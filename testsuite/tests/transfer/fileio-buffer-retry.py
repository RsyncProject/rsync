#!/usr/bin/env python3

import subprocess

from harness import metadata
from harness.environment import TOOLDIR
from harness.results import test_fail


metadata(transports={'pipe'})

helper = TOOLDIR / 't_fileio_buffer'
if not helper.is_file():
    test_fail('missing t_fileio_buffer helper')

for case in ('short-error', 'zero-write'):
    result = subprocess.run([str(helper), case], capture_output=True, text=True, timeout=5)
    if result.returncode:
        test_fail(f'{case} returned {result.returncode}: {result.stderr}')
