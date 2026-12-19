#!/usr/bin/env python3

from harness.environment import FROMDIR, TODIR
from harness.filesystem import make_tree, rmtree
from harness.results import test_fail
from harness.rsync import file_id_limits, run_rsync
from harness import metadata

metadata(transports={'pipe'})

src = FROMDIR
rmtree(src)
make_tree(src, depth=1)
uid_max, gid_max = file_id_limits()

# Both the selected native type and the 32-bit file list must hold the ID.
for opt in (
    f'--chown={uid_max + 1}:',
    '--chown=5000000000:',
    '--chown=9999999999:',
    '--chown=99999999999999999999:',
    f'--chown=:{gid_max + 1}',
    '--chown=:5000000000',
    f'--usermap={uid_max + 1}:0',
    f'--usermap=0-{uid_max + 1}:0',
    f'--groupmap={gid_max + 1}:0',
    f'--groupmap=0-{gid_max + 1}:0',
):
    rmtree(TODIR)
    proc = run_rsync('-a', opt, f'{src}/', f'{TODIR}/',
                     check=False, capture_output=True)
    if proc.returncode not in (1, 12) or 'Invalid ID number' not in proc.stderr:
        test_fail(f"{opt} was not rejected cleanly "
                  f"(rc={proc.returncode}, stderr={proc.stderr!r})")

# On an unsigned 32-bit host the maximum is chown(2)'s no-change sentinel.
# Check parsing without asking the filesystem to set it as an owner.
rmtree(TODIR)
proc = run_rsync('-an', f'--chown={uid_max}:{gid_max}', f'{src}/', f'{TODIR}/',
                 check=False, capture_output=True)
if proc.returncode != 0:
    test_fail(f"maximum IDs {uid_max}:{gid_max} were rejected "
              f"(rc={proc.returncode}, stderr={proc.stderr!r})")
