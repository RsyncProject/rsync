#include "rsync.h"

struct stats stats;
int dry_run = 0, am_root = 0, am_sender = 1, read_only = 0, list_only = 0;
int copy_links = 0, copy_unsafe_links = 0;
short info_levels[COUNT_INFO], debug_levels[COUNT_DEBUG];

static char written[32];
static size_t written_len;
static int attempt;
static int zero_write;

ssize_t test_fileio_write(int fd, const void *buf, size_t count)
{
	size_t len = count;

	(void)fd;
	attempt++;
	if (zero_write)
		return 0;
	if (!zero_write && attempt == 1)
		len = 3;
	else if (!zero_write && attempt == 2) {
		errno = EAGAIN;
		return -1;
	}
	if (len > sizeof written - written_len)
		exit(2);
	memcpy(written + written_len, buf, len);
	written_len += len;
	return (ssize_t)len;
}

int main(int argc, char **argv)
{
	static const char expected[] = "abcdef";
	int expected_error;

	if (argc != 2 || (strcmp(argv[1], "short-error") != 0
			&& strcmp(argv[1], "zero-write") != 0))
		return 2;
	zero_write = strcmp(argv[1], "zero-write") == 0;
	expected_error = zero_write ? EIO : EAGAIN;
	if (write_file(-1, 0, 0, expected, sizeof expected - 1) != sizeof expected - 1)
		return 3;
	if (zero_write)
		alarm(2);
	errno = 0;
	if (flush_write_file(-1) >= 0 || errno != expected_error)
		return 4;
	alarm(0);
	if (zero_write) {
		zero_write = 0;
		attempt = 2;
	}
	if (flush_write_file(-1) < 0)
		return 5;
	if (written_len != sizeof expected - 1 || memcmp(written, expected, written_len) != 0)
		return 6;
	return 0;
}
