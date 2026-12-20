#!/usr/bin/env python3

import re

from harness import metadata
from harness.environment import SCRATCHDIR
from harness.rsync import run_rsync

metadata(transports={'pipe'}, mutates={'filesystem', 'process'}, tags={'transfer', 'regression'})

src, dst = SCRATCHDIR / 'source', SCRATCHDIR / 'basis'
# The sender slides across a one-byte insertion before finding the first match.
# Full blocks and the short final block should agree with those from the generator.
for size in (15, 16, 17, 63, 64, 65, 700, 4096):
    basis = bytes((i * 173 + i // size * 71) & 255 for i in range(size * 4 + 5))
    dst.write_bytes(basis)
    src.write_bytes(b'\x80' + basis)
    result = run_rsync('--no-whole-file', f'--block-size={size}', '--stats',
                       '--no-human-readable', src, dst, capture_output=True)
    if dst.read_bytes() != src.read_bytes():
        raise AssertionError(f'incorrect destination for block size {size}')
    match = re.search(r'^Matched data: ([0-9]+) bytes$', result.stdout, re.MULTILINE)
    if not match or int(match[1]) != len(basis):
        raise AssertionError(f'expected all {len(basis)} basis bytes to match: {result.stdout}')
