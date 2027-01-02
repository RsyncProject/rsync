#!/usr/bin/env python3

import shutil
import subprocess

from harness import TestContext, requires, run
from harness.results import test_fail
from harness.rsync import rsync_argv, run_rsync

@requires(features={'batch'}, transports={'pipe'}, mutates={'filesystem'}, tags={'transfer', 'regression'})
def test(context: TestContext):
    source, current, batch = context.source, context.scratch / 'current', context.scratch / 'batch'
    for name in ('one', 'folder/two', 'folder/three'):
        (source / name).parent.mkdir(parents=True, exist_ok=True)
        (source / name).write_text(f'{name}\n')
    for updated in ((), ('folder/two',)):
        shutil.rmtree(current, ignore_errors=True)
        run_rsync('-a', f'{source}/', f'{current}/')
        for name in updated:
            (current / name).unlink()
        run_rsync('-a', f'--write-batch={batch}', f'{source}/', f'{current}/')

        # This destination needs every file, but the batch has only the updated ones
        shutil.rmtree(context.destination, ignore_errors=True)
        try:
            result = subprocess.run(rsync_argv('-a', f'--read-batch={batch}', f'{context.destination}/'),
                                    capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            test_fail(f'--read-batch hung with a batch of {updated}')
        copied = [str(path.relative_to(context.destination))
                  for path in context.destination.rglob('*') if path.is_file()]
        if (result.returncode != 23 or copied != list(updated)
                or result.stderr.count('No batched update for') != 3 - len(updated)):
            test_fail(f'a batch of {updated} gave {copied}, exit {result.returncode}: {result.stderr}')

if __name__ == '__main__':
    run(test)
