#!/usr/bin/env python3

import subprocess

from harness import metadata
from harness.daemon_config import write_daemon_conf
from harness.environment import SCRATCHDIR
from harness.filesystem import makepath
from harness.results import test_fail
from harness.rsync import forced_protocol, rsync_argv

metadata(transports={'pipe'}, min_peer={'primary': '4.0.0', 'secondary': '2.6.0'},
         mutates={'filesystem', 'process'}, tags={'daemon', 'regression'})

module = SCRATCHDIR / 'module'
makepath(module)
long_name = 'long-' + 'n' * 155
long_comment = 'c' * 5000
modules = [
    ('module', {'comment': 'normal row'}),
    (long_name, {}),
    ('comment', {'comment': long_comment}),
    ('hidden-' + 'h' * 200, {'list': 'no'}),
]
conf = write_daemon_conf([(name, {'path': str(module), **options}) for name, options in modules])
args = rsync_argv('--server', '--daemon', f'--config={conf}', '.')


def request(name, protocol=31):
    return subprocess.run(args, input=f'@RSYNCD: {protocol}.0\n{name}\n',
                          capture_output=True, text=True, timeout=15)


# The simulated peer advertises protocol 31 but the harness can cap the server lower.
width = len(long_name) if (forced_protocol() or 31) >= 30 else 15
for name in ('#list', ''):
    result = request(name)
    if result.returncode != 0:
        test_fail(f'module list {name!r}: expected exit 0, got {result.returncode}')
    lines = result.stdout.splitlines()
    if not lines or not lines[0].startswith('@RSYNCD: ') or lines[-1] != '@RSYNCD: EXIT':
        test_fail(f'incomplete module list: {result.stdout!r}')
    rows = [line.partition('\t') for line in lines[1:-1]]
    if [(field.rstrip(' '), comment) for field, _, comment in rows] != [
        ('module', 'normal row'), (long_name, ''), ('comment', long_comment)
    ] or any(sep != '\t' for _, sep, _ in rows):
        test_fail('listed module names or comments did not match the configuration')
    if rows[0][0] != 'module'.ljust(width):
        test_fail(f'expected module field width {width}, got {len(rows[0][0])}')

legacy = request('#list', protocol=27)
if legacy.returncode != 0 or legacy.stdout.splitlines()[1:2] != ['module'.ljust(15) + '\tnormal row']:
    test_fail('legacy module list did not retain the original field width')

result = request('missing-module')
if result.returncode == 0 or '@ERROR: Unknown module' not in result.stdout:
    test_fail(f'unknown module did not fail: {result.returncode}: {result.stdout!r}')
