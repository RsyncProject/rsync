#!/usr/bin/env python3

import os
import shutil
import subprocess
import sys
import time

from harness import TestContext, requires, run
from harness.results import test_fail
from harness.rsync import rsh_cmd, rsync_argv, rsync_path_arg, run_rsync

# Passes on some of the data and then acts like a lost connection: the remote
# rsync hears nothing until "release" exists
LOSE_CONNECTION = '''
import os, subprocess, sys, threading, time
base = sys.argv[1]
server = subprocess.Popen(' '.join(sys.argv[3:]), shell=True, start_new_session=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE)

def forward():
    while True:
        data = os.read(server.stdout.fileno(), 65536)
        if not data:
            return
        try:
            os.write(1, data)
        except OSError:
            pass

threading.Thread(target=forward, daemon=True).start()
left = 300000
while left:
    data = os.read(0, min(left, 65536))
    if not data:
        sys.exit('the client ended early')
    os.write(server.stdin.fileno(), data)
    left -= len(data)
open(base + '/lost', 'w').close()
while not os.path.exists(base + '/release'):
    time.sleep(.02)
server.stdin.close()
server.wait()
os.rename(base + '/lost', base + '/ended')
'''

def wait_for(path):
    deadline = time.monotonic() + 30
    while not path.exists():
        if time.monotonic() > deadline:
            test_fail(f'{path.name}: timed out')
        time.sleep(.02)

@requires(features={'remote-shell'}, transports={'pipe'}, mutates={'filesystem', 'process'},
          tags={'transfer', 'regression'})
def test(context: TestContext):
    data, destination = os.urandom(1000000), context.destination / 'file'
    context.source.write_bytes(data)
    (context.scratch / 'lose').write_text(LOSE_CONNECTION)
    options = ('--partial', f'--rsync-path={rsync_path_arg()}', str(context.source), f'localhost:{destination}')

    for old, finish in ((None, True), (b'old\n', True), (b'old\n', False)):
        shutil.rmtree(context.destination, ignore_errors=True)
        context.destination.mkdir()
        for name in ('ended', 'release'):
            if (context.scratch / name).exists():
                (context.scratch / name).unlink()
        if old:
            destination.write_bytes(old)
        client = subprocess.Popen(rsync_argv(
            '-e', f'{sys.executable} {context.scratch}/lose {context.scratch}', *options),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        wait_for(context.scratch / 'lost')
        client.kill()
        client.wait()
        if finish:
            run_rsync('-e', rsh_cmd(), *options)
        (context.scratch / 'release').touch()
        wait_for(context.scratch / 'ended')

        result = destination.read_bytes()
        if finish and result != data:
            test_fail(f'the first rsync replaced the finished file with {len(result)} bytes')
        if not finish and not (len(old) < len(result) < len(data) and data.startswith(result)):
            test_fail(f'the partial file was not kept: {len(result)} bytes')
        if os.listdir(context.destination) != ['file']:
            test_fail(f'files were left behind: {os.listdir(context.destination)}')

if __name__ == '__main__':
    run(test)
