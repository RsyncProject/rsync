#!/usr/bin/env python3

import errno
import fcntl
import os
import struct
import sys
import time

from harness.environment import FROMDIR, TODIR, TMPDIR
from harness.filesystem import (allocated_size, assert_mode, assert_not_hardlinked,
                                assert_same, makepath, rmtree)
from harness.results import test_fail, test_skipped
from harness.rsync import rsh_cmd, rsync_path_arg, run_rsync
from harness import metadata

metadata(features={'alt-dest'}, transports={'pipe'}, min_peer='4.0.0',
         mutates={'filesystem'}, tags={'transfer'})

FICLONE = 0x40049409  # Linux _IOW(0x94, 9, int)
FIEMAP = 0xC020660B
FIEMAP_EXTENT_SIZE = 56

SIZE = 1024 * 1024


def physical_extents(path):
    """(physical start, length) pairs reported by Linux FIEMAP, or None."""
    if not sys.platform.startswith('linux'):
        return None
    header = struct.pack('<QQIIII', 0, 0xFFFFFFFFFFFFFFFF, 0, 0, 256, 0)
    request = bytearray(header + bytes(256 * FIEMAP_EXTENT_SIZE))
    fd = os.open(path, os.O_RDONLY)
    try:
        fcntl.ioctl(fd, FIEMAP, request, True)
    except OSError:
        return None
    finally:
        os.close(fd)
    mapped = struct.unpack_from('<I', request, 20)[0]
    extents = []
    for index in range(mapped):
        offset = 32 + index * FIEMAP_EXTENT_SIZE
        physical = struct.unpack_from('<Q', request, offset + 8)[0]
        length = struct.unpack_from('<Q', request, offset + 16)[0]
        extents.append((physical, length))
    return extents


def shares_extents(first, second) -> bool:
    first_extents = physical_extents(first)
    second_extents = physical_extents(second)
    if first_extents is None or second_extents is None:
        return False
    for first_start, first_length in first_extents:
        first_end = first_start + first_length
        for second_start, second_length in second_extents:
            second_end = second_start + second_length
            if max(first_start, second_start) < min(first_end, second_end):
                return True
    return False


def scratch_can_reflink():
    """Probe whether the scratch filesystem supports FICLONE cloning."""
    probe_src = TMPDIR / 'reflink-probe-src'
    probe_dst = TMPDIR / 'reflink-probe-dst'
    try:
        probe_src.write_bytes(b'probe')
        fd_r = os.open(probe_src, os.O_RDONLY)
        try:
            fd_w = os.open(probe_dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                fcntl.ioctl(fd_w, FICLONE, fd_r)
                return True
            except OSError as exc:
                if exc.errno in (errno.EOPNOTSUPP, errno.ENOTTY, errno.EINVAL,
                                 errno.ENOSYS, errno.EXDEV, errno.EPERM):
                    return False
                return False
            finally:
                os.close(fd_w)
        finally:
            os.close(fd_r)
    except OSError:
        return False
    finally:
        for probe in (probe_src, probe_dst):
            try:
                os.unlink(probe)
            except OSError:
                pass


CAN_REFLINK = scratch_can_reflink()

src = FROMDIR
prior = TMPDIR / 'prior'
dest = TODIR

# A deterministic, non-compressible megabyte so extents really exist.
data = bytes(bytearray((index * 31 + 7) % 256 for index in range(SIZE)))

rmtree(src)
rmtree(prior)
rmtree(dest)
makepath(src)

(src / 'data1').write_bytes(data)

# Initial backup generation: a plain full copy.
run_rsync('-a', f'{src}/', f'{prior}/')

# Second generation with --reflink-dest into a fresh dest, using a relative
# basis dir the way incremental-backup scripts do.
run_rsync('-a', '--reflink-dest=../prior', f'{src}/', f'{dest}/')

assert_same(dest / 'data1', src / 'data1', label='cloned content')
assert_not_hardlinked(dest / 'data1', prior / 'data1', label='clone is independent')

src_mtime_ns = os.stat(src / 'data1').st_mtime_ns
dest_mtime_ns = os.stat(dest / 'data1').st_mtime_ns
if dest_mtime_ns != src_mtime_ns:
    test_fail(f"clone mtime {dest_mtime_ns} != source mtime {src_mtime_ns}")

if CAN_REFLINK:
    if not shares_extents(dest / 'data1', prior / 'data1'):
        test_fail("--reflink-dest did not share any extents with the basis file")
else:
    # Unsupported filesystem: the copy fallback must still produce a correct,
    # fully allocated independent file.
    assert_same(dest / 'data1', src / 'data1', label='fallback copy content')
    if allocated_size(dest / 'data1') < SIZE:
        test_fail(f"fallback copy is not fully allocated "
                  f"({allocated_size(dest / 'data1')} < {SIZE})")

# Same content and mtime but different permissions: a clone does not share
# metadata with the basis, so the file must still be cloned where --link-dest
# could only copy, and the result must carry the source permissions.
(src / 'data2').write_bytes(data)
now = time.time() - 100
os.utime(src / 'data2', (now, now))
os.chmod(src / 'data2', 0o600)

run_rsync('-a', f'{src}/', f'{prior}/')
os.chmod(prior / 'data2', 0o644)

rmtree(dest)
run_rsync('-a', '--reflink-dest=../prior', f'{src}/', f'{dest}/')

assert_same(dest / 'data2', src / 'data2', label='attrs-differ clone content')
assert_mode(dest / 'data2', 0o600, label='attrs-differ clone mode')
assert_not_hardlinked(dest / 'data2', prior / 'data2', label='attrs-differ independence')
if CAN_REFLINK and not shares_extents(dest / 'data2', prior / 'data2'):
    test_fail("attrs-differ file was copied, not cloned")

# A pre-existing correct destination gets replaced by a clone on a re-run,
# mirroring --link-dest's space-sharing replacement.
run_rsync('-a', '--reflink-dest=../prior', f'{src}/', f'{dest}/')
assert_same(dest / 'data1', src / 'data1', label='re-run content')
assert_not_hardlinked(dest / 'data1', prior / 'data1', label='re-run independence')
if CAN_REFLINK and not shares_extents(dest / 'data1', prior / 'data1'):
    test_fail("re-run did not re-clone the existing destination")

# A sparse file keeps its holes through the clone without needing --sparse.
sparse_src = src / 'sparse'
with open(sparse_src, 'wb') as holey:
    holey.write(b'head')
    holey.seek(SIZE - 4)
    holey.write(b'tail')
run_rsync('-a', '-S', f'{src}/', f'{prior}/')

rmtree(dest)
run_rsync('-a', '--reflink-dest=../prior', f'{src}/', f'{dest}/')
assert_same(dest / 'sparse', src / 'sparse', label='sparse clone content')
if CAN_REFLINK and allocated_size(dest / 'sparse') >= SIZE:
    test_fail(f"sparse clone lost its holes (allocated {allocated_size(dest / 'sparse')})")

# --partial-dir must not disturb clones: a cloned file and a freshly
# transferred file both land correctly.
(src / 'data3').write_bytes(b'late-addition' * 1000)
os.utime(src / 'data3', (now, now))
os.chmod(src / 'data3', 0o644)
rmtree(dest)
run_rsync('-a', '--partial-dir=../partial', '--reflink-dest=../prior', f'{src}/', f'{dest}/')
assert_same(dest / 'data1', src / 'data1', label='partial-dir clone content')
assert_same(dest / 'data3', src / 'data3', label='partial-dir transfer content')
assert_not_hardlinked(dest / 'data1', prior / 'data1', label='partial-dir independence')
if CAN_REFLINK and not shares_extents(dest / 'data1', prior / 'data1'):
    test_fail("--partial-dir run copied instead of cloning")

# --inplace must not break the clone path: a clone still lands atomically.
rmtree(dest)
run_rsync('-a', '--inplace', '--reflink-dest=../prior', f'{src}/', f'{dest}/')
assert_same(dest / 'data1', src / 'data1', label='inplace-combo clone content')
assert_not_hardlinked(dest / 'data1', prior / 'data1', label='inplace-combo independence')
if CAN_REFLINK and not shares_extents(dest / 'data1', prior / 'data1'):
    test_fail("--inplace run copied instead of cloning")

# -H: files hardlinked to each other in the source stay hardlinked to each
# other in the destination while their data is cloned from the basis.
hdata = bytes(bytearray((index * 17 + 3) % 256 for index in range(256 * 1024)))
(src / 'hl_a').write_bytes(hdata)
os.link(src / 'hl_a', src / 'hl_b')
run_rsync('-aH', f'{src}/', f'{prior}/')
rmtree(dest)
run_rsync('-aH', '--reflink-dest=../prior', f'{src}/', f'{dest}/')
assert_same(dest / 'hl_a', src / 'hl_a', label='-H clone content')
if os.stat(dest / 'hl_a').st_ino != os.stat(dest / 'hl_b').st_ino:
    test_fail("-H pair lost its hardlink inside the destination")
assert_not_hardlinked(dest / 'hl_a', prior / 'hl_a', label='-H independence')
if CAN_REFLINK and not shares_extents(dest / 'hl_a', prior / 'hl_a'):
    test_fail("-H pair was copied, not cloned")
os.unlink(src / 'hl_a')
os.unlink(src / 'hl_b')

# --checksum: a basis whose content matches but whose mtime differs still
# clones, and the clone carries the source mtime.
cdata = bytes(bytearray((index * 11 + 1) % 256 for index in range(128 * 1024)))
(src / 'cfile').write_bytes(cdata)
(prior / 'cfile').write_bytes(cdata)
os.utime(src / 'cfile', (now - 500, now - 500))
os.utime(prior / 'cfile', (now + 500, now + 500))
rmtree(dest)
run_rsync('-ac', '--reflink-dest=../prior', f'{src}/', f'{dest}/')
assert_same(dest / 'cfile', src / 'cfile', label='checksum clone content')
cfile_mtime = os.stat(dest / 'cfile').st_mtime
if abs(cfile_mtime - (now - 500)) > 1.0:
    test_fail(f"checksum clone mtime {cfile_mtime} != source mtime {now - 500}")
if CAN_REFLINK and not shares_extents(dest / 'cfile', prior / 'cfile'):
    test_fail("checksum-matched file was copied, not cloned")

# The remote-shell path: the receiver parses --reflink-dest itself.
SSH = rsh_cmd()
rmtree(dest)
run_rsync('-ave', SSH, f'--rsync-path={rsync_path_arg()}',
          '--reflink-dest=../prior', f'{src}/', f'localhost:{dest}/')
assert_same(dest / 'data1', src / 'data1', label='remote clone content')
assert_not_hardlinked(dest / 'data1', prior / 'data1', label='remote independence')
if CAN_REFLINK and not shares_extents(dest / 'data1', prior / 'data1'):
    test_fail("remote transfer copied instead of cloning")

flavour = 'clone' if CAN_REFLINK else 'copy-fallback'
print(f"reflink-dest: content, attrs, sparse, partial-dir and remote paths correct ({flavour} on this fs)")
