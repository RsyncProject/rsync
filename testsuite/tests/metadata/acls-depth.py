#!/usr/bin/env python3

import shutil
import subprocess

from harness.environment import FROMDIR, TODIR
from harness.filesystem import acl_get, make_tree, rmtree, walk_dirs, walk_files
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
    out = acl_get(path)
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

def check_named_acl(path, uid, gid):
    named = {entry for entry in acl_get(path, numeric=True).splitlines()
             if entry.startswith(('user:', 'group:')) and entry.split(':', 2)[1]}
    expected = {f'user:{uid}:r--', f'group:{gid}:r--'}
    if named != expected:
        test_fail(f'{path}: expected {sorted(expected)}, got {sorted(named)}')

def unmapped_ids(kind, *ids):
    try:
        with open(f'/proc/self/{kind}_map', encoding='ascii') as table:
            ranges = [range(start, start + count) for start, _, count in
                      (map(int, line.split()) for line in table)]
    except OSError:
        return []  # No known namespace restriction: require the original IDs.
    return [f'{kind} {value}' for value in ids if not any(value in span for span in ranges)]

# Keep the file's real owner and group outside both maps for non-root runs.
seed = TODIR / 'acl-seed'
seed.touch()
st = seed.stat()
owner_ids = (st.st_uid, st.st_gid)
seed_id = 1
while seed_id in owner_ids:
    seed_id += 1
source_id = (min(file_id_limits()) + 1) // 2
while source_id in owner_ids:
    source_id += 1

missing = unmapped_ids('uid', seed_id, 42) + unmapped_ids('gid', seed_id, 43)
if missing:
    print(f"acls-depth: named UID/GID remapping not exercised; unmapped: {', '.join(missing)}")
else:
    missing = unmapped_ids('uid', source_id) + unmapped_ids('gid', source_id)
    if missing:
        print(f"acls-depth: {', '.join(missing)} not mapped; testing ID {seed_id} instead")
        source_id = seed_id

    # On 32-bit Linux setfacl parses numeric IDs as signed longs. Map a small
    # ID up and read it back before testing the high ID as a mapping source.
    subprocess.run(['setfacl', '-b', '-m', f'u:{seed_id}:r--,g:{seed_id}:r--', str(seed)], check=True)
    leaf = src / 'mapped-acl'
    run_rsync('-aA', '--super', '--numeric-ids', '--no-inc-recursive',
              f'--usermap={seed_id}:{source_id}', f'--groupmap={seed_id}:{source_id}', str(seed), str(leaf))
    check_named_acl(leaf, source_id, source_id)

    for mode in ('--no-inc-recursive', '--inc-recursive'):
        if mode == '--inc-recursive' and (forced_protocol() or 30) < 30:
            continue
        dest = TODIR / mode[2:]
        run_rsync('-aA', '--super', '--numeric-ids', mode, f'--usermap={source_id}:42',
                  f'--groupmap={source_id}:43', f'{src}/', f'{dest}/')
        check_named_acl(dest / leaf.name, 42, 43)
