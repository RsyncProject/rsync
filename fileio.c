/*
 * File IO utilities used in rsync.
 *
 * Copyright (C) 1998 Andrew Tridgell
 * Copyright (C) 2002 Martin Pool
 * Copyright (C) 2004-2023 Wayne Davison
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

#include "rsync.h"
#include "inums.h"
#ifdef SUPPORT_STREAM_SOURCE
#include <poll.h>
#endif

#ifndef ENODATA
#define ENODATA EAGAIN
#endif

/* We want all reads to be aligned on 1K boundaries. */
#define ALIGN_BOUNDARY 1024
/* How far past the boundary is an offset? */
#define ALIGNED_OVERSHOOT(oft) ((oft) & (ALIGN_BOUNDARY-1))
/* Round up a length to the next boundary */
#define ALIGNED_LENGTH(len) ((((len) - 1) | (ALIGN_BOUNDARY-1)) + 1)

extern int sparse_files;
extern struct stats stats;

OFF_T preallocated_len = 0;

static OFF_T sparse_seek = 0;
static OFF_T sparse_past_write = 0;

static int last_tracked_fd = -1;
static int64 last_touched_blk = -1;

int sparse_end(int f, OFF_T size, int updating_basis_or_equiv)
{
	int ret = 0;

	if (updating_basis_or_equiv) {
		if (sparse_seek && do_punch_hole(f, sparse_past_write, sparse_seek) < 0)
			ret = -1;
#ifdef HAVE_FTRUNCATE /* A compilation formality -- in-place requires ftruncate() */
		else /* Just in case the original file was longer */
			ret = do_ftruncate(f, size);
#endif
	} else if (sparse_seek) {
#ifdef HAVE_FTRUNCATE
		ret = do_ftruncate(f, size);
#else
		if (do_lseek(f, sparse_seek-1, SEEK_CUR) != size-1)
			ret = -1;
		else {
			do {
				ret = write(f, "", 1);
			} while (ret < 0 && errno == EINTR);

			ret = ret <= 0 ? -1 : 0;
		}
#endif
	}

	sparse_past_write = sparse_seek = 0;

	return ret;
}

/* Note that the offset is just the caller letting us know where
 * the current file position is in the file. The use_seek arg tells
 * us that we should seek over matching data instead of writing it. */
/* Flush any deferred run of zero bytes as a hole, advancing the file
 * position past it (both do_lseek() and do_punch_hole() move the offset). */
static int flush_sparse_hole(int f)
{
	if (!sparse_seek)
		return 0;
	if (sparse_past_write >= preallocated_len) {
		if (do_lseek(f, sparse_seek, SEEK_CUR) < 0) {
			sparse_seek = 0;
			return -1;
		}
	} else if (do_punch_hole(f, sparse_past_write, sparse_seek) < 0) {
		sparse_seek = 0;
		return -1;
	}
	sparse_seek = 0;
	return 0;
}

static int full_sparse_write(int f, const char *buf, int len)
{
	while (len > 0) {
		int ret = write(f, buf, len);
		if (ret <= 0) {
			if (ret < 0 && errno == EINTR)
				continue;
			sparse_seek = 0;
			return -1;
		}
		buf += ret;
		len -= ret;
	}
	return 0;
}

/* Emit one span of data that is not being turned into a hole.  For an in-place
 * update (use_seek) the bytes on disk already match, so we only need to move
 * past them; otherwise we write them out.  Either way a deferred hole is
 * flushed first so that the span lands at the right offset. */
static int emit_sparse_span(int f, int use_seek, const char *buf, int len)
{
	if (flush_sparse_hole(f) < 0)
		return -1;
	if (use_seek)
		return do_lseek(f, len, SEEK_CUR) < 0 ? -1 : 0;
	return full_sparse_write(f, buf, len);
}

static int write_sparse(int f, int use_seek, OFF_T offset, const char *buf, int len)
{
	int l1, l2, i, start, end;

	/* Always treat a leading and trailing run of zeros as a (deferred)
	 * hole, since they may merge with holes in the adjacent write calls. */
	for (l1 = 0; l1 < len && buf[l1] == 0; l1++) {}
	for (l2 = 0; l2 < len-l1 && buf[len-(l2+1)] == 0; l2++) {}

	/* The first sparse write can start after an existing append prefix. */
	if (l1 && !sparse_seek)
		sparse_past_write = offset;
	sparse_seek += l1;

	if (l1 == len)
		return len;

	/* Scan the middle [l1, len-l2) for interior runs of zeros that are at
	 * least SPARSE_WRITE_SIZE long (the hole granularity rsync has always
	 * used) and defer those as holes.  Everything in between -- which may
	 * include shorter zero runs not worth a hole -- is emitted in one go,
	 * rather than being chopped into SPARSE_WRITE_SIZE-byte pieces, which
	 * made copying a large non-sparse file cost ~one write() per KiB.
	 *
	 * The matched (use_seek) case runs through the same scan: its interior
	 * zero runs still have to be punched out, which is what --inplace
	 * --sparse relies on to keep a hole-y basis file sparse. */
	start = l1;
	end = len - l2;
	for (i = l1; i < end; ) {
		int z;
		if (buf[i] != 0) {
			i++;
			continue;
		}
		for (z = 1; i + z < end && buf[i+z] == 0; z++) {}
		if (z < SPARSE_WRITE_SIZE) {
			i += z;
			continue;
		}
		if (i > start) {
			if (!use_seek)
				track_block_touches(f, offset + start, i - start);
			if (emit_sparse_span(f, use_seek, buf + start, i - start) < 0)
				return -1;
			sparse_past_write = offset + i;
		}
		sparse_seek += z;
		i += z;
		start = i;
	}
	if (end > start) {
		if (!use_seek)
			track_block_touches(f, offset + start, end - start);
		if (emit_sparse_span(f, use_seek, buf + start, end - start) < 0)
			return -1;
	}

	sparse_seek = l2;
	sparse_past_write = offset + len - l2;

	return len;
}

static char *wf_writeBuf;
static size_t wf_writeBufSize;
static size_t wf_writeBufCnt;

#ifdef RSYNC_TEST_FILEIO_WRITE
extern ssize_t test_fileio_write(int fd, const void *buf, size_t count);
#define FILEIO_BUFFER_WRITE test_fileio_write
#else
#define FILEIO_BUFFER_WRITE write
#endif

int flush_write_file(int f)
{
	int ret = 0;
	char *bp = wf_writeBuf;

	while (wf_writeBufCnt > 0) {
		if ((ret = FILEIO_BUFFER_WRITE(f, bp, wf_writeBufCnt)) <= 0) {
			int e = ret < 0 ? errno : EIO;
			if (ret < 0 && e == EINTR)
				continue;
			/* A later flush starts at the buffer's beginning. */
			if (bp != wf_writeBuf)
				memmove(wf_writeBuf, bp, wf_writeBufCnt);
			errno = e;
			return -1;
		}
		wf_writeBufCnt -= ret;
		bp += ret;
	}
	return ret;
}

void reset_block_tracker(void)
{
	last_tracked_fd = -1;
	last_touched_blk = -1;
}

void track_block_touches(int f, OFF_T offset, int32 len)
{
	int64 start_blk, end_blk, blocks_to_add = 0;

	if (len <= 0)
		return;
	if (f != last_tracked_fd) {
		last_tracked_fd = f;
		last_touched_blk = -1;
	}
	start_blk = offset / 4096;
	end_blk = start_blk + (((offset % 4096) + len - 1) / 4096);
	if (start_blk > last_touched_blk)
		blocks_to_add = end_blk - start_blk + 1;
	else if (end_blk > last_touched_blk)
		blocks_to_add = end_blk - last_touched_blk;
	if (blocks_to_add > 0) {
		if (INT64_MAX - stats.touched_blocks_4k < blocks_to_add)
			stats.touched_blocks_4k = INT64_MAX;
		else
			stats.touched_blocks_4k += blocks_to_add;
	}
	if (end_blk > last_touched_blk)
		last_touched_blk = end_blk;
}

/* write_file does not allow incomplete writes.  It loops internally
 * until len bytes are written or errno is set.  Note that use_seek and
 * offset are only used in sparse processing (see write_sparse()). */
int write_file(int f, int use_seek, OFF_T offset, const char *buf, int len)
{
	int ret = 0;

	if (!use_seek && sparse_files == 0)
		track_block_touches(f, offset, len);
	while (len > 0) {
		int r1;
		if (sparse_files > 0) {
			/* write_sparse() handles the whole span itself, scanning
			 * for holes and coalescing the non-zero data into large
			 * write()s instead of SPARSE_WRITE_SIZE-byte dribbles. */
			r1 = write_sparse(f, use_seek, offset, buf, len);
			offset += r1;
		} else {
			if (!wf_writeBuf) {
				wf_writeBufSize = WRITE_SIZE * 8;
				wf_writeBufCnt  = 0;
				wf_writeBuf = new_array(char, wf_writeBufSize);
			}
			r1 = (int)MIN((size_t)len, wf_writeBufSize - wf_writeBufCnt);
			if (r1) {
				memcpy(wf_writeBuf + wf_writeBufCnt, buf, r1);
				wf_writeBufCnt += r1;
			}
			if (wf_writeBufCnt == wf_writeBufSize) {
				if (flush_write_file(f) < 0)
					return -1;
				if (!r1 && len)
					continue;
			}
		}
		if (r1 <= 0) {
			if (ret > 0)
				return ret;
			return r1;
		}
		len -= r1;
		buf += r1;
		ret += r1;
	}
	return ret;
}

/* An in-place update found identical data at an identical location. We either
 * just seek past it, or (for an in-place sparse update), we give the data to
 * the sparse processor with the use_seek flag set. */
int skip_matched(int fd, OFF_T offset, const char *buf, int len)
{
	OFF_T pos;

	if (sparse_files > 0) {
		if (write_file(fd, 1, offset, buf, len) != len)
			return -1;
		return 0;
	}

	if (flush_write_file(fd) < 0)
		return -1;

	if ((pos = do_lseek(fd, len, SEEK_CUR)) != offset + len) {
		rsyserr(FERROR_XFER, errno, "lseek returned %s, not %s",
			big_num(pos), big_num(offset));
		return -1;
	}

	return 0;
}

/* This provides functionality somewhat similar to mmap() but using read().
 * It gives sliding window access to a file.  mmap() is not used because of
 * the possibility of another program (such as a mailer) truncating the
 * file thus giving us a SIGBUS. */
struct map_struct *map_file(int fd, OFF_T len, int32 read_size, int32 blk_size)
{
	struct map_struct *map;

	map = new0(struct map_struct);

	if (blk_size && (read_size % blk_size))
		read_size += blk_size - (read_size % blk_size);

	map->fd = fd;
	map->file_size = len;
	map->def_window_size = ALIGNED_LENGTH(read_size);

	return map;
}


#ifdef SUPPORT_STREAM_SOURCE
static int64 stream_millis(void)
{
	struct timespec now;

	if (clock_gettime(CLOCK_MONOTONIC, &now) < 0) {
		rsyserr(FERROR, errno, "cannot read monotonic clock for FIFO input");
		exit_cleanup(RERR_FILEIO);
	}
	return (int64)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static int32 read_stream(struct map_struct *map, char *buf, int32 len)
{
	int64 deadline = stream_millis() + map->stream_timeout * 1000;
	struct pollfd pfd = { map->fd, POLLIN, 0 };

	/* Linux suppresses POLLHUP on this nonblocking FIFO reader until a
	 * writer has opened it. Do not interpret a bare read of zero as EOF. */
	for (;;) {
		int64 remaining = deadline - stream_millis();
		int ready;
		ssize_t n;

		if (remaining <= 0 || (ready = poll(&pfd, 1, (int)remaining)) == 0) {
			rprintf(FERROR, "FIFO input timed out after %d seconds waiting for data or EOF\n",
				map->stream_timeout);
			exit_cleanup(RERR_TIMEOUT);
		}
		if (ready < 0) {
			if (errno == EINTR)
				continue;
			rsyserr(FERROR, errno, "cannot poll FIFO input");
			exit_cleanup(RERR_FILEIO);
		}
		if (pfd.revents & (POLLERR | POLLNVAL) || !(pfd.revents & (POLLIN | POLLHUP))) {
			rprintf(FERROR, "unexpected FIFO poll events %#x\n", (unsigned int)pfd.revents);
			exit_cleanup(RERR_FILEIO);
		}
		n = read(map->fd, buf, len);
		if (n >= 0)
			return (int32)n;
		if (errno != EINTR && errno != EAGAIN && errno != EWOULDBLOCK) {
			rsyserr(FERROR, errno, "cannot read FIFO input");
			exit_cleanup(RERR_FILEIO);
		}
	}
}

void check_stream_eof(struct map_struct *map)
{
	char extra;

	if (map->p_fd_offset != map->file_size) {
		rprintf(FERROR, "FIFO transfer did not read the declared stream size\n");
		exit_cleanup(RERR_FILEIO);
	}
	if (read_stream(map, &extra, 1) != 0) {
		rprintf(FERROR, "FIFO input exceeds --stream-size (%s bytes)\n", big_num(map->file_size));
		exit_cleanup(RERR_FILEIO);
	}
}

static char *map_stream_ptr(struct map_struct *map, OFF_T offset, int32 len)
{
	/* The matcher may look ahead beyond unsent literals. Keep those bytes
	 * until it has sent and checksummed them rather than seeking backwards. */
	const int32 max_window = 4 * MAX_BLOCK_SIZE + 3 * CHUNK_SIZE + ALIGN_BOUNDARY;
	OFF_T start = map->stream_keep - ALIGNED_OVERSHOOT(map->stream_keep);
	int32 window, kept;

	if (start < map->p_offset || start > map->p_fd_offset || offset < start
	 || len > map->file_size - offset || offset - start > max_window - len) {
		rprintf(FERROR, "FIFO read exceeds the forward input window\n");
		exit_cleanup(RERR_FILEIO);
	}
	window = MAX(map->def_window_size, ALIGNED_LENGTH((int32)(offset - start) + len));
	window = (int32)MIN((OFF_T)window, map->file_size - start);
	if (window > map->p_size) {
		map->p = realloc_array(map->p, char, window);
		map->p_size = window;
	}
	kept = (int32)(map->p_fd_offset - start);
	if (kept)
		memmove(map->p, map->p + (start - map->p_offset), kept);
	while (kept < window) {
		int32 n = read_stream(map, map->p + kept, window - kept);
		if (!n) {
			rprintf(FERROR, "FIFO input ended before --stream-size at %s of %s bytes\n",
				big_num(map->p_fd_offset), big_num(map->file_size));
			exit_cleanup(RERR_FILEIO);
		}
		map->p_fd_offset += n;
		kept += n;
	}
	map->p_offset = start;
	map->p_len = window;
	return map->p + (offset - start);
}
#endif

/* slide the read window in the file */
char *map_ptr(struct map_struct *map, OFF_T offset, int32 len)
{
	OFF_T window_start, read_start;
	int32 window_size, read_size, read_offset, align_fudge;

	if (len == 0)
		return NULL;
	if (len < 0) {
		rprintf(FERROR, "invalid len passed to map_ptr: %ld\n",
			(long)len);
		exit_cleanup(RERR_FILEIO);
	}

	/* in most cases the region will already be available */
	if (offset >= map->p_offset && offset+len <= map->p_offset+map->p_len)
		return map->p + (offset - map->p_offset);

#ifdef SUPPORT_STREAM_SOURCE
	if (map->stream_timeout)
		return map_stream_ptr(map, offset, len);
#endif

	/* nope, we are going to have to do a read. Work out our desired window */
	align_fudge = (int32)ALIGNED_OVERSHOOT(offset);
	window_start = offset - align_fudge;
	window_size = map->def_window_size;
	if (window_start + window_size > map->file_size)
		window_size = (int32)(map->file_size - window_start);
	if (window_size < len + align_fudge)
		window_size = ALIGNED_LENGTH(len + align_fudge);

	/* make sure we have allocated enough memory for the window */
	if (window_size > map->p_size) {
		map->p = realloc_array(map->p, char, window_size);
		map->p_size = window_size;
	}

	/* Now try to avoid re-reading any bytes by reusing any bytes from the previous buffer. */
	if (window_start >= map->p_offset && window_start < map->p_offset + map->p_len
	 && window_start + window_size >= map->p_offset + map->p_len) {
		read_start = map->p_offset + map->p_len;
		read_offset = (int32)(read_start - window_start);
		read_size = window_size - read_offset;
		memmove(map->p, map->p + (map->p_len - read_offset), read_offset);
	} else {
		read_start = window_start;
		read_size = window_size;
		read_offset = 0;
	}

	if (read_size <= 0) {
		rprintf(FERROR, "invalid read_size of %ld in map_ptr\n",
			(long)read_size);
		exit_cleanup(RERR_FILEIO);
	}

	if (map->p_fd_offset != read_start) {
		OFF_T ret = do_lseek(map->fd, read_start, SEEK_SET);
		if (ret != read_start) {
			rsyserr(FERROR, errno, "lseek returned %s, not %s",
				big_num(ret), big_num(read_start));
			exit_cleanup(RERR_FILEIO);
		}
		map->p_fd_offset = read_start;
	}
	map->p_offset = window_start;
	map->p_len = window_size;

	while (read_size > 0) {
		int32 nread = read(map->fd, map->p + read_offset, read_size);
		if (nread <= 0) {
			if (!map->status)
				map->status = nread ? errno : ENODATA;
			/* The best we can do is zero the buffer -- the file
			 * has changed mid transfer! */
			memset(map->p + read_offset, 0, read_size);
			break;
		}
		map->p_fd_offset += nread;
		read_offset += nread;
		read_size -= nread;
	}

	return map->p + align_fudge;
}

int unmap_file(struct map_struct *map)
{
	int	ret;

	if (map->p) {
		free(map->p);
		map->p = NULL;
	}
	ret = map->status;
#if 0 /* I don't think we really need this. */
	force_memzero(map, sizeof map[0]);
#endif
	free(map);

	return ret;
}
