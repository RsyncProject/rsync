/* Receiver-side, cross-directory delta bases. */

#include "rsync.h"
#include "ifuncs.h"

#ifdef SUPPORT_FUZZY_TREE

extern int one_file_system;
extern int open_noatime;
extern int allowed_lull;

#define TREE_ENTRY_LIMIT (1024U * 1024)
#define TREE_PATH_LIMIT (64U * 1024 * 1024)
#define TREE_DEPTH_LIMIT 32
#define TREE_LOOKUP_LIMIT 512
#define TREE_LOOKUP_TOTAL_LIMIT 1000000

struct tree_entry {
	uint32 path, basename; /* Offsets remain valid when the path buffer grows. */
	dev_t dev;
	uintmax_t ino;
	OFF_T size;
};

enum { TREE_UNAVAILABLE = -1, TREE_NEW, TREE_NAMES_READY, TREE_NAMES_ONLY, TREE_SIZES_READY };

static struct {
	int state;
	unsigned int sort_checks;
	STRUCT_STAT root;
	struct tree_entry *entries;
	size_t examined, count, allocated;
	uint32 *size_index;
	size_t lookup_examined;
	char *paths;
	size_t bytes, path_allocated;
} tree;

void fuzzy_tree_free(void)
{
	free(tree.entries);
	free(tree.size_index);
	free(tree.paths);
	memset(&tree, 0, sizeof tree);
}

/* Both callers bound needed before we double capacity.  An optional basis
 * must not abort the transfer when an allocation (or --max-alloc) fails. */
static void *tree_grow(void *old, size_t *capacity, size_t needed, size_t width)
{
	size_t n = *capacity ? *capacity : 256;
	void *p;

	while (n < needed)
		n *= 2;
	p = my_alloc(old, n, width, NULL, 0);
	if (p)
		*capacity = n;
	return p;
}

static int add_entry(const char *path, size_t len, size_t basename, const STRUCT_STAT *st)
{
	struct tree_entry *e;
	size_t needed;

	if (len + 1 > TREE_PATH_LIMIT - tree.bytes)
		return 0;
	needed = tree.bytes + len + 1;
	if (needed > tree.path_allocated) {
		char *p = tree_grow(tree.paths, &tree.path_allocated, needed, 1);
		if (!p)
			return 0;
		tree.paths = p;
	}
	if (tree.count == tree.allocated) {
		e = tree_grow(tree.entries, &tree.allocated, tree.count + 1, sizeof *e);
		if (!e)
			return 0;
		tree.entries = e;
	}
	e = tree.entries + tree.count++;
	e->path = (uint32)tree.bytes;
	e->basename = (uint32)(tree.bytes + basename);
	e->dev = st->st_dev;
	e->ino = st->st_ino;
	e->size = st->st_size;
	memcpy(tree.paths + tree.bytes, path, len + 1);
	tree.bytes = needed;
	return 1;
}

static int open_directory(int parent, const char *name)
{
	int flags = O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC;
#ifdef O_NOATIME
	if (open_noatime)
		flags |= O_NOATIME;
#endif
	return openat(parent, name, flags);
}

/* Takes ownership of fd. Reuse one path buffer across all recursion levels. */
static int scan_directory(int fd, char *path, size_t len, int depth)
{
	DIR *dir = fdopendir(fd);
	struct dirent *di;
	size_t base = len + (len != 0);
	void *save_filters;
	int ok = 0;

	if (!dir) {
		close(fd);
		return 0;
	}
	/* Apply receiver and daemon filters, including per-directory merge files,
	 * so the tree walk sees the same excluded paths as the rest of the receiver. */
	save_filters = push_local_filters(len ? path : "", (unsigned int)len);
	if (len)
		path[len] = '/';
	for (errno = 0, di = readdir(dir); di; errno = 0, di = readdir(dir)) {
		const char *name = d_name(di);
		STRUCT_STAT st;
		size_t n;

		if (strcmp(name, ".") == 0 || strcmp(name, "..") == 0)
			continue;
		if (tree.examined == TREE_ENTRY_LIMIT || !*name || strchr(name, '/'))
			goto done;
		tree.examined++;
		if (allowed_lull)
			maybe_send_keepalive(time(NULL), MSK_ALLOW_FLUSH);
		if (fstatat(fd, name, &st, AT_SYMLINK_NOFOLLOW) < 0)
			goto done;
		/* An empty exact name must not hide a usable renamed basis. */
		if (!(S_ISDIR(st.st_mode) || (S_ISREG(st.st_mode) && st.st_size > 0))
		 || (one_file_system && st.st_dev != tree.root.st_dev))
			continue;
		n = strlcpy(path + base, name, MAXPATHLEN - base);
		if (n >= MAXPATHLEN - base)
			goto done;
		if (name_is_excluded(path, S_ISDIR(st.st_mode) ? NAME_IS_DIR : 0, ALL_FILTERS))
			continue;
		if (S_ISDIR(st.st_mode)) {
			STRUCT_STAT opened;
			int child;
			if (depth == TREE_DEPTH_LIMIT || (child = open_directory(fd, name)) < 0)
				goto done;
			if (do_fstat(child, &opened) < 0 || opened.st_dev != st.st_dev
			 || opened.st_ino != st.st_ino) {
				close(child);
				goto done;
			}
			if (!scan_directory(child, path, base + n, depth + 1))
				goto done;
		} else if (!add_entry(path, base + n, base, &st))
			goto done;
	}
	ok = errno == 0;
  done:
	pop_local_filters(save_filters);
	if (closedir(dir) < 0)
		ok = 0;
	return ok;
}

static int compare_name(const void *key, const void *item)
{
	const struct tree_entry *e = item;
	return strcmp(key, tree.paths + e->basename);
}

static int compare_entries(const void *a, const void *b)
{
	const struct tree_entry *e = a;
	if (allowed_lull && (tree.sort_checks++ & 4095) == 0)
		maybe_send_keepalive(time(NULL), MSK_ALLOW_FLUSH);
	return compare_name(tree.paths + e->basename, b);
}

static int compare_size_index(const void *a, const void *b)
{
	const struct tree_entry *e = tree.entries + *(const uint32 *)a;
	const struct tree_entry *other = tree.entries + *(const uint32 *)b;
	if (allowed_lull && (tree.sort_checks++ & 4095) == 0)
		maybe_send_keepalive(time(NULL), MSK_ALLOW_FLUSH);
	return e->size < other->size ? -1 : e->size > other->size;
}

static void build_tree(int root_fd, const STRUCT_STAT *st)
{
	char path[MAXPATHLEN];
	int fd = open_directory(root_fd, ".");
	int ok;

	/* A keepalive can process other messages. Never expose a partial index. */
	tree.state = TREE_UNAVAILABLE;
	tree.root = *st;
	ok = fd >= 0 && scan_directory(fd, path, 0, 0);
	if (ok && tree.count > 1)
		qsort(tree.entries, tree.count, sizeof *tree.entries, compare_entries);
	if (DEBUG_GTE(FUZZY, 2))
		rprintf(FINFO, "fuzzy tree scan: %s after %lu entries\n",
			ok ? "complete" : "disabled", (unsigned long)tree.examined);
	if (!ok) {
		fuzzy_tree_free();
		tree.state = TREE_UNAVAILABLE;
	} else
		tree.state = TREE_NAMES_READY;
}

/* A component is never followed as a symlink, even if it points back into
 * the tree. The caller passes a checked, root-relative path in a buffer. */
static int open_parent(int root_fd, char *path, char **leaf, STRUCT_STAT *parent_st)
{
	int fd = open_directory(root_fd, ".");
	char *slash;
	int depth = 0;

	while (fd >= 0 && (slash = strchr(path, '/')) != NULL) {
		int next = -1;
		*slash = '\0';
		if (++depth <= TREE_DEPTH_LIMIT)
			next = open_directory(fd, path);
		*slash = '/';
		close(fd);
		fd = next;
		path = slash + 1;
		if (fd >= 0 && one_file_system && (do_fstat(fd, parent_st) < 0
		 || parent_st->st_dev != tree.root.st_dev)) {
			close(fd);
			return -1;
		}
	}
	if (fd >= 0 && do_fstat(fd, parent_st) < 0) {
		close(fd);
		return -1;
	}
	*leaf = path;
	return fd;
}

static int matches_entry(const struct tree_entry *e, const STRUCT_STAT *st)
{
	return S_ISREG(st->st_mode) && st->st_dev == e->dev
	    && st->st_ino == e->ino && st->st_size == e->size;
}

/* A dup would share its seek position with the receiver.  Open two distinct
 * read descriptions of the same regular inode without opening special files. */
static int open_pair(int parent, const char *name, const struct tree_entry *e, int *receiver_fd)
{
	STRUCT_STAT actual;
	int fds[2] = { -1, -1 }, flags = O_NONBLOCK | O_NOCTTY | O_BINARY, i;
#ifdef SUPPORT_STREAM_SOURCE
	int pin = openat(parent, name, O_PATH | O_NOFOLLOW | O_CLOEXEC);
	if (pin < 0)
		return -1;
	if (do_fstat(pin, &actual) < 0 || !matches_entry(e, &actual))
		goto failed;
#endif
#ifdef O_NOATIME
	if (open_noatime)
		flags |= O_NOATIME;
#endif
	for (i = 0; i < 2; i++) {
#ifdef SUPPORT_STREAM_SOURCE
		fds[i] = reopen_stream_file(pin, &actual, flags);
		if (fds[i] < 0)
			goto failed;
#else /* O_REGULAR rejects a non-regular leaf at open time. */
		fds[i] = openat(parent, name, O_RDONLY | O_REGULAR | O_NOFOLLOW | O_CLOEXEC | flags);
		if (fds[i] < 0 || do_fstat(fds[i], &actual) < 0)
			goto failed;
#endif
		if (!matches_entry(e, &actual))
			goto failed;
	}
#ifdef SUPPORT_STREAM_SOURCE
	close(pin);
#endif
	*receiver_fd = fds[1];
	return fds[0];

  failed:
#ifdef SUPPORT_STREAM_SOURCE
	close(pin);
#endif
	for (i = 0; i < 2; i++) {
		if (fds[i] >= 0)
			close(fds[i]);
	}
	return -1;
}

static size_t name_bound(const char *name, int upper)
{
	size_t low = 0, high = tree.count;
	while (low < high) {
		size_t mid = low + (high - low) / 2;
		int cmp = compare_name(name, tree.entries + mid);
		if (cmp > 0 || (upper && cmp == 0))
			low = mid + 1;
		else
			high = mid;
	}
	return low;
}

static void sort_by_size(void)
{
	size_t i;
	tree.size_index = my_alloc(NULL, tree.count, sizeof *tree.size_index, NULL, 0);
	if (!tree.size_index) {
		tree.state = TREE_NAMES_ONLY;
		return;
	}
	tree.state = TREE_UNAVAILABLE;
	for (i = 0; i < tree.count; i++)
		tree.size_index[i] = (uint32)i;
	if (tree.count > 1)
		qsort(tree.size_index, tree.count, sizeof *tree.size_index, compare_size_index);
	tree.state = TREE_SIZES_READY;
}

static size_t size_lower_bound(uintmax_t size)
{
	size_t low = 0, high = tree.count;
	while (low < high) {
		size_t mid = low + (high - low) / 2;
		if ((uintmax_t)tree.entries[tree.size_index[mid]].size < size)
			low = mid + 1;
		else
			high = mid;
	}
	return low;
}

/* Parent spans include the final slash. Equal parents are not candidates. */
static int parent_proximity(const char *target, size_t len, const struct tree_entry *e)
{
	const char *path = tree.paths + e->path;
	size_t i, plen = e->basename - e->path;
	int count = 0;
	for (i = 0; i < len && i < plen && target[i] == path[i]; i++) {
		if (target[i] == '/' && count < 8)
			count++;
	}
	return i == len && i == plen ? -1 : count;
}

static const char *name_extension(const char *name)
{
	const char *dot = strrchr(name, '.');
	return dot && dot != name && dot[1] ? dot : name + strlen(name);
}

/* Use the longer matching end: two short fragments should not qualify a stem. */
static int name_resemblance(const char *a, size_t alen, const char *b, size_t blen)
{
	size_t prefix = 0, suffix = 0, shorter = alen < blen ? alen : blen;
	if (alen == blen && memcmp(a, b, alen) == 0)
		return 2;
	while (prefix < shorter && a[prefix] == b[prefix])
		prefix++;
	while (suffix < shorter && a[alen - suffix - 1] == b[blen - suffix - 1])
		suffix++;
	if (suffix > prefix)
		prefix = suffix;
	return prefix >= 4 && prefix * 3 >= shorter * 2 ? 1 : 0;
}

struct tree_choice {
	const struct tree_entry *entry;
	OFF_T size_delta;
	int resemblance, extension, path_proximity, tied;
};

static void consider_entry(struct tree_choice *best, const struct tree_entry *e,
			   OFF_T target_size, int resemblance, int ext, int proximity)
{
	OFF_T delta;
	int cmp;

	if (!resemblance)
		return;
	delta = e->size >= target_size ? e->size - target_size : target_size - e->size;
	if (best->entry) {
		cmp = resemblance - best->resemblance;
		if (!cmp && delta != best->size_delta)
			cmp = delta < best->size_delta ? 1 : -1;
		if (!cmp)
			cmp = ext - best->extension;
		if (!cmp)
			cmp = proximity - best->path_proximity;
		if (cmp <= 0) {
			if (!cmp)
				best->tied = 1;
			return;
		}
	}
	best->entry = e;
	best->size_delta = delta;
	best->resemblance = resemblance;
	best->extension = ext;
	best->path_proximity = proximity;
	best->tied = 0;
}

static const struct tree_entry *choose_entry(const char *target, const char *name,
					      OFF_T target_size, const char **status,
					      size_t *examined)
{
	struct tree_choice best = {0};
	const struct tree_entry *single_extension = NULL;
	const char *extension = NULL;
	size_t low, high, i, matching_extensions = 0;
	size_t allowance = MIN(TREE_LOOKUP_LIMIT, TREE_LOOKUP_TOTAL_LIMIT - tree.lookup_examined);
	int exact;

	*status = "limit";
	*examined = 0;
	if (!allowance)
		return NULL;
	low = name_bound(name, 0);
	high = name_bound(name, 1);
	exact = low != high;
	if (!exact) {
		OFF_T slack = MAX(target_size / 16, 4096);
		if (tree.state == TREE_NAMES_READY)
			sort_by_size();
		if (tree.state != TREE_SIZES_READY) {
			*status = "no-size-index";
			return NULL;
		}
		extension = name_extension(name);
		low = size_lower_bound(MAX(target_size - slack, 1));
		/* The exclusive end can exceed the largest signed file size. */
		high = size_lower_bound((uintmax_t)target_size + slack + 1);
	}
	if (high - low > allowance)
		return NULL;
	*examined = high - low;
	tree.lookup_examined += *examined;
	for (i = low; i < high; i++) {
		const struct tree_entry *e = exact ? tree.entries + i : tree.entries + tree.size_index[i];
		int proximity = parent_proximity(target, name - target, e);
		int resemblance = 2, ext = 1;
		if (proximity < 0)
			continue;
		if (!exact) {
			const char *candidate = tree.paths + e->basename;
			const char *candidate_extension = name_extension(candidate);
			resemblance = name_resemblance(name, extension - name,
						       candidate, candidate_extension - candidate);
			ext = strcmp(extension, candidate_extension) == 0;
			if (ext) {
				matching_extensions++;
				single_extension = e;
			}
		}
		consider_entry(&best, e, target_size, resemblance, ext, proximity);
	}
	if (best.entry) {
		*status = best.tied ? "ambiguous" : exact ? "exact" : "ranked";
		return best.tied ? NULL : best.entry;
	}
	if (!exact && matching_extensions == 1) {
		*status = "single-extension";
		return single_extension;
	}
	*status = matching_extensions ? "ambiguous" : "none";
	return NULL;
}

/* Borrow the transfer root. Return the donor size and two owned fds on a
 * match. A miss leaves both fds at -1; the ordinary transfer continues. */
int fuzzy_tree_find(int root_fd, const char *target, OFF_T target_size,
		    OFF_T *size, int *receiver_fd)
{
	char dest[MAXPATHLEN], candidate[MAXPATHLEN], *name, *leaf;
	STRUCT_STAT root, dest_parent, basis_parent, exists;
	const struct tree_entry *e;
	const char *status;
	size_t examined;
	int dfd, bfd, result = -1;

	*receiver_fd = -1;
	if (tree.state == TREE_UNAVAILABLE || root_fd < 0 || !target || target_size <= 0 || *target == '/'
	 || strlcpy(dest, target, sizeof dest) >= sizeof dest
	 || clean_fname(dest, CFN_REFUSE_DOT_DOT_DIRS) < 0)
		return -1;
	name = strrchr(dest, '/');
	name = name ? name + 1 : dest;
	if (strcmp(name, ".") == 0 || do_fstat(root_fd, &root) < 0 || !S_ISDIR(root.st_mode))
		return -1;
	if (tree.state == TREE_NEW)
		build_tree(root_fd, &root);
	if (!tree.count || root.st_dev != tree.root.st_dev || root.st_ino != tree.root.st_ino)
		return -1;
	e = choose_entry(dest, name, target_size, &status, &examined);
	if (!e)
		goto report;

	dfd = open_parent(root_fd, dest, &leaf, &dest_parent);
	if (dfd < 0)
		return -1;
	if (fstatat(dfd, leaf, &exists, AT_SYMLINK_NOFOLLOW) < 0 && errno == ENOENT) {
		strlcpy(candidate, tree.paths + e->path, sizeof candidate);
		bfd = open_parent(root_fd, candidate, &leaf, &basis_parent);
		if (bfd >= 0) {
			if (dest_parent.st_dev != basis_parent.st_dev || dest_parent.st_ino != basis_parent.st_ino)
				result = open_pair(bfd, leaf, e, receiver_fd);
			close(bfd);
		}
	}
	close(dfd);
	if (result >= 0)
		*size = e->size;
	else
		status = "stale";
  report:
	if (DEBUG_GTE(FUZZY, 2))
		rprintf(FINFO, "fuzzy tree lookup: %s after %lu candidates (%lu total)\n",
			status, (unsigned long)examined, (unsigned long)tree.lookup_examined);
	return result;
}

#endif /* SUPPORT_FUZZY_TREE */
