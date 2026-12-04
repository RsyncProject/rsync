#!/usr/bin/env python3

from harness import TestContext, requires, run
from harness.results import test_fail
from harness.rsync import run_rsync


@requires(transports={'pipe'}, min_peer={'primary': '4.0.0', 'secondary': '2.6.0'},
          mutates={'filesystem', 'process'}, tags={'transfer', 'regression'})
def test(context: TestContext):
    prefix = b'P' * (256 * 1024 + 17)
    gap = bytes(128 * 1024 + 3)
    data = {
        'a-zero-tail': prefix + gap,
        'b-zero-and-data': prefix + gap + b'T' * 8192 + gap + b'END',
    }
    context.source.mkdir()
    for name, contents in data.items():
        (context.source / name).write_bytes(contents)

    cases = (('append', '--append', False), ('verify', '--append-verify', False),
             ('verify-redo', '--append-verify', True))
    for mode, options in (('local', ()), ('delta', ('--no-whole-file',))):
        for label, append, mismatched in cases:
            dest = context.scratch / f'{mode}-{label}'
            dest.mkdir()
            for name in data:
                initial = prefix
                if mismatched and name == 'b-zero-and-data':
                    initial = b'X' + prefix[1:]
                (dest / name).write_bytes(initial)
            run_rsync('-a', '--sparse', append, *options, f'{context.source}/', f'{dest}/')
            for name, expected in data.items():
                if (dest / name).read_bytes() != expected:
                    test_fail(f'{mode}-{label}: {name} lost data or has the wrong length')


if __name__ == '__main__':
    run(test)
