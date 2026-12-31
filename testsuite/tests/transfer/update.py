#!/usr/bin/env python3

import os

from harness.environment import FROMDIR, TODIR
from harness.filesystem import assert_same, make_tree, makepath, rmtree
from harness.results import test_fail
from harness.rsync import forced_protocol, run_rsync
from harness import metadata

metadata(transports={'pipe'})

src = FROMDIR
deep = os.path.join('d1', 'd2', 'd3', 'f3')

rmtree(src)
rmtree(TODIR)
make_tree(src, depth=3)
run_rsync('-a', f'{src}/', f'{TODIR}/')

(src / deep).write_text("new source content\n")
keep = "destination is newer - keep me\n"
(TODIR / deep).write_text(keep)
st = os.stat(src / deep)
os.utime(TODIR / deep, (st.st_atime, st.st_mtime + 100))

run_rsync('-a', '-u', f'{src}/', f'{TODIR}/')
if (TODIR / deep).read_text() != keep:
    test_fail("-u overwrote a destination file that was newer than the source")

os.utime(TODIR / deep, (st.st_atime, st.st_mtime - 100))
run_rsync('-a', '-u', f'{src}/', f'{TODIR}/')
assert_same(TODIR / deep, src / deep, label='-u updated an older dest file')

# A negative window compares the exact times
STAMP = 1_600_000_000_000_000_000
SECOND = 1_000_000_000
for src_time, dest_time in ((STAMP, STAMP + SECOND),
                            (STAMP + SECOND // 10, STAMP + SECOND // 2),
                            (STAMP + SECOND // 2, STAMP + SECOND // 10)):
    os.utime(src / deep, ns=(src_time, src_time))
    (TODIR / deep).write_text(keep)
    os.utime(TODIR / deep, ns=(dest_time, dest_time))
    times = [os.stat(tree / deep).st_mtime_ns for tree in (src, TODIR)]
    # Some filesystems round to a second and protocols below 31 only send seconds
    if times[0] // SECOND == times[1] // SECOND and (forced_protocol() or 31) < 31:
        times = [0, 0]
    run_rsync('-a', '-u', '--modify-window=-1', f'{src}/', f'{TODIR}/')
    kept = (TODIR / deep).read_text() == keep
    if kept != (times[1] > times[0]):
        test_fail(f"-u with a window of -1 {'kept' if kept else 'overwrote'} a destination file "
                  f"{(dest_time - src_time) / SECOND:+}s from the source")

rmtree(src)
rmtree(TODIR)
makepath(src, TODIR)
(src / 'foo').write_text("regular source file\n")
os.symlink('/should/not/exist', TODIR / 'foo')
st = os.stat(src / 'foo')
os.utime(TODIR / 'foo', (st.st_atime, st.st_mtime + 100),
         follow_symlinks=False)
run_rsync('-a', '-u', f'{src}/', f'{TODIR}/')
if os.path.islink(TODIR / 'foo'):
    test_fail("-u skipped a source file over a newer destination symlink")
assert_same(TODIR / 'foo', src / 'foo',
            label='-u replaced a newer dest symlink with a regular file')

rmtree(src)
rmtree(TODIR)
makepath(src / 'd1' / 'd2' / 'd3')
(src / deep).write_text("now a regular file\n")
makepath(TODIR / 'd1' / 'd2' / 'd3' / 'f3')
(TODIR / 'd1' / 'd2' / 'd3' / 'f3' / 'occupant').write_text("blocker\n")

proc = run_rsync('-a', f'{src}/', f'{TODIR}/', check=False)
if proc.returncode == 0 and (TODIR / deep).is_file():
    test_fail("a non-empty directory was replaced by a file without --force")

run_rsync('-a', '--force', f'{src}/', f'{TODIR}/')
if not (TODIR / deep).is_file():
    test_fail("--force did not replace the directory with the file at depth")
assert_same(TODIR / deep, src / deep, label='--force replacement content')

print("update: -u keeps newer dest / updates older; --force replaces a dir at depth")
