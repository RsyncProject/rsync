#!/usr/bin/env python3
# Both sides use the client's order when their lists differ.
import os
import subprocess

from harness.environment import FROMDIR, TODIR
from harness.filesystem import assert_same, make_tree, rmtree, walk_files
from harness.results import test_fail, test_skipped
from harness.rsync import forced_protocol, rsync_argv
from harness import metadata

metadata(transports={'pipe'}, tags={'transfer', 'regression'})

if (forced_protocol() or 30) < 30:
    test_skipped('negotiation needs protocol 30', capability='protocol_30')

make_tree(FROMDIR, depth=3, data=True, data_size=4096)

for kind, client, server in (('checksum', 'md4 md5', 'md5 md4'),
                             ('compress', 'zlibx zlib', 'zlib zlibx')):
    rmtree(TODIR)
    result = subprocess.run(rsync_argv('-az', '--debug=NSTR3', f'{FROMDIR}/', f'{TODIR}/'),
                            env={**os.environ, f'RSYNC_{kind.upper()}_LIST': f'{client} & {server}'},
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    choice = client.split()[0]
    for side in ('Client', 'Server'):
        if f'{side} negotiated {kind}: {choice}' not in result.stdout:
            test_fail(f'{side} did not choose {choice}: {result}')
    if result.returncode:
        test_fail(f'{kind} transfer failed: {result}')
    for path in walk_files(FROMDIR):
        name = path.relative_to(FROMDIR)
        assert_same(TODIR / name, path, label=f'{kind} {name}')
