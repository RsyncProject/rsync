#!/usr/bin/env python3

import os
import socket as _socket
import stat

from harness.environment import SCRATCHDIR, TOOLDIR
from harness.filesystem import assert_same, rmtree
from harness.results import test_fail, test_skipped
from harness.rsync import run_rsync
from harness import metadata

metadata(transports={'pipe'})

base = SCRATCHDIR / 'nested-socket'
src = base / 'src'
dest = base / 'dest'
rmtree(base)
(src / 'sub').mkdir(parents=True)
(src / 'sub' / 'f.txt').write_text('regular\n')
(src / 'top.txt').write_text('top\n')

socket_paths = ('topsock', 'sub/thesock')
for rel in socket_paths:
    path = src / rel
    prev = os.getcwd()
    try:
        os.chdir(path.parent)
        with _socket.socket(_socket.AF_UNIX) as sock:
            sock.bind(path.name)
        os.chmod(path.name, 0o640)
    except OSError as e:
        test_skipped(f"cannot create a unix socket fixture ({e})")
    finally:
        os.chdir(prev)

run_rsync('-a', f'{src}/', f'{dest}/')

for rel in ('sub/f.txt', 'top.txt'):
    got = dest / rel
    if not got.is_file():
        test_fail(f"a regular file was lost alongside the nested socket: {got}")
    assert_same(src / rel, got, label=rel)

system = os.uname().sysname
if system in ('Linux', 'FreeBSD', 'OpenBSD', 'DragonFly', 'SunOS', 'Darwin', 'NetBSD'):
    nested = system in ('Linux', 'FreeBSD', 'OpenBSD', 'DragonFly')
    if system == 'SunOS':
        nested = '#define RSYNC_TARGET_ILLUMOS 1' in (TOOLDIR / 'config.h').read_text().splitlines()
    for rel in socket_paths if nested else socket_paths[:1]:
        got = dest / rel
        got_mode = got.lstat().st_mode if got.exists() else 0
        if not stat.S_ISSOCK(got_mode):
            test_fail(f"socket was not restored: {got}")
        if stat.S_IMODE(got_mode) != stat.S_IMODE((src / rel).lstat().st_mode):
            test_fail(f"socket permissions were not preserved: {got}")

print("nested-socket-specials: transfer and socket support verified")
