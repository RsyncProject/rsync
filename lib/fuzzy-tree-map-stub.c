/* Stubs for builds without the required descriptor-passing support. */

#include "rsync.h"

#ifndef SUPPORT_FUZZY_TREE

void fuzzy_tree_build(struct file_list *flist, const char *local_name)
{
	(void)flist;
	(void)local_name;
}

const char *fuzzy_tree_basis(int ndx, int *kind_p)
{
	(void)ndx;
	(void)kind_p;
	return NULL;
}

int fuzzy_tree_may_link(int ndx)
{
	(void)ndx;
	return 0;
}

int fuzzy_tree_unchanged(int ndx, STRUCT_STAT *st)
{
	(void)ndx;
	(void)st;
	return 0;
}

int fuzzy_tree_defer_delete(const char *fbuf, uint16 mode, uint16 flags)
{
	(void)fbuf;
	(void)mode;
	(void)flags;
	return 0;
}

int fuzzy_tree_is_deferred_basis(const char *fbuf, uint16 mode)
{
	(void)fbuf;
	(void)mode;
	return 0;
}

int fuzzy_tree_deferred_deletes(void)
{
	return 0;
}

void fuzzy_tree_flush_deletes(void)
{
}

int fuzzy_tree_verify_link(int ndx, STRUCT_STAT *st, struct file_struct *file)
{
	(void)ndx;
	(void)st;
	(void)file;
	return 0;
}

int fuzzy_tree_clone_delta(STRUCT_STAT *st)
{
	(void)st;
	return 0;
}

void fuzzy_tree_add_blocks(int64 n)
{
	(void)n;
}

int64 fuzzy_tree_copied_blocks(void)
{
	return 0;
}

#endif /* !SUPPORT_FUZZY_TREE */
