#!/usr/bin/env python3

from harness import TestContext, requires, run
from harness.filesystem import acl_get, acl_set, acls_supported
from harness.results import test_fail, test_skipped
from harness.rsync import run_rsync

def entries(path):
    return [line for line in acl_get(path, numeric=True).splitlines() if line and not line.startswith('#')]

# rsync sets these ACLs with an empty mask until the mode is right
@requires(features={'linux_acl', 'protocol_30'}, transports={'pipe'},
          mutates={'filesystem'}, tags={'metadata', 'regression'})
def test(context: TestContext):
    if not acls_supported():
        test_skipped('rsync or the system has no ACL support', capability='linux_acl')
    sticky, program = context.source / 'sticky', context.source / 'program'
    sticky.mkdir(parents=True)
    sticky.chmod(0o1777)
    context.destination.mkdir()
    for path in (program, context.destination / 'program'):
        path.write_text('data\n')
    program.chmod(0o775)
    (context.destination / 'program').chmod(0o4775)
    for path in (sticky, program):
        if not acl_set('u:0:rwx', path):
            test_fail(f'cannot set an ACL on {path}')

    run_rsync('-aA', f'{context.source}/', f'{context.destination}/')
    for path in (sticky, program):
        copy = context.destination / path.name
        if entries(copy) != entries(path) or copy.stat().st_mode != path.stat().st_mode:
            test_fail(f'{path.name}: expected {path.stat().st_mode:o} {entries(path)}, '
                      f'got {copy.stat().st_mode:o} {entries(copy)}')

if __name__ == '__main__':
    run(test)
