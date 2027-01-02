#!/usr/bin/env python3

import shutil
import subprocess
import sys

from harness import TestContext, requires, run
from harness.results import test_fail
from harness.rsync import rsh_cmd, rsync_argv, rsync_path_arg

CHANGE_DATA = '''
import os
while True:
    data = os.read(0, 65536)
    if not data:
        break
    os.write(1, data.replace(b'good', b'evil'))
'''

@requires(features={'remote-shell'}, transports={'pipe'}, mutates={'filesystem', 'process'}, tags={'transfer'})
def test(context: TestContext):
    source, destination = context.source, context.destination
    source.mkdir()
    (source / 'changed').write_text('good data\n')
    (source / 'other').write_text('data\n')
    (context.scratch / 'change').write_text(CHANGE_DATA)
    shell = context.scratch / 'shell'
    shell.write_text(f'#!/bin/sh\n{rsh_cmd()} "$@" | {sys.executable} "{context.scratch}/change"\n')
    shell.chmod(0o755)

    for options, kept, update in (
        ((), {'changed': 'old\n'}, 'discarded'),
        (('--partial',), {'changed': 'evil data\n'}, 'retained'),
        (('--partial-dir=part',), {'changed': 'old\n', 'part/changed': 'evil data\n'}, 'put into partial-dir'),
    ):
        shutil.rmtree(destination, ignore_errors=True)
        destination.mkdir()
        (destination / 'changed').write_text('old\n')
        result = subprocess.run(
            rsync_argv('-r', *options, '-e', str(shell), f'--rsync-path={rsync_path_arg()}',
                       f'localhost:{source}/', f'{destination}/'), capture_output=True, text=True)
        if (result.returncode != 23
                or f'ERROR: changed failed verification -- update {update}.' not in result.stderr):
            test_fail(f'{options}: the failure was not reported: exit {result.returncode}: {result.stderr}')
        files = {str(path.relative_to(destination)): path.read_text()
                 for path in destination.rglob('*') if path.is_file()}
        if files != {**kept, 'other': 'data\n'}:
            test_fail(f'{options} left {files}')

if __name__ == '__main__':
    run(test)
