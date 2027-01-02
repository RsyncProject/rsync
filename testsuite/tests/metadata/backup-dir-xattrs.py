#!/usr/bin/env python3

from harness import TestContext, requires, run
from harness.results import test_fail, test_skipped
from harness.rsync import run_rsync
from harness.xattrs import dump_values, get_value, is_supported, set_value

@requires(features={'protocol_30', 'xattr_runtime'}, transports={'pipe'},
          mutates={'filesystem'}, tags={'metadata', 'regression'})
def test(context: TestContext):
    if not is_supported():
        test_skipped('rsync has no usable xattr support', capability='xattr_runtime')
    values = {'sub': 'short', 'sub/deep': 'long value ' * 20}
    for root, text in ((context.source, 'new data\n'), (context.destination, 'old\n')):
        (root / 'sub/deep').mkdir(parents=True)
        (root / 'sub/deep/file').write_text(text)
        for name, value in values.items():
            set_value('backup-dir', value, root / name)
            set_value('excluded', value, root / name)

    (context.destination / 'sub/deep/extra').write_text('extra\n')

    backup = context.scratch / 'backup'
    options = ('-aX', '--delete', '--backup', f'--backup-dir={backup}', '--filter=-x *excluded',
               f'{context.source}/', f'{context.destination}/')
    # A dry run makes no backup directory to put xattrs on
    run_rsync('-n', '--insecure-links', *options)
    run_rsync(*options)
    if (backup / 'sub/deep/file').read_text() != 'old\n':
        test_fail('the old file is not in the backup')
    for name, value in values.items():
        saved = dump_values(backup / name)
        if 'backup-dir' not in saved or get_value('backup-dir', backup / name) != value.encode():
            test_fail(f'the backup of {name} lost its xattr: {saved!r}')
        if 'excluded' in saved:
            test_fail(f'the backup of {name} has an excluded xattr: {saved!r}')

if __name__ == '__main__':
    run(test)
