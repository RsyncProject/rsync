#!/usr/bin/env python3

import os
import shutil
import subprocess

from harness.environment import FROMDIR, TODIR
from harness.filesystem import make_tree, rmtree, walk_dirs, walk_files
from harness.results import test_fail, test_skipped
from harness.rsync import file_id_limits, forced_protocol, run_rsync
from harness import metadata

metadata(features={'linux_acl'}, transports={'pipe'})

vv = run_rsync('-VV', check=True, capture_output=True).stdout
if '"ACLs": true' not in vv:
    test_skipped("rsync built without ACL support", capability='linux_acl')
if not (shutil.which('setfacl') and shutil.which('getfacl')):
    test_skipped("setfacl/getfacl not available", capability='linux_acl')

src = FROMDIR
rmtree(src)
rmtree(TODIR)
make_tree(src, depth=3)

entries = [p.relative_to(src) for p in (walk_dirs(src) + walk_files(src))]
entries.sort()

for rel in entries:
    r = subprocess.run(['setfacl', '-m', 'u:0:r-x', str(src / rel)])
    if r.returncode != 0:
        test_skipped("filesystem does not support setting ACLs", capability='linux_acl')

def getfacl(path):
    out = subprocess.check_output(['getfacl', str(path)], text=True,
                                  stderr=subprocess.DEVNULL)
    return ''.join(ln for ln in out.splitlines(keepends=True)
                   if not ln.startswith('#'))

run_rsync('-aA', f'{src}/', f'{TODIR}/')

for rel in entries:
    want = getfacl(src / rel)
    got = getfacl(TODIR / rel)
    if 'user:root:r-x' not in got and 'user:0:r-x' not in got:
        test_fail(f"-A did not reproduce the named-user ACL on {rel}:\n{got}")
    if want != got:
        test_fail(f"-A: ACL of {rel} differs\n--- source ---\n{want}"
                  f"--- dest ---\n{got}")

print("acls-depth: -A reproduced a POSIX ACL on every entry at depth")

# Numeric maps apply to named ACL entries in both file-list modes. Keep the
# fixture's real owner and group outside the mapping so non-root can set it.
source_id = (min(file_id_limits()) + 1) // 2
while source_id in (os.getuid(), os.getgid()):
    source_id -= 1
leaf = src / 'mapped-acl'
leaf.touch()
subprocess.run(['setfacl', '-m', f'u:{source_id}:r--,g:{source_id}:r--', str(leaf)], check=True)
for mode in ('--no-inc-recursive', '--inc-recursive'):
    if mode == '--inc-recursive' and (forced_protocol() or 30) < 30:
        continue
    dest = TODIR / mode[2:]
    run_rsync('-aA', '--super', '--numeric-ids', mode, f'--usermap={source_id}:42',
              f'--groupmap={source_id}:43', f'{src}/', f'{dest}/')
    entries = subprocess.check_output(['getfacl', '-n', str(dest / leaf.name)], text=True).splitlines()
    if not {'user:42:r--', 'group:43:r--'}.issubset(entries):
        test_fail(f'{mode}: named ACL entries were not mapped: {entries!r}')
