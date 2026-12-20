#include "rsync.h"
#include <arm_sve.h>

/* The non-LTO object must export this entry even with -fwhole-program. */
__attribute__((target("+sve"), used))
uint32 get_checksum1_sve(const char *buf, int32 len)
{
	const int32 width = (int32)svcntb();
	const svbool_t all = svptrue_b32();
	const svint8_t weights = svindex_s8(INT8_MAX, -1);
	svint32_t sums = svdup_s32(0), weighted = svdup_s32(0), prior = svdup_s32(0);
	uint32 s1, s2;

	if (len <= 0)
		return 0;

	/* At up to 256 bytes per vector, 127 - byte index fits in a signed byte.
	 * Give every byte the rest of its weight after the loop: one vector width
	 * per later vector plus the final vector's byte count minus 127. */
	for (;;) {
		svbool_t active = svwhilelt_b8_s32(0, len);
		svint8_t bytes = svld1_s8(active, (const int8_t *)buf);
		prior = svadd_s32_x(all, prior, sums);
		sums = svdot_s32(sums, bytes, svdup_s8(1));
		weighted = svdot_s32(weighted, bytes, weights);
		if (len <= width)
			break;
		buf += width;
		len -= width;
	}
	s1 = (uint32)svaddv_s32(all, sums);
	weighted = svmla_n_s32_x(all, weighted, prior, width);
	s2 = (uint32)svaddv_s32(all, weighted) + (len - INT8_MAX) * s1;
	return (s1 & 0xffff) | (s2 << 16);
}
