#!/usr/bin/env python3
"""Exercise package lifecycle failures without a NAS or the RustFS executable."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PackageLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="rustfs-package-test-")
        self.root = Path(self.tmp.name)
        self.process_groups = []
        self.target = self.root / "target"
        self.var = self.root / "var"
        (self.target / "bin").mkdir(parents=True)
        self.daemon = self.target / "bin/rustfs"
        self.daemon.write_text(
            "#!" + sys.executable + "\n"
            "import os,sys,time\n"
            "if '--version' in sys.argv:\n"
            " print('rustfs test fixture'); sys.exit(int(os.getenv('MOCK_VERSION_EXIT', '0')))\n"
            "assert sys.argv[1:] == ['server']\n"
            "assert os.getcwd() == os.path.realpath(os.environ['SYNOPKG_PKGVAR'])\n"
            "assert os.environ.get('RUSTFS_ACCESS_KEY') and os.environ.get('RUSTFS_SECRET_KEY')\n"
            "assert os.path.isdir(os.environ['RUSTFS_VOLUMES'])\n"
            "print('mock service started', flush=True)\n"
            "if os.getenv('MOCK_CRASH'):\n"
            " time.sleep(1.5); print('simulated bind failure', flush=True); sys.exit(42)\n"
            "deadline = time.monotonic() + 60\n"
            "while time.monotonic() < deadline: time.sleep(0.2)\n"
        )
        self.daemon.chmod(0o755)
        self.env = dict(os.environ, SYNOPKG_PKGDEST=str(self.target), SYNOPKG_PKGVAR=str(self.var))
        for key in list(self.env):
            if key.startswith(('RUSTFS_', 'MOCK_')):
                self.env.pop(key)

    def tearDown(self):
        # Own the launch process groups as well as the package PID file. This
        # also cleans up when a broken status check has already removed its PID.
        try:
            self.run_script('start-stop-status', 'stop')
        finally:
            for group in self.process_groups:
                try:
                    os.killpg(group, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            self.tmp.cleanup()

    def run_script(self, name, *args):
        command = ['sh', str(ROOT / 'templates' / name), *args]
        process = subprocess.Popen(command, env=self.env, text=True,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   start_new_session=True)
        self.process_groups.append(process.pid)
        try:
            stdout, stderr = process.communicate(timeout=75)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            raise
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)

    def install(self):
        result = self.run_script('postinst')
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.var / 'rustfs.env'

    def test_fresh_install_generates_private_unique_credentials(self):
        config = self.install()
        first = config.read_text()
        self.assertRegex(first, r'RUSTFS_ACCESS_KEY=[0-9a-f]{20}\n')
        self.assertRegex(first, r'RUSTFS_SECRET_KEY=[0-9a-f]{40}\n')
        self.assertEqual(config.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.install().read_text(), first)

    def test_upgrades_unconfigured_0001_only_once(self):
        self.var.mkdir()
        config = self.var / 'rustfs.env'
        config.write_text('RUSTFS_ACCESS_KEY=\nRUSTFS_SECRET_KEY=\nRUSTFS_ADDRESS=:19000\n')
        self.install()
        migrated = config.read_text()
        self.assertIn('RUSTFS_ADDRESS=:19000', migrated)
        self.assertRegex(migrated, r'RUSTFS_SECRET_KEY=[0-9a-f]{40}\n')
        self.assertEqual(self.install().read_text(), migrated)

    def test_preserves_configured_credentials_and_custom_settings(self):
        config = self.install()
        custom = "RUSTFS_ACCESS_KEY='keep-this-key'\nRUSTFS_SECRET_KEY='keep this secret'\nRUSTFS_ADDRESS=:19000\n"
        config.write_text(custom)
        self.assertEqual(self.install().read_text(), custom)

    def test_does_not_rotate_half_configured_credentials(self):
        config = self.install()
        custom = 'RUSTFS_ACCESS_KEY=existing-key\nRUSTFS_SECRET_KEY=\n'
        config.write_text(custom)
        self.assertEqual(self.install().read_text(), custom)
        result = self.run_script('start-stop-status', 'start')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Set both', result.stderr)
        self.assertIn('Set both', (self.var / 'logs/rustfs.log').read_text())

    def test_start_status_repeat_start_stop(self):
        self.install()
        result = self.run_script('start-stop-status', 'start')
        self.assertEqual(result.returncode, 0, result.stderr)
        pid = (self.var / 'rustfs.pid').read_text()
        self.assertEqual(self.run_script('start-stop-status', 'status').returncode, 0)
        self.assertEqual(self.run_script('start-stop-status', 'start').returncode, 0)
        self.assertEqual((self.var / 'rustfs.pid').read_text(), pid)
        self.assertEqual(self.run_script('start-stop-status', 'stop').returncode, 0)
        self.assertEqual(self.run_script('start-stop-status', 'status').returncode, 3)
        self.assertFalse((self.var / 'rustfs.pid').exists())

    def test_detects_delayed_crash_instead_of_reporting_started(self):
        self.install()
        self.env['MOCK_CRASH'] = '1'
        result = self.run_script('start-stop-status', 'start')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('RustFS started (PID', result.stderr)
        self.assertIn('simulated bind failure', (self.var / 'logs/rustfs.log').read_text())
        self.assertFalse((self.var / 'rustfs.pid').exists())

    def test_binary_execution_failure_is_logged(self):
        self.install()
        self.env['MOCK_VERSION_EXIT'] = '77'
        result = self.run_script('start-stop-status', 'start')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('binary cannot execute', (self.var / 'logs/rustfs.log').read_text())
        self.assertFalse((self.var / 'rustfs.pid').exists())

    def test_stale_pid_never_signals_unrelated_process(self):
        self.install()
        unrelated = subprocess.Popen(['sleep', '30'])
        try:
            (self.var / 'rustfs.pid').write_text(str(unrelated.pid))
            self.assertEqual(self.run_script('start-stop-status', 'status').returncode, 3)
            self.assertEqual(self.run_script('start-stop-status', 'stop').returncode, 0)
            self.assertIsNone(unrelated.poll())
        finally:
            unrelated.terminate()
            unrelated.wait(timeout=5)

    def test_lifecycle_hooks(self):
        for hook in ('prestart', 'prestop'):
            self.assertEqual(self.run_script('start-stop-status', hook).returncode, 0)

    def test_diagnose_does_not_dump_config(self):
        config = self.install()
        config.write_text('RUSTFS_ACCESS_KEY=private-access\nRUSTFS_SECRET_KEY=private-secret\n')
        result = self.run_script('start-stop-status', 'diagnose')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('private-access', result.stdout + result.stderr)
        self.assertNotIn('private-secret', result.stdout + result.stderr)

    def test_missing_and_malformed_config_fail_with_log(self):
        self.install().unlink()
        self.assertNotEqual(self.run_script('start-stop-status', 'start').returncode, 0)
        (self.var / 'rustfs.env').write_text("RUSTFS_ACCESS_KEY='unterminated\n")
        self.assertNotEqual(self.run_script('start-stop-status', 'start').returncode, 0)
        self.assertIn('invalid shell syntax', (self.var / 'logs/rustfs.log').read_text())

    def test_rejects_invalid_startup_window(self):
        config = self.install()
        original = config.read_text()
        for invalid in ('0', '61', '999999999999999999999999999999', 'abc'):
            config.write_text(original + f'\nRUSTFS_STARTUP_SECONDS={invalid}\n')
            result = self.run_script('start-stop-status', 'start')
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('must be between 1 and 60', result.stderr)

    def test_pid_path_failure_is_logged_before_daemon_launch(self):
        self.install()
        (self.var / 'rustfs.pid').mkdir()
        result = self.run_script('start-stop-status', 'start')
        self.assertNotEqual(result.returncode, 0)
        log = (self.var / 'logs/rustfs.log').read_text()
        self.assertIn('cannot remove its stale PID file', log)
        self.assertNotIn('mock service started', log)

    def test_rejects_wrong_cpu_and_non_elf_inputs(self):
        result = subprocess.run(['bash', str(ROOT / 'scripts/build-spk.sh'), '--binary', str(self.daemon),
                                 '--synology-arch', 'x86_64', '--output-dir', str(self.root / 'out')],
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('ELF', result.stderr)
        header = bytearray(64)
        header[:7] = b'\x7fELF\x02\x01\x01'
        header[16:20] = b'\x02\x00\xb7\x00'
        self.daemon.write_bytes(header)
        result = subprocess.run(['bash', str(ROOT / 'scripts/build-spk.sh'), '--binary', str(self.daemon),
                                 '--synology-arch', 'x86_64', '--output-dir', str(self.root / 'out')],
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('CPU does not match', result.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
