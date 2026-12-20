#!/usr/bin/env python3

import re

from harness import TestContext, requires, run
from harness.results import test_fail
from harness.rsync import forced_protocol, run_rsync


@requires(transports={'pipe'}, mutates={'filesystem', 'process'},
          tags={'transfer', 'regression'})
def test(context: TestContext):
    source = context.source
    destination = context.destination
    source.mkdir()
    destination.mkdir()
    # Each change adds zero to both halves of the rolling checksum. Matching
    # these permuted blocks requires looking up the correct strong signature.
    blocks = []
    for i in range(1, 33):
        block = bytearray(b'@' * 700)
        block[i:i + 3] = b'A>A'
        blocks.append(block)
    basis = b''.join(blocks)
    reordered = b''.join(reversed(blocks))
    (source / 'f').write_bytes(reordered)
    forced = forced_protocol()
    for protocol in ((forced,) if forced is not None else (26, 31)):
        (destination / 'f').write_bytes(basis)
        result = run_rsync('--ignore-times', '--no-whole-file', '--stats',
                           '--no-human-readable', '--block-size=700',
                           '--checksum-seed=42', f'--protocol={protocol}',
                           str(source / 'f'), str(destination / 'f'),
                           capture_output=True)
        match = re.search(r'^Matched data: ([0-9]+) bytes$', result.stdout, re.MULTILINE)
        if not match or int(match.group(1)) != len(reordered):
            test_fail(f'protocol {protocol} missed a matching block:\n{result.stdout}')
        if (destination / 'f').read_bytes() != reordered:
            test_fail(f'protocol {protocol} chose an incorrect strong signature')


if __name__ == '__main__':
    run(test)
