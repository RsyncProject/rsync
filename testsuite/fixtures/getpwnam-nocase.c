#define _GNU_SOURCE
#include <ctype.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <pwd.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

struct passwd *getpwnam(const char *name)
{
	struct passwd *(*original)(const char *) = dlsym(RTLD_NEXT, "getpwnam");
	const char *marker = getenv("RSYNC_TEST_GETPWNAM_MARKER");
	char lower[256];
	size_t i;

	for (i = 0; name[i] && i < sizeof lower - 1; i++)
		lower[i] = tolower((unsigned char)name[i]);
	lower[i] = '\0';
	if (marker && strcmp(lower, name) != 0)
		close(open(marker, O_WRONLY | O_CREAT, 0600));
	return original(lower);
}
