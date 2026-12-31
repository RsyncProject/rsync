#!/usr/bin/env python3

import subprocess

from harness.environment import SCRATCHDIR
from harness.filesystem import rmtree
from harness.mutation import build_patched_rsync
from harness.results import test_fail
from harness.rsync import rsync_argv_for
from harness import metadata

metadata(features={'native_build'}, transports={'pipe'},
         mutates={'filesystem', 'process'}, tags={'regression', 'transfer'})

# The receiver checks for SIGUSR2, then calls poll().  Hold it between the two
# until the signal has come, so that every run meets the race.  The generator
# sends it once the receiver has answered the first goodbye, so hold only the
# read after that, and only when there is nothing left to write.
LAST_READ = '''				write_int(f_out, NDX_DONE);
			}
'''
BEFORE_POLL = '''				timeout = 0; /* The normal message pass below already has input. */
		}
'''
HOLD = '''		while (in_last_read && !out && !got_sigusr2)
			msleep(1);
'''
FLAG = 'volatile sig_atomic_t got_sigusr2'

probe_rsync = build_patched_rsync('receiver-wrapup-signal-rsync', [
    ('main.c', LAST_READ, LAST_READ + '			in_last_read = am_receiver;\n'),
    ('main.c', f'extern {FLAG};\n', f'extern {FLAG};\nint in_last_read = 0;\n'),
    ('io.c', f'{FLAG} = 0;', f'extern int in_last_read;\n{FLAG} = 0;'),
    ('io.c', BEFORE_POLL, BEFORE_POLL + HOLD),
])

base = SCRATCHDIR / 'receiver-wrapup-signal'
src = base / 'src'
dest = base / 'dest'
rmtree(base)
src.mkdir(parents=True)
(src / 'file').write_text('content\n')

try:
    # A missed signal costs SELECT_TIMEOUT, 60 seconds.
    result = subprocess.run(
        rsync_argv_for(probe_rsync, '-a', f'{src}/', f'{dest}/'),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
    )
except subprocess.TimeoutExpired:
    test_fail('the receiver slept through the SIGUSR2 that ends the transfer')
if result.returncode != 0 or (dest / 'file').read_text() != 'content\n':
    test_fail(f'transfer failed (rc={result.returncode}): {result.stderr!r}')

print('receiver-wrapup-signal: a SIGUSR2 just before poll() ends the wait')
