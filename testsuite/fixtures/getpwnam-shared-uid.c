#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <grp.h>
#include <pwd.h>
#include <stdlib.h>
#include <string.h>

struct passwd *getpwnam(const char *name)
{
	struct passwd *(*original)(const char *) = dlsym(RTLD_NEXT, "getpwnam");
	const char *alias = getenv("RSYNC_TEST_SHARED_ALIAS");
	const char *real = getenv("RSYNC_TEST_SHARED_REAL");
	const char *gid = getenv("RSYNC_TEST_SHARED_GID");
	static struct passwd entry;
	struct passwd *pw;

	if (!original)
		return NULL;
	if (!alias || !real || !gid || strcmp(name, alias) != 0)
		return original(name);
	pw = original(real);
	if (!pw)
		return NULL;
	entry = *pw;
	entry.pw_name = (char *)alias;
	entry.pw_gid = (gid_t)strtoul(gid, NULL, 10);
	return &entry;
}

int getgrouplist(const char *user, gid_t group, gid_t *groups, int *ngroups)
{
	int (*original)(const char *, gid_t, gid_t *, int *) = dlsym(RTLD_NEXT, "getgrouplist");
	const char *alias = getenv("RSYNC_TEST_SHARED_ALIAS");
	const char *fail_groups = getenv("RSYNC_TEST_SHARED_FAIL_GROUPS");

	if (alias && strcmp(user, alias) == 0) {
		if (fail_groups && *fail_groups) {
			errno = EIO;
			return -1;
		}
		if (*ngroups < 1) {
			*ngroups = 1;
			return -1;
		}
		groups[0] = group;
		*ngroups = 1;
		return 1;
	}
	if (!original) {
		errno = ENOSYS;
		return -1;
	}
	return original(user, group, groups, ngroups);
}
