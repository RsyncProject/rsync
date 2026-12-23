#!/usr/bin/env python3

import errno
import os
import re
import subprocess

from harness import TestContext, requires, run
from harness.daemon import start_test_daemon
from harness.daemon_config import write_daemon_conf
from harness.results import test_fail
from harness.rsync import rsync_argv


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


@requires(features={'daemon', 'files-from'}, transports={'pipe', 'tcp'},
          min_peer={'primary': '3.0.0', 'secondary': '3.5.3'},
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

    def transfer(listing, *options):
        dest = module / f'out-{listing}'
        dest.mkdir()
        (dest / 'original').write_bytes(b'keep me\n')
        result = subprocess.run(rsync_argv('-r', *options, f'--files-from=:/{listing}',
                                           f'{source}/', f'{url}dest/{dest.name}/'),
                                capture_output=True, timeout=15)
        return result, dest

    for listing in ('empty', 'names', 'no-newline', 'nul-names'):
        options = ('--from0',) if listing == 'nul-names' else ()
        result, dest = transfer(listing, *options)
        if result.returncode:
            test_fail(f'{listing} list failed with {result.returncode}: {result.stderr!r}')
        check_contents(dest, None if listing == 'empty' else payload)

    with (context.scratch / 'rsyncd.log').open('rb') as logfile:
        logfile.seek(0, os.SEEK_END)
        result, dest = transfer('directory', '-vvvv')
        log = logfile.read()
    # Older clients support -vvvv too. Use the negotiated protocol, not the binary's maximum.
    match = re.search(rb'^\(Client\) Protocol versions: remote=\d+, negotiated=(\d+)\r?$',
                      result.stdout + b'\n' + result.stderr, re.MULTILINE)
    if not match:
        test_fail(f'missing negotiated protocol: {result.stdout!r} {result.stderr!r}')
    # A raw filename stream has no channel for the daemon's exit status.
    protocol = int(match.group(1))
    allowed = (10, 11, 12) if protocol < 31 else (11,)
    if result.returncode not in allowed or not read_error(log, errno.EISDIR):
        test_fail(f'protocol {protocol}: expected {allowed} and EISDIR, got {result.returncode}: '
                  f'{result.stderr!r}\n{log!r}')
    if protocol >= 31 and not read_error(result.stderr, errno.EISDIR):
        test_fail(f'protocol {protocol}: missing files-from read error on client: {result.stderr!r}')
    check_contents(dest)


if __name__ == '__main__':
    run(test)
