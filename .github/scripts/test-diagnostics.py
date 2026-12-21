from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import call, patch


diagnostics = runpy.run_path(str(Path(__file__).with_name('diagnostics.py')))


class Diagnostics(unittest.TestCase):
    @unittest.skipUnless(os.name == 'posix' and shutil.which('sh'), 'macOS setup test needs POSIX sh')
    def test_macos_xxhash_provisioning(self):
        setup = Path(__file__).with_name('prepare-macos.sh').resolve()
        with tempfile.TemporaryDirectory(prefix='rsync-brew-') as directory:
            root = Path(directory)
            keg = root / 'keg'
            keg.mkdir()
            for formula in ('openssl@3', 'zstd', 'lz4', 'libidn2'):
                (root / formula).symlink_to(keg, target_is_directory=True)
            uname = root / 'uname'
            uname.write_text('#!/bin/sh\n[ "$1" = -m ] || exit 97\necho "$TEST_ARCH"\n', encoding='ascii')
            uname.chmod(0o755)
            brew = root / 'brew'
            brew.write_text(
                '#!/bin/sh\n'
                'case "$1" in\n'
                '    --prefix)\n'
                '        [ "$#" -eq 2 ] || exit 97\n'
                '        [ "$2" != "$FAIL_FORMULA" ] || exit 29\n'
                '        case "$2" in openssl) set -- "$1" openssl@3 ;; esac\n'
                '        printf "%s/%s\\n" "$BREW_ROOT" "$2" ;;\n'
                '    install|fetch) echo "$*" >> "$BREW_ROOT/actions";;\n'
                '    --cache) [ "$*" = "--cache --build-from-source xxhash" ] || exit 97\n'
                '        echo "$BREW_ROOT/xxhash.tar";;\n'
                '    *) exit 97 ;;\n'
                'esac\n', encoding='ascii')
            brew.chmod(0o755)
            actions = root / 'actions'
            exports = root / 'github-env'

            def run_setup(arch, fail_formula=''):
                actions.write_text('')
                exports.write_text('')
                env = dict(os.environ, PATH=os.pathsep.join((str(root), os.environ['PATH'])),
                           BREW_ROOT=str(root), TEST_ARCH=arch, FAIL_FORMULA=fail_formula,
                           RUNNER_TEMP=str(root), GITHUB_ENV=str(exports))
                return subprocess.run(['sh', str(setup)], cwd=root, env=env, capture_output=True, timeout=10)

            result = run_setup('arm64')
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b'', b''))
            self.assertEqual(actions.read_text().splitlines(), ['install automake xxhash'])
            self.assertEqual(exports.read_text(), f'XXHASH_PREFIX={root / "xxhash"}\n')
            result = run_setup('arm64', 'openssl')
            self.assertEqual((result.returncode, result.stdout), (29, b''))
            self.assertEqual((actions.read_text(), exports.read_text()), ('', ''))

            (root / 'xxhash').symlink_to(keg, target_is_directory=True)
            (root / 'automake').symlink_to(keg, target_is_directory=True)
            result = run_setup('x86_64')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(actions.read_text(), '')
            self.assertEqual(exports.read_text(), f'XXHASH_PREFIX={root / "xxhash"}\n')

            (root / 'xxhash').unlink()
            (root / 'automake').unlink()
            (root / 'xxhash').symlink_to(root / 'removed-keg', target_is_directory=True)
            self.assertNotEqual(run_setup('x86_64').returncode, 0)  # No source archive.
            self.assertEqual(exports.read_text(), '')
            source = root / 'xxhash-test'
            source.mkdir()
            (source / 'LICENSE').write_text('xxHash test notice\n')
            (source / 'xxhash.h').write_text('int test_xxhash(void);\n')
            (source / 'xxhash.c').write_text('#include "xxhash.h"\nint test_xxhash(void) { return 42; }\n')
            with tarfile.open(root / 'xxhash.tar', 'w') as archive:
                archive.add(source, arcname=source.name)
            result = run_setup('x86_64')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(actions.read_text().splitlines(), ['fetch --build-from-source xxhash', 'install automake'])
            key, value = exports.read_text().strip().split('=', 1)
            prefix = Path(value)
            self.assertEqual((key, prefix.parent), ('XXHASH_PREFIX', root))
            probe = root / 'probe.c'
            probe.write_text('#include <xxhash.h>\nint main(void) { return test_xxhash() != 42; }\n')
            subprocess.run(['cc', '-I', prefix / 'include', probe, prefix / 'lib/libxxhash.a', '-o', root / 'probe'],
                           check=True, timeout=10)
            subprocess.run([root / 'probe'], check=True, timeout=10)
            self.assertEqual((root / 'LICENSE.xxhash').read_bytes(), (source / 'LICENSE').read_bytes())

    @unittest.skipUnless(os.name == 'posix' and shutil.which('bash') and shutil.which('sh'),
                         'VM SSH test needs POSIX, bash and sh')
    def test_installed_vm_ssh_in_forwarding_environment(self):
        scripts = Path(__file__).resolve().parent
        payload = b'rsync protocol\0\xff\n'
        with tempfile.TemporaryDirectory(prefix='rsync-vm-ssh-') as directory:
            root = Path(directory)
            setup_scripts = root / '.github/scripts'
            setup_scripts.mkdir(parents=True)
            for name in ('prepare-vm-host.sh', 'vm-ssh.sh'):
                shutil.copyfile(scripts / name, setup_scripts / name)
            (setup_scripts / 'ubuntu-apt.sh').write_text(
                'printf "%s\\n" "$*" >>"$APT_CALLS"\n', encoding='ascii')
            original_bin = root / 'original-bin'
            original_bin.mkdir()
            (original_bin / 'ssh').symlink_to(shutil.which('sh'))
            path_file = root / 'github-path'
            apt_calls = root / 'apt-calls'
            path = os.environ['PATH']
            subprocess.run(['sh', str(setup_scripts / 'prepare-vm-host.sh'), 'minimal', 'base'],
                           cwd=root, env=dict(os.environ, PATH=os.pathsep.join((str(original_bin), path)),
                                              RUNNER_TEMP=str(root), GITHUB_PATH=str(path_file),
                                              APT_CALLS=str(apt_calls)),
                           check=True, timeout=10)
            self.assertEqual(apt_calls.read_text().splitlines(), [
                'update -q',
                'install -y -q -o Acquire::Retries=3 --no-install-recommends qemu-utils qemu-system-x86 ovmf',
            ])
            # The detached forwarder keeps PATH and the tracking ID, not the job environment.
            env = dict(PATH=os.pathsep.join((path_file.read_text().strip(), path)),
                       RUNNER_TRACKING_ID='test')
            notice = ("Warning: Permanently added '[127.0.0.1]:10022' (ED25519) "
                      "to the list of known hosts.")
            result = subprocess.run(['ssh', '-c',
                                     'cat; printf "%s\\n%s\\r\\n%s\\r\\n" "$1" "$1" "$2" >&2; exit 13',
                                     'fixture', notice, 'transport diagnostic'],
                                    env=env, input=payload, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 13)
        self.assertEqual(result.stdout, payload)
        normalised = b'VM SSH accepted the host key for [127.0.0.1]:10022 (ED25519).'
        self.assertEqual(result.stderr, normalised + b'\n' + normalised + b'\r\ntransport diagnostic\r\n')

    def test_helper_runner_covers_the_roster(self):
        with tempfile.TemporaryDirectory(prefix='rsync-helpers-') as directory:
            root = Path(directory)
            for name in ('test-z.py', 'test-a.py', 'support.py'):
                (root / name).touch()
            with patch.object(diagnostics['subprocess'], 'call', side_effect=[0, 17]) as run, redirect_stdout(StringIO()):
                self.assertEqual(diagnostics['check_helpers'](root), 17)
            self.assertEqual(run.call_args_list, [call([sys.executable, '-B', '-S', str(root / name)])
                                                  for name in ('test-a.py', 'test-z.py')])

    def test_helper_runner_rejects_an_empty_roster(self):
        with tempfile.TemporaryDirectory(prefix='rsync-helpers-') as directory:
            with self.assertRaisesRegex(ValueError, 'No CI helper tests'):
                diagnostics['check_helpers'](Path(directory))

    def test_shellcheck_discovers_tracked_scripts_and_propagates_failure(self):
        with tempfile.TemporaryDirectory(prefix='rsync-diagnostics-') as directory:
            root = Path(directory)
            files = {'--shell helper': '#! /bin/sh -e\n',
                     'backup.txt': '#!/usr/bin/env -S bash -e\n',
                     'template.sh.in': '# shellcheck shell=sh\n',
                     'example.md': 'Example:\n#!/bin/sh\n',
                     'other': '#!/usr/bin/env python3\n',
                     'untracked.sh': '#!/bin/sh\n'}
            for name, contents in files.items():
                (root / name).write_text(contents)
            tracked = b'--shell helper\0backup.txt\0template.sh.in\0example.md\0other\0'
            process = diagnostics['subprocess']
            with patch.object(process, 'check_output', return_value=tracked) as list_files, \
                 patch.object(process, 'call', return_value=17) as lint, redirect_stdout(StringIO()):
                self.assertEqual(diagnostics['check_shell_scripts'](root), 17)
            list_files.assert_called_once_with(['git', 'ls-files', '-z'], cwd=root)
            lint.assert_called_once_with(['shellcheck', '--', '--shell helper', 'backup.txt',
                                          'template.sh.in'], cwd=root)

    def test_logged_failure(self):
        with tempfile.TemporaryDirectory(prefix='rsync-diagnostics-') as directory:
            log = Path(directory) / 'run.log'
            output = StringIO()
            with redirect_stdout(output):
                status = diagnostics['logged']([sys.executable, '-S', '-c',
                                                 'print("retained output"); raise SystemExit(17)'], log)
            self.assertEqual(status, 17)
            self.assertEqual(log.read_text(), 'retained output\n')
            self.assertEqual(output.getvalue(), log.read_text())

    def test_valgrind_results(self):
        with tempfile.TemporaryDirectory(prefix='rsync-diagnostics-') as directory:
            root = Path(directory)
            output = root / 'scratch' / 'testtmp' / 'valgrind-logs'
            output.mkdir(parents=True)
            previous = Path.cwd()
            os.chdir(root)
            try:
                argv = ['diagnostics.py', 'valgrind-results', '--privilege', 'non-root', '--transport', 'pipe']
                with patch.dict(os.environ, {'VALGRIND_SCRATCH': str(root)}), \
                     patch.object(sys, 'argv', argv), redirect_stdout(StringIO()):
                    with self.assertRaisesRegex(ValueError, 'No Valgrind logs'):
                        diagnostics['main']()
                    path = output / 'valgrind.1.log'
                    path.write_text('ERROR SUMMARY: 0 errors\n')
                    self.assertEqual(diagnostics['main'](), 0)
                    self.assertEqual((root / 'test-results/valgrind-logs' / path.name).read_text(), path.read_text())
                    path.write_text('ERROR SUMMARY: 2 errors\n')
                    with self.assertRaisesRegex(ValueError, 'Valgrind reported errors'):
                        diagnostics['main']()
            finally:
                os.chdir(previous)

    def test_summary(self):
        with tempfile.TemporaryDirectory(prefix='rsync-diagnostics-') as directory:
            root = Path(directory)
            log = root / 'build.log'
            log.write_text('compiler output\nlines: 50%\n')
            summary = root / 'summary.md'
            with patch.dict(os.environ, {'GITHUB_STEP_SUMMARY': str(summary)}), redirect_stdout(StringIO()):
                diagnostics['summary']('Coverage', log, r'^lines:')
            self.assertIn('lines: 50%', summary.read_text())
            self.assertNotIn('compiler output', summary.read_text())

    def test_scan_flags_and_exit_status(self):
        for status in (0, 17):
            with self.subTest(status=status):
                calls = []
                def logged(command, path):
                    calls.append(command)
                    return status
                argv = ['diagnostics.py', 'scan', '23']
                with patch.object(sys, 'argv', argv), patch.dict(diagnostics['main'].__globals__,
                        {'logged': logged, 'summary': lambda *args: None}):
                    self.assertEqual(diagnostics['main'](), status)
                self.assertEqual(calls[0][:2], ['intercept-build-23', 'scan-build-23'])
                self.assertIn('--status-bugs', calls[0])
                self.assertIn('check-progs', calls[0])

    def test_cppcheck_uses_the_configured_database_and_propagates_failure(self):
        build = Path.cwd() / 'build'
        with patch.object(diagnostics['subprocess'], 'call', return_value=17) as run:
            self.assertEqual(diagnostics['check_cppcheck'](build), 17)
        command = run.call_args[0][0]
        self.assertEqual(command[0], 'cppcheck')
        self.assertIn('--project=' + str(build / 'compile_commands.json'), command)
        self.assertIn('-i' + str(build / 'rounding.c'), command)
        self.assertIn('--library=' + str(Path(__file__).resolve().with_name('cppcheck.cfg')), command)
        self.assertIn('--enable=warning,performance,portability,missingInclude', command)
        self.assertIn('--error-exitcode=1', command)
        self.assertEqual(run.call_args[1]['cwd'], build.parent)


if __name__ == '__main__':
    unittest.main()
