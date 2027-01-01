#!/usr/bin/env python3
# Test --fuzzy-tree: a missing file may be created from a file found anywhere
# in the destination tree.
#
#  - an identical file (same checksum with -c, else same size and mtime down
#    to non-zero nanoseconds) is copied locally, or hard-linked with
#    with --delete under --fuzzy-tree, with no data transfer;
#  - a moved-and-edited file is used as a read-only delta basis;
#  - an old file, any other link to it, and any backup of it is never
#    modified, whatever the delete mode, and without --delete nothing in the
#    destination is touched (not even permissions);
#  - a basis survives --delete-before/--delete-during until it has been used.

import errno
import fcntl
import os
import random
import re
import shutil
import stat

from harness import metadata
from harness.environment import SCRATCHDIR
from harness.filesystem import makepath, rmtree
from harness.results import test_fail
from harness.rsync import forced_protocol, run_rsync

metadata(transports={'pipe'}, protocols={29, 30, 31, 32, 33},
         mutates={'filesystem', 'process'}, tags={'transfer'})

SRC = SCRATCHDIR / 'ft-src'
DST = SCRATCHDIR / 'ft-dst'
SIZE = 256 * 1024
OLD_MTIME = 1_600_000_000
NSEC = 123_456_789

PROTO = forced_protocol()
TOUCHED_STATS = PROTO is None or PROTO >= 33
# Modified-time nanoseconds are only sent with protocol 31 and later; with an
# older protocol, identical files are only recognised with --checksum.
EXACT = () if PROTO is None or PROTO >= 31 else ('--checksum',)


def data(seed, size=SIZE):
    out = bytearray()
    x = seed * 2654435761 & 0xFFFFFFFF
    while len(out) < size:
        x = (x * 1103515245 + 12345) & 0xFFFFFFFF
        out += x.to_bytes(4, 'little')
    return bytes(out[:size])


def write(path, content, mtime=OLD_MTIME, nsec=NSEC):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    ns = mtime * 1_000_000_000 + nsec
    os.utime(path, ns=(ns, ns))


# The size tier only considers files of at least 32 MiB (FT_MIN_SIZE_TIER);
# the directory and similar tiers files of at least 8 KiB (FT_MIN_NAME_SIZE).
BIG = 33 * 1024 * 1024


def big(seed, size=BIG):
    return random.Random(seed).getrandbits(8 * size).to_bytes(size, 'little')


def edited(content, at=None, patch=b'EDITED-EDITED'):
    at = len(content) // 2 if at is None else at
    return content[:at] + patch + content[at + len(patch):]


def fresh():
    for d in (SRC, DST):
        if d.exists():
            for root, dirs, _ in os.walk(d):
                for name in dirs:
                    os.chmod(os.path.join(root, name), 0o755)
        rmtree(d)
    makepath(SRC, DST)


def rsync(*opts, check=True):
    proc = run_rsync('-a', '--fuzzy-tree', '--info=copy1', '--stats', '-i', *opts,
                     f'{SRC}/', f'{DST}/', check=check, capture_output=True)
    return proc


def literal(proc):
    m = re.search(r'Literal data:\s*([\d,]+)', proc.stdout)
    if not m:
        test_fail(f'no --stats output:\n{proc.stdout}{proc.stderr}')
    return int(m.group(1).replace(',', ''))


def touched(proc):
    m = re.search(r'4 KiB logical blocks touched:\s*([\d,]+)', proc.stdout)
    return int(m.group(1).replace(',', '')) if m else None


def expect(cond, msg, proc=None):
    if not cond:
        extra = f'\n--- stdout:\n{proc.stdout}--- stderr:\n{proc.stderr}' if proc else ''
        test_fail(msg + extra)


def same(a, b):
    return a.read_bytes() == b.read_bytes()


# 1. A renamed directory, no --delete: identical files are copied locally,
#    nothing is sent and the old tree is left alone.
fresh()
for i, name in enumerate(('alpha.iso', 'beta.img', 'gamma.tar')):
    write(SRC / 'newroot/l1/l2' / name, data(i))
    write(DST / 'oldroot/l1/l2' / name, data(i))
p = rsync(*EXACT)
expect(p.stdout.count('found tree basis:') == 3, '1: tree bases not reported', p)
expect('(copy)' in p.stdout and literal(p) == 0, '1: identical files were not copied locally', p)
for name in ('alpha.iso', 'beta.img', 'gamma.tar'):
    expect(same(SRC / 'newroot/l1/l2' / name, DST / 'newroot/l1/l2' / name), f'1: {name} differs')
    expect((DST / 'oldroot/l1/l2' / name).read_bytes() == data(('alpha.iso', 'beta.img', 'gamma.tar').index(name)),
           f'1: old {name} changed')

# 2. Same with --delete: hard-linked (a rename in effect), old names removed.
fresh()
write(SRC / 'new/disk.img', data(1))
write(DST / 'old/disk.img', data(1))
ino = (DST / 'old/disk.img').stat().st_ino
p = rsync('--delete', *EXACT)
expect('(link)' in p.stdout and literal(p) == 0, '2: identical file was not linked', p)
expect((DST / 'new/disk.img').stat().st_ino == ino, '2: new file is not the old inode', p)
expect(not (DST / 'old').exists(), '2: old directory was not deleted', p)
if TOUCHED_STATS:
    expect(touched(p) == 0, '2: data blocks were written for a link', p)

# 2b. A read-only extraneous basis is hard-linked under --delete: the
#     chmod-before-unlink in the delete path used to turn the new name into
#     0644, so the next run reported a spurious .f...p..... change.
for delete in (('--delete',), ('--delete-before',), ('--delete-after',)):
    fresh()
    write(DST / 'old' / 'r.dat', data(3))
    write(SRC / 'new' / 'r.dat', data(3))
    os.chmod(DST / 'old' / 'r.dat', 0o444)
    os.chmod(SRC / 'new' / 'r.dat', 0o444)
    p = rsync(*delete)
    expect('(link)' in p.stdout, f'2b{delete}: read-only basis not linked', p)
    expect((DST / 'new' / 'r.dat').stat().st_mode & 0o777 == 0o444,
           f'2b{delete}: new file mode changed', p)
    p2 = rsync('-n', *delete)
    expect('.f' not in p2.stdout, f'2b{delete}: spurious metadata change', p2)

# 3. Moved and edited (different mtime): a read-only delta basis.
for delete in ((), ('--delete',), ('--delete-before',), ('--delete-delay',), ('--delete-after',)):
    fresh()
    write(DST / 'a-old/report.dat', data(2))
    write(SRC / 'z-new/report.dat', edited(data(2)), mtime=OLD_MTIME + 99)
    p = rsync('--no-whole-file', *delete)
    expect('(delta)' in p.stdout, f'3{delete}: no delta basis', p)
    expect(literal(p) < SIZE // 4, f'3{delete}: delta basis was not used', p)
    expect(same(SRC / 'z-new/report.dat', DST / 'z-new/report.dat'), f'3{delete}: content differs', p)
    if delete:
        expect(not (DST / 'a-old').exists(), f'3{delete}: old file was not deleted', p)
    else:
        expect((DST / 'a-old/report.dat').read_bytes() == data(2), '3: old file changed', p)

# 4. Renamed (and edited) large files: name similarity ignores case and
#    tolerates added or removed prefixes and suffixes; failing that, a file
#    of the same extension and nearly the same size is used.
for old, new in (('isos/linux-distro-1.0.iso', 'isos/linux-distro-latest.iso'),
                 ('docs/unreported.txt', 'docs/Reported-20261201.txt'),
                 ('vm/disk.img', 'other/clone-of-vm.img')):
    fresh()
    content = big(3)
    write(DST / old, content)
    write(SRC / new, edited(content), mtime=OLD_MTIME + 5)
    p = rsync('--no-whole-file', '--delete')
    expect(f'{old} => {new} (delta)' in p.stdout, f'4: {old} not used as a basis for {new}', p)
    expect(literal(p) < BIG // 100, f'4: delta basis was not used for {new}', p)

# 4b. A renamed directory of small edited files: the same names count,
#     unrelated names do not.
fresh()
for i in range(5):
    write(DST / f'proj-old/src/mod{i}.c', data(90 + i, 20000))
    write(SRC / f'proj-new/src/mod{i}.c', edited(data(90 + i, 20000), at=100), mtime=OLD_MTIME + 3)
write(DST / 'proj-old/src/unrelated.c', data(99, 20000))
write(SRC / 'proj-new/src/renamed.c', edited(data(99, 20000), at=100), mtime=OLD_MTIME + 3)
p = rsync('--no-whole-file', '--delete')
expect(p.stdout.count('(delta)') == 5, '4b: same-named small files not used as bases', p)
expect('unrelated.c =>' not in p.stdout, '4b: a small file was matched by a similar name', p)

# 4e. In the file's own directory, at any size (what --fuzzy does): a
#     similar name, then another extension, then the same size and second.
fresh()
write(DST / 'docs/notes-v1.txt', data(100, 3000))
write(SRC / 'docs/notes-v2.txt', edited(data(100, 3000), at=10), mtime=OLD_MTIME + 1)
write(DST / 'docs/readme.txt', data(101, 3000))
write(SRC / 'docs/readme.md', edited(data(101, 3000), at=10), mtime=OLD_MTIME + 1)
write(DST / 'docs/a1b2c3.bin', data(102, 3000), nsec=0)
write(SRC / 'docs/zz-unrelated.bin', edited(data(102, 3000), at=10), nsec=0)
p = rsync('--no-whole-file')
for old, new in (('notes-v1.txt', 'notes-v2.txt'), ('readme.txt', 'readme.md'),
                 ('a1b2c3.bin', 'zz-unrelated.bin')):
    expect(f'docs/{old} => docs/{new} (delta)' in p.stdout, f'4e: {old} not used for {new}', p)
    expect(same(SRC / 'docs' / new, DST / 'docs' / new), f'4e: {new} differs', p)

# 4f. Across directories, the similar tier serves files from 8 KiB up.
fresh()
write(DST / 'a/report-2025.dat', data(103, 16000))
write(SRC / 'b/c/Report-2026.dat', edited(data(103, 16000), at=10), mtime=OLD_MTIME + 1)
write(DST / 'a/memo-2025.dat', data(104, 4000))
write(SRC / 'b/c/memo-2026.dat', edited(data(104, 4000), at=10), mtime=OLD_MTIME + 1)
p = rsync('--no-whole-file')
expect('a/report-2025.dat => b/c/Report-2026.dat (delta)' in p.stdout, '4f: 16 KB file not matched', p)
expect('memo-2026.dat (delta)' not in p.stdout, '4f: a file under 8 KiB was matched across directories', p)

# 4c. A file of the transfer that is already up to date is a basis for a
#     copy of it elsewhere (and is itself left alone); an identical one is
#     copied, never hard-linked to the file that stays.
fresh()
content = big(4)
write(SRC / 'vm/disk.img', content)
write(DST / 'vm/disk.img', content)
write(SRC / 'backup/disk-copy.img', edited(content), mtime=OLD_MTIME + 9)
write(SRC / 'dup/disk.img', content)
p = rsync('--no-whole-file', '--delete', *EXACT)
expect('vm/disk.img => backup/disk-copy.img (delta)' in p.stdout, '4c: up-to-date file not used', p)
expect('vm/disk.img => dup/disk.img (copy)' in p.stdout, '4c: duplicate not copied locally', p)
expect(literal(p) < BIG // 100, '4c: data was sent', p)
expect((DST / 'vm/disk.img').stat().st_nlink == 1 and (DST / 'vm/disk.img').read_bytes() == content,
       '4c: the up-to-date file was linked or changed', p)

# 4d. With --inplace, an identical file is copied, not hard-linked: a later
#     --inplace update would otherwise write through the shared inode.
fresh()
write(SRC / 'new/disk.img', data(5))
write(DST / 'old/disk.img', data(5))
p = rsync('--inplace', '--delete', *EXACT)
expect('(copy)' in p.stdout and '(link)' not in p.stdout, '4d: linked under --inplace', p)

# 5. Other links to the old inode and backups must keep the old content.
for opts in (('--delete',), ('--delete-before',), ('--delete', '--backup',
             f'--backup-dir={SCRATCHDIR}/bak'), ('--delete-before', '--backup'),
             ('--delete', '--max-delete=0')):
    fresh()
    rmtree(SCRATCHDIR / 'bak')
    rmtree(SCRATCHDIR / 'snap')
    write(DST / 'old/r.dat', data(4))
    write(SRC / 'new/r.dat', edited(data(4)), mtime=OLD_MTIME + 7)
    shutil.copytree(DST, SCRATCHDIR / 'snap', copy_function=os.link)
    p = rsync('--no-whole-file', *opts, check=False)
    expect(p.returncode in (0, 25), f'5{opts}: rsync failed', p)
    expect(same(SRC / 'new/r.dat', DST / 'new/r.dat'), f'5{opts}: content differs', p)
    expect((SCRATCHDIR / 'snap/old/r.dat').read_bytes() == data(4),
           f'5{opts}: another hard link to the old file was modified', p)
    for kept in (DST / 'old/r.dat', DST / 'old/r.dat~', SCRATCHDIR / 'bak/old/r.dat'):
        if kept.exists():
            expect(kept.read_bytes() == data(4), f'5{opts}: {kept} was modified', p)

# 6. --checksum with candidates in a directory that is also in the transfer
#    (regression: the checksum used to overwrite neighbouring entries).
fresh()
write(SRC / 'keep/k', b'k')
write(DST / 'keep/k', b'k')
for i in range(1, 9):
    write(SRC / f'new/file{i}.dat', data(10 + i, SIZE + i))
    write(DST / f'keep/old-name-{i}.dat', data(10 + i, SIZE + i), mtime=OLD_MTIME + i)
p = rsync('--checksum', '--delete')
expect(literal(p) == 0, '6: checksum matches were not used', p)
expect(sorted(os.listdir(DST / 'keep')) == ['k'], '6: extraneous files were not all deleted', p)
expect('delete_item' not in p.stderr and '\\#' not in p.stdout, '6: corrupted names', p)

# 7. A whole-second mtime is never enough to adopt content unverified, even
#    with the same name and size (and --size-only does not weaken this).
for opts in ((), ('--size-only',)):
    for new_name in ('payload.bin', 'other.bin'):
        fresh()
        write(DST / 'old/payload.bin', data(20), nsec=0)
        write(SRC / f'new/{new_name}', data(21), nsec=0)
        p = rsync(*opts)
        expect(same(SRC / f'new/{new_name}', DST / f'new/{new_name}'),
               f'7{opts}{new_name}: unrelated file adopted', p)

# 7b. Files stamped with one time (touch -r, cp -p of a batch) share size and
#     nanoseconds: they are only paired without -c when the pairing is
#     unambiguous (same name in the same relative place), else verified.
fresh()
for i, (new, old) in enumerate((('a-latest.iso', 'a-1.0.iso'), ('b-latest.iso', 'b-1.0.iso'),
                                ('c-latest.iso', 'c-1.0.iso'))):
    write(SRC / f'n/{new}', data(70 + i))
    write(DST / f'o/{old}', data(70 + i))
    for d in ('d1', 'd2', 'd3'):
        write(SRC / f'new/{d}/same.dat', data(80 + i * 3 + int(d[1])))
        write(DST / f'old/{d}/same.dat', data(80 + i * 3 + int(d[1])))
p = rsync('--no-whole-file', '--delete')
for f in ('n/a-latest.iso', 'n/b-latest.iso', 'n/c-latest.iso',
          'new/d1/same.dat', 'new/d2/same.dat', 'new/d3/same.dat'):
    expect(same(SRC / f, DST / f), f'7b: {f} paired with the wrong file', p)
if not EXACT:
    expect(len(re.findall(r'^found tree basis: .*\(link\)$', p.stdout, re.M)) == 3,
           '7b: unambiguous pairs were not linked', p)

# 8. Without --delete nothing in the destination is changed, not even modes.
fresh()
write(SRC / 'new/f.bin', data(30))
write(DST / 'old/f.bin', data(30))
write(DST / 'ro-dir/sub/x', b'x')
write(DST / 'ro-file', b'z')
os.chmod(DST / 'ro-file', 0o444)
os.chmod(DST / 'ro-dir/sub', 0o555)
os.chmod(DST / 'ro-dir', 0o555)
p = rsync()
expect(stat.S_IMODE((DST / 'ro-file').stat().st_mode) == 0o444, '8: file mode changed', p)
expect(stat.S_IMODE((DST / 'ro-dir').stat().st_mode) == 0o555, '8: dir mode changed', p)
expect(stat.S_IMODE((DST / 'ro-dir/sub').stat().st_mode) == 0o555, '8: subdir mode changed', p)

# 9. A destination symlink where the source has a directory: nothing is
#    created through it.
fresh()
outside = SCRATCHDIR / 'outside'
rmtree(outside)
outside.mkdir()
write(SRC / 'b/deep/payload.bin', data(40))
write(DST / 'old/payload.bin', data(40))
os.symlink(outside, DST / 'b')
p = rsync()
expect(os.listdir(outside) == [], '9: something was created outside the destination', p)
expect(same(SRC / 'b/deep/payload.bin', DST / 'b/deep/payload.bin'), '9: content differs', p)

# 10. --dry-run creates nothing; the option is not used without the flag.
fresh()
write(SRC / 'new/a.dat', data(50))
write(DST / 'old/a.dat', data(50))
p = rsync('--dry-run', '--delete', *EXACT)
expect('found tree basis' in p.stdout and not (DST / 'new').exists() and (DST / 'old/a.dat').exists(),
       '10: --dry-run changed the destination', p)
p = run_rsync('-a', '--info=copy1', f'{SRC}/', f'{DST}/', capture_output=True)
expect('found tree basis' not in p.stdout, '10: tree basis without --fuzzy-tree', p)

# 11. Option conflicts.
for bad in (('--append',), (f'--write-batch={SCRATCHDIR}/batch',)):
    p = run_rsync('-a', '--fuzzy-tree', *bad, f'{SRC}/', f'{DST}/', check=False, capture_output=True)
    expect(p.returncode != 0 and 'fuzzy-tree' in p.stderr, f'11: {bad[0]} was not rejected', p)

# 12. Reflink cloning, where the scratch filesystem supports it: a delta
#     update only writes the blocks that changed.
FICLONE = 0x40049409
probe_a, probe_b = SCRATCHDIR / 'clone-a', SCRATCHDIR / 'clone-b'
probe_a.write_bytes(data(60, 8192))
can_clone = False
with open(probe_a, 'rb') as a, open(probe_b, 'wb') as b:
    try:
        fcntl.ioctl(b.fileno(), FICLONE, a.fileno())
        can_clone = True
    except OSError as e:
        if e.errno not in (errno.EOPNOTSUPP, errno.EXDEV, errno.EINVAL, errno.ENOTTY, errno.EBADF):
            raise
if can_clone and TOUCHED_STATS:
    size = 4 * 1024 * 1024
    for opts in ((), ('--inplace',)):
        fresh()
        write(DST / 'same-name.bin', data(61, size))
        write(SRC / 'same-name.bin', edited(data(61, size), at=12345), mtime=OLD_MTIME + 1)
        write(DST / 'old/moved.bin', data(62, size))
        write(SRC / 'new/moved.bin', edited(data(62, size), at=54321), mtime=OLD_MTIME + 1)
        p = rsync('--no-whole-file', '--delete', *opts)
        expect(same(SRC / 'same-name.bin', DST / 'same-name.bin')
               and same(SRC / 'new/moved.bin', DST / 'new/moved.bin'), f'12{opts}: content differs', p)
        # With --inplace, the same-named file is updated in place as usual
        # (only changed blocks); the new file starts as a clone.
        expect(touched(p) < (2 * size // 4096) // 10, f'12{opts}: a cloned basis was rewritten', p)
    print('reflink cloning verified')
else:
    print('reflink cloning not available on the scratch filesystem; skipped that part')

# 13. A local copy defaults to --whole-file.  It still uses delta bases (and
#     delta updates of same-named files) where they can be cloned, and
#     otherwise says why it does not; an explicit -W is obeyed.
fresh()
write(DST / 'old/linux-1.0.iso', data(110))
write(SRC / 'new/linux-latest.iso', edited(data(110)), mtime=OLD_MTIME + 1)
write(DST / 'same.img', data(111))
write(SRC / 'same.img', edited(data(111), at=100), mtime=OLD_MTIME + 1)
p = rsync('--info=misc1')
expect(same(SRC / 'new/linux-latest.iso', DST / 'new/linux-latest.iso')
       and same(SRC / 'same.img', DST / 'same.img'), '13: content differs', p)
if can_clone:
    expect('(delta)' in p.stdout and literal(p) < SIZE // 4, '13: no delta where reflinks work', p)
    if TOUCHED_STATS:
        expect(touched(p) < (2 * SIZE // 4096) // 4, '13: delta updates were not cloned', p)
else:
    expect('(delta)' not in p.stdout and 'without an identical match' in p.stdout,
           '13: no notice about unused delta bases', p)
fresh()
write(DST / 'old/linux-1.0.iso', data(110))
write(SRC / 'new/linux-latest.iso', edited(data(110)), mtime=OLD_MTIME + 1)
p = rsync('-W', '--info=misc1')
expect('(delta)' not in p.stdout and 'without an identical match' not in p.stdout,
       '13: an explicit --whole-file was not obeyed quietly', p)

# 14. A delta basis with the same size and mtime second (a whole-second
#     mtime, or a timestamp shared with other files) that a --delete option
#     removes is verified block by block and hard-linked if it holds the
#     same data: nothing is written.  A local copy does this too, without
#     reflinks.  A basis that differs is written out as usual.
def nlink(path):
    return os.lstat(path).st_nlink


for opts in ((), ('--no-whole-file',)):
    fresh()
    for i, name in enumerate(('a.bin', 'b.bin', 'c.bin')):
        write(SRC / f'new/{name}', data(120 + i), nsec=0)
    write(DST / 'old/a.bin', data(120), nsec=0)                      # same data
    write(DST / 'old/b-renamed.bin', data(121), nsec=0)              # renamed too
    write(DST / 'old/c.bin', edited(data(122), at=200000), nsec=0)   # differs
    p = rsync('--delete', *opts)
    for name in ('a.bin', 'b.bin', 'c.bin'):
        expect(same(SRC / f'new/{name}', DST / f'new/{name}'), f'14{opts}: {name} differs', p)
        expect(nlink(DST / f'new/{name}') == 1, f'14{opts}: {name} still shares its inode', p)
    expect(not (DST / 'old').exists(), f'14{opts}: old names were not deleted', p)
    if can_clone:
        continue    # a basis that can be cloned is cloned instead (section 12)
    for name in ('a.bin', 'b.bin'):
        expect(re.search(rf'^verified tree basis: .* => new/{name} \(link\)$', p.stdout, re.M),
               f'14{opts}: {name} was not verified and linked', p)
    expect(not re.search(r'^verified tree basis: .* => new/c\.bin', p.stdout, re.M),
           f'14{opts}: a different basis was linked', p)
    if TOUCHED_STATS:
        expect(touched(p) == SIZE // 4096, f'14{opts}: verified files were written', p)

# Without --delete the old name stays, so a local copy sends the file whole.
fresh()
write(SRC / 'new/a.bin', data(120), nsec=0)
write(DST / 'old/a.bin', data(120), nsec=0)
p = rsync()
expect(same(SRC / 'new/a.bin', DST / 'new/a.bin') and (DST / 'old/a.bin').exists(),
       '14: no-delete copy is wrong', p)
expect('verified tree basis' not in p.stdout and nlink(DST / 'new/a.bin') == 1,
       '14: a basis that stays was linked', p)

# The generator's local copies are counted with the receiver's writes.
if TOUCHED_STATS and not can_clone:
    fresh()
    write(SRC / 'new/a.bin', data(130))
    write(DST / 'old/a.bin', data(130))
    p = rsync(*EXACT)
    expect('(copy)' in p.stdout and touched(p) == SIZE // 4096,
           '14: a local copy was not counted', p)

print('fuzzy-tree: links, copies, delta bases, deferral and safety verified')
