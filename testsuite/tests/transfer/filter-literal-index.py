#!/usr/bin/env python3

from harness.environment import FROMDIR, SCRATCHDIR, TODIR
from harness.filesystem import assert_exists, assert_not_exists, makepath, rmtree
from harness.rsync import run_rsync
from harness import metadata

metadata(transports={'pipe'})

src = FROMDIR
dst = TODIR
rules_dir = SCRATCHDIR / 'literal-index-rules'
makepath(rules_dir)


def reset_tree():
    rmtree(src)
    rmtree(dst)
    makepath(src / 'a' / 'b' / 'c')
    makepath(src / 'x' / 'a' / 'b')
    makepath(src / 'dir1' / 'onlydir')
    makepath(src / 'dir2' / 'sub')
    makepath(src / 'dir3')
    makepath(src / 'xa' / 'b')
    for rel in (
        'topfile',
        'dup_file',
        'send_only',
        'a/b/target',
        'a/b/c/target',
        'x/a/b/target',
        'dir1/onlydir/inside',
        'dir1/keep',
        'dir1/drop',
        'onlydir',
        'dir2/keep',
        'dir2/drop',
        'dir2/sub/keep',
        'dir2/sub/drop',
        'dir2/sub/nested',
        'dir3/keep',
        'dir3/drop',
        'xa/b/target',
    ):
        (src / rel).write_text(f'{rel}\n')


# 1. Mixed include/exclude, anchored vs suffix, dir-only vs file, and duplicates (>16 rules).
reset_tree()
r1 = rules_dir / 'r1.rules'
lines = [f'- pad_{i:02d}' for i in range(20)] + [
    '+ /a/b/target',
    '- a/b/target',
    '- onlydir/',
    '+ onlydir',
    '- /dir1/drop',
    '+ /dir1/keep',
    '- dup_file',
    '+ dup_file',
]
r1.write_text('\n'.join(lines) + '\n')

run_rsync('-a', f'--filter=merge {r1}', f'{src}/', f'{dst}/')
assert_exists(dst / 'a' / 'b' / 'target', label='anchored include wins over later suffix exclude')
assert_not_exists(dst / 'x' / 'a' / 'b' / 'target', label='suffix exclude drops x/a/b/target')
assert_not_exists(dst / 'dir1' / 'onlydir', label='dir-only exclude drops directory onlydir/')
assert_exists(dst / 'onlydir', label='dir-only exclude does not shadow later file include')
assert_not_exists(dst / 'dir1' / 'drop', label='anchored exclude drops /dir1/drop')
assert_exists(dst / 'dir1' / 'keep', label='anchored include keeps /dir1/keep')
assert_not_exists(dst / 'dup_file', label='earlier duplicate exclude wins over later include')

# 2. Multiple indexed runs separated by wildcard rules.
reset_tree()
r2 = rules_dir / 'r2.rules'
lines = (
    [f'- run1_{i:02d}' for i in range(20)]
    + ['+ /a/b/c/target', '- *.nomatch_wild']
    + [f'- run2_{i:02d}' for i in range(20)]
    + ['- target', '- *.other_wild']
    + [f'- run3_{i:02d}' for i in range(20)]
    + ['- /dir2/drop', '+ /dir2/keep']
)
r2.write_text('\n'.join(lines) + '\n')

run_rsync('-a', f'--filter=merge {r2}', f'{src}/', f'{dst}/')
assert_exists(dst / 'a' / 'b' / 'c' / 'target', label='run1 include wins over run2 exclude')
assert_not_exists(dst / 'a' / 'b' / 'target', label='run2 basename exclude drops a/b/target')
assert_not_exists(dst / 'dir2' / 'drop', label='run3 anchored exclude drops /dir2/drop')
assert_exists(dst / 'dir2' / 'keep', label='run3 anchored include keeps /dir2/keep')

# 3. Side-specific (H/P/R/S) rules with --delete and --delete-excluded.
reset_tree()
run_rsync('-a', f'{src}/', f'{dst}/')
(dst / 'extra_protect').write_text('keep\n')
(dst / 'extra_delete').write_text('bye\n')
r3 = rules_dir / 'r3.rules'
lines = [f'- side_pad_{i:02d}' for i in range(20)] + [
    'H send_only',
    'P extra_protect',
    'R extra_delete',
    '- /dir1/drop',
    'S /dir1/drop',
]
r3.write_text('\n'.join(lines) + '\n')

run_rsync('-a', '--delete', f'--filter=merge {r3}', f'{src}/', f'{dst}/')
assert_exists(dst / 'extra_protect', label='P protects receiver-only file')
assert_not_exists(dst / 'extra_delete', label='R allows deletion of receiver-only file')
assert_not_exists(dst / 'send_only', label='H hides on sender so --delete removes it on receiver')
assert_exists(dst / 'dir1' / 'drop', label='- protects /dir1/drop from --delete')

run_rsync('-a', '--delete', '--delete-excluded', f'--filter=merge {r3}', f'{src}/', f'{dst}/')
assert_not_exists(dst / 'dir1' / 'drop', label='--delete-excluded removes excluded /dir1/drop')

# 4. Per-dir .rsync-filter (-F) push/pop with >=20 literal rules, local override, and clear (!).
reset_tree()
(src / '.rsync-filter').write_text(
    '\n'.join([f'- root_pad_{i:02d}' for i in range(20)] + ['- drop', '+ keep']) + '\n'
)
(src / 'dir2' / '.rsync-filter').write_text(
    '\n'.join([f'- dir2_pad_{i:02d}' for i in range(20)] + ['+ drop', '- keep']) + '\n'
)
(src / 'dir2' / 'sub' / '.rsync-filter').write_text(
    '\n'.join(['!'] + [f'- sub_pad_{i:02d}' for i in range(20)] + ['- nested']) + '\n'
)

run_rsync('-aF', f'{src}/', f'{dst}/')
assert_not_exists(dst / 'dir1' / 'drop', label='root .rsync-filter excludes dir1/drop')
assert_exists(dst / 'dir1' / 'keep', label='root .rsync-filter keeps dir1/keep')
assert_exists(dst / 'dir2' / 'drop', label='dir2 .rsync-filter overrides to include dir2/drop')
assert_not_exists(dst / 'dir2' / 'keep', label='dir2 .rsync-filter overrides to exclude dir2/keep')
assert_exists(dst / 'dir2' / 'sub' / 'keep', label='clear (!) in dir2/sub restores keep')
assert_not_exists(dst / 'dir2' / 'sub' / 'nested', label='dir2/sub excludes nested after clear')
assert_exists(dst / 'dir3' / 'keep', label='root .rsync-filter still keeps dir3/keep after pop')
assert_not_exists(dst / 'dir3' / 'drop', label='root .rsync-filter still excludes dir3/drop after pop')

# 5. Earlier suffix/anchored rules must beat a later basename rule, and a
# suffix rule must not match a longer path component (xa/b/target vs a/b/target).
reset_tree()
r5 = rules_dir / 'r5.rules'
lines = [f'- order_pad_{i:02d}' for i in range(20)] + [
    '+ a/b/target',
    '- target',
    '+ /x/a/b/target',
    '- a/b/target',
]
r5.write_text('\n'.join(lines) + '\n')

run_rsync('-a', f'--filter=merge {r5}', f'{src}/', f'{dst}/')
assert_exists(dst / 'a' / 'b' / 'target', label='earlier suffix include beats later basename exclude')
assert_exists(dst / 'x' / 'a' / 'b' / 'target', label='earlier anchored include beats later suffix exclude')
assert_not_exists(dst / 'a' / 'b' / 'c' / 'target', label='later basename exclude drops a/b/c/target')

reset_tree()
r6 = rules_dir / 'r6.rules'
lines = [f'- bound_pad_{i:02d}' for i in range(20)] + [
    '- a/b/target',
]
r6.write_text('\n'.join(lines) + '\n')
run_rsync('-a', f'--filter=merge {r6}', f'{src}/', f'{dst}/')
assert_not_exists(dst / 'a' / 'b' / 'target', label='suffix exclude drops a/b/target')
assert_exists(dst / 'xa' / 'b' / 'target', label='suffix a/b/target does not match xa/b/target')

print("filter-literal-index: literal hash index ordering, multi-run, sides, and -F push/pop")
