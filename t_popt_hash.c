#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define _JLU3_jlu32lpair 1
#define jlu32lpair popt_hash_test
#include "popt/lookup3.c"

static const struct {
	size_t length;
	uint32_t first, second;
} cases[] = {
	{ 0,  0xdeadbeefU, 0xdeadbeefU },
	{ 1,  0x1d7d1c42U, 0x8e52e415U },
	{ 3,  0xdd43c912U, 0xe2fb34d6U },
	{ 5,  0x43fcbca5U, 0x5fee27e3U },
	{ 7,  0xf99473baU, 0x34e11d9bU },
	{ 9,  0x61d75ea9U, 0x345e1c66U },
	{ 11, 0x08e2938fU, 0x5300c7b5U },
	{ 12, 0x6ea98463U, 0x4ac33e45U },
	{ 13, 0xa6df8451U, 0x63541563U },
	{ 64, 0x07683424U, 0xc8f9f989U },
};

int main(int argc, char **argv)
{
	uint8_t pattern[64];
	size_t checked = 0;

	(void)argc;
	(void)argv;
	for (size_t i = 0; i < sizeof pattern; i++)
		pattern[i] = (uint8_t)(i * 73 + 17);
	for (size_t i = 0; i < sizeof cases / sizeof cases[0]; i++) {
		for (size_t offset = 0; offset < 4; offset++) {
			size_t bytes = cases[i].length + offset;
			uint8_t *storage = malloc(bytes ? bytes : 1);
			uint32_t first = 0, second = 0;

			if (!storage)
				return 2;
			memcpy(storage + offset, pattern, cases[i].length);
			popt_hash_test(storage + offset, cases[i].length, &first, &second);
			free(storage);
			if (first != cases[i].first || second != cases[i].second) {
				fprintf(stderr, "popt hash mismatch at length %zu, offset %zu\n",
					cases[i].length, offset);
				return 1;
			}
			checked++;
		}
	}
	printf("popt hash: %zu lengths and alignments passed\n", checked);
	return 0;
}
