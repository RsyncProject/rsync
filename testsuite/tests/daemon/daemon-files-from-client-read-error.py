#!/usr/bin/env python3

import errno
import os
import subprocess
import sys
from contextlib import contextmanager

from harness import TestContext, requires, run
from harness.daemon import start_test_daemon
from harness.daemon_config import write_daemon_conf
from harness.results import test_fail, test_skipped
from harness.rsync import rsync_argv


@contextmanager
def failing_list(scratch):
    if not sys.platform.startswith('linux'):
        # Regular files are pollable even when read() will fail on the write-only fd.
        with (scratch / 'write-only').open('xb') as names:
            yield names, errno.EBADF
        return

    import tty
    try:
        master, slave = os.openpty()
    except OSError as error:
        if error.errno not in (errno.ENOENT, errno.ENODEV, errno.ENXIO, errno.EACCES, errno.EPERM):
            raise
        test_skipped(f'cannot open a PTY: {error}', capability='pty')
    with os.fdopen(master, 'rb') as names:
        with os.fdopen(slave, 'wb') as feed:
            tty.setraw(feed.fileno())
            feed.write(b'empty\nnam')
        # After the queued bytes drain, a Linux PTY master returns EIO, not EOF.
        yield names, errno.EIO


@requires(features={'daemon', 'files-from'}, transports={'pipe', 'tcp'},
          min_peer={'primary': '4.0.0', 'secondary': '3.0.0'},
          mutates={'environment', 'filesystem', 'process', 'socket'}, tags={'regression', 'version-mix'})
def test(context: TestContext):
    module, dest = context.source, context.destination
    module.mkdir()
    (module / 'empty').touch()
    (module / 'nam').write_bytes(b'unrequested prefix\n')
    dest.mkdir()
    original = dest / 'original'
    original.write_bytes(b'keep me\n')
    config = write_daemon_conf([('source', {'path': str(module)})])
    url = start_test_daemon(config, 12998)

    with failing_list(context.scratch) as (names, error):
        result = subprocess.run(rsync_argv('-r', '--no-inc-recursive', '--files-from=-',
                                           f'{url}source/', f'{dest}/'),
                                stdin=names, capture_output=True, timeout=15)
    reason = f'({error})'.encode()
    if result.returncode != 11 or not any(b'failed to read --files-from input:' in line and line.endswith(reason)
                                          for line in result.stderr.splitlines()):
        test_fail(f'expected files-from read error {error} and exit 11, got {result.returncode}: {result.stderr!r}')
    if (list(dest.iterdir()) != [original] or original.is_symlink() or not original.is_file()
            or original.read_bytes() != b'keep me\n'):
        test_fail('failed client list changed the destination')


if __name__ == '__main__':
    run(test)
