#!/usr/bin/env python3

from harness import TestContext, requires, run
from harness.daemon import start_test_daemon
from harness.environment import RSYNC_PEER
from harness.results import test_fail
from harness.rsync import run_rsync

DAEMON_PORT = 12925

@requires(features={'daemon'}, transports={'pipe', 'tcp'}, mutates={'filesystem', 'process', 'socket'},
          tags={'configuration', 'daemon', 'regression'})
def test(context: TestContext):
    def module(name):
        return f'[{name}]\npath = {context.scratch}\n'

    include = context.scratch / 'include'
    include.mkdir()
    (context.scratch / 'first.conf').write_text(module('first'))
    for name in ('second', 'third'):
        (include / f'{name}.conf').write_text(module(name))
    config = context.scratch / 'rsyncd.conf'
    config.write_text(f'use chroot = no\npid file = {context.scratch}/pid\nlog file = {context.scratch}/log\n'
                      f'&include {context.scratch}/first.conf\n&include {include}\n{module("fourth")}')
    url = start_test_daemon(config, DAEMON_PORT, f'{RSYNC_PEER} --dparam=comment=given')
    modules = [line.split() for line in run_rsync(url, capture_output=True).stdout.splitlines()]
    if modules != [[name, 'given'] for name in ('first', 'second', 'third', 'fourth')]:
        test_fail(f'--dparam did not reach every module: {modules}')

if __name__ == '__main__':
    run(test)
