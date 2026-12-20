#include "rsync.h"

#ifdef USE_ROLL_SVE
#ifdef HAVE_PRCTL_SVE_GET_VL
#include <sys/prctl.h>
#endif
static BOOL have_sve, used_sve;

uint32 __real_get_checksum1_sve(const char *buf, int32 len);
uint32 __wrap_get_checksum1_sve(const char *buf, int32 len);

/* Only simdtest wraps the production dispatch. Direct comparisons bypass it. */
uint32 __wrap_get_checksum1_sve(const char *buf, int32 len)
{
	used_sve = True;
	return __real_get_checksum1_sve(buf, len);
}
#endif

static int check(const char *pattern, uchar *data, int offset, int len)
{
	const char *path = "get_checksum1";
	uint32 s1 = 0, s2 = 0, expected, actual;
	int i;

	data += offset;
	for (i = 0; i < len; i++) {
		int byte = data[i];
		s1 += (byte < 128 ? byte : byte - 256) + CHAR_OFFSET;
		s2 += s1;
	}
	expected = (s2 << 16) | (s1 & 0xffff);
	actual = get_checksum1((char *)data, len);
#ifdef USE_ROLL_SVE
	if (actual == expected && have_sve) {
		path = "get_checksum1_sve";
		actual = __real_get_checksum1_sve((const char *)data, len);
	}
#endif
	if (actual == expected)
		return 0;
	fprintf(stderr, "%s: %s, offset %d length %d: expected %08lx, got %08lx\n",
		path, pattern, offset, len, (unsigned long)expected, (unsigned long)actual);
	return 1;
}

#define MAX_LENGTH 131073

static int check_lengths(const char *pattern, uchar *data, int offset)
{
	static const int lengths[] = { 700, 4095, 4096, 4097, 65535, 65536, 65537,
		MAX_LENGTH - 2, MAX_LENGTH - 1, MAX_LENGTH };
	int len;
	size_t i;

	/* Cover every tail through two vectors at any SVE width (16 to 256 bytes). */
	for (len = 0; len <= 513; len++) {
		if (check(pattern, data, offset, len))
			return 1;
	}
	for (i = 0; i < sizeof lengths / sizeof lengths[0]; i++) {
		if (check(pattern, data, offset, lengths[i]))
			return 1;
	}
	return 0;
}

static int require_mode(const char *arg)
{
#ifdef USE_ROLL_SVE
	if (!strcmp(arg, have_sve ? "--require-sve" : "--require-no-sve"))
		return 0;
	if (have_sve && !strncmp(arg, "--require-sve=", sizeof "--require-sve=" - 1)) {
#ifdef HAVE_PRCTL_SVE_GET_VL
		int vl = prctl(PR_SVE_GET_VL, 0L, 0L, 0L, 0L);
		char observed[32];
		if (vl < 0) {
			perror("PR_SVE_GET_VL");
			return 1;
		}
		snprintf(observed, sizeof observed, "--require-sve=%d", vl & PR_SVE_VL_LEN_MASK);
		if (!strcmp(arg, observed))
			return 0;
		fprintf(stderr, "%s: actual SVE vector length %d bytes\n", arg, vl & PR_SVE_VL_LEN_MASK);
#else
		fprintf(stderr, "%s: this build cannot query the SVE vector length\n", arg);
#endif
		return 1;
	}
	fprintf(stderr, "%s: runtime SVE %s\n", arg, have_sve ? "available" : "unavailable");
#else
	fprintf(stderr, "%s: SVE was not built\n", arg);
#endif
	return 1;
}

int main(int argc, char *argv[])
{
	static uchar data[MAX_LENGTH + 31];
	size_t i;
	int offset;

#ifdef USE_ROLL_SVE
	have_sve = roll_sve_available();
#endif
	if (argc > 2 || (argc == 2 && require_mode(argv[1])))
		return 1;
	for (i = 0; i < sizeof data; i++)
		data[i] = (uchar)(37 * i + (i >> 8));
	for (offset = 0; offset < 32; offset++) {
		if (check_lengths("mixed", data, offset))
			return 1;
	}
	memset(data, 0x80, sizeof data);
	if (check_lengths("0x80", data, 1))
		return 1;
	memset(data, 0x7f, sizeof data);
	if (check_lengths("0x7f", data, 1))
		return 1;
#ifdef USE_ROLL_SVE
	if (used_sve != have_sve) {
		fprintf(stderr, "get_checksum1: SVE available=%d, used=%d\n", have_sve, used_sve);
		return 1;
	}
#endif
	return 0;
}
