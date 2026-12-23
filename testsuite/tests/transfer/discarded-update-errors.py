#!/usr/bin/env python3

import os
import subprocess

from harness import TestContext, requires, run
from harness.results import test_fail
from harness.rsync import rsync_argv, run_rsync


@requires(transports={'pipe'}, mutates={'filesystem'},
          tags={'transfer', 'regression'})
def test(context: TestContext):
    files = context.scratch / 'files'
    links = context.scratch / 'links'
    files.mkdir()
    links.mkdir()
    (files / 'item').write_text('new contents\n')
    (links / 'item').symlink_to('new-target')

    def refused(label, source, diagnostic, *options):
        destination = context.scratch / label
        destination.mkdir()
        item = destination / 'item'
        if source is links:
            item.symlink_to('old-target')
        else:
            item.write_text('old\n')
            os.utime(item, (1_000_000_000, 1_000_000_000))
        result = run_rsync('-a', *options, f'{source}/', f'{destination}/',
                           check=False, capture_output=True)
        if result.returncode != 23 or diagnostic not in result.stderr:
            test_fail(f'{label}: expected exit 23 and {diagnostic!r}, '
                      f'got {result.returncode}: {result.stderr}')
        if source is links:
            unchanged = os.readlink(item) == 'old-target'
        else:
            unchanged = item.read_text() == 'old\n'
        if not unchanged:
            test_fail(f'{label}: the destination was replaced')

    refused('partial-dir', files, 'Unable to create partial-dir', '--delay-updates',
            f'--partial-dir={context.scratch}/missing/partial')

    # The name is too long on every platform, including when running as root.
    too_long = 'backup filename too long'
    backup = ('--backup', f'--suffix={"x" * 8192}')
    partial = context.scratch / 'partial'
    refused('delayed', files, too_long, '--delay-updates', f'--partial-dir={partial}', *backup)
    if (partial / 'item').read_text() != 'new contents\n':
        test_fail('the completed update was lost after its backup failed')
    refused('inplace', files, too_long, '--inplace', '--whole-file', *backup)
    refused('inplace-delta', files, too_long, '--inplace', '--no-whole-file', *backup)
    refused('symlink', links, too_long, *backup)

    # A member of a hard-link group must not wait for one which was refused.
    os.link(files / 'item', files / 'first')
    for label, mode in (('hard-link', '--whole-file'), ('hard-link-delta', '--no-whole-file')):
        destination = context.scratch / label
        destination.mkdir()
        (destination / 'item').write_text('old\n')
        os.utime(destination / 'item', (1_000_000_000, 1_000_000_000))
        result = subprocess.run(
            rsync_argv('-aH', '--inplace', mode, *backup, f'{files}/', f'{destination}/'),
            capture_output=True, text=True, timeout=30)
        if result.returncode != 23:
            test_fail(f'{label}: expected exit 23, got {result.returncode}: {result.stderr}')
        if ((destination / 'item').read_text() != 'old\n'
                or (destination / 'first').read_text() != 'new contents\n'):
            test_fail(f'{label}: the wrong member was updated')


if __name__ == '__main__':
    run(test)
