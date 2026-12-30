#!/usr/bin/env python3

import errno
import subprocess

from harness import metadata
from harness.environment import FROMDIR, TODIR
from harness.results import test_fail
from harness.rsync import forced_protocol, rsh_cmd, rsync_argv, rsync_path_arg

metadata(transports={'pipe'})

FROMDIR.mkdir(exist_ok=True)
TODIR.mkdir(exist_ok=True)
sources = [str(FROMDIR / name) for name in ('missing-a', 'missing-b')]

for value, status, errors in (
    ('EROFS', 23, 2),
    ('EROFS,EIO', 23, 2),
    ('ENOENT', 36, 1),
    (str(errno.ENOENT), 36, 1),
    ('ENOENT,EROFS,EIO', 36, 1),
    (f'EROFS,{errno.ENOENT},EIO', 36, 1),
    (f'{errno.EIO},{errno.EROFS},{errno.ENOENT}', 36, 1),
):
    cmd = rsync_argv('-r', '--stop-on-dest-error=ENOENT', f'--stop-on-src-error={value}', *sources, f'{TODIR}/')
    result = subprocess.run(cmd, capture_output=True, text=True,
                            start_new_session=True, timeout=15)
    if status == 36 and "Stopped on source error (code 36)" not in result.stderr:
        test_fail(f"missing stop diagnostic: {result.stderr}")
    if result.returncode != status or result.stderr.count(f'({errno.ENOENT})') != errors:
        test_fail(f'{cmd} returned {result.returncode}, expected {status} '
                  f'and {errors} ENOENT diagnostics: {result.stderr}')

for value in (',EIO', 'EROFS,', 'EIO,,EROFS', 'EROFS,0', 'EIO,unknown'):
    cmd = rsync_argv('-r', '--stop-on-dest-error=ENOENT', f'--stop-on-src-error={value}', *sources, f'{TODIR}/')
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    if result.returncode != 1 or 'invalid --stop-on-src-error' not in result.stderr:
        test_fail(f'expected invalid list {value!r}, got {result.returncode}: {result.stderr}')

# Protocol 31 introduced MSG_ERROR_EXIT. A sender that exits before
# sending its file list must still deliver the error to the client.
cmd = rsync_argv('-r', '--debug=CMD2', f'--stop-on-src-error={errno.EROFS},ENOENT,{errno.EIO}',
                 '--stop-on-dest-error=EIO', '-e', rsh_cmd(),
                 f'--rsync-path={rsync_path_arg()}', f'localhost:{sources[0]}',
                 f'localhost:{sources[1]}', f'{TODIR}/')
result = subprocess.run(cmd, capture_output=True, text=True,
                        start_new_session=True, timeout=15)
remote_cmd = result.stdout + result.stderr
if f'--stop-on-src-error={errno.EROFS},ENOENT,{errno.EIO}' not in remote_cmd or '--stop-on-dest-error' in remote_cmd:
    test_fail('expected only the unchanged source list on a pull')
if (forced_protocol() or 31) < 31:
    if result.returncode != 2 or 'requires protocol 31' not in result.stderr:
        test_fail(f'expected protocol mismatch, got {result.returncode}: {result.stderr}')
elif result.returncode != 36 or result.stderr.count(f'({errno.ENOENT})') != 1:
    test_fail(f'expected remote ENOENT and status 36, got {result.returncode}: '
              f'{result.stderr}')

# The local shell peer lists this file before --delete-before removes it.
if (forced_protocol() or 31) >= 31:
    queued = TODIR / 'prune' / 'queued'
    queued.parent.mkdir()
    queued.write_bytes(b'queued')
    cmd = rsync_argv('-r', '--delete-before', '--stop-on-src-error=ENOENT',
                     '-e', rsh_cmd(), f'--rsync-path={rsync_path_arg()}',
                     f'localhost:{FROMDIR}/', f'localhost:{queued}', f'{TODIR}/')
    result = subprocess.run(cmd, capture_output=True, text=True,
                            start_new_session=True, timeout=15)
    if result.returncode != 36 or 'file has vanished:' not in result.stderr:
        test_fail(f'expected a vanished file and status 36: {result.returncode} {result.stderr}')
