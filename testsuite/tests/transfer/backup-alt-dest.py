#!/usr/bin/env python3

import os
import shutil
import tempfile

from harness.environment import SCRATCHDIR
from harness.filesystem import assert_not_exists, makepath, rmtree, unlink_if_exists
from harness.results import test_fail
from harness.rsync import run_rsync
from harness import metadata

metadata(transports={'pipe'})

base = SCRATCHDIR / 'backup-alt-dest'
src, ref, dest, bak = (base / name for name in ('src', 'ref', 'dest', 'bak'))

for option in ('link', 'compare', 'copy'):
    for args, backup in ((['--backup'], dest / 'sub' / 'file~'),
                         (['--backup', f'--backup-dir={bak}'], bak / 'sub' / 'file')):
        label = f"--{option}-dest {' '.join(args)}"
        rmtree(base)
        makepath(src / 'sub', ref / 'sub', dest / 'sub')
        (src / 'sub' / 'file').write_text('new\n')
        shutil.copy2(src / 'sub' / 'file', ref / 'sub' / 'file')
        target = dest / 'sub' / 'file'
        target.write_text('only copy\n')
        os.utime(target, (1_600_000_000, 1_600_000_000))

        cmd = ['-a', *args, f'--{option}-dest={ref}', f'{src}/', f'{dest}/']
        run_rsync(*cmd)
        if not backup.is_file() or backup.read_text() != 'only copy\n':
            test_fail(f'{label}: the replaced file was not backed up')
        if option == 'compare':
            assert_not_exists(target, label=label)
        elif target.read_text() != 'new\n':
            test_fail(f'{label}: the destination file was not updated')
        if option == 'link' and not target.samefile(ref / 'sub' / 'file'):
            test_fail(f'{label}: the destination file is not linked to the basis')

        # Nothing is replaced in the second run, so nothing may be backed up.
        backup.unlink()
        run_rsync(*cmd)
        assert_not_exists(backup, label=f'{label}: unchanged file')

        # A separate copy of the basis file is what remains after a hard link
        # failed. It passes the quick check, so an older backup must survive.
        unlink_if_exists(target)
        shutil.copy2(ref / 'sub' / 'file', target)
        backup.write_text('only copy\n')
        run_rsync(*cmd)
        if backup.read_text() != 'only copy\n':
            test_fail(f'{label}: an unchanged file replaced the older backup')

# With the basis on another filesystem the hard link really fails and the file
# is copied in every run. This part only runs where there is such a filesystem.
device = os.stat(SCRATCHDIR).st_dev
other = next((path for path in ('/dev/shm', os.environ.get('TMPDIR', '/tmp'))
              if os.path.isdir(path) and os.access(path, os.W_OK | os.X_OK)
              and os.stat(path).st_dev != device), None)
if other:
    with tempfile.TemporaryDirectory(prefix='rsync-alt-dest-', dir=other) as far:
        for args, backup in ((['--backup'], dest / 'sub' / 'file~'),
                             (['--backup', f'--backup-dir={bak}'], bak / 'sub' / 'file')):
            label = f"--link-dest on another filesystem {' '.join(args)}"
            basis = os.path.join(far, 'ref')
            rmtree(base)
            rmtree(basis)
            makepath(src / 'sub', dest / 'sub')
            (src / 'sub' / 'file').write_text('new\n')
            shutil.copytree(src, basis)
            target = dest / 'sub' / 'file'
            target.write_text('only copy\n')
            os.utime(target, (1_600_000_000, 1_600_000_000))
            for run in range(1, 4):
                run_rsync('-a', *args, f'--link-dest={basis}', f'{src}/', f'{dest}/')
                if target.read_text() != 'new\n':
                    test_fail(f'{label}: run {run} did not update the destination file')
                if not backup.is_file() or backup.read_text() != 'only copy\n':
                    test_fail(f'{label}: the backup is wrong after run {run}')
else:
    print('no second filesystem: not testing a hard link that fails')

print('backups are made for files replaced or removed for an alternate basis')
