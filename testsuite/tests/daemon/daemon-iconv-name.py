#!/usr/bin/env python3

import os

from harness import TestContext, requires, run
from harness.daemon import start_test_daemon
from harness.daemon_config import write_daemon_conf
from harness.results import test_fail, test_skipped
from harness.rsync import run_rsync

DAEMON_PORT = 12928

@requires(features={'daemon', 'iconv'}, transports={'pipe', 'tcp'}, mutates={'filesystem', 'process', 'socket'},
          tags={'daemon', 'regression'})
def test(context: TestContext):
    source, destination, local = context.source, context.destination, context.scratch / 'local'
    for path in (source, destination):
        path.mkdir()
    # ISO-8859-1 has no euro sign. Some systems refuse to convert it and others
    # replace it, but a daemon must do the same as a local copy
    for name in ('plain', 'euro-\u20ac'):
        (source / name).write_text('data\n')
    expected = run_rsync('-r', '--iconv=UTF-8,ISO-8859-1', f'{source}/', f'{local}/',
                         check=False, capture_output=True)
    if expected.returncode not in (0, 23):
        test_skipped('rsync has no working --iconv support', capability='iconv')
    url = start_test_daemon(write_daemon_conf([
        ('module', {'path': destination, 'read only': 'no', 'charset': 'ISO-8859-1'})]), DAEMON_PORT)
    result = run_rsync('-r', '--iconv=UTF-8', f'{source}/', f'{url}module/', check=False, capture_output=True)
    files, expected_files = sorted(os.listdir(destination)), sorted(os.listdir(local))
    if result.returncode != expected.returncode or files != expected_files or 'plain' not in files:
        test_fail(f'the daemon has {files}, exit {result.returncode}, but a local copy has {expected_files}, '
                  f'exit {expected.returncode}: {result.stderr}')

if __name__ == '__main__':
    run(test)
