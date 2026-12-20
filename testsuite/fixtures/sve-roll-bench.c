#include "rsync.h"
#include <asm/hwcap.h>
#include <sys/auxv.h>
#ifdef HAVE_PRCTL_SVE_GET_VL
#include <sys/prctl.h>
#endif
#include <time.h>

static int neon_only;
unsigned long __real_getauxval(unsigned long type);
unsigned long __wrap_getauxval(unsigned long type);

/* Mask only SVE for the NEON run. The measured checksum call is not wrapped. */
unsigned long __wrap_getauxval(unsigned long type)
{
	unsigned long value = __real_getauxval(type);
	return type == AT_HWCAP && neon_only ? value & ~(unsigned long)HWCAP_SVE : value;
}

int main(int argc, char *argv[])
{
	static const int lengths[] = { 15, 16, 17, 32, 64, 128, 256, 700, 4096, 131072 };
	static char data[131072 + 31];
	size_t i;
#ifdef HAVE_PRCTL_SVE_GET_VL
	int vl;
#endif

	if (argc != 2 || (strcmp(argv[1], "neon") && strcmp(argv[1], "sve"))) {
		fprintf(stderr, "usage: %s neon|sve\n", argv[0]);
		return 1;
	}
	neon_only = !strcmp(argv[1], "neon");
	if (roll_sve_available() != !neon_only) {
		fprintf(stderr, "%s: requested dispatch unavailable\n", argv[1]);
		return 1;
	}
#ifdef HAVE_PRCTL_SVE_GET_VL
	vl = prctl(PR_SVE_GET_VL, 0L, 0L, 0L, 0L);
	if (vl >= 0)
		printf("SVE vector length: %d bytes\n", vl & PR_SVE_VL_LEN_MASK);
#endif
	for (i = 0; i < sizeof data; i++)
		data[i] = (char)(37 * i + (i >> 8));
	puts("backend bytes calls ns/call");
	for (i = 0; i < sizeof lengths / sizeof lengths[0]; i++) {
		int len = lengths[i], calls = (32 * 1024 * 1024 / len) & ~31;
		uint32 sum = 0, expected = 0;
		struct timespec start, end;
		int j;

		/* Check and warm each alignment before timing the production entry. */
		for (j = 0; j < 32; j++) {
			uint32 s1 = 0, s2 = 0, ref;
			int k;
			for (k = 0; k < len; k++) {
				unsigned byte = (uchar)data[j + k];
				s1 += (byte < 128 ? (int)byte : (int)byte - 256) + CHAR_OFFSET;
				s2 += s1;
			}
			ref = (s2 << 16) | (s1 & 0xffff);
			if (get_checksum1(data + j, len) != ref) {
				fprintf(stderr, "%s: incorrect checksum at length %d, offset %d\n", argv[1], len, j);
				return 1;
			}
			expected += ref;
		}
		if (clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &start) != 0) {
			perror("clock_gettime");
			return 1;
		}
		for (j = 0; j < calls; j++)
			sum += get_checksum1(data + (j & 31), len);
		if (clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &end) != 0) {
			perror("clock_gettime");
			return 1;
		}
		if (sum != expected * (uint32)(calls / 32)) {
			fprintf(stderr, "%s: incorrect timed result at length %d\n", argv[1], len);
			return 1;
		}
		printf("%s %d %d %.2f\n", argv[1], len, calls,
		       ((end.tv_sec - start.tv_sec) * 1e9 + end.tv_nsec - start.tv_nsec) / calls);
	}
	return 0;
}
