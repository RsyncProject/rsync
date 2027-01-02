#!/usr/bin/env python3

import shutil

from harness import TestContext, requires, run
from harness.results import test_fail
from harness.rsync import rsh_cmd, rsync_path_arg, run_rsync

@requires(features={'remote-shell'}, transports={'pipe'}, mutates={'filesystem', 'process'},
          tags={'transfer', 'regression'})
def test(context: TestContext):
    source, destination, log = context.source, context.destination, context.scratch / 'log'
    source.mkdir()
    remote = ('-e', rsh_cmd(), f'--rsync-path={rsync_path_arg()}')
    for label, paths in (
        ('local', (f'{source}/', f'{destination}/')),
        ('push', (*remote, f'{source}/', f'localhost:{destination}/')),
        ('pull', (*remote, f'localhost:{source}/', f'{destination}/')),
    ):
        for options in ((), ('--dry-run',), ('--log-file-format=%n',)):
            shutil.rmtree(destination, ignore_errors=True)
            (destination / 'old').mkdir(parents=True)
            (destination / 'old/file').write_text('data\n')
            log.write_text('')
            result = run_rsync('-r', '--delete', *options, f'--log-file={log}', *paths, capture_output=True)
            deleted = sorted(line.split()[-1] for line in log.read_text().splitlines() if 'deleting' in line)
            if deleted != ['old/', 'old/file'] or result.stdout:
                test_fail(f'{label} {options}: the log has {log.read_text()}, the output was {result.stdout!r}')

if __name__ == '__main__':
    run(test)
