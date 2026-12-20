/* Receiver-local fuzzy-tree basis tickets. */

#include "rsync.h"

#ifdef SUPPORT_FUZZY_TREE
#include <sys/uio.h>
#ifdef HAVE_SYS_RESOURCE_H
#include <sys/resource.h>
#endif

#ifndef MSG_CMSG_CLOEXEC
#define MSG_CMSG_CLOEXEC 0
#endif

/* After fork the generator reserves slots for offered indices; the receiver
 * owns the parked fds for out-of-order files. Taking or cancelling a ticket
 * returns its slot, not file-transfer success. Enqueue the fd before publishing
 * the request. No pathname crosses this socket. */
enum { TICKET_LIMIT = 8, FD_HEADROOM = 32, DEFAULT_WAIT_SECONDS = 60,
	/* A peer can independently select a one-second I/O timeout. */
	LEGACY_IDLE_MS = 1000 / 2, LEGACY_NOTICE_MS = LEGACY_IDLE_MS / 2,
	GEN_END = 0, RECV_END = 1 };
extern int io_timeout;
extern int protocol_version;
extern int basis_ticket_liveness_fd;
static int sockets[2] = { -1, -1 };
static int ticket_limit;
static unsigned occupied, released;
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
	warned_no_credit = False;
	wait_suspended = False;
	basis_ticket_liveness_fd = -1;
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
	int pair[2], i, save_errno;

	if (sockets[GEN_END] >= 0 || sockets[RECV_END] >= 0) {
		errno = EBUSY;
		return -1;
	}
	if (socketpair(AF_UNIX, SOCK_DGRAM, 0, pair) < 0)
		return -1;
	ticket_limit = ticket_window(MAX(pair[0], pair[1]));
	if (ticket_limit <= 0) {
		if (!ticket_limit)
			errno = EMFILE;
		goto failed;
	}
	for (i = 0; i < 2; i++) {
		int flags = fcntl(pair[i], F_GETFL);
		if (flags < 0 || fcntl(pair[i], F_SETFL, flags | O_NONBLOCK) < 0
		 || set_cloexec(pair[i]) < 0)
			goto failed;
	}
	memcpy(sockets, pair, sizeof sockets);
	return 0;

  failed:
	save_errno = errno;
	close(pair[0]);
	close(pair[1]);
	ticket_limit = 0;
	errno = save_errno;
	return -1;
}

void basis_tickets_after_fork(BOOL generator)
{
	int unused = generator ? RECV_END : GEN_END;
	if (sockets[unused] >= 0) {
		close(sockets[unused]);
		sockets[unused] = -1;
	}
}

static NORETURN void channel_error(const char *operation)
{
	rsyserr(FERROR, errno, "fuzzy-tree basis ticket %s", operation);
	exit_cleanup(RERR_IPC);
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
			channel_error("credit receive");
		if (n != sizeof done || !done || (done & ~occupied)) {
			errno = EIO;
			channel_error("credit receive");
		}
		occupied &= ~done;
	}
	for (i = 0; i < ticket_limit; i++) {
		if (occupied & (1U << i)) {
			if (slots[i].ticket.ndx == ndx) {
				errno = EIO;
				channel_error("credit receive");
			}
		} else if (free_slot < 0)
			free_slot = i;
	}
	return free_slot;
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

BOOL basis_ticket_progress_due(void)
{
	static int64 last_notice = -1;
	int64 now = ticket_millis();
	if (last_notice >= 0 && now >= last_notice && now - last_notice < LEGACY_NOTICE_MS)
		return False;
	last_notice = now;
	return True;
}

/* Flush requests before waiting. A short I/O inactivity limit does not bound
 * an active file. Protocol 29 can skip files without notice: wait only while
 * the receiver is active and cap the total wait even then. After a stalled
 * window, use literals until a slot is actually released. */
static int wait_for_slot(int ndx)
{
	int slot, wait_seconds;
	int64 deadline, last_activity, now, remaining;

	slot = available_slot(ndx);
	if (slot >= 0 || wait_suspended)
		return slot;
	io_flush(FULL_FLUSH);
	slot = available_slot(ndx);
	if (slot >= 0)
		return slot;
	wait_seconds = protocol_version == 29 ? DEFAULT_WAIT_SECONDS : MAX(DEFAULT_WAIT_SECONDS, io_timeout);
	now = last_activity = ticket_millis();
	deadline = last_activity + (int64)wait_seconds * 1000;
	while ((remaining = deadline - now) > 0) {
		int active;
		int64 before = now;
		if (protocol_version == 29) {
			int64 idle = last_activity + LEGACY_IDLE_MS - now;
			if (idle <= 0)
				break;
			remaining = MIN(remaining, idle);
		}
		active = io_wait_for_ticket(sockets[GEN_END], remaining > INT_MAX ? INT_MAX : (int)remaining);
		if (active < 0)
			channel_error("wait");
		slot = available_slot(ndx);
		if (slot >= 0)
			return slot;
		now = ticket_millis();
		if (now < before) /* A backwards wall clock must not extend this wait. */
			break;
		if (active && protocol_version == 29)
			last_activity = now;
	}
	wait_suspended = True;
	if (!warned_no_credit) {
		rprintf(FWARNING, "fuzzy-tree basis ticket window has no credit; continuing without a tree basis\n");
		warned_no_credit = True;
	}
	return -1;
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
	int i;
	ssize_t n;

	if (sockets[GEN_END] < 0 || ndx < 0) {
		errno = EINVAL;
		channel_error("wait");
	}
	if (size <= 0)
		return False;
	i = wait_for_slot(ndx);
	if (i < 0)
		return False;
	wait_suspended = False;
	/* The private caller supplies a fresh, read-only regular file description.
	 * Its size, unlike its access mode and initial offset, can change while we wait. */
	if (do_fstat(fd, &st) < 0 || !S_ISREG(st.st_mode) || st.st_size != size)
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

/* Return the owned fd and signature size, -1 for a miss or -2 for fatal local
 * IPC failure. A NULL size cancels the ticket and closes its fd. */
int basis_ticket_take(int ndx, OFF_T *size)
{
	int i;

	if (sockets[RECV_END] < 0 || ndx < 0)
		return -1;
	if (acknowledge_slots() < 0)
		return -2;
	for (i = 0; i < ticket_limit; i++) {
		if ((occupied & (1U << i)) && slots[i].ticket.ndx == ndx)
			break;
	}
	if (i == ticket_limit) {
		do {
			i = receive_ticket();
			if (i < 0)
				return i;
		} while (slots[i].ticket.ndx != ndx);
	}
	occupied &= ~(1U << i);
	released |= 1U << i;
	if (acknowledge_slots() < 0) {
		int e = errno;
		close(slots[i].fd);
		errno = e;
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
