#!/usr/bin/env python3

import os
import shutil

from harness import TestContext, requires, run
from harness.daemon import start_test_daemon
from harness.daemon_config import write_daemon_conf
from harness.results import test_fail, test_skipped
from harness.rsync import run_rsync

DAEMON_PORT = 12927

@requires(features={'daemon', 'dac_restriction', 'nonroot', 'protocol_30'}, transports={'pipe', 'tcp'},
          mutates={'filesystem', 'process', 'socket'}, tags={'daemon', 'regression'})
def test(context: TestContext):
    source, destination = context.source, context.destination
    source.mkdir()
    (source / 'unreadable').write_text('data\n')
    (source / 'unreadable').chmod(0)
    if os.access(source / 'unreadable', os.R_OK):
        test_skipped('this user can read every file', capability='dac_restriction')
    url = start_test_daemon(write_daemon_conf([
        ('normal', {'path': source}), ('ignore', {'path': source, 'ignore errors': 'yes'})]), DAEMON_PORT)
    for module, deletes in (('normal', False), ('ignore', True)):
        shutil.rmtree(destination, ignore_errors=True)
        destination.mkdir()
        (destination / 'old').write_text('old\n')
        result = run_rsync('-r', '--delete-after', f'{url}{module}/', f'{destination}/',
                           check=False, capture_output=True)
        if result.returncode != 23 or (destination / 'old').exists() == deletes:
            test_fail(f'{module}: exit {result.returncode}, left {os.listdir(destination)}: {result.stderr}')

if __name__ == '__main__':
    run(test)
