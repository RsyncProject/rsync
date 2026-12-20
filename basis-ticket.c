/*
 * Receiver-local hand-off of already opened fuzzy-tree delta bases.
 *
 * This program is free software; you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation; either version 3 of the License, or
 * (at your option) any later version.
 *
 * In addition, as a special exception, the copyright holders give
 * permission to dynamically link rsync with the OpenSSL and xxhash
 * libraries when those libraries are being distributed in compliance
 * with their license terms, and to distribute a dynamically linked
 * combination of rsync and these libraries.  This is also considered
 * to be covered under the GPL's System Libraries exception.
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

#ifdef SUPPORT_FUZZY_TREE
#include <sys/uio.h>
#ifdef HAVE_SYS_RESOURCE_H
#include <sys/resource.h>
#endif

#ifndef MSG_CMSG_CLOEXEC
#define MSG_CMSG_CLOEXEC 0
#endif

/* Each slot covers one fd, whether queued in the kernel or held by the
 * receiver awaiting an out-of-order file. No pathname crosses this socket.
 * The generator must enqueue the ticket before publishing the file request. */
enum { TICKET_LIMIT = 8, FD_HEADROOM = 32, DEFAULT_WAIT_SECONDS = 60, GEN_END = 0, RECV_END = 1 };
extern int io_timeout;
static int sockets[2] = { -1, -1 };
static int ticket_limit;
static unsigned occupied, released;
static int receive_error;
static BOOL warned_no_credit;
static BOOL wait_suspended;

/* Private to two processes forked from the same binary, not a wire format. */
struct ticket {
	OFF_T size;
	int ndx, slot;
};

static struct {
	struct ticket ticket;
	int fd;
} slots[TICKET_LIMIT];

union ticket_control {
	struct cmsghdr align;
	unsigned char data[CMSG_SPACE(sizeof(int))];
};

static int set_cloexec(int fd)
{
	int flags = fcntl(fd, F_GETFD);
	if (flags < 0)
		return -1;
	return flags & FD_CLOEXEC ? 0 : fcntl(fd, F_SETFD, flags | FD_CLOEXEC);
}

void basis_tickets_close(void)
{
	int i;

	if (sockets[RECV_END] >= 0) {
		for (i = 0; i < TICKET_LIMIT; i++) {
			if (occupied & (1U << i))
				close(slots[i].fd);
		}
		close(sockets[RECV_END]); /* drops the kernel's remaining fd references */
	}
	if (sockets[GEN_END] >= 0)
		close(sockets[GEN_END]);
	sockets[GEN_END] = sockets[RECV_END] = -1;
	ticket_limit = 0;
	occupied = released = 0;
	receive_error = 0;
	warned_no_credit = False;
	wait_suspended = False;
}

/* Leave descriptors for ordinary directory walks and temporary output. Count
 * vacant numbers below the actual limit, not inherited fds as spare capacity.
 * Only a bounded prefix is needed: underestimating space just sends literals. */
static int ticket_window(int fd)
{
	int empty = 0, scan = 2 * (FD_HEADROOM + TICKET_LIMIT);
#if defined HAVE_GETRLIMIT && defined RLIMIT_NOFILE
	struct rlimit limit;
	int ceiling;
	if (getrlimit(RLIMIT_NOFILE, &limit) < 0)
		return -1;
	ceiling = limit.rlim_cur > INT_MAX ? INT_MAX : (int)limit.rlim_cur;
#elif defined _SC_OPEN_MAX
	long ceiling = sysconf(_SC_OPEN_MAX);
#else
	int ceiling = 0;
#endif
	while (scan-- > 0 && fd < INT_MAX && fd + 1 < ceiling) {
		if (fcntl(++fd, F_GETFD) < 0 && errno == EBADF && ++empty == FD_HEADROOM + TICKET_LIMIT)
			break;
	}
	return empty > FD_HEADROOM ? empty - FD_HEADROOM : 0;
}

int basis_tickets_init(void)
{
	int pair[2], i;

	if (sockets[GEN_END] >= 0 || sockets[RECV_END] >= 0) {
		errno = EBUSY;
		return -1;
	}
	if (socketpair(AF_UNIX, SOCK_DGRAM, 0, pair) < 0)
		return -1;
	ticket_limit = ticket_window(MAX(pair[0], pair[1]));
	if (ticket_limit <= 0) {
		int e = ticket_limit < 0 ? errno : EMFILE;
		ticket_limit = 0;
		close(pair[0]);
		close(pair[1]);
		errno = e;
		return -1;
	}
	for (i = 0; i < 2; i++) {
		int flags = fcntl(pair[i], F_GETFL);
		if (flags < 0 || fcntl(pair[i], F_SETFL, flags | O_NONBLOCK) < 0
		 || set_cloexec(pair[i]) < 0) {
			int e = errno;
			close(pair[0]);
			close(pair[1]);
			errno = e;
			return -1;
		}
	}
	memcpy(sockets, pair, sizeof sockets);
	return 0;
}

void basis_tickets_after_fork(BOOL generator)
{
	int unused = generator ? RECV_END : GEN_END;
	if (sockets[unused] >= 0) {
		close(sockets[unused]);
		sockets[unused] = -1;
	}
}

static int available_slot(int ndx)
{
	int i, free_slot = -1;
	unsigned done;
	ssize_t n;

	while (occupied) {
		n = recv(sockets[GEN_END], &done, sizeof done, 0);
		if (n < 0 && errno == EINTR)
			continue;
		if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK))
			break;
		if (n < 0)
			return -2;
		if (n != sizeof done || !done || (done & ~occupied)) {
			errno = EIO;
			return -2;
		}
		occupied &= ~done;
	}
	for (i = 0; i < ticket_limit; i++) {
		if (occupied & (1U << i)) {
			if (slots[i].ticket.ndx == ndx) {
				errno = EIO;
				return -2;
			}
		} else if (free_slot < 0)
			free_slot = i;
	}
	return free_slot;
}

static void channel_error(const char *operation)
{
	rsyserr(FERROR, errno, "fuzzy-tree basis ticket %s", operation);
	exit_cleanup(RERR_IPC);
}

static int64 ticket_millis(void)
{
#if defined HAVE_CLOCK_GETTIME && defined CLOCK_MONOTONIC
	struct timespec now;
	if (clock_gettime(CLOCK_MONOTONIC, &now) < 0)
		channel_error("clock");
	return (int64)now.tv_sec * 1000 + now.tv_nsec / 1000000;
#else
	struct timeval now;
	if (gettimeofday(&now, NULL) < 0)
		channel_error("clock");
	return (int64)now.tv_sec * 1000 + now.tv_usec / 1000;
#endif
}

/* The request for each ticket must reach the sender before waiting for the
 * receiver to release it. A timeout loses only this prospective basis. */
BOOL basis_ticket_wait_for_slot(int ndx)
{
	int slot, ready, wait_seconds;
	int64 started, deadline, remaining, peer_deadline;

	if (sockets[GEN_END] < 0 || ndx < 0) {
		errno = EINVAL;
		channel_error("wait");
	}
	slot = available_slot(ndx);
	if (slot == -2)
		channel_error("credit receive");
	if (slot >= 0) {
		wait_suspended = False;
		return True;
	}
	if (wait_suspended)
		return False;
	io_flush(FULL_FLUSH);
	slot = available_slot(ndx);
	if (slot == -2)
		channel_error("credit receive");
	if (slot >= 0)
		return True;
	wait_seconds = io_timeout > 0 ? io_timeout : DEFAULT_WAIT_SECONDS;
	started = ticket_millis();
	deadline = started + (int64)wait_seconds * 1000;
	while ((remaining = deadline - ticket_millis()) > 0) {
		ready = io_wait_for_ticket(sockets[GEN_END], remaining > INT_MAX ? INT_MAX : (int)remaining);
		if (ready < 0)
			channel_error("wait");
		slot = available_slot(ndx);
		if (slot == -2)
			channel_error("credit receive");
		if (slot >= 0) {
			wait_suspended = False;
			return True;
		}
		if (io_timeout > 0 && (peer_deadline = started + (int64)io_timeout * 1000) < deadline)
			deadline = peer_deadline;
	}
	wait_suspended = True;
	if (!warned_no_credit) {
		rprintf(FWARNING, "fuzzy-tree basis ticket window has no credit after %d seconds; continuing without a tree basis\n",
			wait_seconds);
		warned_no_credit = True;
	}
	return False;
}

/* fd is borrowed. SCM_RIGHTS shares an open file description: the generator
 * must read its signatures using a separate open, not this fd or a dup(). */
BOOL basis_ticket_offer(int ndx, int fd, OFF_T size)
{
	struct ticket ticket;
	struct iovec iov = { &ticket, sizeof ticket };
	struct msghdr msg;
	union ticket_control control;
	struct cmsghdr *c;
	STRUCT_STAT st;
	int i, flags;
	ssize_t n;

	if (sockets[GEN_END] < 0 || ndx < 0 || size <= 0)
		return False;
	i = available_slot(ndx);
	if (i == -2)
		channel_error("credit receive");
	if (i < 0)
		return False;
	flags = fcntl(fd, F_GETFL);
	if (flags < 0 || (flags & O_ACCMODE) != O_RDONLY || do_fstat(fd, &st) < 0
	 || !S_ISREG(st.st_mode) || st.st_size != size || do_lseek(fd, 0, SEEK_CUR) != 0)
		return False;
	memset(&ticket, 0, sizeof ticket);
	ticket.size = size;
	ticket.ndx = ndx;
	ticket.slot = i;
	memset(&msg, 0, sizeof msg);
	msg.msg_iov = &iov;
	msg.msg_iovlen = 1;
	memset(&control, 0, sizeof control);
	msg.msg_control = control.data;
	msg.msg_controllen = sizeof control.data;
	c = CMSG_FIRSTHDR(&msg);
	c->cmsg_level = SOL_SOCKET;
	c->cmsg_type = SCM_RIGHTS;
	c->cmsg_len = CMSG_LEN(sizeof fd);
	memcpy(CMSG_DATA(c), &fd, sizeof fd);
	do {
		n = sendmsg(sockets[GEN_END], &msg, 0);
	} while (n < 0 && errno == EINTR);
	if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK))
		return False;
	if (n != sizeof ticket) {
		if (n >= 0)
			errno = EIO;
		channel_error("send");
	}
	slots[i].ticket.ndx = ndx;
	occupied |= 1U << i;
	return True;
}

/* A truncated message can still install descriptors. Close every delivered
 * right on rejection, including extras that fit in the control padding. */
static int received_fd(struct msghdr *msg)
{
	const char *end = (char *)msg->msg_control + msg->msg_controllen;
	struct cmsghdr *c;
	int fd = -1;
	BOOL invalid = (msg->msg_flags & (MSG_CTRUNC | MSG_TRUNC)) != 0;

	for (c = CMSG_FIRSTHDR(msg); c; c = CMSG_NXTHDR(msg, c)) {
		size_t off, available = end - (char *)c;
		size_t len = MIN(available, (size_t)c->cmsg_len);
		if (len < CMSG_LEN(0)) {
			invalid = True;
			break;
		}
		if (c->cmsg_level != SOL_SOCKET || c->cmsg_type != SCM_RIGHTS) {
			invalid = True;
			continue;
		}
		for (off = 0; CMSG_LEN(off + sizeof fd) <= len; off += sizeof fd) {
			int delivered;
			memcpy(&delivered, (char *)CMSG_DATA(c) + off, sizeof delivered);
			if (fd < 0)
				fd = delivered;
			else {
				close(delivered);
				invalid = True;
			}
		}
		if (len != c->cmsg_len) {
			invalid = True;
			break;
		}
	}
	if (invalid && fd >= 0) {
		close(fd);
		fd = -1;
	}
	if (fd < 0)
		errno = EIO;
	return fd;
}

static int receive_ticket(void)
{
	struct ticket ticket;
	struct iovec iov = { &ticket, sizeof ticket };
	struct msghdr msg;
	union ticket_control control;
	ssize_t n;
	int fd, e, flags = MSG_CMSG_CLOEXEC;

	memset(&msg, 0, sizeof msg);
	msg.msg_iov = &iov;
	msg.msg_iovlen = 1;
	msg.msg_control = control.data;
	msg.msg_controllen = sizeof control.data;
	for (;;) {
		n = recvmsg(sockets[RECV_END], &msg, flags);
		if (n < 0 && errno == EINVAL && flags) {
			flags = 0; /* headers newer than the running kernel */
			continue;
		}
		if (n >= 0 || errno != EINTR)
			break;
	}
	if (n < 0)
		return errno == EAGAIN || errno == EWOULDBLOCK ? -1 : -2;
	if ((fd = received_fd(&msg)) < 0)
		return -2;
	if (n != sizeof ticket || ticket.ndx < 0 || ticket.size <= 0
	 || ticket.slot < 0 || ticket.slot >= ticket_limit || (occupied & (1U << ticket.slot)))
		e = EIO;
	else if (set_cloexec(fd) < 0)
		e = errno;
	else {
		slots[ticket.slot].ticket = ticket;
		slots[ticket.slot].fd = fd;
		occupied |= 1U << ticket.slot;
		return ticket.slot;
	}
	close(fd);
	errno = e;
	return -2;
}

static int acknowledge_slots(void)
{
	ssize_t n;
	if (!released)
		return 0;
	do {
		n = send(sockets[RECV_END], &released, sizeof released, 0);
	} while (n < 0 && errno == EINTR);
	if (n == sizeof released) {
		released = 0;
		return 0;
	}
	/* A full reverse queue delays credit, never the transfer. */
	if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK))
		return 0;
	if (n >= 0)
		errno = EIO;
	return -1;
}

/* Return an owned fd and the size used for signatures, -1 for a definite
 * miss or -2 for a local IPC failure (no pathname fallback is valid then).
 * A NULL size cancels the ticket, closing its fd and returning -1. */
int basis_ticket_take(int ndx, OFF_T *size)
{
	int i;

	if (sockets[RECV_END] < 0 || ndx < 0)
		return -1;
	if (receive_error) {
		errno = receive_error;
		return -2;
	}
	if (acknowledge_slots() < 0) {
		receive_error = errno;
		return -2;
	}
	for (i = 0; i < ticket_limit; i++) {
		if ((occupied & (1U << i)) && slots[i].ticket.ndx == ndx)
			break;
	}
	if (i == ticket_limit) {
		do {
			i = receive_ticket();
			if (i < 0) {
				if (i == -2)
					receive_error = errno;
				return i;
			}
		} while (slots[i].ticket.ndx != ndx);
	}
	occupied &= ~(1U << i);
	released |= 1U << i;
	if (acknowledge_slots() < 0) {
		receive_error = errno;
		close(slots[i].fd);
		return -2;
	}
	if (!size) {
		close(slots[i].fd);
		return -1;
	}
	*size = slots[i].ticket.size;
	return slots[i].fd;
}

#endif /* SUPPORT_FUZZY_TREE */
