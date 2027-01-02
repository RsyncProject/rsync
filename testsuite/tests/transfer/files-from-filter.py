#!/usr/bin/env python3

from harness import TestContext, requires, run
from harness.results import test_fail
from harness.rsync import rsh_cmd, rsync_path_arg, run_rsync

# The remote side reads the .rsync-filter files, whose rules end with a null only with --from0
@requires(features={'files-from', 'remote-shell'}, transports={'pipe'}, mutates={'filesystem', 'process'},
          tags={'transfer', 'regression'})
def test(context: TestContext):
    folder = context.source / 'folder'
    folder.mkdir(parents=True)
    for name in ('kept', 'first', 'second'):
        (folder / name).write_text('data\n')
    names = context.scratch / 'names'
    for options, end in (((), '\n'), (('--from0',), '\0')):
        (folder / '.rsync-filter').write_text(f'- first{end}- second{end}')
        names.write_text(f'folder{end}')
        for host in ('', 'localhost:'):
            destination = context.scratch / f'to-{len(options)}-{len(host)}'
            run_rsync('-rFF', *options, f'--files-from={host}{names}', '-e', rsh_cmd(),
                      f'--rsync-path={rsync_path_arg()}', f'localhost:{context.source}/', f'{destination}/')
            files = sorted(path.name for path in (destination / 'folder').iterdir())
            if files != ['kept']:
                test_fail(f'{options} with the list on {host or "this side"}: copied {files}')

if __name__ == '__main__':
    run(test)
