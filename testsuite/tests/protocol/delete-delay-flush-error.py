#!/usr/bin/env python3

import subprocess
import sys
from functools import partial

from harness import TestContext, requires, run
from harness.results import test_fail
from harness.rsync import forced_protocol, rsync_argv


def limit_file_size(limit):
    import resource
    import signal

    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))


@requires(transports={'pipe'}, min_peer='4.0.0', mutates={'filesystem', 'process'}, tags={'regression'})
def test(context: TestContext):
    src = context.source
    (src / 'd').mkdir(parents=True)
    (src / 'tmp').write_bytes(b'payload\n')
    names = [f'del{i:03d}-' + 'n' * 240 for i in range(200)]

    def check(recursion, case, status, message='', preexec_fn=None):
        dest = context.destination / f'{recursion}-{case}'
        extra = dest / 'd'
        extra.mkdir(parents=True)
        for name in names:
            (extra / name).touch()
        options = []
        if case == 'create':
            # The generator removes tmp to make way for the source file before it scans d.
            # --inplace lets the transfer itself succeed without a temporary file.
            tmp = dest / 'tmp'
            tmp.mkdir()
            options = ['--inplace', f'--temp-dir={tmp}']
        result = subprocess.run(
            rsync_argv('-r', '--delete-delay', recursion, *options, f'{src}/', f'{dest}/'),
            capture_output=True, text=True, preexec_fn=preexec_fn, timeout=30)
        left = sum(1 for _ in extra.iterdir())
        output = result.stdout + result.stderr
        if result.returncode != status or bool(left) != bool(status) or message not in output:
            test_fail(f'{recursion} {case}: expected status {status} and {message!r}, got {result.returncode} '
                      f'with {left} extras left: {output}')
        if (dest / 'tmp').read_bytes() != b'payload\n':
            test_fail(f'{recursion} {case}: the source file was not transferred')

    modes = [('--no-inc-recursive', 0)]
    if (forced_protocol() or 30) >= 30:
        modes.append(('--inc-recursive', 23))

    for recursion, failure_status in modes:
        check(recursion, 'success', 0)
        check(recursion, 'create', failure_status, 'create delete-delay temp file')
        if sys.platform.startswith('linux'):
            # The queue is about 50 KiB. Fail its first spill and its final flush separately.
            for limit in (8192, 40960):
                check(recursion, limit, failure_status, 'flush of delete-delay buffer', partial(limit_file_size, limit))


if __name__ == '__main__':
    run(test)
