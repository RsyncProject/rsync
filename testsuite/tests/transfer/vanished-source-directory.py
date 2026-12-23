#!/usr/bin/env python3

import os

from harness import TestContext, requires, run
from harness.results import test_fail
from harness.rsync import forced_protocol, rsh_cmd, rsync_path_arg, run_rsync


@requires(features={'hardlinks', 'remote-shell'}, transports={'pipe'},
          mutates={'filesystem', 'process'}, tags={'regression', 'transfer'})
def test(context: TestContext):
    protocol = forced_protocol()
    later = context.scratch / 'later'
    later.mkdir()
    for name in ('later1', 'later2', 'link1'):
        (later / name).write_bytes(name.encode())

    for delete in ('--delete-before', '--delete-during'):
        for option in ('--no-hard-links', '--hard-links'):
            label = delete[2:] + option[1:]
            dest = context.scratch / label
            gone = dest / 'prune' / 'gone'
            gone.mkdir(parents=True)
            (gone / 'file').write_bytes(b'file')
            os.link(later / 'link1', gone / 'link2')
            # The local shell peer lists this source before the destination deletes it.
            result = run_rsync('-e', rsh_cmd(), f'--rsync-path={rsync_path_arg()}', '-r',
                               delete, option, '--timeout=5', f'lh:{gone}/', f'lh:{later}/',
                               f'{dest}/', check=False, capture_output=True)
            log = result.stdout + result.stderr
            if result.returncode != 23 or 'change_dir' not in log:
                test_fail(f'{label}: unexpected status {result.returncode} or diagnostics:\n{log}')
            expected = {'later1': b'later1', 'later2': b'later2', 'link1': b'link1'}
            if option == '--hard-links':
                # The last member is requested first and has gone, so the other one is
                # sent instead. A protocol 29 sender cannot report that.
                if protocol is not None and protocol < 30:
                    del expected['link1']
            actual = {path.name: path.read_bytes() for path in dest.iterdir()}
            if actual != expected:
                test_fail(f'{label}: unexpected destination files {actual!r}:\n{log}')


if __name__ == '__main__':
    run(test)
