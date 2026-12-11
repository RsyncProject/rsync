#!/usr/bin/env python3

import grp
import os
import pwd
import subprocess
import sys

from harness import TestContext, requires, run
from harness.daemon import start_test_daemon
from harness.daemon_config import write_daemon_conf
from harness.environment import SCRATCHDIR
from harness.filesystem import write_text_file
from harness.results import test_fail, test_skipped
from harness.rsync import rsync_argv


@requires(features={'darwin', 'nonroot'}, transports={'pipe', 'tcp'},
          mutates={'filesystem', 'process', 'socket'},
          tags={'authentication', 'daemon'})
def test(_context: TestContext):
    if sys.platform != 'darwin':
        test_skipped('native case-variant account lookup requires Darwin', capability='darwin')
    if os.geteuid() == 0:
        test_skipped('native case-variant account lookup uses the runner account',
                     capability='nonroot')

    candidates = [pwd.getpwuid(os.geteuid())]
    try:
        candidates.append(pwd.getpwnam('root'))
    except KeyError:
        pass
    for candidate in candidates:
        spelling = candidate.pw_name.swapcase()
        if spelling == candidate.pw_name:
            continue
        try:
            resolved = pwd.getpwnam(spelling)
            group_name = grp.getgrgid(candidate.pw_gid).gr_name
        except KeyError:
            continue
        if resolved.pw_uid == candidate.pw_uid and resolved.pw_name == candidate.pw_name:
            account, alternate, group = candidate, spelling, group_name
            break
    else:
        test_skipped('no existing account has a case-folded lookup with a canonical name',
                     capability='darwin_casefold')

    module = SCRATCHDIR / 'module'
    module.mkdir()
    password = write_text_file(SCRATCHDIR / 'password', 'gpass\n', 0o600)
    secrets = write_text_file(
        SCRATCHDIR / 'secrets', f'@{group}:gpass\n{alternate}:gpass\n', 0o600)
    options = {'path': str(module), 'use chroot': 'no', 'strict modes': 'no',
               'read only': 'no', 'secrets file': str(secrets)}
    config = write_daemon_conf([
        ('group', {**options, 'auth users': f'@{group}:rw'}),
        ('direct', {**options, 'auth users': alternate}),
    ], name='auth-group-case-macos.conf')
    url = start_test_daemon(config, 12951)

    def transfer(name, target, source=None):
        destination = url.replace('rsync://', f'rsync://{name}@', 1) + f'{target}/'
        args = ([str(source)] if source else []) + [destination]
        return subprocess.run(rsync_argv(f'--password-file={password}', *args),
                              capture_output=True, text=True)

    canonical = transfer(account.pw_name, 'group')
    if canonical.returncode != 0:
        test_fail(f'canonical account could not use its group rule: {canonical.stderr}')
    variant = transfer(alternate, 'group')
    if variant.returncode == 0:
        test_fail('case-variant account used a group rule')
    direct = transfer(alternate, 'direct')
    if direct.returncode != 0:
        test_fail(f'explicit case-variant account rule failed: {direct.stderr}')

    source = SCRATCHDIR / 'payload'
    source.write_text('native case-variant check\n', encoding='ascii')
    if transfer(alternate, 'group', source).returncode == 0 or (module / source.name).exists():
        test_fail('case-variant account wrote through a group rule')
    canonical = transfer(account.pw_name, 'group', source)
    if canonical.returncode != 0:
        test_fail(f'canonical account could not use its write grant: {canonical.stderr}')
    if (module / source.name).read_text(encoding='ascii') != 'native case-variant check\n':
        test_fail('canonical account write did not produce the expected file')


if __name__ == '__main__':
    run(test)
