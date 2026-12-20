#!/usr/bin/env python3

from harness import metadata
from harness.environment import FROMDIR, TODIR
from harness.results import test_fail, test_skipped
from harness.rsync import file_id_limits, run_rsync
from harness.xattrs import RSYNC_PREFIX, get_value, is_supported, set_value

metadata(features={'xattr_runtime'}, transports={'pipe'})

if not is_supported():
    test_skipped('checking mapped owners without root needs xattrs', capability='xattr_runtime')

limit = (min(file_id_limits()) + 1) // 2
ordinary = min(1000, limit // 2)
mapped = f'{limit + 2}:{limit + 3}'
cases = (
    ('ordinary', ordinary, ordinary, mapped),
    ('ends', 1, limit, mapped),
    ('ends-reversed', limit, 1, mapped),
    ('outside', limit + 1, 0, f'{limit + 1}:0'),
    ('outside-reversed', 0, limit + 1, f'0:{limit + 1}'),
)
attr = f'{RSYNC_PREFIX}.%stat'
FROMDIR.mkdir(parents=True)
for name, uid, gid, expected in cases:
    path = FROMDIR / name
    path.write_text(name)
    # The read-only mode requires a fake stat even when the IDs match the process.
    set_value(attr, f'100444 0,0 {uid}:{gid}', path)

run_rsync('-a', '--numeric-ids', '--fake-super',
          f'--usermap=1-{limit}:{limit + 2}', f'--groupmap=1-{limit}:{limit + 3}',
          f'{FROMDIR}/', f'{TODIR}/')
for name, uid, gid, expected in cases:
    owners = get_value(attr, TODIR / name).decode().split()[-1]
    if owners != expected:
        test_fail(f'{name}: {uid}:{gid} mapped to {owners}, expected {expected}')
