#!/usr/bin/env python3

import os
import shutil

from harness.environment import SCRATCHDIR
from harness.filesystem import assert_not_exists, makepath, rmtree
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

print('backups are made for files replaced or removed for an alternate basis')
