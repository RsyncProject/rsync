#!/usr/bin/env python3

import os
import subprocess

from harness import TestContext, requires, run
from harness.results import test_fail
from harness.rsync import rsync_argv, run_rsync


@requires(features={'batch'}, transports={'pipe'}, mutates={'filesystem'},
          tags={'transfer', 'regression'})
def test(context: TestContext):
    old = os.urandom(200_000)
    new = old + b'new\n'

    for label, options in (('incremental', ()),
                           ('full', ('--no-inc-recursive',)),
                           ('delayed', ('--delay-updates',))):
        source = context.scratch / label / 'source'
        destination = context.scratch / label / 'destination'
        batch = context.scratch / label / 'batch'
        for root, contents in ((source, new), (destination, old)):
            for name in ('changed', 'intact'):
                path = root / name / 'file'
                path.parent.mkdir(parents=True)
                path.write_bytes(contents)
                os.utime(path, (1_000_000_000, 1_000_000_000))
        run_rsync('-a', *options, '--no-whole-file', f'--only-write-batch={batch}',
                  f'{source}/', f'{destination}/')

        # The batch now copies a block which this file no longer has.
        changed = destination / 'changed' / 'file'
        damaged = b'X' + old[1:] if old[:1] != b'X' else b'Y' + old[1:]
        changed.write_bytes(damaged)
        os.utime(changed, (1_000_000_000, 1_000_000_000))

        try:
            result = subprocess.run(
                rsync_argv('-a', *options, f'--read-batch={batch}', f'{destination}/'),
                capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            test_fail(f'{label}: --read-batch hung after a failed verification')
        if result.returncode != 23 or 'No batched update for resend of "changed/file"' not in (
                result.stdout + result.stderr):
            test_fail(f'{label}: expected exit 23 and a missing resend, '
                      f'got {result.returncode}: {result.stdout}{result.stderr}')
        if changed.read_bytes() != damaged:
            test_fail(f'{label}: the unverified update replaced the file')
        if (destination / 'intact' / 'file').read_bytes() != new:
            test_fail(f'{label}: the other update was not applied')


if __name__ == '__main__':
    run(test)
