#!/usr/bin/env python3

import subprocess

from harness import TestContext, requires, run
from harness.daemon import start_test_daemon
from harness.daemon_config import write_daemon_conf
from harness.results import test_fail
from harness.rsync import run_rsync

DAEMON_PORT = 12924

# --read-batch refuses these options, so the script must not have them
@requires(features={'batch', 'daemon'}, transports={'pipe', 'tcp'}, mutates={'filesystem', 'process', 'socket'},
          tags={'daemon', 'transfer', 'regression'})
def test(context: TestContext):
    source, destination = context.source, context.destination
    module, batch, password = context.scratch / 'module', context.scratch / 'batch', context.scratch / 'password'
    for path in (source, destination, module):
        path.mkdir()
    password.write_text('secret\n')
    password.chmod(0o600)
    url = start_test_daemon(write_daemon_conf([('module', {'path': module, 'read only': 'no'})]), DAEMON_PORT)
    for options in ((f'--password-file={password}', '--contimeout=10', '--remove-source-files'),
                    ('--password-file', str(password), '--contimeout', '10', '--remove-sent-files')):
        (source / 'file').write_text(f'{options}\n')
        run_rsync('-a', f'--write-batch={batch}', *options, f'{source}/', f'{url}module/')
        result = subprocess.run(['sh', f'{batch}.sh', str(destination)], capture_output=True, text=True)
        if result.returncode or (destination / 'file').read_text() != f'{options}\n':
            test_fail(f'{options}: the script failed with exit {result.returncode}: {result.stderr}')

if __name__ == '__main__':
    run(test)
