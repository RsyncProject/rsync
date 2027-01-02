import functools
import hashlib
import os
import re
import shlex
import subprocess
import sys
from .results import test_fail

def quote_command(arguments):
    return ' '.join(map(shlex.quote, arguments))

def file_digest(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(65536), b''):
            digest.update(block)
    return digest.hexdigest()

def split_rsync_cmd(command: str) -> list:
    if os.path.isfile(command):
        return [command]
    for match in reversed(list(re.finditer(r'\s+', command))):
        executable = command[:match.start()]
        if os.path.isfile(executable):
            return [executable] + shlex.split(command[match.start():])
    return shlex.split(command)

def rsync_binary_index(argv):
    for index in range(len(argv) - 1, -1, -1):
        if os.path.isfile(argv[index]):
            return index
    raise ValueError('rsync command contains no executable file')

def rsync_command_binary(command: str) -> str:
    argv = split_rsync_cmd(command)
    return argv[rsync_binary_index(argv)]

def under_valgrind(*commands: str) -> bool:
    return any(os.path.basename(split_rsync_cmd(command)[0]) == 'valgrind' for command in commands)

def rsh_cmd(command: str, *options: str) -> str:
    return quote_command([command, *options])

def rsync_path_arg(command: str) -> str:
    return quote_command(split_rsync_cmd(command))

def rsync_argv(command: str, *args: str) -> list:
    return split_rsync_cmd(command) + list(args)

def rsync_argv_for(command: str, binary, *args: str) -> list:
    argv = split_rsync_cmd(command)
    argv[rsync_binary_index(argv)] = os.fspath(binary)
    return argv + list(args)

def run_rsync(command: str, *args: str, check: bool = True,
              capture_output: bool = False) -> subprocess.CompletedProcess:
    argv = rsync_argv(command, *args)
    result = subprocess.run(argv, capture_output=capture_output, text=capture_output, errors='backslashreplace')
    if check and result.returncode != 0:
        test_fail(f"rsync exited {result.returncode}: {' '.join(argv)}")
    return result

def capture_command(argv, *, env=None, cwd=None):
    result = subprocess.run(argv, capture_output=True, text=True, env=env, cwd=cwd)
    return result, (result.stdout or '') + (result.stderr or '')

@functools.lru_cache(maxsize=64)
def rsync_supports(command: str, flag: str) -> bool:
    try:
        result = subprocess.run(rsync_argv(command, flag, '--version'),
                                capture_output=True, text=True, timeout=5)
    except (subprocess.TimeoutExpired, OSError):
        return True
    if result.returncode == 0:
        return True
    stderr = (result.stderr or '').lower()
    return not any(marker in stderr for marker in (
        'unknown option', 'unrecognized option', 'no such option',
    ))

def forced_protocol(command: str):
    argv = split_rsync_cmd(command)
    for index, argument in enumerate(argv):
        if argument.startswith('--protocol='):
            value = argument.partition('=')[2]
        elif argument == '--protocol' and index + 1 < len(argv):
            value = argv[index + 1]
        else:
            continue
        return int(value) if value.isdigit() else None
    return None

def process_thread_count(pid: int) -> int:
    if sys.platform == 'darwin':
        result = subprocess.run(['ps', '-M', str(pid)], capture_output=True, text=True, timeout=5)
        return max(0, len(result.stdout.splitlines()) - 1)
    if sys.platform.startswith(('freebsd', 'openbsd')):
        result = subprocess.run(['ps', '-H', '-p', str(pid), '-o', 'tid='],
                                capture_output=True, text=True, timeout=5)
        return len(result.stdout.split()) if result.returncode == 0 else 0
    if sys.platform.startswith('linux'):
        try:
            with open(f'/proc/{pid}/status') as stream:
                status = stream.read()
        except OSError:
            return 0
        match = re.search(r'^Threads:\s+(\d+)', status, re.M)
        return int(match.group(1)) if match else 0
    return -1

def expect_fail(argv, text, env=None, cwd=None):
    proc, out = capture_command(argv, env=env, cwd=cwd)
    if proc.returncode == 0:
        test_fail(f"command unexpectedly succeeded: {argv!r}\n{out}")
    if text not in out:
        test_fail(f"expected {text!r} in command output:\n{out}")
    return proc
