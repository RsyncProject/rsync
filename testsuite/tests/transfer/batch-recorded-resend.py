#!/usr/bin/env python3

import os
import shutil
import subprocess

from harness import TestContext, requires, run
from harness.results import test_fail
from harness.rsync import rsync_argv


@requires(features={'batch', 'linux_interpose'}, transports={'pipe'},
          mutates={'filesystem', 'process'}, tags={'transfer', 'regression'})
def test(context: TestContext):
    fixture = context.repository / 'testsuite/fixtures/file-budget-redo.c'
    library = context.scratch / 'file-budget-redo.so'
    build = subprocess.run(['cc', '-shared', '-fPIC', '-o', str(library), str(fixture), '-ldl'],
                           capture_output=True, text=True, timeout=30)
    if build.returncode:
        test_fail(f'cannot build the basis-read fixture: {build.stderr}')

    old = os.urandom(200_000)
    new = old + b'new\n'

    def rsync(label, *args, hook):
        env = {**os.environ, 'LC_ALL': 'C'}
        if hook:
            env.update(hook, LD_PRELOAD=str(library))
        try:
            result = subprocess.run(rsync_argv('-av', *args), env=env,
                                    capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            test_fail(f'{label}: rsync hung')
        output = result.stdout + result.stderr
        if result.returncode:
            test_fail(f'{label}: exit {result.returncode}: {output}')
        return output

    for name, options in (('incremental', ()), ('full', ('--no-inc-recursive',))):
        source = context.scratch / name / 'source'
        destination = context.scratch / name / 'destination'
        batch = context.scratch / name / 'batch'
        marker = context.scratch / name / 'first-basis-read'
        for directory in ('first', 'second'):
            (source / directory).mkdir(parents=True)
            (source / directory / 'file').write_bytes(new)
        basis = destination / 'first' / 'file'
        hook = {'RSYNC_TEST_BUDGET_BASIS': str(basis),
                'RSYNC_TEST_BUDGET_READER': str(marker)}

        def reset():
            shutil.rmtree(destination, ignore_errors=True)
            for directory in ('first', 'second'):
                (destination / directory).mkdir(parents=True)
                (destination / directory / 'file').write_bytes(old)

        def updated(label):
            for directory in ('first', 'second'):
                if (destination / directory / 'file').read_bytes() != new:
                    test_fail(f'{label}: {directory}/file was not updated')

        # The receiver misreads its basis once, so the batch records a resend.
        reset()
        output = rsync(f'{name} write', *options, '--no-whole-file', f'--write-batch={batch}',
                       f'{source}/', f'{destination}/', hook=hook)
        if 'will try again' not in output:
            test_fail(f'{name}: no resend was recorded: {output}')
        updated(f'{name} write')

        reset()
        output = rsync(f'{name} unneeded resend', *options, f'--read-batch={batch}',
                       f'{destination}/', hook=None)
        if 'Skipping batched update for resend of "first/file"' not in output:
            test_fail(f'{name}: the unneeded resend was not skipped: {output}')
        updated(f'{name} unneeded resend')

        # The marker still exists, so this receiver misreads its basis too.
        reset()
        output = rsync(f'{name} needed resend', *options, f'--read-batch={batch}',
                       f'{destination}/', hook=hook)
        if 'may try again' not in output or 'No batched update' in output:
            test_fail(f'{name}: the recorded resend was not used: {output}')
        updated(f'{name} needed resend')


if __name__ == '__main__':
    run(test)
