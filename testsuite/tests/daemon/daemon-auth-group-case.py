#!/usr/bin/env python3

import grp
import os
import pwd
import subprocess

from harness import TestContext, requires, run
from harness.daemon import start_test_daemon
from harness.daemon_config import write_daemon_conf
from harness.environment import SCRATCHDIR
from harness.filesystem import write_text_file
from harness.results import test_fail, test_skipped
from harness.rsync import rsync_argv


@requires(features={'linux_interpose'}, transports={'pipe', 'tcp'}, mutates={'filesystem', 'process', 'socket'}, tags={'authentication', 'daemon'})
def test(context: TestContext):
    entry = pwd.getpwuid(os.geteuid())
    user, group = entry.pw_name, grp.getgrgid(entry.pw_gid).gr_name
    alias = user.upper()
    virtual = f'rsync-virtual-{os.getpid()}'
    if alias == user:
        test_skipped(f'user name {user!r} has no lowercase letters')
    try:
        pwd.getpwnam(virtual)
    except KeyError:
        pass
    else:
        test_skipped(f'virtual name {virtual!r} exists on this system')
    library = SCRATCHDIR / 'getpwnam-nocase.so'
    fixture = context.repository / 'testsuite/fixtures/getpwnam-nocase.c'
    build = subprocess.run(['cc', '-shared', '-fPIC', '-o', str(library), str(fixture), '-ldl'], capture_output=True, text=True)
    if build.returncode:
        test_fail(f'cannot build getpwnam hook: {build.stderr}')
    module = SCRATCHDIR / 'module'
    module.mkdir()
    marker = SCRATCHDIR / 'getpwnam'
    password = write_text_file(SCRATCHDIR / 'password', 'gpass\n', 0o600)
    options = {'path': str(module), 'use chroot': 'no', 'strict modes': 'no',
               'secrets file': str(write_text_file(SCRATCHDIR / 'secrets',
                                                   f'@{group}:gpass\n{alias}:gpass\n'
                                                   f'{virtual}:gpass\n', 0o600))}
    if os.geteuid() == 0:
        options.update(uid=str(os.getuid()), gid=str(os.getgid()))
    config = write_daemon_conf([
        ('open', {**options, 'auth users': f'@{group}'}),
        ('denied', {**options, 'auth users': f'{user}:deny, @{group}'}),
        ('group-denied', {**options, 'auth users': f'@{group}:deny, *'}),
        ('group-ro', {**options, 'read only': 'no',
                      'auth users': f'@{group}:ro, *:rw'}),
        ('direct', {**options, 'auth users': alias}),
    ], name='auth-group-case.conf')
    os.environ.update(LD_PRELOAD=str(library), RSYNC_TEST_GETPWNAM_MARKER=str(marker),
                      RSYNC_TEST_GETPWNAM_ALIAS=alias, RSYNC_TEST_GETPWNAM_REAL=user)
    url = start_test_daemon(config, 12948)
    for name, target, allowed in ((user, 'open', True), (alias, 'open', False),
                                  (user, 'denied', False), (alias, 'denied', False),
                                  (user, 'group-denied', False),
                                  (alias, 'group-denied', False),
                                  (virtual, 'group-denied', True),
                                  (user, 'group-ro', True), (alias, 'group-ro', False),
                                  (alias, 'direct', True)):
        result = subprocess.run(rsync_argv(f'--password-file={password}',
                                           url.replace('rsync://', f'rsync://{name}@', 1) + f'{target}/'),
                                capture_output=True, text=True)
        if (result.returncode == 0) != allowed:
            test_fail(f'{name}@{target}: expected {"success" if allowed else "auth failure"}, '
                      f'got exit {result.returncode}: {result.stderr}')
    source = SCRATCHDIR / 'payload'
    source.write_text('protected\n', encoding='ascii')
    for name in (user, alias):
        result = subprocess.run(rsync_argv(f'--password-file={password}', str(source),
                                           url.replace('rsync://', f'rsync://{name}@', 1)
                                           + 'group-ro/'),
                                capture_output=True, text=True)
        if result.returncode == 0 or (module / source.name).exists():
            test_fail(f'{name}@group-ro: group read-only rule was bypassed: {result.stderr}')
    if not marker.exists():
        test_fail('getpwnam hook did not fire')


if __name__ == '__main__':
    run(test)
