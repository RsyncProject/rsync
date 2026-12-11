#define _GNU_SOURCE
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
	const char *alias = getenv("RSYNC_TEST_GETPWNAM_ALIAS");
	const char *real = getenv("RSYNC_TEST_GETPWNAM_REAL");

	if (!original)
		return NULL;
	if (!alias || !real || strcmp(name, alias) != 0)
		return original(name);
	if (marker)
		close(open(marker, O_WRONLY | O_CREAT, 0600));
	return original(real);
}
