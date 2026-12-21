#!/usr/bin/env python3

import errno
import os
import subprocess
import sys

from harness import TestContext, requires, run
from harness.daemon import start_test_daemon
from harness.daemon_config import write_daemon_conf
from harness.environment import RSYNC, RSYNC_PEER
from harness.results import test_fail
from harness.rsync import rsync_argv


def directory_read_gives_eisdir(path):
    try:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.read(fd, 2048)
        except IsADirectoryError:
            return True
        finally:
            os.close(fd)
    except OSError as error:
        if error.errno not in (errno.EISDIR, errno.EINVAL, errno.ENOTSUP, errno.EACCES, errno.EPERM):
            raise
    return False


def read_error(output, error):
    reason = f'({error})'.encode()
    return any(b'failed to read --files-from input:' in line and line.endswith(reason)
               for line in output.splitlines())


def check_contents(dest, payload=None):
    expected = {'original': b'keep me\n'}
    if payload is not None:
        expected['payload'] = payload
    actual = {p.name: p.read_bytes() if not p.is_symlink() and p.is_file() else None for p in dest.iterdir()}
    if actual != expected:
        test_fail(f'{dest.name}: unexpected destination contents: {actual!r}')


def check_truncated_list(url, module, dest):
    import tty
    try:
        master, slave = os.openpty()
    except OSError as error:
        if error.errno not in (errno.ENOENT, errno.ENODEV, errno.ENXIO, errno.EACCES, errno.EPERM):
            raise
        print(f'truncated files-from input not exercised: cannot open a PTY: {error}')
        return
    # After the queued bytes drain, a Linux PTY master returns EIO, not EOF.
    with os.fdopen(master, 'rb') as names:
        with os.fdopen(slave, 'wb') as feed:
            tty.setraw(feed.fileno())
            feed.write(b'empty\nnam')
        (module / 'nam').write_bytes(b'not the requested names file\n')
        dest.mkdir()
        (dest / 'original').write_bytes(b'keep me\n')
        result = subprocess.run(rsync_argv('-r', '--no-inc-recursive', '--files-from=-',
                                           f'{url}dest/', f'{dest}/'),
                                stdin=names, capture_output=True, timeout=15)
    if result.returncode != 11 or not read_error(result.stderr, errno.EIO):
        test_fail(f'truncated list: expected a files-from read error, got {result.returncode}: {result.stderr!r}')
    check_contents(dest)


@requires(features={'daemon', 'files-from'}, transports={'pipe', 'tcp'},
          min_peer={'primary': '3.0.0', 'secondary': '4.0.0'},
          mutates={'environment', 'filesystem', 'process', 'socket'}, tags={'regression', 'version-mix'})
def test(context: TestContext):
    source, module = context.source, context.destination
    source.mkdir()
    module.mkdir()
    payload = b'selected bytes\n'
    (source / 'payload').write_bytes(payload)
    (source / 'unlisted').write_bytes(b'not listed\n')
    (module / 'empty').touch()
    (module / 'names').write_bytes(b'payload\n')
    (module / 'no-newline').write_bytes(b'payload')
    (module / 'nul-names').write_bytes(b'payload\0')
    (module / 'directory').mkdir()
    config = write_daemon_conf([('dest', {'path': str(module), 'read only': 'no'})])
    url = start_test_daemon(config, 12997)

    if sys.platform.startswith('linux') and RSYNC == RSYNC_PEER:
        check_truncated_list(url, module, context.scratch / 'truncated')

    for listing in ('empty', 'names', 'no-newline', 'nul-names', 'directory'):
        if listing == 'directory' and not directory_read_gives_eisdir(module / listing):
            print('directory files-from input not exercised: this filesystem does not return read-time EISDIR')
            continue
        dest = module / f'out-{listing}'
        dest.mkdir()
        (dest / 'original').write_bytes(b'keep me\n')
        options = ['--from0'] if listing == 'nul-names' else []
        result = subprocess.run(rsync_argv('-r', *options, f'--files-from=:/{listing}',
                                           f'{source}/', f'{url}dest/{dest.name}/'),
                                capture_output=True, timeout=15)
        if listing == 'directory':
            # A raw filename stream can end with a socket or stream error on the client.
            log = (context.scratch / 'rsyncd.log').read_bytes()
            if result.returncode not in (10, 11, 12) or not read_error(log, errno.EISDIR):
                test_fail(f'expected a files-from read failure, got {result.returncode}: {result.stderr!r}\n{log!r}')
        elif result.returncode:
            test_fail(f'{listing} list failed with {result.returncode}: {result.stderr!r}')

        check_contents(dest, payload if listing in ('names', 'no-newline', 'nul-names') else None)


if __name__ == '__main__':
    run(test)
