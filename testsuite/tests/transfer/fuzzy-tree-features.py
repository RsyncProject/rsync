#!/usr/bin/env python3

import json
import os

from harness import TestContext, requires, run
from harness.environment import RSYNC
from harness.results import test_fail
from harness.rsync import forced_protocol, rsh_cmd, rsync_path_arg, run_rsync

BLOCK = 1024


def put(path, data, stamp, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(mode)
    ns = stamp * 1_000_000_000 + 123_456_789
    os.utime(path, ns=(ns, ns))
    return path


def attributes(path):
    st = path.stat()
    return stat_mode(st), int(st.st_mtime)


def stat_mode(st):
    import stat
    return stat.S_IMODE(st.st_mode)


@requires(transports={'pipe'}, protocols={29, 30, 31, 32, 33},
          mutates={'filesystem', 'process'}, tags={'transfer'})
def test(context: TestContext):
    capabilities = json.loads(run_rsync('-VV', capture_output=True).stdout)['capabilities']
    if not capabilities['fuzzy_tree']:
        return
    protocol = forced_protocol()
    if protocol is not None and protocol < 29:
        return

    block = BLOCK
    original = b''.join(bytes([i]) * block for i in range(64))
    updated = original[:-block] + b'\xff' * block
    unchanged = len(updated) - block
    stamp = 1_700_000_000
    entry = 'new/report'
    old_entry = 'old/report'

    def run(dest, source, *options):
        result = run_rsync('-a', '--no-whole-file', '--stats', '--no-human-readable',
                           f'--block-size={block}', '--fuzzy-tree', *options,
                           f'{source}/', f'{dest}/', capture_output=True)
        if result.returncode:
            test_fail(f'{dest.name}: rsync exited {result.returncode}: {result.stderr}')
        return result.stdout + result.stderr

    def expect_stats(log, size, matched):
        lines = log.splitlines()
        if (f'Matched data: {matched} bytes' not in lines
                or f'Literal data: {size - matched} bytes' not in lines):
            test_fail(f'expected matched {matched}, literal {size - matched}:\n{log}')

    # Plain --fuzzy-tree finds a delta basis and copies the resulting file.
    src = context.scratch / 'extended-src'
    source = put(src / entry, updated, stamp, 0o640)
    dest = context.scratch / 'extended-copy'
    put(dest / old_entry, original, stamp - 60, 0o600)
    log = run(dest, src)
    expect_stats(log, len(updated), unchanged)
    output = dest / entry
    if output.read_bytes() != updated or attributes(output) != attributes(source):
        test_fail('plain --fuzzy-tree produced wrong output')

    # --fuzzy-tree participates in an ordinary remote hard-link reuse.
    for direction in ('push', 'pull'):
        remote_src = context.scratch / f'remote-src-{direction}'
        remote_dest = context.scratch / f'remote-dest-{direction}'
        put(remote_src / entry, updated, stamp, 0o640)
        basis = put(remote_dest / old_entry, updated, stamp, 0o640)
        old_inode = basis.stat().st_ino
        args = ['-a', '--no-whole-file', '--fuzzy-tree', '--delete',
                '--info=copy1', '--stats', '--no-human-readable',
                f'--rsh={rsh_cmd()}', f'--rsync-path={rsync_path_arg()}']
        if direction == 'push':
            args += [f'{remote_src}/', f'lh:{remote_dest}/']
        else:
            args += [f'lh:{remote_src}/', f'{remote_dest}/']
        result = run_rsync(*args, capture_output=True)
        if result.returncode:
            test_fail(f'remote {direction} link failed: {result.stderr}')
        log = result.stdout + result.stderr
        if 'found tree basis:' not in log or '(link)' not in log:
            test_fail(f'remote {direction} did not hard-link the tree basis: {log}')
        if (remote_dest / entry).stat().st_ino != old_inode:
            test_fail(f'remote {direction} did not preserve the donor inode')
        if (remote_dest / entry).read_bytes() != updated:
            test_fail(f'remote {direction} produced wrong output')

    # Receiver filters (plain, merge file, per-directory file) must be
    # honored by the tree scan.
    filtered_src = context.scratch / 'filtered-src'
    put(filtered_src / 'new/report', updated, stamp, 0o640)
    rules = context.scratch / 'merge.rules'
    rules.write_text('- /old/\n')
    for label, candidate, options, matched in (
        ('exclude-hit', 'old/report', ('--exclude=/old/',), 0),
        ('exclude-miss', 'old/report', ('--exclude=/unused/',), unchanged),
        ('merge-hit', 'old/report', (f'--filter=merge {rules}',), 0),
        ('perdir-hit', 'old/report', ('-F',), 0),
    ):
        dest = context.scratch / label
        put(dest / candidate, original, stamp - 60, 0o600)
        if label == 'perdir-hit':
            (dest / '.rsync-filter').write_text('- /old/\n')
        log = run(dest, filtered_src, *options)
        expect_stats(log, len(updated), matched)
        if (dest / entry).read_bytes() != updated:
            test_fail(f'{label}: wrong output')

    # Legacy zlib compression and --inplace remain usable.
    for label, options in (('zlib', ('-z',)),
                           ('zlib-choice', ('--compress-choice=zlib',))):
        dest = context.scratch / label
        put(dest / old_entry, original, stamp - 60, 0o600)
        log = run(dest, src, *options)
        expect_stats(log, len(updated), unchanged)
        if (dest / entry).read_bytes() != updated:
            test_fail(f'{label}: wrong output')
    dest = context.scratch / 'inplace-tree-basis'
    put(dest / old_entry, original, stamp - 60, 0o600)
    log = run(dest, src, '--inplace')
    expect_stats(log, len(updated), unchanged)
    if (dest / entry).read_bytes() != updated:
        test_fail('--fuzzy-tree --inplace produced wrong output')

    # Confined receiver still finds the tree basis under its root.
    root = context.scratch / 'confined-extended'
    confined_src = root / 'source'
    confined_dest = root / 'dest'
    put(confined_src / entry, updated, stamp, 0o640)
    put(confined_dest / old_entry, original, stamp - 60, 0o600)
    log = run(confined_dest, confined_src, f'--confine-root={root}')
    expect_stats(log, len(updated), unchanged)
    if (confined_dest / entry).read_bytes() != updated:
        test_fail('confined transfer produced wrong output')


if __name__ == '__main__':
    run(test)
