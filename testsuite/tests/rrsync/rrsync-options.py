#!/usr/bin/env python3

import subprocess
import sys

from fixtures.rrsync import patched_rrsync, rrsync_shell, rsync_wrapper
from harness import TestContext, requires, run
from harness.results import test_fail
from harness.rsync import rsync_argv

@requires(transports={'pipe'}, mutates={'filesystem', 'process'}, tags={'regression'})
def test(context: TestContext):
    # The table in rrsync is a copy of what this script finds in options.c
    table = subprocess.run([sys.executable, 'cull-options'], cwd=context.repository / 'packaging',
                           capture_output=True, text=True, check=True).stdout
    if table not in (context.repository / 'support/rrsync').read_text():
        test_fail(f'rrsync needs the option table of packaging/cull-options:\n{table}')

    source, destination = context.source, context.destination
    for path in (source / 'kept', source / 'skipped', destination / 'kept'):
        path.mkdir(parents=True)
        if path.parent == source:
            (path / 'file').write_text('data\n')
    rsync, shell = context.scratch / 'rsync', context.scratch / 'shell'
    rsync_wrapper(rsync)
    rrsync_shell(shell, patched_rrsync(context.scratch, rsync_path=str(rsync)), destination)
    result = subprocess.run(rsync_argv('-rl', '--update-links', '--ignore-non-existing-directory',
                                       '-e', str(shell), f'{source}/', 'host:'), capture_output=True, text=True)
    copied = sorted(str(path.relative_to(destination)) for path in destination.rglob('*'))
    if result.returncode or copied != ['kept', 'kept/file']:
        test_fail(f'the upload copied {copied}, exit {result.returncode}: {result.stderr}')

if __name__ == '__main__':
    run(test)
