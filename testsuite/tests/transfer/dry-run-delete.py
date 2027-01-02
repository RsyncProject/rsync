#!/usr/bin/env python3

import itertools
import os
import shutil
import subprocess

from harness import TestContext, requires, run
from harness.results import test_fail
from harness.rsync import rsync_argv

@requires(transports={'pipe'}, mutates={'filesystem'}, tags={'transfer', 'regression'})
def test(context: TestContext):
    source, destination, backup = context.source, context.destination, context.scratch / 'backup'

    def trees():
        for path in (source, destination, backup):
            shutil.rmtree(path, ignore_errors=True)
        for path in (source / 'sub/same', source / 'replaced', destination / 'sub/same', destination / 'sub/extra',
                     destination / 'gone/deep/file', destination / 'kept/deep/protected',
                     destination / 'replaced/file'):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('data\n')
        for name in ('sub/same', 'sub', '.'):
            for root in (source, destination):
                os.utime(root / name, (1000000000, 1000000000))

    for when, options in itertools.product(
            ('--delete-before', '--delete-during', '--delete-delay', '--delete-after'),
            ((), ('--backup',), ('--backup', f'--backup-dir={backup}'), ('--max-delete=2',))):
        results = []
        for dry_run in (('-n',), ()):
            trees()
            result = subprocess.run(
                rsync_argv('-ai', *dry_run, when, *options, '--filter=P protected', f'{source}/', f'{destination}/'),
                capture_output=True, text=True)
            # The order depends on when a file arrives
            results.append((result.returncode, sorted(result.stdout.splitlines()), sorted(result.stderr.splitlines())))
        if results[0] != results[1]:
            test_fail(f'{when} {options}: the dry run gave {results[0]}\nbut the real run gave {results[1]}')

if __name__ == '__main__':
    run(test)
