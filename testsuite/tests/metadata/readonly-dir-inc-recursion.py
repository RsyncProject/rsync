#!/usr/bin/env python3

import os
import stat

from harness import TestContext, requires, run
from harness.filesystem import rmtree
from harness.results import test_fail, test_skipped
from harness.rsync import run_rsync


@requires(features={'dac_restriction', 'nonroot'}, transports={'pipe'},
          mutates={'filesystem', 'process'}, tags={'metadata', 'regression'})
def test(context: TestContext):
    if os.geteuid() == 0:
        test_skipped('requires non-root directory permissions', capability='nonroot')

    base = context.scratch / 'readonly-dir-inc-recursion'
    rmtree(base)
    source = base / 'source'
    contents = {'a': b'first child', 'b': b'second child'}
    for name, data in contents.items():
        (source / name).mkdir(parents=True)
        (source / name / 'payload').write_bytes(data)
    source.chmod(0o555)

    cases = [
        (('-r',), 0o555),
        (('-rtO',), 0o555),
        (('-r', '--chmod=-w'), 0o755),
    ]
    destinations = []
    failures = []
    try:
        if os.access(source, os.W_OK):
            test_skipped('directory writes are not restricted', capability='dac_restriction')
        for index, (options, source_mode) in enumerate(cases):
            source.chmod(source_mode)
            label = ' '.join(options)
            dest = base / f'dest-{index}'
            copied = dest / source.name
            destinations.append(copied)
            result = run_rsync(*options, str(source), f'{dest}/',
                               check=False, capture_output=True)
            if result.returncode != 0:
                failures.append(f'{label}: rsync exited with {result.returncode}: {result.stderr}')
                continue
            if stat.S_IMODE(copied.stat().st_mode) != 0o555:
                failures.append(f'{label}: the copied parent directory mode was not restored to 0555')
            for name, data in contents.items():
                payload = copied / name / 'payload'
                if not payload.is_file() or payload.read_bytes() != data:
                    failures.append(f'{label}: missing or incorrect payload for {name}')
        if failures:
            test_fail('\n'.join(failures))
    finally:
        source.chmod(0o755)
        for copied in destinations:
            if copied.is_dir():
                copied.chmod(0o755)


if __name__ == '__main__':
    run(test)
