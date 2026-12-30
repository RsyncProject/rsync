#!/usr/bin/env python3

import errno
import shutil
import subprocess
import sys

from harness import metadata
from harness.environment import FROMDIR, TODIR
from harness.results import test_fail, test_skipped
from harness.rsync import rsync_argv

metadata(features={'user_namespace'}, transports={'pipe'})

if not sys.platform.startswith('linux') or not all(map(shutil.which, ('unshare', 'mount'))):
    test_skipped('requires Linux unshare and mount', capability='user_namespace')

FROMDIR.mkdir(exist_ok=True)
TODIR.mkdir(exist_ok=True)
for name in ('a', 'b'):
    (FROMDIR / name).write_text('new contents')
    (TODIR / name).write_text('old')

# Only the child sees the read-only mount. Use the same setup for the probe.
prefix = ['unshare', '--user', '--map-root-user', '--mount', '--propagation',
          'private', 'sh', '-ec', '''
    mount --bind "$1" "$1"
    mount -o remount,bind,ro "$1"
    shift
    exec "$@"
''', 'sh', str(TODIR)]
if subprocess.run(prefix + ['true']).returncode:
    test_skipped('cannot create a private read-only mount', capability='user_namespace')

for mode in ([], ['--inplace']):
    for flags, status, errors in (
        ([], 23, 2),
        (['--stop-on-src-error=EROFS'], 23, 2),
        (['--stop-on-src-error=EIO', '--stop-on-dest-error=EROFS'], 37, 1),
        (['--stop-on-dest-error=ENOSPC'], 23, 2),
        (['--stop-on-dest-error=ENOSPC,EIO'], 23, 2),
        (['--stop-on-dest-error=EROFS'], 37, 1),
        (['--stop-on-dest-error=EROFS,ENOSPC,EIO'], 37, 1),
        ([f'--stop-on-dest-error=EIO,{errno.EROFS},ENOSPC'], 37, 1),
        ([f'--stop-on-dest-error={errno.EIO},{errno.ENOSPC},{errno.EROFS}'], 37, 1),
        ([f'--stop-on-dest-error={errno.EROFS}'], 37, 1),
    ):
        cmd = rsync_argv('-r', *mode, *flags, f'{FROMDIR}/', f'{TODIR}/')
        result = subprocess.run(prefix + cmd, capture_output=True, text=True,
                                start_new_session=True, timeout=15)
        if status == 37 and "Stopped on destination error (code 37)" not in result.stderr:
            test_fail(f"missing stop diagnostic: {result.stderr}")
        if result.returncode != status or result.stderr.count(f'({errno.EROFS})') != errors:
            test_fail(f'{cmd} returned {result.returncode}, expected {status} '
                      f'and {errors} EROFS diagnostics: {result.stderr}')
