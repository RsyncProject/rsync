#!/usr/bin/env python3

from harness import TestContext, requires, run
from harness.daemon import claim_free_port, start_rsyncd
from harness.results import test_fail

DAEMON_PORT = 12926

# A daemon reads only the global parameters before it starts to listen
@requires(features={'daemon', 'tcp'}, transports={'tcp'}, mutates={'filesystem', 'process', 'socket'},
          tags={'configuration', 'daemon', 'regression'})
def test(context: TestContext):
    pid, log = context.scratch / 'pid', context.scratch / 'log'
    config = context.scratch / 'rsyncd.conf'
    config.write_text(f'use chroot = no\n[global]\npid file = {pid}\n[ Global ]\nlog file = {log}\n'
                      f'[module]\npath = {context.scratch}\n')
    daemon = start_rsyncd(config, claim_free_port(DAEMON_PORT))
    if not pid.exists() or int(pid.read_text()) != daemon.pid:
        test_fail('the daemon ignored the pid file in the [global] section')
    if not log.exists() or 'starting' not in log.read_text():
        test_fail('the daemon ignored the log file in the second [global] section')

if __name__ == '__main__':
    run(test)
