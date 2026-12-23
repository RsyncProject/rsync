#!/usr/bin/env python3

import os
import subprocess
import tempfile

from harness import TestContext, requires, run
from harness.results import test_fail, test_skipped
from harness.rsync import rsync_argv, under_valgrind
from harness.xattrs import is_supported as xattrs_supported


@requires(features={'cross_device', 'linux_interpose', 'xattr_runtime'}, transports={'pipe'},
          mutates={'filesystem', 'process'}, tags={'transfer', 'regression'})
def test(context: TestContext):
    if under_valgrind():
        test_skipped('requires direct xattr interposition', capability='linux_interpose')
    if not xattrs_supported():
        test_skipped('no user xattrs here', capability='xattr_runtime')

    device = os.stat(context.scratch).st_dev
    for other in ('/dev/shm', os.environ.get('TMPDIR', '/tmp')):
        if (os.path.isdir(other) and os.access(other, os.W_OK)
                and os.stat(other).st_dev != device):
            break
    else:
        test_skipped('no writable directory on another filesystem', capability='cross_device')

    fixture = context.repository / 'testsuite/fixtures/backup-delta-failures.c'
    library = context.scratch / 'xattr-failure.so'
    build = subprocess.run(['cc', '-shared', '-fPIC', '-o', str(library), str(fixture), '-ldl'],
                           capture_output=True, text=True, timeout=30)
    if build.returncode:
        test_fail(f'cannot build xattr hook: {build.stderr}')

    context.source.mkdir()
    context.destination.mkdir()
    source, copied = context.source / 'file', context.destination / 'file'
    source.write_text('contents\n')
    os.setxattr(source, 'user.rejected', b'value')
    source.chmod(0o640)
    os.utime(source, (1_200_000_000, 1_200_000_000))
    marker = context.scratch / 'failure-triggered'

    with tempfile.TemporaryDirectory(prefix='rsync-temp-xattr-', dir=other) as temporary:
        result = subprocess.run(
            rsync_argv('-aX', f'--temp-dir={temporary}', f'{context.source}/',
                       f'{context.destination}/'),
            env={**os.environ, 'LD_PRELOAD': str(library),
                 'RSYNC_TEST_BACKUP_FILE': str(copied),
                 'RSYNC_TEST_BACKUP_MARKER': str(marker),
                 'RSYNC_TEST_BACKUP_FAILURE': 'xattr'},
            capture_output=True, text=True, timeout=30)
        if os.listdir(temporary):
            test_fail('the temporary file was left behind')
    if not marker.exists():
        test_fail(f'the xattr failure was not injected: {result.stderr}')
    if result.returncode != 23:
        test_fail(f'expected exit 23, got {result.returncode}: {result.stderr}')
    status = copied.stat()
    if (copied.read_text() != 'contents\n' or status.st_mode & 0o7777 != 0o640
            or int(status.st_mtime) != 1_200_000_000):
        test_fail(f'the xattr failure lost other attributes: mode {status.st_mode:o}, '
                  f'mtime {status.st_mtime}')


if __name__ == '__main__':
    run(test)
