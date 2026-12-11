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


@requires(features={'linux_interpose'}, transports={'pipe', 'tcp'},
          mutates={'filesystem', 'process', 'socket'},
          tags={'authentication', 'daemon'})
def test(context: TestContext):
    account = pwd.getpwuid(os.geteuid())
    primary = grp.getgrgid(account.pw_gid)
    secondary = next((group for group in grp.getgrall()
                      if group.gr_gid != primary.gr_gid), None)
    if secondary is None:
        test_skipped('no second group is available for a shared-UID account')
    alias = f'rsync-shared-alias-{os.getpid()}'
    try:
        pwd.getpwnam(alias)
    except KeyError:
        pass
    else:
        test_skipped(f'test alias {alias!r} already exists')

    library = SCRATCHDIR / 'getpwnam-shared-uid.so'
    fixture = context.repository / 'testsuite/fixtures/getpwnam-shared-uid.c'
    build = subprocess.run(['cc', '-shared', '-fPIC', '-o', str(library),
                            str(fixture), '-ldl'], capture_output=True, text=True)
    if build.returncode:
        test_fail(f'cannot build shared-UID lookup hook: {build.stderr}')

    module = SCRATCHDIR / 'module'
    module.mkdir()
    password = write_text_file(SCRATCHDIR / 'password', 'gpass\n', 0o600)
    secrets = write_text_file(
        SCRATCHDIR / 'secrets',
        f'@{primary.gr_name}:gpass\n@{secondary.gr_name}:gpass\n'
        f'{account.pw_name}:gpass\n{alias}:gpass\n', 0o600)
    options = {'path': str(module), 'use chroot': 'no', 'strict modes': 'no',
               'secrets file': str(secrets)}
    if os.geteuid() == 0:
        options.update(uid=str(os.getuid()), gid=str(os.getgid()))
    modules = [
        ('primary', {**options, 'read only': 'yes',
                     'auth users': f'@{primary.gr_name}:rw'}),
        ('alias-ro', {**options, 'read only': 'no',
                      'auth users': f'@{secondary.gr_name}:ro, *:rw'}),
        ('alias-deny', {**options, 'auth users': f'@{secondary.gr_name}:deny, *:rw'}),
        ('direct', {**options, 'auth users': alias}),
    ]
    config = write_daemon_conf(modules, name='auth-shared-uid.conf')

    os.environ.update(LD_PRELOAD=str(library), RSYNC_TEST_SHARED_ALIAS=alias,
                      RSYNC_TEST_SHARED_REAL=account.pw_name,
                      RSYNC_TEST_SHARED_GID=str(secondary.gr_gid))
    url = start_test_daemon(config, 12949)

    def transfer(name, target, source=None):
        destination = url.replace('rsync://', f'rsync://{name}@', 1) + f'{target}/'
        args = ([str(source)] if source else []) + [destination]
        return subprocess.run(rsync_argv(f'--password-file={password}', *args),
                              capture_output=True, text=True)

    if transfer(account.pw_name, 'primary').returncode != 0:
        test_fail('canonical account could not use its own group grant')
    if transfer(alias, 'direct').returncode != 0:
        test_fail('an explicitly named alias could not authenticate')
    if transfer(alias, 'primary').returncode == 0:
        test_fail('shared-UID alias inherited the canonical account group grant')
    if transfer(alias, 'alias-ro').returncode != 0:
        test_fail('shared-UID alias could not read using its own group rule')
    if transfer(alias, 'alias-deny').returncode == 0:
        test_fail('shared-UID alias bypassed its own group deny rule')

    source = SCRATCHDIR / 'payload'
    source.write_text('shared-UID check\n', encoding='ascii')
    if transfer(alias, 'alias-ro', source).returncode == 0 or (module / source.name).exists():
        test_fail('shared-UID alias bypassed its own read-only group rule')
    if transfer(account.pw_name, 'primary', source).returncode != 0:
        test_fail('canonical account could not use its write grant')
    if (module / source.name).read_text(encoding='ascii') != 'shared-UID check\n':
        test_fail('canonical account write did not produce the expected file')

    os.environ['RSYNC_TEST_SHARED_FAIL_GROUPS'] = '1'
    failure_config = write_daemon_conf(
        modules,
        global_options={
            'pid file': str(SCRATCHDIR / 'rsyncd-failed-groups.pid'),
            'log file': str(SCRATCHDIR / 'rsyncd-failed-groups.log'),
        },
        name='auth-shared-uid-failed-groups.conf',
    )
    url = start_test_daemon(failure_config, 12950)
    if transfer(alias, 'direct').returncode != 0:
        test_fail('a direct alias rule required group enumeration')
    if transfer(account.pw_name, 'primary').returncode != 0:
        test_fail('canonical account was affected by alias group lookup failure')
    if transfer(alias, 'alias-deny').returncode == 0:
        test_fail('group lookup failure bypassed a deny rule')
    if transfer(alias, 'alias-ro').returncode == 0:
        test_fail('group lookup failure bypassed a read-only rule')

    refused_source = SCRATCHDIR / 'failure-payload'
    refused_source.write_text('must not upload\n', encoding='ascii')
    if (transfer(alias, 'alias-ro', refused_source).returncode == 0
            or (module / refused_source.name).exists()):
        test_fail('group lookup failure allowed a write through the fallback rule')


if __name__ == '__main__':
    run(test)
