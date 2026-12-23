#!/usr/bin/env python3

import os
import subprocess

from harness import metadata
from harness.environment import SCRATCHDIR
from harness.filesystem import rmtree
from harness.results import test_fail
from harness.rsync import rsync_argv


metadata(features={'hardlinks'}, transports={'pipe'}, mutates={'filesystem', 'process'})

base = SCRATCHDIR / 'hard-links-redo'
rmtree(base)
source = base / 'source'
source.mkdir(parents=True)
members = ('f1', 'f2', 'f3', 'f4')
data = b'source data\n' * 1000
(source / 'f1').write_bytes(data)
for member in members[1:]:
    os.link(source / 'f1', source / member)

# A different prefix makes --append-verify fail and send the file again
for mode in ('--inc-recursive', '--no-inc-recursive'):
    for existing in members:
        name = f'{mode[2:]}-{existing}'
        destination = base / name
        destination.mkdir()
        (destination / existing).write_bytes(b'different prefix\n')
        try:
            result = subprocess.run(
                rsync_argv('-aH', '--append-verify', mode, f'{source}/', f'{destination}/'),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=8)
        except subprocess.TimeoutExpired as error:
            test_fail(f'{name}: transfer stalled: {error.output!r}')
        if result.returncode != 0:
            test_fail(f'{name}: rsync exited {result.returncode}: {result.stdout!r}')
        for member in members:
            if (destination / member).read_bytes() != data:
                test_fail(f'{name}: {member} has the wrong contents')
        if len({(destination / member).stat().st_ino for member in members}) != 1:
            test_fail(f'{name}: the members are not hard links to one file')
