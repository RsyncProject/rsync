#!/usr/bin/env python3

import os

from harness.environment import SCRATCHDIR
from harness.filesystem import assert_same, makepath, rmtree
from harness.results import test_fail
from harness.rsync import run_rsync
from harness import metadata

metadata(transports={'pipe'})

base = SCRATCHDIR / 'kdl'
src = base / 'src'
dest = base / 'dest'
rmtree(base)
makepath(src / 'dir', dest / 'realdir')
(src / 'dir' / 'f1').write_text('one\n')
(src / 'dir' / 'f2').write_text('two\n')
(src / 'top.txt').write_text('top\n')
os.symlink('realdir', dest / 'dir')

run_rsync('-aK', f'{src}/', f'{dest}/')

real = dest / 'realdir'
for n in ('f1', 'f2'):
    if not (real / n).is_file():
        test_fail(f"-K did not follow the symlinked dest dir: {real / n} missing")
    assert_same(src / 'dir' / n, real / n, label=f'-K content {n}')

outside = base / 'outside'
makepath(outside, dest / 'inside')
hint = '--keep-dirlinks only follows relative symlinks that stay inside the destination'
for target in ('../outside', str(outside), str(dest / 'inside')):
    (dest / 'dir').unlink()
    os.symlink(target, dest / 'dir')
    proc = run_rsync('-aK', f'{src}/', f'{dest}/', check=False, capture_output=True)
    if proc.returncode != 23:
        test_fail(f"-K through a link to {target} exited {proc.returncode}, not 23")
    if proc.stderr.count(hint) != 1:
        test_fail(f"-K through a link to {target} did not explain the refusal once:\n{proc.stderr}")
    if os.listdir(outside) or os.listdir(dest / 'inside'):
        test_fail(f"-K wrote through a link to {target}")

(dest / 'dir').unlink()
os.symlink('../outside', dest / 'dir')
run_rsync('-a', f'{src}/dir/', f'{dest}/dir/')
if not (dest / 'dir').is_symlink():
    test_fail("a symlink named as the destination was replaced")
for n in ('f1', 'f2'):
    assert_same(src / 'dir' / n, outside / n, label=f'symlinked destination {n}')

print("keep-dirlinks-symlinked-dest: -K follows a symlink inside the destination and "
      "explains why it refuses others; a symlink named as the destination is followed")
