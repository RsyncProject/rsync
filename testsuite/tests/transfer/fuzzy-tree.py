#!/usr/bin/env python3

import json
import os
import stat

from harness import TestContext, requires, run
from harness.results import test_fail
from harness.rsync import forced_protocol, run_rsync


def put(path, data, stamp, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(mode)
    os.utime(path, (stamp, stamp))
    return path


def attributes(path):
    st = path.stat()
    return stat.S_IMODE(st.st_mode), st.st_mtime


def check_stats(dest, log, size, matched):
    lines = log.splitlines()
    if (f'Matched data: {matched} bytes' not in lines
            or f'Literal data: {size - matched} bytes' not in lines):
        test_fail(f'{dest.name}: expected {matched} matched bytes:\n{log}')


@requires(transports={'pipe'}, protocols={29, 30, 31, 32, 33},
          mutates={'filesystem', 'process'}, tags={'transfer', 'regression'})
def test(context: TestContext):
    block = 1024
    original = b''.join(bytes([i]) * block for i in range(64))
    updated = original[:-block] + b'\xff' * block
    different = b'x' * len(updated)
    unchanged = len(updated) - block
    stamp = 1_700_000_000
    entry = 'new/report'
    old_entry = 'archive/old/report'
    source = put(context.source / entry, updated, stamp, 0o640)

    def expect_refusal(label, diagnostic, *options):
        dest = context.scratch / label
        basis = put(dest / old_entry, original, stamp - 60, 0o600)
        result = run_rsync('-a', '--no-whole-file', '--fuzzy-tree', *options,
                           f'{context.source}/', f'{dest}/', capture_output=True, check=False)
        if not result.returncode or diagnostic not in result.stderr:
            test_fail(f'{label}: expected --fuzzy-tree refusal: {result.stderr}')
        if (dest / 'new').exists() or basis.read_bytes() != original:
            test_fail(f'{label}: the refused transfer changed the destination')

    capabilities = json.loads(run_rsync('-VV', capture_output=True).stdout)['capabilities']
    if not capabilities['fuzzy_tree']:
        expect_refusal('unsupported-build', '--fuzzy-tree is not supported')
        return
    protocol = forced_protocol()
    if protocol is None:
        expect_refusal('old-protocol', '--fuzzy-tree requires protocol 29', '--protocol=28')
    elif protocol < 29:
        expect_refusal('old-protocol', '--fuzzy-tree requires protocol 29')
        return

    def transfer_data(src, dest, *options, scan=None):
        result = run_rsync('-a', '--no-whole-file', '--stats', '--no-human-readable', '--debug=FUZZY2',
                           f'--block-size={block}', *options, f'{src}/', f'{dest}/',
                           capture_output=True, check=False)
        if result.returncode:
            test_fail(f'{dest.name}: rsync exited {result.returncode}: {result.stderr}')
        log = result.stdout + result.stderr
        if 'failed verification' in log:
            test_fail(f'{dest.name}: a stable basis triggered a retry: {log}')
        if scan is not None and ('fuzzy tree scan:' in log) != scan:
            test_fail(f'{dest.name}: expected tree scan={scan}: {log}')
        return log

    def transfer(dest, matched, *options, scan=None):
        log = transfer_data(context.source, dest, *options, scan=scan)
        check_stats(dest, log, len(updated), matched)
        output = dest / entry
        if (not output.is_file() or output.read_bytes() != updated
                or attributes(output) != attributes(source)):
            test_fail(f'{dest.name}: output contents, permissions or mtime differ from the source')
        return output

    def check_basis(basis, data, attrs, output):
        if basis.samefile(output) or basis.read_bytes() != data or attributes(basis) != attrs:
            test_fail(f'{basis}: the output is not independent of the original basis')

    for label, data, mtime, mode, matched in (
        ('moved-and-edited', original, stamp - 60, 0o600, unchanged),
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
    renamed_attrs = attributes(renamed_basis)
    renamed_log = transfer_data(renamed_source, renamed_dest, '--fuzzy-tree', scan=True)
    check_stats(renamed_dest, renamed_log, len(updated), unchanged)
    renamed_output = renamed_dest / 'new/renamed.bin'
    if renamed_output.read_bytes() != updated or attributes(renamed_output) != attributes(renamed):
        test_fail('renamed file was not reconstructed with its source attributes')
    check_basis(renamed_basis, original, renamed_attrs, renamed_output)

    default_dest = context.scratch / 'local-default-delta'
    put(default_dest / old_entry, original, stamp - 60, 0o600)
    default_result = run_rsync('-a', '--fuzzy-tree', '--stats', '--no-human-readable',
                               f'--block-size={block}', f'{context.source}/', f'{default_dest}/',
                               capture_output=True)
    check_stats(default_dest, default_result.stdout, len(updated), unchanged)
    if (default_dest / entry).read_bytes() != updated:
        test_fail('--fuzzy-tree did not enable delta transfer for a local copy')

    for label, option in (('excluded', '--exclude=/archive/'),
                          ('unrelated-filter', '--exclude=/unused/')):
        expect_refusal(label, '--fuzzy-tree cannot be combined with filters', option)
    expect_refusal('implicit-filter', '--fuzzy-tree cannot be combined with receiver filters',
                   '--old-dirs')
    selection = context.scratch / 'selection.txt'
    selection.write_text('new/report\n')
    expect_refusal('files-from', '--fuzzy-tree cannot be combined with filters',
                   f'--files-from={selection}')
    expect_refusal('backup-filter', '--fuzzy-tree cannot be combined with receiver filters',
                   '--backup', '--delete')

    local_remote_option = run_rsync('-a', '-M--fuzzy-tree', f'{context.source}/',
                                    f'{context.scratch}/remote-option/', capture_output=True,
                                    check=False)
    if (not local_remote_option.returncode
            or '--fuzzy-tree supplied through -M needs --no-whole-file' not in local_remote_option.stderr):
        test_fail('local -M--fuzzy-tree silently used whole-file mode')

    for label, names, options, scan in (
        ('off', (old_entry,), (), False),
        ('fuzzy-only', (old_entry,), ('--fuzzy',), False),
        ('explicit-whole-file', (old_entry,), ('--fuzzy-tree', '--whole-file'), False),
        ('legacy-zlib', (old_entry,), ('--fuzzy-tree', '-z', '--compress-choice=zlib'), False),
        ('ambiguous', (old_entry, 'other/report'), ('--fuzzy-tree',), True),
        ('same-parent-rename', ('new/report.previous',), ('--fuzzy-tree',), True),
        ('wrong-name', ('old/unrelated.previous',), ('--fuzzy-tree',), True),
    ):
        dest = context.scratch / label
        for name in names:
            put(dest / name, original, stamp - 60, 0o600)
        transfer(dest, 0, *options, scan=scan)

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
    for label, name, mtime, options in (
        ('existing', entry, stamp - 60, ()),
        ('same-directory', 'new/report.previous', stamp, ('--fuzzy',)),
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


if __name__ == '__main__':
    run(test)
