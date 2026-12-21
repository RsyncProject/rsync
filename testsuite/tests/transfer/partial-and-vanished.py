#!/usr/bin/env python3

from harness import TestContext, requires, run
from harness.results import test_fail
from harness.rsync import rsh_cmd, rsync_path_arg, run_rsync


@requires(features={'remote-shell'}, transports={'pipe'},
          mutates={'filesystem', 'process'}, tags={'regression', 'transfer'})
def test(context: TestContext):
    src = context.source
    (src / 'prune').mkdir(parents=True)
    (src / 'keep').write_bytes(b'keep')
    (src / 'blocked').write_bytes(b'file')

    for label, name, partial, status in (('clean', None, False, 0),
                                        ('partial', None, True, 23),
                                        ('vanished', 'queued', False, 24),
                                        ('mixed-early', 'a-queued', True, 23),
                                        ('mixed-late', 'z-queued', True, 23)):
        dest = context.scratch / label
        (dest / 'prune').mkdir(parents=True)
        sources = [f'lh:{src}/']
        if name:
            # The local shell peer lists this source before the destination deletes it.
            queued = dest / 'prune' / name
            queued.write_bytes(b'queued')
            sources.append(f'lh:{queued}')
        if partial:
            (dest / 'blocked').mkdir()
            (dest / 'blocked/protected').write_bytes(b'keep')
        result = run_rsync('-e', rsh_cmd(), f'--rsync-path={rsync_path_arg()}',
                           '-r', '--delete-before', '--exclude=protected', *sources,
                           f'{dest}/', check=False, capture_output=True)
        log = result.stdout + result.stderr
        if ((result.returncode, 'file has vanished:' in log,
             'could not make way for new regular file: blocked' in log) != (status, bool(name), partial)):
            test_fail(f'{label}: unexpected status {result.returncode} or diagnostics:\n{log}')
        if (dest / 'keep').read_bytes() != b'keep':
            test_fail(f'{label}: missing transferred data')
        if partial and (dest / 'blocked/protected').read_bytes() != b'keep':
            test_fail(f'{label}: changed protected file')
        if not partial and (dest / 'blocked').read_bytes() != b'file':
            test_fail(f'{label}: missing regular file')
        if name and (queued.exists() or (dest / name).exists()):
            test_fail(f'{label}: vanished source still present')


if __name__ == '__main__':
    run(test)
