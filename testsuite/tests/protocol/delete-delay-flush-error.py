#!/usr/bin/python3

# A failed write of the --delete-delay temp file must not leave the
# extraneous files in place while rsync exits 0.

import resource
import signal
import subprocess
from harness.environment import FROMDIR, TODIR
from harness.filesystem import makepath, rmtree
from harness.results import test_fail
from harness.rsync import rsync_argv
from harness import metadata

metadata(transports={'pipe'})

src = FROMDIR
dest = TODIR
rmtree(src)
rmtree(dest)
makepath(src)
makepath(dest)

(src / 'keep').write_text('k\n')
# More names than the delete-delay buffer holds, so it is flushed.
for i in range(200):
    (dest / (f'del{i:03d}-' + 'n' * 240)).write_text('old\n')


def limit_file_size():
    # Writes past 8 KiB fail with EFBIG, like a full disk.
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (8192, 8192))


r = subprocess.run(rsync_argv('-r', '--delete-delay', f'{src}/', f'{dest}/'),
                   capture_output=True, text=True, preexec_fn=limit_file_size)
left = [q.name for q in dest.iterdir() if q.name.startswith('del')]
if left and r.returncode == 0:
    test_fail(f'{len(left)} extraneous files left but rsync exited 0: {r.stderr.strip()[:200]}')
if r.returncode not in (0, 23):
    test_fail(f'unexpected exit code {r.returncode}: {r.stderr.strip()[:200]}')
print('delete-delay flush error verified')
