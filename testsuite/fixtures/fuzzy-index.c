/* The caller supplies old/report.bin as the only donor and an empty new/. */
#include "rsync.h"

#ifdef SUPPORT_FUZZY_TREE
extern size_t max_alloc;

static int lookup(int root, const char *target)
{
	int receiver_fd;
	OFF_T size;
	int fd = fuzzy_tree_find(root, target, 4096, &size, &receiver_fd);
	if (fd < 0)
		return 0;
	close(fd);
	close(receiver_fd);
	return 1;
}
#endif

int main(int argc, char **argv)
{
#ifdef SUPPORT_FUZZY_TREE
	int root, ok;
	size_t saved = max_alloc;
	if (argc != 2 || (root = open(argv[1], O_RDONLY | O_DIRECTORY)) < 0)
		return 1;
	ok = lookup(root, "new/report.bin");
	/* Only the optional index still needs allocating. */
	max_alloc = 1;
	ok = ok && !lookup(root, "new/renamed.bin") && lookup(root, "new/report.bin");
	max_alloc = saved;
	ok = ok && !lookup(root, "new/renamed.bin") && lookup(root, "new/report.bin");
	fuzzy_tree_free();
	ok = ok && lookup(root, "new/renamed.bin");
	fuzzy_tree_free();
	close(root);
	return !ok;
#else
	(void)argc;
	(void)argv;
	return 77;
#endif
}
