#!/usr/bin/env python3

import errno
import os
import stat

from harness import metadata
from harness.environment import SCRATCHDIR
from harness.results import test_fail, test_skipped
from harness.rsync import run_rsync


metadata(features={'device_nodes', 'scratch_device_io'}, transports={'pipe'},
         mutates={'filesystem', 'process'}, tags={'metadata', 'regression'})

if os.geteuid() != 0:
    test_skipped('device tests need root', capability='device_nodes')

null_stat = os.stat('/dev/null')
if not stat.S_ISCHR(null_stat.st_mode):
    test_skipped('no character device is available', capability='device_nodes')

base = SCRATCHDIR / 'write-devices'
source = base / 'source'
dest = base / 'dest'
source.mkdir(parents=True)
dest.mkdir()
(source / 'a-device').write_bytes(b'device data\n')
(source / 'b-regular').write_bytes(b'ordinary data\n')

device = dest / 'a-device'
try:
    os.mknod(device, stat.S_IFCHR | 0o600, null_stat.st_rdev)
except OSError as error:
    test_skipped(f'cannot create a device node: {error}', capability='device_nodes')

# Some scratch mounts allow mknod but deny opening the resulting device.
try:
    fd = os.open(device, os.O_RDWR)
except OSError as error:
    if error.errno not in (errno.EACCES, errno.ENXIO, errno.EPERM):
        raise
    test_skipped(f'cannot open a scratch character device: {error}', capability='scratch_device_io')
os.close(fd)
before = device.stat()

result = run_rsync('-rt', '--write-devices', '--ignore-times', f'{source}/', f'{dest}/',
                   capture_output=True, check=False)
if result.returncode != 0:
    test_fail(f'writing to the device failed: {result.stderr}')
after = device.stat()
if (not stat.S_ISCHR(after.st_mode)
        or (after.st_dev, after.st_ino, after.st_rdev) != (before.st_dev, before.st_ino, before.st_rdev)):
    test_fail('the destination device was replaced or changed')
if (dest / 'b-regular').read_bytes() != b'ordinary data\n':
    test_fail('the following regular file was not copied')
