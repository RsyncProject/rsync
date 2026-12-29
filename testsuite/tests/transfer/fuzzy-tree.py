#!/usr/bin/env python3

import errno
import json
import os
import shlex
import stat
import subprocess
import time
from functools import partial

from harness import TestContext, requires, run
from harness.environment import RSYNC, TOOLDIR
from harness.results import test_fail
from harness.rsync import forced_protocol, rsh_cmd, rsync_argv, rsync_path_arg, run_rsync

BLOCK = 1024


def put(path, data, stamp, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(mode)
    os.utime(path, (stamp, stamp))
    return path


def attributes(path):
    st = path.stat()
    return stat.S_IMODE(st.st_mode), st.st_mtime


def can_clone(path):
    try:
        import fcntl
    except ImportError:
        return False
    probe = path / '.fuzzy-clone-probe'
    probe.mkdir(parents=True, exist_ok=True)
    src = probe / 'src'
    dst = probe / 'dst'
    src.write_bytes(b'x' * 4096)
    try:
        with open(src, 'rb') as a, open(dst, 'wb') as b:
            try:
                fcntl.ioctl(b.fileno(), 0x40049409, a.fileno())
                return True
            except OSError:
                return False
    finally:
        for item in (src, dst):
            try:
                item.unlink()
            except OSError:
                pass
        try:
            probe.rmdir()
        except OSError:
            pass


def check_stats(dest, log, size, matched):
    lines = log.splitlines()
    if (f'Matched data: {matched} bytes' not in lines
            or f'Literal data: {size - matched} bytes' not in lines):
        test_fail(f'{dest.name}: expected {matched} matched bytes:\n{log}')


def endpoints(src, dest, direction, peer=RSYNC):
    if direction == 'local':
        return [f'{src}/', f'{dest}/']
    remote = [f'--rsh={rsh_cmd()}', f'--rsync-path={rsync_path_arg(peer)}']
    if direction == 'push':
        return remote + [f'{src}/', f'lh:{dest}/']
    return remote + [f'lh:{src}/', f'{dest}/']


def transfer_data(src, dest, *options, scan=None, direction='local', peer=RSYNC, before_exec=None):
    args = rsync_argv('-a', '--no-whole-file', '--stats', '--no-human-readable', '--debug=FUZZY2',
                      f'--block-size={BLOCK}', *options, *endpoints(src, dest, direction, peer))
    result = subprocess.run(args, capture_output=True, text=True, preexec_fn=before_exec)
    if result.returncode:
        test_fail(f'{dest.name}: rsync exited {result.returncode}: {result.stderr}')
    log = result.stdout + result.stderr
    if 'failed verification' in log:
        test_fail(f'{dest.name}: a stable basis triggered a retry: {log}')
    if scan is not None and log.count('fuzzy tree scan:') != int(scan):
        test_fail(f'{dest.name}: expected {int(scan)} tree scans: {log}')
    return log


def check_batches(scratch, original, updated, stamp):
    src = scratch / 'batch-source'
    for path in ('new/report', 'existing'):
        put(src / path, updated, stamp, 0o640)
    for label, direction, options in (
        ('push', 'push', ('--fuzzy-tree',)),
        ('remote-option', 'push', ('-M--fuzzy-tree',)),
        ('secluded', 'push', ('-s', '-M--fuzzy-tree')),
        ('local-reparse', 'local', ('--fuzzy-tree', '-M--fsync')),
    ):
        root = scratch / f'batch-{label}'
        capture, replay, batch = root / 'capture', root / 'replay', root / 'record'
        for dest in (capture, replay):
            for path in ('old/report', 'existing'):
                put(dest / path, original, stamp - 60, 0o600)
        log = transfer_data(src, capture, *options, f'--write-batch={batch}', direction=direction)
        # Only the existing destination can provide blocks during replay.
        check_stats(capture, log, 2 * len(updated), len(updated) - BLOCK)
        run_rsync('-a', f'--read-batch={batch}', str(replay))
        for dest in (capture, replay):
            for path, expected in (('new/report', updated), ('existing', updated), ('old/report', original)):
                if (dest / path).read_bytes() != expected:
                    test_fail(f'{label}: wrong contents for {dest.name}/{path}')


def check_slow_window(scratch, stamp):
    # The first literal token spans several reads before any donor can be taken.
    src, dest = scratch / 'slow-source', scratch / 'slow-dest'
    put(src / 'new/00-literal', b'L' * (48 * BLOCK), stamp, 0o640)
    for i in range(12):
        name = f'item-{i:02}'
        data = bytes([i]) * BLOCK
        put(src / 'new' / name, data, stamp, 0o640)
        put(dest / 'old' / name, data, stamp - 60, 0o600)
    log = transfer_data(src, dest, '--fuzzy-tree', '--protocol=29', '--bwlimit=8', scan=True)
    check_stats(dest, log, 60 * BLOCK, 12 * BLOCK)
    for item in (src / 'new').iterdir():
        if (dest / 'new' / item.name).read_bytes() != item.read_bytes():
            test_fail(f'{item.name}: wrong output behind a slow transfer')


def check_legacy_skips(scratch, stamp):
    # Protocol 29 does not send MSG_NO_SEND for files it cannot open.
    src = scratch / 'skipped-source'
    files = []
    for i in range(12):
        name = f'file-{i:02}'
        old = bytes([i]) * (8 * BLOCK)
        data = old[:-BLOCK] + bytes([255 - i]) * BLOCK
        put(src / 'new' / name, data, stamp, 0o000 if i < 8 else 0o640)
        files.append((name, old, data))
    if os.access(src / 'new/file-00', os.R_OK):
        return
    for label, timeout, options in (('control', 1, ()), ('one', 1, ('--fuzzy-tree',)),
                                    ('two', 2, ('--fuzzy-tree',)), ('long', 600, ('--fuzzy-tree',))):
        dest = scratch / f'skipped-{label}'
        for name, old, _ in files:
            put(dest / 'old' / name, old, stamp - 60, 0o600)
        start = time.monotonic()
        proc = run_rsync('-a', '--no-whole-file', '--protocol=29', f'--timeout={timeout}',
                         *options, f'{src}/', f'{dest}/', capture_output=True, check=False)
        elapsed = time.monotonic() - start
        if proc.returncode != 23:
            test_fail(f'{label}: expected partial transfer (23), got {proc.returncode}: {proc.stderr}')
        for i, (name, _, data) in enumerate(files):
            out = dest / 'new' / name
            if i < 8:
                if out.exists():
                    test_fail(f'{label}: unreadable source {name} was installed')
            elif not out.is_file() or out.read_bytes() != data:
                test_fail(f'{label}: readable file {name} was not copied correctly')
        if timeout == 600 and elapsed >= 60:
            test_fail('protocol 29 waited for missing tickets despite an idle receiver')


@requires(transports={'pipe'}, protocols={29, 30, 31, 32, 33},
          mutates={'filesystem', 'process'}, tags={'transfer', 'regression'})
def test(context: TestContext):
    capabilities = json.loads(run_rsync('-VV', capture_output=True).stdout)['capabilities']
    block = BLOCK
    original = b''.join(bytes([i]) * block for i in range(64))
    updated = original[:-block] + b'\xff' * block
    different = b'x' * len(updated)
    unchanged = len(updated) - block
    stamp = 1_700_000_000
    entry = 'new/report'
    old_entry = 'archive/old/report'
    source = put(context.source / entry, updated, stamp, 0o640)

    def expect_refusal(label, diagnostic, *options, direction='local',
                       root=context.scratch, src=context.source, peer=RSYNC):
        dest = root / label
        basis = put(dest / old_entry, original, stamp - 60, 0o600)
        attrs = attributes(basis)
        result = run_rsync('-a', '--no-whole-file', '--fuzzy-tree', *options,
                           *endpoints(src, dest, direction, peer), capture_output=True, check=False)
        if not result.returncode or diagnostic not in result.stderr or '--fuzzy-tree' not in result.stderr:
            test_fail(f'{label}: expected --fuzzy-tree refusal: {result.stderr}')
        if (dest / 'new').exists() or basis.read_bytes() != original or attributes(basis) != attrs:
            test_fail(f'{label}: the refused transfer changed the destination')
        return result

    if not capabilities['fuzzy_tree']:
        expect_refusal('unsupported-build', '--fuzzy-tree is not supported')
        return
    protocol = forced_protocol()
    if protocol is None:
        expect_refusal('old-protocol', '--fuzzy-tree requires protocol 29', '--protocol=28')
    elif protocol < 29:
        expect_refusal('old-protocol', '--fuzzy-tree requires protocol 29')
        return

    index_helper = TOOLDIR / 't_fuzzy_index'
    if not index_helper.is_file():
        test_fail('Missing fuzzy-tree test helper. Build it with: make t_fuzzy_index')
    index_root = context.scratch / 'index-allocation'
    put(index_root / 'old/report.bin', b'x' * 4096, stamp, 0o600)
    (index_root / 'new').mkdir()
    subprocess.run([str(index_helper), str(index_root)], check=True, timeout=10)

    def check_output(dest, log, matched):
        check_stats(dest, log, len(updated), matched)
        output = dest / entry
        if (not output.is_file() or output.read_bytes() != updated
                or attributes(output) != attributes(source)):
            test_fail(f'{dest.name}: output contents, permissions or mtime differ from the source')
        return output

    def transfer(dest, matched, *options, scan=None, direction='local', peer=RSYNC):
        log = transfer_data(context.source, dest, *options, scan=scan, direction=direction, peer=peer)
        return check_output(dest, log, matched)

    def check_basis(basis, data, attrs, output):
        if basis.samefile(output) or basis.read_bytes() != data or attributes(basis) != attrs:
            test_fail(f'{basis}: the output is not independent of the original basis')

    root = context.scratch / 'confined'
    confined_src = root / 'source'
    put(confined_src / entry, updated, stamp, 0o640)
    for label, options in (('plain', ()), ('reparse', ('-M--fsync',))):
        dest = root / label
        basis = put(dest / old_entry, original, stamp - 60, 0o600)
        attrs = attributes(basis)
        log = transfer_data(confined_src, dest, '--fuzzy-tree', f'--confine-root={root}',
                            *options, scan=True)
        check_stats(dest, log, len(updated), unchanged)
        output = dest / entry
        if (not output.is_file() or output.read_bytes() != updated
                or attributes(output) != attributes(confined_src / entry)):
            test_fail(f'{label}: confined transfer output differs')
        check_basis(basis, original, attrs, output)

    for direction in ('local', 'push'):
        for label, selection, options in (
            ('negative-first', '--partial-dir=.part', ('-M--no-fuzzy-tree', '-M--fsync')),
            ('negative-last', '--partial-dir=.part', ('-M--fsync', '-M--no-fuzzy-tree')),
            ('filtered', '--exclude=/unused/', ('-M--no-fuzzy-tree', '-M--fsync')),
        ):
            dest = context.scratch / f'{label}-{direction}'
            basis = put(dest / old_entry, original, stamp - 60, 0o600)
            attrs = attributes(basis)
            output = transfer(dest, 0, '--fuzzy-tree', *options, selection, direction=direction)
            check_basis(basis, original, attrs, output)
        expect_refusal(f'reenabled-{direction}', '--fuzzy-tree cannot be combined with',
                       '-M--no-fuzzy-tree', '-M--fsync', '-M--fuzzy-tree', '--partial-dir=.part',
                       direction=direction)

    def descriptor_case(label, expect_donor, before_exec=None):
        dest = context.scratch / label
        basis = put(dest / old_entry, original, stamp - 60, 0o600)
        attrs = attributes(basis)
        log = transfer_data(context.source, dest, '--fuzzy-tree', before_exec=before_exec)
        exhausted = any('cannot set up --fuzzy-tree; using ordinary transfer:' in line
                        and line.endswith(f' ({errno.EMFILE})') for line in log.splitlines())
        donor = not exhausted
        if ((expect_donor is not None and donor != expect_donor)
                or log.count('fuzzy tree scan:') != int(donor)):
            test_fail(f'{label}: unexpected donor or descriptor fallback: {log}')
        output = check_output(dest, log, unchanged if donor else 0)
        check_basis(basis, original, attrs, output)
        return donor

    try:
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        set_nofile = partial(resource.setrlimit, resource.RLIMIT_NOFILE)
    except (ImportError, AttributeError):
        print('Cannot set RLIMIT_NOFILE here; testing the ambient descriptor limit')
        try:
            n = os.sysconf('SC_OPEN_MAX')
            soft_limit = n if n >= 0 else None
        except (AttributeError, OSError, ValueError):
            soft_limit = None
    else:
        soft_limit = None if soft == resource.RLIM_INFINITY else soft
        ceiling = None if hard == resource.RLIM_INFINITY else hard
        low = 32 if ceiling is None else min(32, ceiling)
        # rsync raises its soft limit at startup. Cap both limits in the launched child alone.
        descriptor_case('restricted-descriptors', False, partial(set_nofile, (low, low)))
        if ceiling is None or ceiling >= 48:
            descriptor_case('intermediate-descriptors', None, partial(set_nofile, (48, 48)))
    # Ordinary descriptors, 32 reserved slots and eight outstanding donors fit at 64.
    # Raising a smaller inherited soft limit is best effort.
    expect_donor = True if soft_limit is None or soft_limit >= 64 else None
    if not descriptor_case('moved-and-edited', expect_donor):
        print(f'Inherited descriptor limit {soft_limit}: verified literal fallback at the available limit')
        return

    if can_clone(context.scratch):
        dest = context.scratch / 'cloned-basis'
        basis = put(dest / old_entry, original, stamp - 60, 0o600)
        attrs = attributes(basis)
        log = transfer_data(context.source, dest, '--fuzzy-tree', scan=True)
        check_stats(dest, log, len(updated), unchanged)
        output = check_output(dest, log, unchanged)
        if 'cloned fuzzy-tree basis' not in log:
            test_fail('reflink-capable destination did not clone the tree basis')
        check_basis(basis, original, attrs, output)

    dest = context.scratch / 'inplace-basis'
    basis = put(dest / old_entry, original, stamp - 60, 0o600)
    attrs = attributes(basis)
    output = transfer(dest, unchanged, '--fuzzy-tree', '--inplace', scan=True)
    check_basis(basis, original, attrs, output)

    for label, data, mtime, mode, matched in (
        ('moved', updated, stamp, 0o640, len(updated)),
        ('unrelated-same-metadata', different, stamp, 0o640, 0),
    ):
        dest = context.scratch / label
        basis = put(dest / old_entry, data, mtime, mode)
        attrs = attributes(basis)
        output = transfer(dest, matched, '--fuzzy-tree', scan=True)
        check_basis(basis, data, attrs, output)

    renamed_source = context.scratch / 'renamed-source'
    renamed_dest = context.scratch / 'renamed-dest'
    renamed = put(renamed_source / 'new/renamed.bin', updated, stamp, 0o640)
    renamed_basis = put(renamed_dest / 'old/former.bin', original, stamp - 60, 0o600)
    put(renamed_dest / 'empty/renamed.bin', b'', stamp, 0o600)
    renamed_attrs = attributes(renamed_basis)
    renamed_log = transfer_data(renamed_source, renamed_dest, '--fuzzy-tree', scan=True)
    check_stats(renamed_dest, renamed_log, len(updated), unchanged)
    renamed_output = renamed_dest / 'new/renamed.bin'
    if renamed_output.read_bytes() != updated or attributes(renamed_output) != attributes(renamed):
        test_fail('renamed file was not reconstructed with its source attributes')
    check_basis(renamed_basis, original, renamed_attrs, renamed_output)

    for length, matched in ((6, 0), (7, 7)):
        src, dest = context.scratch / f'small-src-{length}', context.scratch / f'small-dest-{length}'
        data = b'x' * length
        put(src / entry, data, stamp, 0o640)
        put(dest / old_entry, data, stamp - 60, 0o600)
        check_stats(dest, transfer_data(src, dest, '--fuzzy-tree', scan=bool(matched)), length, matched)
        if (dest / entry).read_bytes() != data:
            test_fail(f'{length}-byte transfer produced incorrect data')

    # An exact-name group must be evaluated in full or not at all.
    dest = context.scratch / 'exact-limit'
    put(dest / old_entry, original, stamp - 60, 0o600)
    for i in range(511):
        put(dest / str(i) / 'report', b'x', stamp - 60, 0o600)
    transfer(dest, unchanged, '--fuzzy-tree', scan=True).unlink()
    put(dest / '511/report', b'x', stamp - 60, 0o600)
    transfer(dest, 0, '--fuzzy-tree', scan=True)

    default_dest = context.scratch / 'local-default-delta'
    put(default_dest / old_entry, original, stamp - 60, 0o600)
    default_result = run_rsync('-a', '--fuzzy-tree', '--stats', '--no-human-readable',
                               f'--block-size={block}', f'{context.source}/', f'{default_dest}/',
                               capture_output=True)
    check_stats(default_dest, default_result.stdout, len(updated), unchanged)
    if (default_dest / entry).read_bytes() != updated:
        test_fail('--fuzzy-tree did not enable delta transfer for a local copy')

    for label, option, matched in (('excluded', '--exclude=/archive/', 0),
                                   ('unrelated-filter', '--exclude=/unused/', unchanged)):
        dest = context.scratch / label
        basis = put(dest / old_entry, original, stamp - 60, 0o600)
        attrs = attributes(basis)
        output = transfer(dest, matched, '--fuzzy-tree', option, scan=True)
        check_basis(basis, original, attrs, output)
    rules = context.scratch / 'merge.rules'
    rules.write_text('- /archive/\n')
    for label, options in (('merge-filter', (f'--filter=merge {rules}',)),
                           ('perdir-filter', ('-F',))):
        dest = context.scratch / label
        basis = put(dest / old_entry, original, stamp - 60, 0o600)
        attrs = attributes(basis)
        if label == 'perdir-filter':
            (dest / '.rsync-filter').write_text('- /archive/\n')
        output = transfer(dest, 0, '--fuzzy-tree', *options, scan=True)
        check_basis(basis, original, attrs, output)
    expect_refusal('skip-dir-marker', '--fuzzy-tree cannot be combined with --files-from or directory markers',
                   '--skip-dir-with=.skip')
    selection = context.scratch / 'selection.txt'
    selection.write_text('new/report\n')
    expect_refusal('files-from', '--fuzzy-tree cannot be combined with --files-from or directory markers',
                   f'--files-from={selection}')
    dest = context.scratch / 'backup-filter'
    put(dest / old_entry, original, stamp - 60, 0o600)
    output = transfer(dest, 0, '--fuzzy-tree', '--backup', '--delete')
    if output.read_bytes() != updated:
        test_fail('backup-filter: incorrect output')

    for direction in ('local', 'push', 'pull'):
        for label, option in (('relative-partial', '--partial-dir=.part'), ('delayed', '--delay-updates')):
            expect_refusal(f'{label}-{direction}', '--fuzzy-tree', option, direction=direction)

    for label, direction, options, matched in (
        ('push', 'push', ('--fuzzy-tree',), unchanged),
        ('pull', 'pull', ('--fuzzy-tree',), unchanged),
        ('negated-push', 'push', ('--fuzzy-tree', '-M--no-fuzzy-tree'), 0),
        ('remote-push', 'push', ('-M--no-fuzzy-tree', '-M--fuzzy-tree'), unchanged),
    ):
        dest = context.scratch / label
        basis = put(dest / old_entry, original, stamp - 60, 0o600)
        log = transfer_data(context.source, dest, *options, direction=direction)
        check_stats(dest, log, len(updated), matched)
        if (dest / entry).read_bytes() != updated or basis.read_bytes() != original:
            test_fail(f'{direction}: incorrect output or changed donor')

    default_on = f'{rsync_path_arg(RSYNC)} --fuzzy-tree'
    if protocol != 29:
        wrapper = context.scratch / 'future-receiver'
        wrapper.write_text('#!/bin/sh\n[ "$1" = --server ] || exit 1\n'
                           'echo future-receiver-started >&2\n'
                           'group=$2; shift 2\n'
                           f'exec {default_on} --server "${{group}}Z" "$@"\n')
        peer = f'sh {shlex.quote(str(wrapper))}'
        dest = context.scratch / 'future-capability'
        basis = put(dest / old_entry, original, stamp - 60, 0o600)
        attrs = attributes(basis)
        output = transfer(dest, unchanged, '--fuzzy-tree', direction='push', peer=peer)
        check_basis(basis, original, attrs, output)
        dest = context.scratch / 'future-disabled'
        put(dest / old_entry, original, stamp - 60, 0o600)
        transfer(dest, 0, '--no-fuzzy-tree', '-M--fsync', direction='push', peer=peer)
        dest = context.scratch / 'future-filter'
        basis = put(dest / old_entry, original, stamp - 60, 0o600)
        attrs = attributes(basis)
        log = transfer_data(context.source, dest, '--fuzzy-tree', '--exclude=/unused/',
                            '-M--fsync', direction='push', peer=peer)
        check_stats(dest, log, len(updated), unchanged)
        if 'future-receiver-started' not in log:
            test_fail('future-filter did not run the future receiver')
        check_basis(basis, original, attrs, dest / entry)
    # Protocol 29 has no -e capability string. A top-level request marks a live push there.
    live = ('--fuzzy-tree',) if protocol == 29 else ('-M--fsync',)
    defaults = [('on', live, unchanged), ('off', ('-M--no-fuzzy-tree',), 0),
                ('mixed-off', ('-M--no-fuzzy-tree', '-M--fsync'), 0),
                ('client-off', ('--no-fuzzy-tree', '-M--fsync'), 0),
                ('secluded-off', ('-s', '--no-fuzzy-tree', '-M--fsync'), 0)]
    if protocol != 29:
        defaults.append(('reenabled', ('--no-fuzzy-tree', '-M--fsync', '-M--fuzzy-tree'), unchanged))
    for label, options, matched in defaults:
        dest = context.scratch / f'receiver-default-{label}'
        basis = put(dest / old_entry, original, stamp - 60, 0o600)
        attrs = attributes(basis)
        output = transfer(dest, matched, *options, direction='push', peer=default_on)
        check_basis(basis, original, attrs, output)

    old = context.repository / 'old_versions/rsync_3.5.0'
    if protocol is None and old.is_file():
        dest = context.scratch / 'archived-pull'
        put(dest / old_entry, original, stamp - 60, 0o600)
        log = transfer_data(context.source, dest, '--fuzzy-tree', '--protocol=29',
                            direction='pull', peer=str(old))
        check_stats(dest, log, len(updated), unchanged)
        if (dest / entry).read_bytes() != updated:
            test_fail('incorrect output with an older sender')

        # Only the generated server option bundle can identify a live client.
        for label, startup, options in (('wrapper', f"{default_on} -e 'ssh -T'", ()),
                                        ('operand', default_on, ('-M--rsh=.Tool',))):
            root = context.scratch / f'archived-batch-{label}'
            capture, replay, batch = root / 'capture', root / 'replay', root / 'record'
            donor_attrs = {}
            for dest in (capture, replay):
                donor_attrs[dest] = attributes(put(dest / old_entry, original, stamp - 60, 0o600))
            recording = [str(old), '-a', '--protocol=29', '--no-whole-file', '--stats',
                         '--no-human-readable', f'--block-size={BLOCK}', f'--write-batch={batch}',
                         *options, *endpoints(context.source, capture, 'push', startup)]
            recorded = subprocess.run(recording, capture_output=True, text=True)
            if recorded.returncode:
                test_fail(f'{label}: archived batch recording failed: {recorded.stderr}')
            played = subprocess.run([str(old), '-a', f'--read-batch={batch}', str(replay)],
                                    capture_output=True, text=True)
            if played.returncode:
                test_fail(f'{label}: archived batch replay failed: {played.stderr}\n{recorded.stdout}')
            check_stats(capture, recorded.stdout, len(updated), 0)
            for dest in (capture, replay):
                output = dest / entry
                if not output.is_file() or output.read_bytes() != updated or attributes(output) != attributes(source):
                    test_fail(f'{label}: archived batch: {dest.name} did not reproduce the source')
                check_basis(dest / old_entry, original, donor_attrs[dest], output)

    if capabilities['batchfiles']:
        check_batches(context.scratch, original, updated, stamp)

    local_remote_option = run_rsync('-a', '-M--fuzzy-tree', f'{context.source}/',
                                    f'{context.scratch}/remote-option/', capture_output=True,
                                    check=False)
    if (not local_remote_option.returncode
            or '--fuzzy-tree supplied through -M needs --no-whole-file' not in local_remote_option.stderr):
        test_fail('local -M--fuzzy-tree silently used whole-file mode')

    # Disabling the tree must restore the ordinary local whole-file default before validating --append.
    for label, options in (('ordinary', ('-M--append',)),
                           ('negated', ('--fuzzy-tree', '-M--append', '-M--no-fuzzy-tree'))):
        dest = context.scratch / f'append-{label}'
        prefix = put(dest / entry, updated[:block], stamp - 60, 0o600)
        proc = run_rsync('-a', '--timeout=3', *options, f'{context.source}/', f'{dest}/',
                         capture_output=True, check=False)
        if (not proc.returncode or '--append cannot be used with --whole-file' not in proc.stderr
                or prefix.read_bytes() != updated[:block]):
            test_fail(f'{label}: receiver-only append was not refused before writing')

    for label, names, options, scan in (
        ('off', (old_entry,), (), False),
        ('fuzzy-only', (old_entry,), ('--fuzzy',), False),
        ('explicit-whole-file', (old_entry,), ('--fuzzy-tree', '--whole-file'), False),
        ('whole-file-remote-option', (old_entry,), ('--fuzzy-tree', '--whole-file', '-M--fsync'), False),
        ('ambiguous', (old_entry, 'other/report'), ('--fuzzy-tree',), True),
        ('same-parent-rename', ('new/report.previous',), ('--fuzzy-tree',), True),
        ('wrong-name', ('old/unrelated.previous',), ('--fuzzy-tree',), True),
    ):
        dest = context.scratch / label
        for name in names:
            put(dest / name, original, stamp - 60, 0o600)
        transfer(dest, 0, *options, scan=scan)

    for label, options in (('legacy-zlib', ('--fuzzy-tree', '-z', '--compress-choice=zlib')),
                           ('legacy-zlib-short', ('--fuzzy-tree', '-z'))):
        dest = context.scratch / label
        basis = put(dest / old_entry, original, stamp - 60, 0o600)
        attrs = attributes(basis)
        output = transfer(dest, unchanged, *options, scan=True)
        check_basis(basis, original, attrs, output)

    old_umask = os.umask(0o027)
    try:
        modes = []
        for label, options, matched in (('ordinary', (), 0), ('tree', ('--fuzzy-tree',), unchanged)):
            dest = context.scratch / f'no-perms-{label}'
            basis = put(dest / old_entry, original, stamp - 60, 0o600)
            log = transfer_data(context.source, dest, '--no-perms', *options)
            check_stats(dest, log, len(updated), matched)
            modes.append(attributes(dest / entry)[0])
            if (dest / entry).read_bytes() != updated or attributes(basis)[0] != 0o600:
                test_fail(f'{label}: wrong data or donor permissions')
        if modes[0] != modes[1] or modes[1] == 0o600:
            test_fail(f'tree donor must not set new-file permissions: {modes}')
    finally:
        os.umask(old_umask)

    # The eight-component score cap does not make different parents equal.
    deep = 'a/b/c/d/e/f/g/h'
    src, dest = context.scratch / 'deep-source', context.scratch / 'deep-dest'
    put(src / deep / 'left/report', updated, stamp, 0o640)
    put(dest / deep / 'left/report.previous', different, stamp - 60, 0o600)
    put(dest / deep / 'right/report.previous', original, stamp - 60, 0o600)
    check_stats(dest, transfer_data(src, dest, '--fuzzy-tree', scan=True), len(updated), unchanged)
    if (dest / deep / 'left/report').read_bytes() != updated:
        test_fail('deep-parent transfer produced incorrect data')

    if capabilities['symlinks']:
        outside = put(context.scratch / 'outside/report', original, stamp - 60, 0o600)
        attrs = attributes(outside)
        for label, name, target in (('directory-link', 'old', outside.parent),
                                    ('file-link', 'old/report', outside)):
            dest = context.scratch / label
            link = dest / name
            link.parent.mkdir(parents=True)
            link.symlink_to(target, target_is_directory=target.is_dir())
            output = transfer(dest, 0, '--fuzzy-tree')
            check_basis(outside, original, attrs, output)

    # One matching block identifies the normal basis; the tree basis would match 63.
    absolute_partial = context.scratch / 'absolute-partials'
    for label, name, mtime, options in (
        ('existing', entry, stamp - 60, ()),
        ('same-directory', 'new/report.previous', stamp, ('--fuzzy',)),
        ('partial', absolute_partial / 'report', stamp, (f'--partial-dir={absolute_partial}',)),
    ):
        dest = context.scratch / label
        put(dest / old_entry, original, stamp - 60, 0o600)
        put(dest / name, updated[:block] + different[block:], mtime, 0o600)
        transfer(dest, block, '--fuzzy-tree', *options)

    for option, matched in (('--delete-before', 0), ('--delete-after', unchanged)):
        dest = context.scratch / option[2:]
        basis = put(dest / old_entry, original, stamp - 60, 0o600)
        transfer(dest, matched, '--fuzzy-tree', option)
        if basis.exists():
            test_fail(f'{option} retained an obsolete basis')

    # More candidates than outstanding descriptors must still make progress.
    src = context.scratch / 'multi-source'
    dest = context.scratch / 'multi-destination'
    count = 24
    for i in range(count):
        old = bytes([i]) * len(original)
        prior = f'item-{i}' if i < count // 2 else f'item-{i}.previous'
        put(dest / 'old' / prior, old, stamp - 60, 0o600)
        put(src / 'new' / f'item-{i}', old[:-block] + b'\xfe' * block, stamp + i, 0o640 if i % 2 else 0o644)
    put(src / 'new/no-basis', different, stamp, 0o600)
    log = transfer_data(src, dest, '--fuzzy-tree', scan=True)
    selected = sum(line.startswith('using fuzzy-tree basis for new/item-') for line in log.splitlines())
    if selected < count * 3 // 4:
        test_fail(f'multi-file transfer selected {selected} bases:\n{log}')
    check_stats(dest, log, len(updated) * (count + 1), unchanged * selected)
    for item in (src / 'new').iterdir():
        output = dest / 'new' / item.name
        if (not output.is_file() or output.read_bytes() != item.read_bytes()
                or attributes(output) != attributes(item)):
            test_fail(f'{item.name}: multi-file transfer produced incorrect data or metadata')

    if protocol is None:
        check_slow_window(context.scratch, stamp)
    if protocol in (None, 29) and os.geteuid() != 0:
        for timeout in (1, 2):
            dest = context.scratch / f'healthy-short-{timeout}'
            put(dest / old_entry, original, stamp - 60, 0o600)
            transfer(dest, unchanged, '--fuzzy-tree', '--protocol=29', f'--timeout={timeout}', scan=True)
        check_legacy_skips(context.scratch, stamp)


if __name__ == '__main__':
    run(test)
