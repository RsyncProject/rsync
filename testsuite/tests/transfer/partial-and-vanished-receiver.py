#!/usr/bin/env python3

import os
import shlex

from harness import TestContext, requires, run
from harness.environment import RSYNC, RSYNC_PEER
from harness.results import test_fail
from harness.rsync import rsh_cmd, rsync_path_arg, run_rsync


@requires(features={'daemon', 'remote-shell'}, transports={'pipe'},
          min_peer={'primary': '4.0.0', 'secondary': '2.6.0'},
          mutates={'filesystem', 'process'}, tags={'regression', 'transfer', 'version-mix'})
def test(context: TestContext):
    root = context.scratch / 'files'
    src = root / 'src'
    (src / 'prune').mkdir(parents=True)
    (src / 'keep').write_bytes(b'keep')
    (src / 'blocked').write_bytes(b'new data')
    # 2.6.0 treats unknown settings (such as max verbosity) as transfer errors.
    conf = context.scratch / 'rsyncd.conf'
    ids = 'uid = 0\ngid = 0\n' if os.geteuid() == 0 else ''
    conf.write_text('use chroot = no\nhosts allow = 127.0.0.1\n'
                    f'{ids}[files]\npath = {root}\nread only = yes\n')
    peer = rsync_path_arg()
    # lsh does not set a peer address. Archived daemons read different SSH variables.
    daemon_peer = ("env REMOTE_HOST=127.0.0.1 SSH_CLIENT='127.0.0.1 1 2' "
                   f"SSH_CONNECTION='127.0.0.1 1 127.0.0.1 2' {peer} --config={shlex.quote(str(conf))}")

    # 2.6.0 writes its exit message after the client has finished and returns 12
    # if the pipe has closed. Keep reading so that it returns its real status.
    drain = ('sh -c \'{ "$@"; echo $? >"$0"; } | { cat; cat >/dev/null; }; exit "$(cat "$0")"\' '
             f'{shlex.quote(str(context.scratch / "peer-status"))}')

    causes = (('vanished', True, False, 24), ('partial', False, True, 23), ('mixed', True, True, 23))
    modes = [('shell', f'lh:{root}/', (f'--rsync-path={drain} {peer}',), causes),
             ('daemon27', 'lh::files/', ('--protocol=27', f'--rsync-path={drain} {daemon_peer}'), causes)]
    if RSYNC == RSYNC_PEER:
        # The current daemon uses the generic error tag at protocol 27. Without
        # its exit status the client must not turn that notification into success.
        relay = f'''sh -c '"$@"; echo "relayed daemon status: $?" >&2' sh {daemon_peer}'''
        modes.append(('relay27', 'lh::files/', ('--protocol=27', f'--rsync-path={relay}'),
                      (('vanished', True, False, 23),)))

    for mode, prefix, options, checks in modes:
        for cause, vanished, partial, status in checks:
            label = f'{mode}-{cause}'
            dest = root / label
            (dest / 'prune').mkdir(parents=True)
            sources = [f'{prefix}src/']
            queued = dest / 'prune' / 'queued'
            if vanished:
                queued.write_bytes(b'queued')
                sources.append(f'{prefix}{label}/prune/queued')
            if partial:
                # Only the receiver's rename into the delayed-update directory fails.
                (dest / '.stage/blocked').mkdir(parents=True)
                (dest / '.stage/blocked/guard').write_bytes(b'guard')
                (dest / 'blocked').write_bytes(b'old')
            result = run_rsync('-e', rsh_cmd(), *options, '-r', '--delete-before', '--delay-updates',
                               '--partial-dir=.stage', '--exclude=.stage/', *sources, f'{dest}/',
                               check=False, capture_output=True)
            log = result.stdout + result.stderr
            rename_error = any('[receiver] rename ' in line and '".stage/blocked"' in line
                               for line in log.splitlines())
            if (result.returncode, 'file has vanished:' in log, rename_error) != (status, vanished, partial):
                test_fail(f'{label}: unexpected status {result.returncode} or diagnostics:\n{log}')
            if mode == 'relay27' and 'relayed daemon status: 24' not in log.splitlines():
                test_fail(f'{label}: daemon did not return the vanished status:\n{log}')
            if (dest / 'keep').read_bytes() != b'keep':
                test_fail(f'{label}: missing transferred data')
            if (dest / 'blocked').read_bytes() != (b'old' if partial else b'new data'):
                test_fail(f'{label}: unexpected contents of blocked')
            if partial and (dest / '.stage/blocked/guard').read_bytes() != b'guard':
                test_fail(f'{label}: staging directory changed')
            if vanished and (queued.exists() or (dest / 'queued').exists()):
                test_fail(f'{label}: vanished source still present')


if __name__ == '__main__':
    run(test)
