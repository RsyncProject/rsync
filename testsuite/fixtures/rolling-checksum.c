#include "rsync.h"

int main(UNUSED(int argc), UNUSED(char *argv[]))
{
	static const int lengths[] = { 0, 1, 15, 16, 17, 31, 32, 33, 63, 64, 65, 700, 4096, 131072 };
	static uchar data[131072 + 15];
	size_t i;
	int offset;

	for (i = 0; i < sizeof data; i++)
		data[i] = (uchar)(37 * i + (i >> 8));
	for (offset = 0; offset < 16; offset++) {
		uint32 s1 = 0, s2 = 0;
		int len = 0;

		for (i = 0; i < sizeof lengths / sizeof lengths[0]; i++) {
			uint32 expected, actual;
			while (len < lengths[i]) {
				int byte = data[offset + len++];
				s1 += (byte < 128 ? byte : byte - 256) + CHAR_OFFSET;
				s2 += s1;
			}
			expected = (s2 << 16) | (s1 & 0xffff);
			actual = get_checksum1((char *)data + offset, len);
			if (actual != expected) {
				fprintf(stderr, "offset %d length %d: expected %08lx, got %08lx\n",
					offset, len, (unsigned long)expected, (unsigned long)actual);
				return 1;
			}
		}
	}
	return 0;
}
