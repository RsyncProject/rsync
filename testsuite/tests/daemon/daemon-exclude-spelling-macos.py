#!/usr/bin/env python3

import subprocess
import sys

from harness import TestContext, requires, run
from harness.daemon import start_test_daemon
from harness.daemon_config import write_daemon_conf
from harness.environment import SCRATCHDIR
from harness.filesystem import assert_not_exists, makepath, rmtree, write_text_file
from harness.results import test_fail, test_skipped
from harness.rsync import rsync_argv

DECOMPOSED = 'prive\u0301'
COMPOSED = 'priv\u00e9'


@requires(features={'darwin'}, transports={'pipe', 'tcp'},
          mutates={'filesystem', 'process', 'socket'}, tags={'daemon'})
def test(_context: TestContext):
    if sys.platform != 'darwin':
        test_skipped('on-disk name lookup requires Darwin', capability='darwin')

    module, dest = SCRATCHDIR / 'module', SCRATCHDIR / 'dest'
    makepath(module / 'secret', module / DECOMPOSED, module / 'Public')
    excluded = [module / 'secret' / 'file', module / DECOMPOSED / 'file', module / '.rsync-filter']
    for path in excluded:
        write_text_file(path, 'excluded\n')
    write_text_file(module / 'Public' / 'file', 'public\n')
    if not (module / 'SECRET').exists():
        test_skipped('scratch filesystem is case-sensitive', capability='darwin_casefold')

    config = write_daemon_conf([
        ('module', {'path': module, 'read only': 'no',
                    'exclude': f'/secret/ /{DECOMPOSED}/ .rsync-filter'}),
    ], name='exclude-spelling-macos.conf')
    url = start_test_daemon(config, 12952) + 'module/'

    def transfer(*args):
        return subprocess.run(rsync_argv(*args), capture_output=True, text=True)

    def pull(name):
        rmtree(dest)
        makepath(dest)
        return transfer('-r', f'{url}{name}', f'{dest}/')

    for name in ('secret/', 'SECRET/', 'SECRET/file', f'{DECOMPOSED}/', f'{COMPOSED}/'):
        pull(name)
        assert_not_exists(dest / 'file', f'pull of {name!a}')
    pull('.RSYNC-FILTER')
    assert_not_exists(dest / '.RSYNC-FILTER', 'pull of .RSYNC-FILTER')

    source = write_text_file(SCRATCHDIR / 'source', 'uploaded\n')
    for name in ('SECRET/file', f'{COMPOSED}/file', '.RSYNC-FILTER'):
        if transfer(source, f'{url}{name}').returncode == 0:
            test_fail(f'push to {name!a} was accepted')
    for path in excluded:
        if path.read_text() != 'excluded\n':
            test_fail(f'push replaced {path.name!a}')

    allowed = pull('PUBLIC/')
    if allowed.returncode != 0 or (dest / 'file').read_text() != 'public\n':
        test_fail(f'pull of an allowed directory failed: {allowed.stderr}')
    allowed = transfer(source, f'{url}PUBLIC/file')
    if allowed.returncode != 0 or (module / 'Public' / 'file').read_text() != 'uploaded\n':
        test_fail(f'push to an allowed directory failed: {allowed.stderr}')


if __name__ == '__main__':
    run(test)
