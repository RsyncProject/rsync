#!/usr/bin/env python3

import json
import os

from harness import TestContext, requires, run
from harness.daemon import start_test_daemon
from harness.daemon_config import write_daemon_conf
from harness.results import test_fail
from harness.rsync import forced_protocol, run_rsync

BLOCK = 1024
ORIGINAL = b''.join(bytes([i]) * BLOCK for i in range(64))
UPDATED = ORIGINAL[:-BLOCK] + b'\xff' * BLOCK
STAMP = 1_700_000_000
ENTRY = 'new/report'
OLD_ENTRY = 'archive/old/report'


def put(path, data, stamp):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (stamp, stamp))


@requires(features={'daemon'}, transports={'pipe', 'tcp'},
          protocols={29, 30, 31, 32, 33},
          mutates={'filesystem', 'process', 'socket'},
          tags={'daemon', 'transfer'})
def test(context: TestContext):
    capabilities = json.loads(run_rsync('-VV', capture_output=True).stdout)['capabilities']
    if not capabilities['fuzzy_tree']:
        return
    protocol = forced_protocol()
    if protocol is not None and protocol < 29:
        return

    base = context.scratch / 'fuzzy-daemon'
    source = base / 'source'
    dest = base / 'dest'
    pull = base / 'pull'
    excluded = base / 'excluded'
    put(source / ENTRY, UPDATED, STAMP)
    put(dest / OLD_ENTRY, ORIGINAL, STAMP - 60)
    put(pull / OLD_ENTRY, ORIGINAL, STAMP - 60)
    put(excluded / OLD_ENTRY, ORIGINAL, STAMP - 60)

    conf = write_daemon_conf([
        ('dst', {'path': str(dest), 'read only': 'no'}),
        ('src', {'path': str(source), 'read only': 'yes'}),
        ('excl', {'path': str(excluded), 'read only': 'no',
                  'exclude': '/archive/'}),
    ])
    url = start_test_daemon(conf, 13020)

    def transfer(src, dst, *options, matched):
        result = run_rsync('-a', '--no-whole-file', '--fuzzy-tree',
                           '--stats', '--no-human-readable',
                           f'--block-size={BLOCK}', *options,
                           src, dst, capture_output=True)
        if result.returncode:
            test_fail(f'{src} -> {dst} failed: {result.stderr}')
        text = result.stdout + result.stderr
        expected = f'Matched data: {matched} bytes'
        if expected not in text:
            test_fail(f'{src} -> {dst}: expected {expected}:\n{text}')
        return text

    unchanged = len(UPDATED) - BLOCK
    transfer(f'{source}/', f'{url}dst/', matched=unchanged)
    if (dest / ENTRY).read_bytes() != UPDATED:
        test_fail('daemon push produced incorrect data')
    if (dest / OLD_ENTRY).read_bytes() != ORIGINAL:
        test_fail('daemon push changed the basis')

    transfer(f'{url}src/', f'{pull}/', matched=unchanged)
    if (pull / ENTRY).read_bytes() != UPDATED:
        test_fail('daemon pull produced incorrect data')
    if (pull / OLD_ENTRY).read_bytes() != ORIGINAL:
        test_fail('daemon pull changed the basis')

    # A daemon module filter excludes the candidate from the tree scan.
    transfer(f'{source}/', f'{url}excl/', matched=0)
    if (excluded / ENTRY).read_bytes() != UPDATED:
        test_fail('filtered daemon push produced incorrect data')


if __name__ == '__main__':
    run(test)
