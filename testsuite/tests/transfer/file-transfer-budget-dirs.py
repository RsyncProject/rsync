#!/usr/bin/env python3

import os
import stat
from contextlib import ExitStack

from harness import TestContext, requires, run
from harness.results import test_fail
from harness.rsync import forced_protocol, run_rsync


def directory_metadata(path):
    info = path.stat()
    return stat.S_IMODE(info.st_mode), info.st_mtime_ns


def restore_access(*paths):
    for path in paths:
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            continue
        if stat.S_ISDIR(mode):
            path.chmod(0o700)


def check_readonly_tree(context, cleanup):
    source = context.scratch / 'readonly-source'
    dest = context.scratch / 'readonly-dest'
    directories = ('.', 'a', 'b', 'a/nested', 'b/nested')
    for branch, data in (('a', b'123'), ('b', b'4567')):
        nested = source / branch / 'nested'
        nested.mkdir(parents=True)
        (nested / 'payload').write_bytes(data)
    cleanup.callback(restore_access, *(root / name for root in (source, dest)
                                       for name in directories))
    for name in reversed(directories):
        path = source / name
        path.chmod(0o555)
        os.utime(path, (1600000000, 1600000000))

    run_rsync('-rptx', '--inc-recursive', '--file-transfer-budget=7', f'{source}/', f'{dest}/')
    for name in directories:
        if directory_metadata(dest / name) != directory_metadata(source / name):
            test_fail(f'budgeted copy did not restore directory metadata for {name}')
    for branch in ('a', 'b'):
        relative = f'{branch}/nested/payload'
        if (dest / relative).read_bytes() != (source / relative).read_bytes():
            test_fail(f'budgeted copy lost the payload for {branch}')


def check_directories(context, cleanup):
    failures = []
    for mode in ('--inc-recursive', '--no-inc-recursive'):
        for options in ('-rpt', '-r'):
            case = context.scratch / (mode[2:] + options)
            source = case / 'from'
            dest = case / 'to'
            source.mkdir(parents=True)
            dest.mkdir()
            (source / 'a-refused').write_bytes(b'x')
            for relative in ('z-later', 'z-later/child'):
                (source / relative).mkdir()
                (dest / relative).mkdir()
            (source / 'z-later/child/file').write_bytes(b'new')
            (dest / 'z-later/child/file').write_bytes(b'old')
            cleanup.callback(restore_access, source / 'z-later', source / 'z-later/child',
                             dest / 'z-later', dest / 'z-later/child')
            before = {}
            for relative in ('z-later/child', 'z-later'):
                os.chmod(source / relative, 0o555)
                os.utime(source / relative, (1600000000, 1600000000))
                os.chmod(dest / relative, 0o775)
                os.utime(dest / relative, (1500000000, 1500000000))
                before[relative] = directory_metadata(dest / relative)

            result = run_rsync(options, mode, '--file-transfer-budget=0',
                               f'{source}/', f'{dest}/', capture_output=True, check=False)
            if result.returncode != 23 or 'a-refused' not in result.stderr:
                test_fail(f'{mode} {options}: missing budget refusal: {result.stderr}')
            if (dest / 'a-refused').exists() or (dest / 'z-later/child/file').read_bytes() != b'old':
                test_fail(f'{mode} {options}: an entry was installed after refusal')
            for relative, original in before.items():
                actual = directory_metadata(dest / relative)
                if actual != original:
                    failures.append(f'{mode} {options}: skipped {relative} changed '
                                    f'from {original} to {actual}')

            prepared = context.scratch / ('prepared-' + mode[2:] + options)
            source = prepared / 'from'
            dest = prepared / 'to'
            source.mkdir(parents=True)
            dest.mkdir()
            (source / 'a-admitted').write_bytes(b'1234')
            (source / 'b-refused').write_bytes(b'x')
            cleanup.callback(restore_access, source, dest)
            os.chmod(source, 0o555)
            os.chmod(dest, 0o555)
            os.utime(source, (1600000000, 1600000000))
            os.utime(dest, (1500000000, 1500000000))

            result = run_rsync(options, mode, '--file-transfer-budget=4',
                               f'{source}/', f'{dest}/', capture_output=True, check=False)
            if result.returncode != 23 or 'b-refused' not in result.stderr:
                test_fail(f'{mode} {options}: missing later refusal: {result.stderr}')
            if (dest / 'a-admitted').read_bytes() != b'1234' or (dest / 'b-refused').exists():
                test_fail(f'{mode} {options}: admitted work did not finish before refusal')
            actual = directory_metadata(dest)
            if actual[0] != 0o555 or (options == '-rpt' and actual != directory_metadata(source)):
                failures.append(f'{mode} {options}: prepared directory was not finalised: {actual}')

    if (forced_protocol() or 30) >= 30:
        for permissions in (0o555, 0o750):
            case = context.scratch / f'unvisited-{permissions:o}'
            source = case / 'from'
            dest = case / 'to'
            source.mkdir(parents=True)
            dest.mkdir()
            for relative in ('a-stop', 'z-absent', 'zz-existing'):
                (source / relative).mkdir()
            (dest / 'a-stop').mkdir()
            (source / 'a-stop/refused').write_bytes(b'x')
            (source / 'z-absent/unscheduled').write_bytes(b'x')
            (source / 'zz-existing/unscheduled').write_bytes(b'x')
            existing = dest / 'zz-existing'
            existing.write_bytes(b'keep the existing file')
            before = existing.stat()
            cleanup.callback(restore_access, source / 'a-stop', dest / 'a-stop')
            os.chmod(source / 'a-stop', permissions)
            os.utime(source / 'a-stop', (1600000000, 1600000000))
            os.chmod(dest / 'a-stop', permissions)
            result = run_rsync('-rpt', '--inc-recursive', '--file-transfer-budget=0',
                               f'{source}/', f'{dest}/', capture_output=True, check=False)
            if result.returncode != 23 or 'a-stop/refused' not in result.stderr:
                test_fail(f'unvisited directories: missing budget refusal: {result.stderr}')
            if directory_metadata(dest / 'a-stop') != directory_metadata(source / 'a-stop'):
                failures.append('the entered directory did not receive its final metadata')
            if (dest / 'a-stop/refused').exists() or (dest / 'z-absent').exists():
                failures.append('an unadmitted file or directory was created')
            if not existing.is_file() or existing.read_bytes() != b'keep the existing file':
                failures.append('an unvisited directory replaced the existing file')
            elif (existing.stat().st_ino, directory_metadata(existing)) != (
                before.st_ino, (stat.S_IMODE(before.st_mode), before.st_mtime_ns)
            ):
                failures.append('an unvisited directory changed the existing file metadata')

    if failures:
        test_fail('\n'.join(failures))


@requires(transports={'pipe'}, min_peer='4.0.0',
          mutates={'filesystem', 'process'}, tags={'transfer', 'regression'})
def test(context: TestContext):
    with ExitStack() as cleanup:
        check_directories(context, cleanup)
        if (forced_protocol() or 30) >= 30:
            check_readonly_tree(context, cleanup)


if __name__ == '__main__':
    run(test)
