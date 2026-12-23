#!/usr/bin/env python3

import os
import time

from harness import metadata
from harness import protocol as rp
from harness.daemon import claim_ports, require_tcp, start_rsyncd
from harness.environment import SCRATCHDIR
from harness.results import test_fail

metadata(features={'tcp'}, transports={'tcp'}, tags={'protocol', 'regression'})

PORTS = 13015, 13016
require_tcp('the protocol sender requires TCP')
claim_ports(*PORTS)
identity = 'uid = 0\ngid = 0\n' if os.getuid() == 0 else ''


def receive(name, port, modes):
    module = SCRATCHDIR / f'{name}-module'
    module.mkdir()
    log = SCRATCHDIR / f'{name}.log'
    config = SCRATCHDIR / f'{name}.conf'
    config.write_text(f'''pid file = {SCRATCHDIR}/{name}.pid
use chroot = no
log file = {log}
{identity}
[module]
    path = {module}
    read only = no
''')
    start_rsyncd(config, port)
    entries = [rp.FileEntry(f'entry{index}', mode=mode | 0o600)
               for index, mode in enumerate(modes)]
    entries.append(rp.FileEntry('last', mode=rp.S_IFDIR | 0o755))
    sender = rp.DaemonSender('127.0.0.1', port)
    sender.handshake('module', ['--server', '-Dre.LsfxCIu', '.', 'module/'],
                     greeting_version=30)
    try:
        sender.send_flat_flist(entries)
        sender.drain(timeout=3)
    except (OSError, rp.ProtocolError):
        pass
    sender.close()

    for _ in range(50):
        output = log.read_text(errors='replace') if log.exists() else ''
        if (module / 'last').is_dir() or 'invalid file mode' in output:
            break
        time.sleep(0.1)
    return module, output


# Solaris doors, then its event ports, which share a value with BSD whiteouts.
module, output = receive('unsupported', PORTS[0], (0o150000, 0o160000))
if 'invalid file mode' in output or not (module / 'last').is_dir():
    test_fail(f'an unsupported file type stopped the transfer:\n{output}')
if [path.name for path in module.iterdir()] != ['last']:
    test_fail(f'an unsupported file type was created: {list(module.iterdir())}')

module, output = receive('invalid', PORTS[1], (0o030000,))
if 'invalid file mode' not in output or (module / 'last').exists():
    test_fail(f'an unknown file type was accepted:\n{output}')
