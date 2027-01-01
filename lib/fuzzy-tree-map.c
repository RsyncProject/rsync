/*
 * Support for --fuzzy-tree: alternate basis files from anywhere in the
 * destination tree.
 *
 * Copyright (C) 2026 Eugene San (eugenesan)
 *
 * This program is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation; either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License along
 * with this program; if not, visit the http://fsf.org website.
 */

/*
 * Design summary
 *
 * The receiving side builds a match map once, after the complete file list
 * has arrived and before the generator and receiver processes are forked,
 * so both processes inherit the same map and no peer-supplied path is ever
 * trusted for a basis.
 *
 *  1. Every regular source file that is missing on the receiver is noted.
 *     If there are none, nothing else is done (no tree walk).
 *  2. The destination tree is walked once without following symlinks,
 *     honoring daemon "exclude" rules and --one-file-system.  Candidates
 *     are extraneous regular files (not part of the transfer), and files of
 *     the transfer that are already up to date, which this run will not
 *     rewrite.
 *  3. Candidates are matched to missing files in tiers, strongest first:
 *       exact       same checksum with -c, else same size and mtime down to
 *                   equal non-zero nanoseconds, paired unambiguously
 *       basename    same name (ignoring case), best common trailing path
 *       same-dir    similar name, same extension, in the file's own
 *                   directory (what --fuzzy does)
 *       directory   a sibling of an already-matched file came from
 *                   directory D, so look in D for a similar name with the
 *                   same extension, or failing that the same size and
 *                   mtime second (as same-dir also does)
 *       similar     same extension, similar size, similar name, anywhere
 *       size        same extension, nearly the same size (large files)
 *     Exact matches may be shared.  Any other candidate is claimed by at
 *     most one missing file, best-ranked proposals first.
 *
 * An exact match is hard-linked (an extraneous file, with a --delete option,
 * when the attributes already agree and --inplace is not in use) or copied
 * (reflinked where the filesystem supports it) by the generator, without
 * any data transfer.  Any other match becomes a read-only delta basis; old
 * files are never modified.  A delta basis that turns out to hold exactly
 * the new data is hard-linked by the receiver when an exact match would
 * have been (see fuzzy_tree_verify_link()), so nothing is written.
 * Extraneous candidates in use stay in place until the transfer is over:
 * their deletion (or that of a directory holding them) is deferred to the
 * end of the run.
 */

#include "rsync.h"
#include "ifuncs.h"

#ifdef HAVE_SYS_MMAN_H
#include <sys/mman.h>
#endif

#ifdef SUPPORT_FUZZY_TREE

extern int am_daemon;
extern int dry_run;
extern int always_checksum;
extern int size_only;
extern int ignore_times;
extern int inplace;
extern int one_file_system;
extern int whole_file;
extern int whole_file_implied;
extern int sparse_files;
extern int ignore_non_existing;
extern int flist_csum_len;
extern int fuzzy_tree;
extern int fuzzy_tree_extended;
extern int fuzzy_tree_link;
extern int delete_mode;
extern int delay_updates;
extern int cvs_exclude;
extern struct file_list *first_flist;
extern filter_rule_list filter_list, daemon_filter_list;

/* Tuning.  Each value is a trade-off between finding a basis and the cost of
 * looking for one (or of trying a poor one); see the --fuzzy-tree section of
 * the project readme for the reasoning. */

/* Minimum size of a missing file for the directory and similar tiers, which
 * compare names across directories.  Below it, a file still gets a basis by
 * the same name anywhere, or by a similar name in its own directory. */
#define FT_MIN_NAME_SIZE ((OFF_T)8 * 1024)
/* Minimum size for the size tier, which ignores names: among many files of
 * one type (photos), a size-only match below this is mostly a coincidence. */
#define FT_MIN_SIZE_TIER ((OFF_T)32 * 1024 * 1024)
/* A candidate's size must be within this factor of the new file's size in
 * the basename and same-directory tiers (a strong hint, even if the file
 * grew a lot)... */
#define FT_NEAR_SIZE_FACTOR 4
/* ...and within this factor in the directory and similar tiers. */
#define FT_SIZE_FACTOR 2
/* Size tier: sizes must be within this many parts per thousand (1%). */
#define FT_SIZE_TIER_PERMILLE 10
/* Name similarity: the longest common substring of the two names (without
 * extensions, ignoring case) must cover this percentage of the shorter
 * name, and be at least FT_MIN_COMMON characters long.  This accepts added
 * or removed prefixes and suffixes ("unreported" -> "Reported-20261201"),
 * and rejects names that only share a few characters ("IMG00001" ->
 * "IMG01234"). */
#define FT_NAME_COVERAGE 60
#define FT_MIN_COMMON 3
/* Names (without extension) longer than this are only compared for
 * equality. */
#define FT_MAX_NAME_CMP 255
/* Same-directory, directory, similar and size tiers: at most this many
 * candidates (nearest in size first) are compared with each missing file. */
#define FT_SIMILAR_LIMIT 256
/* Basename tier: candidates with the same name are sorted by their
 * directories from the deepest component up, so the best-placed ones are
 * next to the missing file's own position; this many on each side are
 * examined. */
#define FT_NAME_WINDOW 16
/* At most this many proposals are kept per missing file and tier. */
#define FT_MAX_PROPOSALS 4
/* Without --checksum, exact matches are only paired within groups of at
 * most this many files sharing size and mtime; larger groups are left to
 * the delta tiers. */
#define FT_MAX_KEY_GROUP 1000

#define FT_NO_RANK 0xFFFFFFFFU

/* Candidate flags. */
#define FTC_CLAIMED 0x01	/* given to a missing file as a delta basis */
#define FTC_SUM_DONE 0x02	/* cand_sums[] holds this file's checksum */
#define FTC_SUM_BAD 0x04	/* in the transfer, and its checksum differs from
				 * the sender's: this run will rewrite it */

/* Tiers, for statistics. */
enum { FT_TIER_EXACT, FT_TIER_BASENAME, FT_TIER_SAMEDIR, FT_TIER_DIRECTORY,
       FT_TIER_SIMILAR, FT_TIER_SIZE, FT_TIER_CNT };

/* A file in the destination that may serve as a basis. */
struct ft_cand {
	const char *path;	/* relative to the destination root (in the arena) */
	struct file_struct *xfer_file; /* its file-list entry when the path is part
				 * of the transfer (an up-to-date file); NULL
				 * for an extraneous file */
	OFF_T size;		/* size in bytes */
	time_t mtime;		/* modification time, seconds... */
	uint32 mtime_nsec;	/* ...and nanoseconds (0 if unknown) */
	dev_t dev;		/* device and inode: the generator checks that */
	ino_t ino;		/* the file did not change before using it */
	uint16 dirlen;		/* length of the directory part, 0 at the top */
	uint16 ext_off;		/* offset of the extension (the last ".x") in
				 * path, or of the terminating '\0' if none */
	uchar flags;		/* FTC_* bits */
};

/* A sibling-based guess: files of new_dir came from old_dir. */
struct ft_dirpair {
	const char *new_dir;	/* file->dirname of a matched file, or "" */
	const char *old_dir;	/* the candidate's directory (points into its path) */
	int old_dirlen;		/* length of old_dir */
};

/* A proposed (missing file, candidate) pairing for the delta tiers. */
struct ft_pair {
	int32 file;		/* index in first_flist->files */
	int32 cand;		/* index in cands */
	uint32 rank;		/* lower is better */
	OFF_T gap;		/* size difference, the tie-breaker */
	uchar tier;		/* FT_TIER_* (statistics) */
};

/* A deletion that waits for the end of the transfer. */
struct ft_deferred {
	char *path;		/* as passed to delete_item() */
	uint16 mode;		/* the item's mode at the time */
	uint16 flags;		/* the delete_item() flags */
};

/* All candidates found by the walk. */
static struct ft_cand *cands;
static int cand_cnt, cand_alloc;
/* Checksums of candidates (MAX_DIGEST_LEN bytes each), only with -c. */
static char *cand_sums;
/* Storage for candidate paths, carved from large blocks. */
static char *arena_ptr;
static size_t arena_left;

/* The map, indexed like first_flist->files: the candidate chosen for each
 * file (-1 for none) and its kind (FT_KIND_*). */
static int32 *match_cand;
static uchar *match_kind;
static int match_cnt;		/* entries in match_cand[] and match_kind[] */
static int ndx_base;		/* first_flist->ndx_start: wire ndx -> index */
static int tier_counts[FT_TIER_CNT]; /* matches per tier (debug output) */

/* Proposals collected by the current delta tier. */
static struct ft_pair *pairs;
static int pair_cnt, pair_alloc;

/* Sorted paths of the extraneous candidates in use, for deferral. */
static const char **busy;
static int busy_cnt;
/* Deletions put off until fuzzy_tree_flush_deletes(). */
static int deferring;		/* set while deletions may be deferred */
static struct ft_deferred *deferred;
static int deferred_cnt, deferred_alloc;

static dev_t root_dev;		/* device of the destination root (for -x) */
static int clone_ok;		/* reflinks work in the destination root */
static dev_t clone_dev;		/* ...on this device */
static struct ft_cand *cmp_cands; /* the array the comparators sort into */

static const char *arena_strdup(const char *s, size_t len)
{
	char *p;

	if (len + 1 > arena_left) {
		size_t sz = len + 1 > 256 * 1024 ? len + 1 : 256 * 1024;
		arena_ptr = new_array(char, sz);
		arena_left = sz;
	}
	p = arena_ptr;
	memcpy(p, s, len);
	p[len] = '\0';
	arena_ptr += len + 1;
	arena_left -= len + 1;
	return p;
}

static inline const char *cand_base(const struct ft_cand *c)
{
	return c->path + (c->dirlen ? c->dirlen + 1 : 0);
}

static inline const char *cand_ext(const struct ft_cand *c)
{
	return c->path + c->ext_off;
}

/* The extension of a basename, including the dot, or "" (a leading dot is
 * a hidden-file prefix, not an extension). */
static const char *name_ext(const char *base)
{
	const char *dot = strrchr(base, '.');
	if (!dot || dot == base)
		return base + strlen(base);
	return dot;
}

static int size_within(OFF_T want, OFF_T have, int factor)
{
	if (have <= 0)
		return 0;
	if (have > want)
		return have / factor <= want;
	return want / factor <= have;
}

static OFF_T size_gap(OFF_T a, OFF_T b)
{
	return a > b ? a - b : b - a;
}

/* Number of identical trailing directory components of two directory
 * strings ("" is the top level). */
static int common_dir_suffix(const char *d1, int len1, const char *d2, int len2)
{
	int n = 0;

	while (len1 > 0 && len2 > 0) {
		int s1 = len1, s2 = len2;
		while (s1 > 0 && d1[s1-1] != '/')
			s1--;
		while (s2 > 0 && d2[s2-1] != '/')
			s2--;
		if (len1 - s1 != len2 - s2 || memcmp(d1 + s1, d2 + s2, len1 - s1) != 0)
			break;
		n++;
		len1 = s1 ? s1 - 1 : 0;
		len2 = s2 ? s2 - 1 : 0;
	}
	return n;
}

/* Compare two directory strings component by component, deepest first
 * ("x/b/c" sorts next to "a/b/c"), so that directories with the longest
 * common trailing path are adjacent once sorted. */
static int cmp_dir_rev(const char *d1, int l1, const char *d2, int l2)
{
	while (l1 > 0 && l2 > 0) {
		int s1 = l1, s2 = l2, n1, n2, diff;
		while (s1 > 0 && d1[s1-1] != '/')
			s1--;
		while (s2 > 0 && d2[s2-1] != '/')
			s2--;
		n1 = l1 - s1;
		n2 = l2 - s2;
		diff = memcmp(d1 + s1, d2 + s2, n1 < n2 ? n1 : n2);
		if (diff)
			return diff;
		if (n1 != n2)
			return n1 < n2 ? -1 : 1;
		l1 = s1 ? s1 - 1 : 0;
		l2 = s2 ? s2 - 1 : 0;
	}
	return (l1 > 0) - (l2 > 0);
}

static int file_dirlen(struct file_struct *file)
{
	return file->dirname ? (int)strlen(file->dirname) : 0;
}

static const char *file_dir(struct file_struct *file)
{
	return file->dirname ? file->dirname : "";
}

static void add_cand(const char *path, int dirlen, const STRUCT_STAT *st,
		     struct file_struct *xfer_file)
{
	struct ft_cand *c;
	size_t len = strlen(path);

	if (len > 0xFFFF)
		return;
	if (cand_cnt == cand_alloc) {
		cand_alloc = cand_alloc ? cand_alloc * 2 : 1024;
		cands = realloc_array(cands, struct ft_cand, cand_alloc);
	}
	c = &cands[cand_cnt++];
	memset(c, 0, sizeof *c);
	c->path = arena_strdup(path, len);
	c->xfer_file = xfer_file;
	c->dirlen = dirlen;
	c->ext_off = name_ext(cand_base(c)) - c->path;
	c->size = st->st_size;
	c->mtime = st->st_mtime;
#ifdef ST_MTIME_NSEC
	c->mtime_nsec = st->ST_MTIME_NSEC;
#endif
	c->dev = st->st_dev;
	c->ino = st->st_ino;
}

static int tree_has_filters(void)
{
	return filter_list.head || daemon_filter_list.head || cvs_exclude;
}

/* Would the generator leave this file of the transfer alone (rsync's quick
 * check)?  Only such files can be a stable basis for another file. */
static int xfer_up_to_date(struct file_struct *file, const STRUCT_STAT *st)
{
	uint32 nsec = 0;

	if (ignore_times || st->st_size != F_LENGTH(file))
		return 0;
	if (size_only > 0)
		return 1;
#ifdef ST_MTIME_NSEC
	nsec = st->ST_MTIME_NSEC;
#endif
	return same_time(st->st_mtime, nsec, file->modtime, F_MOD_NSEC_or_0(file));
}

#if defined AT_FDCWD && defined O_NOFOLLOW && defined O_DIRECTORY
/* Walk the directory open on dfd (which this function closes), whose path
 * relative to the destination root is path[0..plen). */
static void walk_dir(int dfd, char *path, int plen)
{
	struct dirent *di;
	DIR *d;
	int dir_fd;
	void *save_filters;

	if (!(d = fdopendir(dfd))) {
		close(dfd);
		return;
	}
	if ((dir_fd = dirfd(d)) < 0) {
		closedir(d);
		return;
	}

	if (plen)
		path[plen] = '\0';
	save_filters = tree_has_filters() ? push_local_filters(path, plen) : NULL;

	while ((di = readdir(d)) != NULL) {
		const char *name = di->d_name;
		int nlen = strlen(name), len;
		STRUCT_STAT st;

		if (name[0] == '.' && (!name[1] || (name[1] == '.' && !name[2])))
			continue;
		len = plen ? plen + 1 + nlen : nlen;
		if (len >= MAXPATHLEN)
			continue;
		if (plen) {
			path[plen] = '/';
			memcpy(path + plen + 1, name, nlen + 1);
		} else
			memcpy(path, name, nlen + 1);

		if (fstatat(dir_fd, name, &st, AT_SYMLINK_NOFOLLOW) < 0)
			goto next_entry;

		if (S_ISDIR(st.st_mode)) {
			int sub;
			if (one_file_system && st.st_dev != root_dev)
				goto next_entry;
			if (name_is_excluded(path, NAME_IS_DIR, ALL_FILTERS))
				goto next_entry;
			sub = openat(dir_fd, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW);
			if (sub >= 0)
				walk_dir(sub, path, len);
		} else if (S_ISREG(st.st_mode) && st.st_size > 0) {
			int j;
			if (name_is_excluded(path, 0, ALL_FILTERS))
				goto next_entry;
			if ((j = flist_find_name(first_flist, path, -1)) < 0)
				add_cand(path, plen, &st, NULL);
			else {
				/* Part of the transfer: usable only if rsync
				 * will not rewrite it. */
				struct file_struct *f = first_flist->sorted[j];
				if (F_IS_ACTIVE(f) && S_ISREG(f->mode) && xfer_up_to_date(f, &st))
					add_cand(path, plen, &st, f);
			}
		}
	  next_entry:
		path[plen] = '\0';
	}
	path[plen] = '\0';
	if (save_filters)
		pop_local_filters(save_filters);
	closedir(d);
}
#endif

/* Checksum of candidate c (computed once, only with -c). */
static const char *cand_sum(struct ft_cand *c)
{
	char *sum = cand_sums + (size_t)(c - cands) * MAX_DIGEST_LEN;

	if (!(c->flags & FTC_SUM_DONE)) {
		STRUCT_STAT st;
		memset(&st, 0, sizeof st);
		st.st_size = c->size;
		st.st_mtime = c->mtime;
		file_checksum(c->path, &st, sum);
		c->flags |= FTC_SUM_DONE;
		if (c->xfer_file && memcmp(sum, F_SUM(c->xfer_file), flist_csum_len) != 0)
			c->flags |= FTC_SUM_BAD;
	}
	return sum;
}

/* Is candidate c's content stable for this run?  An up-to-date file of the
 * transfer is rewritten anyway when -c finds its checksum differs. */
static int cand_stable(struct ft_cand *c)
{
	if (!c->xfer_file || always_checksum <= 0)
		return 1;
	cand_sum(c);
	return !(c->flags & FTC_SUM_BAD);
}

static int cmp_by_size(const void *p1, const void *p2)
{
	const struct ft_cand *a = &cmp_cands[*(const int32 *)p1];
	const struct ft_cand *b = &cmp_cands[*(const int32 *)p2];

	if (a->size != b->size)
		return a->size < b->size ? -1 : 1;
	if (a->mtime != b->mtime)
		return a->mtime < b->mtime ? -1 : 1;
	if (a->mtime_nsec != b->mtime_nsec)
		return a->mtime_nsec < b->mtime_nsec ? -1 : 1;
	return strcmp(a->path, b->path);
}

/* Order of the basename tier: name (ignoring case), then directory deepest
 * component first. */
static int cmp_name_key(const char *b1, const char *d1, int dl1,
			const char *b2, const char *d2, int dl2)
{
	int diff = strcasecmp(b1, b2);
	return diff ? diff : cmp_dir_rev(d1, dl1, d2, dl2);
}

static int cmp_by_name(const void *p1, const void *p2)
{
	const struct ft_cand *a = &cmp_cands[*(const int32 *)p1];
	const struct ft_cand *b = &cmp_cands[*(const int32 *)p2];
	int diff = cmp_name_key(cand_base(a), a->path, a->dirlen,
				cand_base(b), b->path, b->dirlen);

	return diff ? diff : strcmp(a->path, b->path);
}

static int cmp_by_ext_size(const void *p1, const void *p2)
{
	const struct ft_cand *a = &cmp_cands[*(const int32 *)p1];
	const struct ft_cand *b = &cmp_cands[*(const int32 *)p2];
	int diff = strcasecmp(cand_ext(a), cand_ext(b));

	if (diff)
		return diff;
	if (a->size != b->size)
		return a->size < b->size ? -1 : 1;
	return strcmp(a->path, b->path);
}

/* Order of the directory tiers: directory, extension (ignoring case), size.
 * The candidates of one directory and extension are then contiguous and
 * sorted by size. */
static int cmp_dir_key(const char *d1, int l1, const char *d2, int l2)
{
	int diff = memcmp(d1, d2, l1 < l2 ? l1 : l2);
	return diff ? diff : l1 - l2;
}

static int cmp_by_dir_ext_size(const void *p1, const void *p2)
{
	const struct ft_cand *a = &cmp_cands[*(const int32 *)p1];
	const struct ft_cand *b = &cmp_cands[*(const int32 *)p2];
	int diff = cmp_dir_key(a->path, a->dirlen, b->path, b->dirlen);

	if (diff)
		return diff;
	if ((diff = strcasecmp(cand_ext(a), cand_ext(b))) != 0)
		return diff;
	if (a->size != b->size)
		return a->size < b->size ? -1 : 1;
	return strcmp(a->path, b->path);
}

/* Order wanted files (file-list indexes) by size, mtime and nanoseconds,
 * to find the files that share an identity key. */
static int cmp_wanted_key(const void *p1, const void *p2)
{
	struct file_struct *a = first_flist->files[*(const int32 *)p1];
	struct file_struct *b = first_flist->files[*(const int32 *)p2];
	uint32 an = F_MOD_NSEC_or_0(a), bn = F_MOD_NSEC_or_0(b);

	if (F_LENGTH(a) != F_LENGTH(b))
		return F_LENGTH(a) < F_LENGTH(b) ? -1 : 1;
	if (a->modtime != b->modtime)
		return a->modtime < b->modtime ? -1 : 1;
	if (an != bn)
		return an < bn ? -1 : 1;
	return strcmp(a->basename, b->basename);
}

static int cmp_str(const void *p1, const void *p2)
{
	return strcmp(*(const char * const *)p1, *(const char * const *)p2);
}

static int cmp_dirpair(const void *p1, const void *p2)
{
	const struct ft_dirpair *a = p1, *b = p2;
	return strcmp(a->new_dir, b->new_dir);
}

static int32 *sorted_index(int (*cmp)(const void *, const void *))
{
	int32 *idx = new_array(int32, cand_cnt);
	int i;

	for (i = 0; i < cand_cnt; i++)
		idx[i] = i;
	cmp_cands = cands;
	qsort(idx, cand_cnt, sizeof idx[0], cmp);
	return idx;
}

/* How well a candidate is placed for a file: +1000 for the same name
 * (ignoring case), +1 more if the case agrees too, +2 per identical trailing
 * directory component. */
static int path_score(struct ft_cand *c, struct file_struct *file)
{
	const char *base = cand_base(c);
	int score = common_dir_suffix(c->path, c->dirlen, file_dir(file), file_dirlen(file)) * 2;

	if (strcasecmp(base, file->basename) == 0)
		score += strcmp(base, file->basename) == 0 ? 1001 : 1000;
	return score;
}

/* Similarity of two names with the same extension, compared without the
 * extension and ignoring case: the longest common substring must cover
 * FT_NAME_COVERAGE percent of the shorter name.  Returns a rank (lower is
 * better: more coverage, then closer lengths) or FT_NO_RANK. */
static uint32 name_rank(const char *n1, int l1, const char *n2, int l2)
{
	unsigned short row[2][FT_MAX_NAME_CMP + 1];
	int minlen = l1 < l2 ? l1 : l2, best = 0, i, j, cov;

	if (minlen <= 0)
		return FT_NO_RANK;
	if (l1 > FT_MAX_NAME_CMP || l2 > FT_MAX_NAME_CMP || minlen < FT_MIN_COMMON) {
		/* Too long or too short to judge: only equal names count. */
		return l1 == l2 && strncasecmp(n1, n2, l1) == 0 ? 0 : FT_NO_RANK;
	}
	memset(row, 0, sizeof row);
	for (i = 1; i <= l1; i++) {
		unsigned short *cur = row[i & 1], *prev = row[!(i & 1)];
		for (j = 1; j <= l2; j++) {
			if (tolower((uchar)n1[i-1]) == tolower((uchar)n2[j-1])) {
				cur[j] = prev[j-1] + 1;
				if (cur[j] > best)
					best = cur[j];
			} else
				cur[j] = 0;
		}
	}
	if (best < FT_MIN_COMMON || best * 100 < minlen * FT_NAME_COVERAGE)
		return FT_NO_RANK;
	cov = best * 1000 / minlen;
	return (uint32)(1000 - cov) << 16 | (uint32)(l1 > l2 ? l1 - l2 : l2 - l1);
}

/* name_rank() for a candidate and a file (extensions already equal). */
static uint32 cand_name_rank(struct ft_cand *c, struct file_struct *file)
{
	const char *base = cand_base(c);
	return name_rank(base, cand_ext(c) - base,
			 file->basename, name_ext(file->basename) - file->basename);
}

static void set_match(int i, int32 c, int kind, int tier)
{
	match_cand[i] = c;
	match_kind[i] = kind;
	tier_counts[tier]++;
	if (kind != FT_KIND_EXACT)
		cands[c].flags |= FTC_CLAIMED;
}

/* Is candidate c an exact match for file, i.e. can its content be adopted
 * without any verification?  This is stricter than rsync's quick check,
 * which only ever compares a file with the old version of the same name:
 *  - with --checksum, the whole-file checksums must agree;
 *  - otherwise size and mtime must agree down to the same non-zero
 *    nanoseconds (--size-only and --ignore-times do not weaken this).
 * A whole-second mtime is too common to identify a file in another place
 * (archive extraction, FAT, protocol < 31), even with the same name.
 * Anything else can still be a (verified) delta basis. */
static int exact_match(struct ft_cand *c, struct file_struct *file)
{
	uint32 nsec;

	if (c->size != F_LENGTH(file) || !cand_stable(c))
		return 0;
	if (always_checksum > 0)
		return memcmp(cand_sum(c), F_SUM(file), flist_csum_len) == 0;
	if (ignore_times || c->mtime != file->modtime)
		return 0;
	nsec = F_MOD_NSEC_or_0(file);
	return nsec != 0 && nsec == c->mtime_nsec;
}

/* Without --checksum, size and mtime (to the nanosecond) only identify a
 * file in another place if the pairing is unambiguous: candidate c must be
 * the single best-placed match for the missing file (same name first, then
 * the longest common directory suffix), and that file must in turn be the
 * single best-placed of the missing files that share the key.  Files
 * stamped with one time (touch -r, cp -p of a batch, ...) would otherwise be
 * paired arbitrarily; ambiguous ones are left to the verified delta tiers. */
static void tier_exact(int32 *wanted, int wanted_cnt, int32 *by_size)
{
	int32 *by_key = NULL;
	int *grp_start = NULL, *grp_end = NULL;
	int w;

	if (always_checksum <= 0) {
		int start, j;
		by_key = new_array(int32, wanted_cnt);
		memcpy(by_key, wanted, wanted_cnt * sizeof (int32));
		qsort(by_key, wanted_cnt, sizeof (int32), cmp_wanted_key);
		grp_start = new_array0(int, match_cnt);
		grp_end = new_array0(int, match_cnt);
		for (start = 0; start < wanted_cnt; start = j) {
			struct file_struct *f0 = first_flist->files[by_key[start]];
			int m;
			for (j = start + 1; j < wanted_cnt; j++) {
				struct file_struct *f = first_flist->files[by_key[j]];
				if (F_LENGTH(f) != F_LENGTH(f0) || f->modtime != f0->modtime
				 || F_MOD_NSEC_or_0(f) != F_MOD_NSEC_or_0(f0))
					break;
			}
			for (m = start; m < j; m++) {
				grp_start[by_key[m]] = start;
				grp_end[by_key[m]] = j;
			}
		}
	}

	for (w = 0; w < wanted_cnt; w++) {
		int i = wanted[w];
		struct file_struct *file = first_flist->files[i];
		OFF_T len = F_LENGTH(file);
		int lo = 0, hi = cand_cnt, best = -1, best_score = -1, tied = 0, n = 0;

		while (lo < hi) {
			int mid = (lo + hi) / 2;
			if (cands[by_size[mid]].size < len)
				lo = mid + 1;
			else
				hi = mid;
		}
		for ( ; lo < cand_cnt && cands[by_size[lo]].size == len; lo++) {
			struct ft_cand *c = &cands[by_size[lo]];
			int score;
			if (!exact_match(c, file))
				continue;
			n++;
			score = path_score(c, file);
			if (score > best_score) {
				best_score = score;
				best = by_size[lo];
				tied = 0;
			} else if (score == best_score)
				tied = 1;
		}
		if (best >= 0 && by_key) {
			int gs = grp_start[i], ge = grp_end[i], k;
			if (tied || n > FT_MAX_KEY_GROUP || ge - gs > FT_MAX_KEY_GROUP)
				continue;
			/* Is this file the single best-placed taker of best? */
			for (k = gs; k < ge; k++) {
				int other = by_key[k];
				if (other != i
				 && path_score(&cands[best], first_flist->files[other]) >= best_score)
					break;
			}
			if (k < ge)
				continue;
		}
		if (best >= 0)
			set_match(i, best, FT_KIND_EXACT, FT_TIER_EXACT);
	}

	free(by_key);
	free(grp_start);
	free(grp_end);
}

/* The delta tiers collect proposals per missing file (only its best few are
 * kept), then hand out candidates best-ranked first, so that a file early in
 * the list cannot take the basis that suits a later file better. */
static struct ft_pair best_props[FT_MAX_PROPOSALS];
static int best_cnt;

static int pair_better(const struct ft_pair *a, const struct ft_pair *b)
{
	return a->rank != b->rank ? a->rank < b->rank : a->gap < b->gap;
}

/* Remember a proposal for the current file if it is among its best. */
static void consider(int32 file, int32 cand, uint32 rank, OFF_T gap, int tier)
{
	struct ft_pair p;
	int k;

	p.file = file;
	p.cand = cand;
	p.rank = rank;
	p.gap = gap;
	p.tier = tier;
	if (best_cnt == FT_MAX_PROPOSALS) {
		if (!pair_better(&p, &best_props[best_cnt-1]))
			return;
		best_cnt--;
	}
	for (k = best_cnt; k > 0 && pair_better(&p, &best_props[k-1]); k--)
		best_props[k] = best_props[k-1];
	best_props[k] = p;
	best_cnt++;
}

/* Move the current file's best proposals to the tier's list. */
static void propose_best(void)
{
	int k;

	for (k = 0; k < best_cnt; k++) {
		if (pair_cnt == pair_alloc) {
			pair_alloc = pair_alloc ? pair_alloc * 2 : 1024;
			pairs = realloc_array(pairs, struct ft_pair, pair_alloc);
		}
		pairs[pair_cnt++] = best_props[k];
	}
	best_cnt = 0;
}

static int cmp_pairs(const void *p1, const void *p2)
{
	const struct ft_pair *a = p1, *b = p2;

	if (a->rank != b->rank)
		return a->rank < b->rank ? -1 : 1;
	if (a->gap != b->gap)
		return a->gap < b->gap ? -1 : 1;
	if (a->file != b->file)
		return a->file < b->file ? -1 : 1;
	return a->cand < b->cand ? -1 : a->cand > b->cand;
}

static void assign_proposals(void)
{
	int j;

	if (pair_cnt)
		qsort(pairs, pair_cnt, sizeof pairs[0], cmp_pairs);
	for (j = 0; j < pair_cnt; j++) {
		struct ft_pair *p = &pairs[j];
		struct ft_cand *c = &cands[p->cand];
		if (match_cand[p->file] >= 0 || c->flags & FTC_CLAIMED || !cand_stable(c))
			continue;
		set_match(p->file, p->cand, FT_KIND_DELTA, p->tier);
	}
	pair_cnt = 0;
}

static int still_wanted(int i, OFF_T min_size)
{
	return match_cand[i] < 0 && F_LENGTH(first_flist->files[i]) >= min_size;
}

/* Same name (ignoring case), wherever it is: rank by the common trailing
 * path, then by size.  Same-named candidates are sorted by directory,
 * deepest component first, so the best-placed ones sit next to the missing
 * file's own position in that order: only a small window is examined. */
static void tier_basename(int32 *wanted, int wanted_cnt, int32 *by_name)
{
	int w;

	for (w = 0; w < wanted_cnt; w++) {
		int i = wanted[w];
		struct file_struct *file = first_flist->files[i];
		const char *dir = file_dir(file);
		int dirlen = file_dirlen(file);
		OFF_T len = F_LENGTH(file);
		int lo = 0, hi = cand_cnt, j, end;

		if (!still_wanted(i, 1))
			continue;
		while (lo < hi) {
			int mid = (lo + hi) / 2;
			struct ft_cand *c = &cands[by_name[mid]];
			if (cmp_name_key(cand_base(c), c->path, c->dirlen,
					 file->basename, dir, dirlen) < 0)
				lo = mid + 1;
			else
				hi = mid;
		}
		j = lo > FT_NAME_WINDOW ? lo - FT_NAME_WINDOW : 0;
		end = lo + FT_NAME_WINDOW < cand_cnt ? lo + FT_NAME_WINDOW : cand_cnt;
		for ( ; j < end; j++) {
			struct ft_cand *c = &cands[by_name[j]];
			int score;
			if (c->flags & FTC_CLAIMED || strcasecmp(cand_base(c), file->basename) != 0
			 || !size_within(len, c->size, FT_NEAR_SIZE_FACTOR))
				continue;
			score = path_score(c, file);
			consider(i, by_name[j], 0xFFFFU - (score < 0xFFFF ? score : 0xFFFF),
				 size_gap(len, c->size), FT_TIER_BASENAME);
		}
		propose_best();
	}
	assign_proposals();
}

/* First position in by_dir whose (directory, extension) is not below
 * (dir, ext) -- or, with upper set, is above it.  ext NULL compares the
 * directory alone. */
static int dir_bound(int32 *by_dir, const char *dir, int dirlen, const char *ext, int upper)
{
	int lo = 0, hi = cand_cnt;

	while (lo < hi) {
		int mid = (lo + hi) / 2;
		struct ft_cand *c = &cands[by_dir[mid]];
		int diff = cmp_dir_key(c->path, c->dirlen, dir, dirlen);
		if (diff == 0 && ext)
			diff = strcasecmp(cand_ext(c), ext);
		if (diff < 0 || (upper && diff == 0))
			lo = mid + 1;
		else
			hi = mid;
	}
	return lo;
}

/* Propose candidates of directory dir (direct children) with file's
 * extension and a size within factor: similar names first, then (same
 * directory only, as --fuzzy does) a file with the same size and modified
 * second.  At most FT_SIMILAR_LIMIT candidates, nearest in size first. */
static void scan_dir(int i, const char *dir, int dirlen, int32 *by_dir,
		     int factor, int tier)
{
	struct file_struct *file = first_flist->files[i];
	OFF_T len = F_LENGTH(file);
	const char *ext = name_ext(file->basename);
	int lo, hi, start, end, examined = 0;

	/* The range of this directory and extension (binary searches: a
	 * linear scan would make a big directory quadratic). */
	start = dir_bound(by_dir, dir, dirlen, ext, 0);
	end = dir_bound(by_dir, dir, dirlen, ext, 1);
	if (start == end)
		return;

	lo = start, hi = end;
	while (lo < hi) {
		int mid = (lo + hi) / 2;
		if (cands[by_dir[mid]].size < len)
			lo = mid + 1;
		else
			hi = mid;
	}
	hi = lo;
	lo--;
	while (examined < FT_SIMILAR_LIMIT) {
		int use_lo = lo >= start && size_within(len, cands[by_dir[lo]].size, factor);
		int use_hi = hi < end && size_within(len, cands[by_dir[hi]].size, factor);
		struct ft_cand *c;
		int32 ci;
		uint32 rank;
		if (!use_lo && !use_hi)
			break;
		if (use_lo && use_hi)
			use_lo = size_gap(len, cands[by_dir[lo]].size) <= size_gap(len, cands[by_dir[hi]].size);
		ci = use_lo ? by_dir[lo--] : by_dir[hi++];
		examined++;
		c = &cands[ci];
		if (c->flags & FTC_CLAIMED)
			continue;
		if ((rank = cand_name_rank(c, file)) != FT_NO_RANK)
			consider(i, ci, rank, size_gap(len, c->size), tier);
		else if ((tier == FT_TIER_SAMEDIR || tier == FT_TIER_DIRECTORY)
		      && c->size == len && c->mtime == file->modtime)
			consider(i, ci, 0x80000000U, 0, tier);
	}
}

/* When nothing with the file's extension was found in its own directory,
 * look at other extensions there too, as --fuzzy does ("notes.txt" ->
 * "notes.md"), ranked after every same-extension match.  These are not
 * sorted by size, so at most FT_SIMILAR_LIMIT are compared. */
static void scan_dir_other_ext(int i, const char *dir, int dirlen, int32 *by_dir)
{
	struct file_struct *file = first_flist->files[i];
	const char *base = file->basename;
	int blen = name_ext(base) - base;
	OFF_T len = F_LENGTH(file);
	const char *ext = name_ext(base);
	int lo = dir_bound(by_dir, dir, dirlen, NULL, 0);
	int end = dir_bound(by_dir, dir, dirlen, NULL, 1);
	int same_start = dir_bound(by_dir, dir, dirlen, ext, 0);
	int same_end = dir_bound(by_dir, dir, dirlen, ext, 1);
	int examined = 0;

	for ( ; lo < end && examined < FT_SIMILAR_LIMIT; lo++) {
		struct ft_cand *c;
		const char *cbase;
		uint32 rank;
		if (lo == same_start && same_end > same_start) {
			lo = same_end - 1;	/* skip the file's own extension */
			continue;
		}
		c = &cands[by_dir[lo]];
		examined++;
		if (c->flags & FTC_CLAIMED || !size_within(len, c->size, FT_NEAR_SIZE_FACTOR))
			continue;
		cbase = cand_base(c);
		rank = name_rank(cbase, cand_ext(c) - cbase, base, blen);
		if (rank != FT_NO_RANK)
			consider(i, by_dir[lo], 0x40000000U | rank, size_gap(len, c->size), FT_TIER_SAMEDIR);
	}
}

/* A similar name in the file's own directory, at any size: what --fuzzy
 * does (a file renamed where it is). */
static void tier_samedir(int32 *wanted, int wanted_cnt, int32 *by_dir)
{
	int w;

	for (w = 0; w < wanted_cnt; w++) {
		int i = wanted[w];
		struct file_struct *file = first_flist->files[i];
		if (!still_wanted(i, 1))
			continue;
		scan_dir(i, file_dir(file), file_dirlen(file), by_dir,
			 FT_NEAR_SIZE_FACTOR, FT_TIER_SAMEDIR);
		if (!best_cnt)
			scan_dir_other_ext(i, file_dir(file), file_dirlen(file), by_dir);
		propose_best();
	}
	assign_proposals();
}

/* A similar name with the same extension in the directory that
 * already-matched files of the same new directory came from. */
static void tier_directory(int32 *wanted, int wanted_cnt, int32 *by_dir)
{
	struct ft_dirpair *dirs;
	int dir_cnt = 0, w, i;

	dirs = new_array(struct ft_dirpair, match_cnt);
	for (i = 0; i < match_cnt; i++) {
		struct file_struct *file;
		struct ft_cand *c;
		if (match_cand[i] < 0)
			continue;
		c = &cands[match_cand[i]];
		if (c->xfer_file)	/* a copy, not a move: no hint */
			continue;
		file = first_flist->files[i];
		if (cmp_dir_key(c->path, c->dirlen, file_dir(file), file_dirlen(file)) == 0)
			continue;	/* same directory: tier_samedir() did it */
		dirs[dir_cnt].new_dir = file_dir(file);
		dirs[dir_cnt].old_dir = c->path;
		dirs[dir_cnt].old_dirlen = c->dirlen;
		dir_cnt++;
	}
	if (!dir_cnt) {
		free(dirs);
		return;
	}
	qsort(dirs, dir_cnt, sizeof dirs[0], cmp_dirpair);

	for (w = 0; w < wanted_cnt; w++) {
		struct ft_dirpair key = { NULL, NULL, 0 }, *d;

		i = wanted[w];
		if (!still_wanted(i, FT_MIN_NAME_SIZE))
			continue;
		key.new_dir = file_dir(first_flist->files[i]);
		if (!(d = bsearch(&key, dirs, dir_cnt, sizeof dirs[0], cmp_dirpair)))
			continue;
		scan_dir(i, d->old_dir, d->old_dirlen, by_dir, FT_SIZE_FACTOR, FT_TIER_DIRECTORY);
		propose_best();
	}
	free(dirs);
	assign_proposals();
}

/* Anywhere: a similar name with the same extension and a similar size, or
 * failing that (size tier), the same extension and nearly the same size.
 * Name matches always rank before size-only matches; among them, nearer
 * paths and closer lengths win. */
static void tier_similar(int32 *wanted, int wanted_cnt, int32 *by_ext)
{
	int w;

	for (w = 0; w < wanted_cnt; w++) {
		int i = wanted[w];
		struct file_struct *file = first_flist->files[i];
		OFF_T len = F_LENGTH(file);
		const char *ext = name_ext(file->basename);
		int lo, hi, start, end, examined = 0;

		if (!still_wanted(i, FT_MIN_NAME_SIZE))
			continue;

		/* The range of candidates with the same extension... */
		lo = 0, hi = cand_cnt;
		while (lo < hi) {
			int mid = (lo + hi) / 2;
			if (strcasecmp(cand_ext(&cands[by_ext[mid]]), ext) < 0)
				lo = mid + 1;
			else
				hi = mid;
		}
		start = lo;
		hi = cand_cnt;
		while (lo < hi) {
			int mid = (lo + hi) / 2;
			if (strcasecmp(cand_ext(&cands[by_ext[mid]]), ext) <= 0)
				lo = mid + 1;
			else
				hi = mid;
		}
		end = lo;
		if (start == end)
			continue;

		/* ...then walk outwards from the closest size, nearest first. */
		lo = start, hi = end;
		while (lo < hi) {
			int mid = (lo + hi) / 2;
			if (cands[by_ext[mid]].size < len)
				lo = mid + 1;
			else
				hi = mid;
		}
		hi = lo;
		lo--;
		while (examined < FT_SIMILAR_LIMIT) {
			int use_lo = lo >= start && size_within(len, cands[by_ext[lo]].size, FT_SIZE_FACTOR);
			int use_hi = hi < end && size_within(len, cands[by_ext[hi]].size, FT_SIZE_FACTOR);
			struct ft_cand *c;
			int32 ci;
			uint32 rank;
			OFF_T gap;
			int near;
			if (!use_lo && !use_hi)
				break;
			if (use_lo && use_hi)
				use_lo = size_gap(len, cands[by_ext[lo]].size) <= size_gap(len, cands[by_ext[hi]].size);
			ci = use_lo ? by_ext[lo--] : by_ext[hi++];
			examined++;
			c = &cands[ci];
			if (c->flags & FTC_CLAIMED)
				continue;
			gap = size_gap(len, c->size);
			near = common_dir_suffix(c->path, c->dirlen, file_dir(file), file_dirlen(file));
			near = 0xFF - (near < 0xFF ? near : 0xFF);
			if ((rank = cand_name_rank(c, file)) != FT_NO_RANK) {
				/* coverage, then nearer path, then closer length */
				uint32 lendiff = rank & 0xFFFF;
				rank = (rank & 0xFFFF0000U) | near << 8 | (lendiff < 0xFF ? lendiff : 0xFF);
				consider(i, ci, rank, gap, FT_TIER_SIMILAR);
			} else if (len >= FT_MIN_SIZE_TIER && gap <= len / 1000 * FT_SIZE_TIER_PERMILLE) {
				/* after every name match; closer size, nearer path */
				uint32 permille = (uint32)(gap * 1000 / len);
				consider(i, ci, 0x80000000U | permille << 8 | near, gap, FT_TIER_SIZE);
			}
		}
		propose_best();
	}
	assign_proposals();
}

/* Can files in the destination share data by reflink (FICLONE)?  Tried
 * once, in the destination root, with two unnamed temporary files
 * (O_TMPFILE), so nothing appears in the destination.  Where O_TMPFILE is
 * not supported (NFS), two named temporary files are used and removed at
 * once, except with --dry-run, which then assumes no reflinks.  On NFS the
 * clone is done by the server (NFSv4.2 CLONE), so this tests the whole
 * client/server path. */
static int probe_clone(void)
{
	char buf[4096], tmp1[32], tmp2[32];
	int a = -1, b = -1, ok = 0, named = 0;

	memset(buf, 'x', sizeof buf);
#ifdef O_TMPFILE
	a = open(".", O_TMPFILE | O_RDWR, 0600);
#endif
	if (a < 0) {
		if (dry_run)
			return 0;
		strlcpy(tmp1, ".fuzzy-tree-probe.XXXXXX", sizeof tmp1);
		strlcpy(tmp2, ".fuzzy-tree-probe.XXXXXX", sizeof tmp2);
		if ((a = do_mkstemp(tmp1, 0600)) < 0)
			return 0;
		if ((b = do_mkstemp(tmp2, 0600)) < 0) {
			close(a);
			do_unlink(tmp1);
			return 0;
		}
		named = 1;
	}
#ifdef O_TMPFILE
	else
		b = open(".", O_TMPFILE | O_RDWR, 0600);
#endif
	if (b >= 0 && write(a, buf, sizeof buf) == (ssize_t)sizeof buf)
		ok = do_clone_fd(b, a) == 0;
	if (b >= 0)
		close(b);
	close(a);
	if (named) {
		do_unlink(tmp1);
		do_unlink(tmp2);
	}
	return ok;
}

/* Should a local copy, which defaults to whole files, use a delta update
 * with the basis st instead?  Only where the new file can start as a
 * reflink clone of the basis (same filesystem, reflinks supported, and the
 * receiver's temporary-file path, which --inplace and --sparse bypass):
 * then only the changed blocks are written.  Without reflinks a delta only
 * adds reads, so the whole-file default stands.  An explicit --whole-file
 * or --no-whole-file is always obeyed. */
/* The generator's local copies are written by a process whose statistics
 * are not reported: it counts their blocks here, in memory shared with the
 * receiver (set up before the fork), and the receiver adds them to its own
 * count of blocks written (see fuzzy_tree_copied_blocks()). */
static int64 *gen_blocks;

static void share_block_count(void)
{
#if defined HAVE_MMAP && defined MAP_SHARED && defined MAP_ANONYMOUS
	void *p = mmap(NULL, sizeof (int64), PROT_READ | PROT_WRITE,
		       MAP_SHARED | MAP_ANONYMOUS, -1, 0);
	if (p != MAP_FAILED) {
		gen_blocks = p;
		*gen_blocks = 0;
	}
#endif
}

/* The generator copied a file, writing this many 4 KiB blocks. */
void fuzzy_tree_add_blocks(int64 n)
{
	if (gen_blocks && n > 0)
		*gen_blocks += n;
}

/* The receiver: blocks written by the generator's local copies. */
int64 fuzzy_tree_copied_blocks(void)
{
	return gen_blocks ? *gen_blocks : 0;
}

/* A local copy without reflinks sends whole files, but a delta match with
 * the same size and mtime (to the second) is probably the same data under
 * another name.  When the basis can be hard-linked in place of the new file
 * (it is extraneous and a --delete option removes it), such a file gets a
 * delta update anyway: the receiver writes nothing while every block
 * matches at its own offset, and links the basis if the whole file (and its
 * checksum) verifies.  This costs a read of both files and the block sums
 * on the wire, and saves rewriting the data. */
static int verify_only(void)
{
#ifdef SUPPORT_HARD_LINKS
	return whole_file > 0 && whole_file_implied && !clone_ok && delete_mode
	    && !inplace && !delay_updates && sparse_files <= 0;
#else
	return 0;
#endif
}

/* May the delta basis st for file be verified and then linked?  The caller
 * also checks that the attributes already match (unchanged_attrs()). */
int fuzzy_tree_verify_link(int ndx, STRUCT_STAT *st, struct file_struct *file)
{
#ifdef SUPPORT_HARD_LINKS
	return fuzzy_tree_link && delete_mode && !inplace && !delay_updates
	    && sparse_files <= 0 && fuzzy_tree_may_link(ndx)
	    && S_ISREG(st->st_mode) && st->st_size > 0
	    && st->st_size == F_LENGTH(file) && st->st_mtime == file->modtime;
#else
	(void)ndx; (void)st; (void)file;
	return 0;
#endif
}

int fuzzy_tree_clone_delta(STRUCT_STAT *st)
{
	return clone_ok && whole_file_implied && whole_file > 0 && !inplace
	    && sparse_files <= 0 && S_ISREG(st->st_mode) && st->st_size > 0
	    && st->st_dev == clone_dev;
}

/* Build the match map for flist.  Called on the receiving side, in the
 * destination directory, after the file list is complete and before the
 * generator/receiver fork. */
void fuzzy_tree_build(struct file_list *flist, const char *local_name)
{
	int32 *wanted, *idx;
	int wanted_cnt = 0, i, xfer_cands = 0, verify_cnt = 0, whole_cnt = 0;
	char fbuf[MAXPATHLEN];
	STRUCT_STAT st;

	if (!fuzzy_tree || !fuzzy_tree_extended || !flist || !flist->used || flist != first_flist)
		return;

	/* A local copy defaults to whole files; find out whether reflinks
	 * make delta updates worth it here (this also covers files updated
	 * under their own name, so it is done even with no file missing). */
	if (whole_file > 0 && whole_file_implied && do_stat(".", &st) == 0) {
		clone_dev = st.st_dev;
		clone_ok = probe_clone();
		if (DEBUG_GTE(FUZZY, 1)) {
			rprintf(FINFO, "fuzzy-tree: reflinks %s in the destination\n",
				clone_ok ? "work" : "do not work");
		}
	}

	if (local_name || ignore_non_existing > 0)
		return;

	share_block_count();

	match_cnt = flist->used;
	ndx_base = flist->ndx_start;
	match_cand = new_array(int32, match_cnt);
	match_kind = new_array0(uchar, match_cnt);
	wanted = new_array(int32, match_cnt);

	for (i = 0; i < match_cnt; i++) {
		struct file_struct *file = flist->files[i];
		match_cand[i] = -1;
		if (!F_IS_ACTIVE(file) || !S_ISREG(file->mode) || !F_LENGTH(file))
			continue;
		f_name(file, fbuf);
		if (do_lstat_at(fbuf, &st) == 0 || errno != ENOENT)
			continue;
		wanted[wanted_cnt++] = i;
	}

	if (!wanted_cnt)
		goto done;

#if defined AT_FDCWD && defined O_NOFOLLOW && defined O_DIRECTORY
	{
		int dfd = open(".", O_RDONLY | O_DIRECTORY);
		if (dfd >= 0 && do_fstat(dfd, &st) == 0) {
			root_dev = st.st_dev;
			fbuf[0] = '\0';
			walk_dir(dfd, fbuf, 0);
		} else if (dfd >= 0)
			close(dfd);
	}
#endif

	if (!cand_cnt)
		goto done;
	if (always_checksum > 0)
		cand_sums = new_array(char, (size_t)cand_cnt * MAX_DIGEST_LEN);

	idx = sorted_index(cmp_by_size);
	/* A daemon only adopts content unseen with checksum verification. */
	if (!am_daemon || always_checksum > 0)
		tier_exact(wanted, wanted_cnt, idx);
	free(idx);

	/* Without delta transfers, only exact matches are useful, except
	 * for the matches that can be verified and linked (see
	 * fuzzy_tree_verify_only()). */
	if (whole_file <= 0 || clone_ok || verify_only()) {
		idx = sorted_index(cmp_by_name);
		tier_basename(wanted, wanted_cnt, idx);
		free(idx);
		idx = sorted_index(cmp_by_dir_ext_size);
		tier_samedir(wanted, wanted_cnt, idx);
		tier_directory(wanted, wanted_cnt, idx);
		free(idx);
		idx = sorted_index(cmp_by_ext_size);
		tier_similar(wanted, wanted_cnt, idx);
		free(idx);
	}

	/* A local copy without reflinks sends whole files: keep only the
	 * delta matches that the receiver can verify and then link. */
	if (whole_file > 0 && !clone_ok) {
		for (i = 0; i < wanted_cnt; i++) {
			int32 n = wanted[i], c = match_cand[n];
			struct file_struct *file = flist->files[n];
			if (c < 0 || match_kind[n] == FT_KIND_EXACT)
				continue;
			if (cands[c].xfer_file || cands[c].size != F_LENGTH(file)
			 || cands[c].mtime != file->modtime) {
				match_cand[n] = -1;
				match_kind[n] = 0;
				whole_cnt++;
			} else
				verify_cnt++;
		}
	}

	/* Remember which extraneous candidates are in use, so that a --delete
	 * option leaves them in place until the transfer is done. */
	busy = new_array(const char *, wanted_cnt);
	for (i = 0; i < wanted_cnt; i++) {
		int32 c = match_cand[wanted[i]];
		if (c >= 0 && !cands[c].xfer_file)
			busy[busy_cnt++] = cands[c].path;
	}
	if (busy_cnt) {
		int j;
		qsort(busy, busy_cnt, sizeof busy[0], cmp_str);
		for (i = j = 1; i < busy_cnt; i++) {
			if (strcmp(busy[i], busy[j-1]) != 0)
				busy[j++] = busy[i];
		}
		busy_cnt = j;
		deferring = 1;
	}
	for (i = 0; i < cand_cnt; i++) {
		if (cands[i].xfer_file)
			xfer_cands++;
	}

  done:
	free(pairs);
	pairs = NULL;
	pair_alloc = 0;
	/* Say why changed files were not matched on a local copy. */
	if (whole_file > 0 && whole_file_implied && !clone_ok && INFO_GTE(MISC, 1)) {
		int n = verify_only() ? whole_cnt : wanted_cnt - tier_counts[FT_TIER_EXACT];
		if (n > 0) {
			rprintf(FINFO,
				"fuzzy-tree: %d missing file%s without an identical match: a local copy"
				" without reflink support does not use delta bases (--no-whole-file does)\n",
				n, n == 1 ? "" : "s");
		}
	}
	if (DEBUG_GTE(FUZZY, 1) && (verify_cnt || whole_cnt)) {
		rprintf(FINFO, "fuzzy-tree: %d match%s to verify, %d sent whole\n",
			verify_cnt, verify_cnt == 1 ? "" : "es", whole_cnt);
	}
	if (DEBUG_GTE(FUZZY, 1)) {
		rprintf(FINFO,
			"fuzzy-tree: %d missing, %d candidates (%d in the transfer),"
			" matched: %d exact, %d basename, %d same-dir, %d directory,"
			" %d similar, %d size\n",
			wanted_cnt, cand_cnt, xfer_cands, tier_counts[FT_TIER_EXACT],
			tier_counts[FT_TIER_BASENAME], tier_counts[FT_TIER_SAMEDIR],
			tier_counts[FT_TIER_DIRECTORY],
			tier_counts[FT_TIER_SIMILAR], tier_counts[FT_TIER_SIZE]);
	}
	free(wanted);
}

/* Return the basis path chosen for ndx (or NULL) and its kind. */
const char *fuzzy_tree_basis(int ndx, int *kind_p)
{
	int i = ndx - ndx_base;
	int32 c;

	if (!match_cand || i < 0 || i >= match_cnt || (c = match_cand[i]) < 0)
		return NULL;
	if (kind_p)
		*kind_p = match_kind[i];
	return cands[c].path;
}

/* May an exact match for ndx be hard-linked rather than copied?  Only an
 * extraneous file (one that a --delete option removes, so the link is a
 * rename in effect), and not with --inplace, which would later write
 * through the shared inode into every other name, backups included. */
int fuzzy_tree_may_link(int ndx)
{
	int i = ndx - ndx_base;

	if (!fuzzy_tree_link || !match_cand || i < 0 || i >= match_cnt || match_cand[i] < 0)
		return 0;
	return !cands[match_cand[i]].xfer_file && !inplace;
}

/* Is st still the candidate that was matched for ndx? */
int fuzzy_tree_unchanged(int ndx, STRUCT_STAT *st)
{
	int i = ndx - ndx_base;
	struct ft_cand *c;

	if (!match_cand || i < 0 || i >= match_cnt || match_cand[i] < 0)
		return 0;
	c = &cands[match_cand[i]];
	return S_ISREG(st->st_mode) && st->st_dev == c->dev && st->st_ino == c->ino
	    && st->st_size == c->size && st->st_mtime == c->mtime;
}

static int busy_has(const char *path, int is_dir)
{
	int lo = 0, hi = busy_cnt, len = strlen(path);

	while (lo < hi) {
		int mid = (lo + hi) / 2;
		if (strcmp(busy[mid], path) < 0)
			lo = mid + 1;
		else
			hi = mid;
	}
	if (lo >= busy_cnt)
		return 0;
	if (!is_dir)
		return strcmp(busy[lo], path) == 0;
	/* Any busy path below this directory?  Those sort right after
	 * "path" itself, as "path/..." (an unrelated "path-x" sorts before
	 * "path/", so scan the few names that share the prefix). */
	for ( ; lo < busy_cnt && strncmp(busy[lo], path, len) == 0; lo++) {
		if (busy[lo][len] == '/')
			return 1;
	}
	return 0;
}

/* Called by delete_item(): defer deleting an item that is (or contains) a
 * basis still to be used.  Returns 1 if the deletion was deferred. */
int fuzzy_tree_defer_delete(const char *fbuf, uint16 mode, uint16 flags)
{
	struct ft_deferred *d;

	if (!deferring || flags & (DEL_MAKE_ROOM | DEL_DIR_IS_EMPTY | DEL_FOR_BACKUP))
		return 0;
	while (fbuf[0] == '.' && fbuf[1] == '/')
		fbuf += 2;
	if (!(S_ISREG(mode) || S_ISDIR(mode)) || !busy_has(fbuf, S_ISDIR(mode)))
		return 0;

	if (deferred_cnt == deferred_alloc) {
		deferred_alloc = deferred_alloc ? deferred_alloc * 2 : 64;
		deferred = realloc_array(deferred, struct ft_deferred, deferred_alloc);
	}
	d = &deferred[deferred_cnt++];
	if (!(d->path = strdup(fbuf)))
		out_of_memory("fuzzy_tree_defer_delete");
	d->mode = mode;
	/* When the deletion is flushed later the basis may still be
	 * hard-linked to its new name: drop DEL_NO_UID_WRITE so delete_item()
	 * does not chmod it writable (which would change the new file too). */
	d->flags = flags & ~DEL_NO_UID_WRITE;
	if (DEBUG_GTE(DEL, 1))
		rprintf(FINFO, "fuzzy-tree: deferring deletion of %s\n", d->path);
	return 1;
}

/* Does delete_item() defer the deletion of this regular file?  Used by the
 * delete scan to avoid a chmod-before-unlink on a basis that is still
 * hard-linked to its new name: unlink needs no write permission, and the
 * chmod would change the mode of the new file too.  The busy list stays
 * populated through the deferred-deletion flush. */
int fuzzy_tree_is_deferred_basis(const char *fbuf, uint16 mode)
{
	const char *p = fbuf;

	if (!S_ISREG(mode))
		return 0;
	while (p[0] == '.' && p[1] == '/')
		p += 2;
	return busy_has(p, 0);
}

/* Non-zero once any deletion was deferred.  This stays set after the
 * flush, because the generator uses it to pick its end-of-run message
 * sequence both before and after the deferred deletions are done. */
int fuzzy_tree_deferred_deletes(void)
{
	return deferred_cnt;
}

/* Perform the deferred deletions.  Called once the receiver has finished
 * with every basis file. */
void fuzzy_tree_flush_deletes(void)
{
	char fbuf[MAXPATHLEN];
	STRUCT_STAT st;
	int i;

	if (!deferring)
		return;
	deferring = 0;
	for (i = 0; i < deferred_cnt; i++) {
		struct ft_deferred *d = &deferred[i];
		strlcpy(fbuf, d->path, sizeof fbuf);
		if (!dry_run) {
			if (do_lstat_at(fbuf, &st) < 0
			 || (st.st_mode & S_IFMT) != (d->mode & S_IFMT))
				continue;
			delete_item(fbuf, st.st_mode, d->flags);
		} else
			delete_item(fbuf, d->mode, d->flags);
		free(d->path);
		d->path = NULL;
	}
}

#endif /* SUPPORT_FUZZY_TREE */
