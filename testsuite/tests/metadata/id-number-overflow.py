#!/usr/bin/env python3

from harness.environment import FROMDIR, TODIR
from harness.filesystem import make_tree, rmtree
from harness.results import test_fail
from harness.rsync import run_rsync
from harness import metadata

metadata(transports={'pipe'})

src = FROMDIR
rmtree(src)
make_tree(src, depth=1)

# A numeric id that does not fit in 32 bits must be refused, not wrapped.
for opt in (
    '--chown=4294967296:',
    '--chown=5000000000:',
    '--chown=9999999999:',
    '--chown=99999999999999999999:',
    '--chown=:5000000000',
    '--usermap=5000000000:0',
    '--usermap=0-5000000000:0',
    '--groupmap=5000000000:0',
):
    rmtree(TODIR)
    proc = run_rsync('-a', opt, f'{src}/', f'{TODIR}/',
                     check=False, capture_output=True)
    if proc.returncode == 0 or 'Invalid ID number' not in proc.stderr:
        test_fail(f"{opt} was not rejected cleanly "
                  f"(rc={proc.returncode}, stderr={proc.stderr!r})")

# The largest 32-bit id is still accepted.
rmtree(TODIR)
proc = run_rsync('-a', '--chown=4294967295:', f'{src}/', f'{TODIR}/',
                 check=False, capture_output=True)
if 'Invalid ID number' in proc.stderr:
    test_fail(f"--chown=4294967295: was rejected (stderr={proc.stderr!r})")
