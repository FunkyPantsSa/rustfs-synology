#!/usr/bin/env python3
"""Exercise package lifecycle failures without a NAS or the RustFS executable."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
import io
import json
import os
from pathlib import Path
import shutil
import signal
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]


def minimal_elf(machine):
    code = (b'\xb8\x3c\x00\x00\x00\x31\xff\x0f\x05' if machine == 62
            else b'\x00\x00\x80\xd2\xa8\x0b\x80\xd2\x01\x00\x00\xd4')
    size = 64 + 56 + len(code)
    header = struct.pack('<16sHHIQQQIHHHHHH', b'\x7fELF\x02\x01\x01' + bytes(9),
                         2, machine, 1, 0x400078, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    segment = struct.pack('<IIQQQQQQ', 1, 5, 0, 0x400000, 0x400000, size, size, 0x1000)
    return header + segment + code


class PackageLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture_tmp = tempfile.TemporaryDirectory(prefix='rustfs-native-fixture-')
        cls.fixture = Path(cls.fixture_tmp.name) / 'rustfs'
        subprocess.run(['cc', '-std=c99', '-Wall', '-Wextra', '-Werror',
                        str(ROOT / 'scripts/fixtures/rustfs-daemon.c'), '-o', str(cls.fixture)], check=True)
        cls.flock_path = shutil.which('flock')
        if cls.flock_path is None:
            cls.flock_path = str(Path(cls.fixture_tmp.name) / 'flock')
            subprocess.run(['cc', '-std=c99', '-Wall', '-Wextra', '-Werror',
                            str(ROOT / 'scripts/fixtures/flock.c'), '-o', cls.flock_path], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.fixture_tmp.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="rustfs-package-test-")
        self.root = Path(self.tmp.name)
        self.process_groups = []
        self.target = self.root / "target"
        self.var = self.root / "var"
        (self.target / "bin").mkdir(parents=True)
        shutil.copytree(ROOT / 'templates/ui', self.target / 'ui')
        self.daemon = self.target / "bin/rustfs"
        shutil.copyfile(self.fixture, self.daemon)
        self.daemon.chmod(0o755)
        self.env = dict(os.environ, SYNOPKG_PKGDEST=str(self.target), SYNOPKG_PKGVAR=str(self.var))
        for key in list(self.env):
            if key.startswith(('RUSTFS_', 'MOCK_', 'wizard_', 'SYNOPKG_TEMP_')):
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
        self.assertRegex(first, r"RUSTFS_ACCESS_KEY='[0-9a-f]{20}'\n")
        self.assertRegex(first, r"RUSTFS_SECRET_KEY='[0-9a-f]{40}'\n")
        self.assertEqual(self.config_values()[2:4], [':30900', ':30901'])
        self.assertTrue((self.var / 'data').is_dir())
        self.assertEqual(config.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.install().read_text(), first)

    def test_wizard_selects_an_existing_custom_data_directory(self):
        data = self.root / "user's-data"
        data.mkdir()
        self.env.update(wizard_data_dir=str(data), SYNOPKG_PKG_STATUS='INSTALL')
        self.assertEqual(self.run_script('preinst').returncode, 0)
        self.install()
        self.assertEqual(self.config_values()[4], str(data.resolve()))

    def test_migration_resumes_without_activating_incomplete_data(self):
        source = self.root / 'old data'
        target = self.root / 'new-data'
        target.mkdir()
        (source / '.rustfs.sys').mkdir(parents=True)
        (source / '.rustfs.sys/format.json').write_text('{"format":"xl-single"}')
        (source / 'bucket').mkdir()
        (source / 'bucket/object').write_bytes(b'old object')
        original = self.install().read_bytes()
        marker = target / '.rustfs-spk-migration'
        marker.write_text(str(source.resolve()) + '\n')
        (target / 'bucket').mkdir()
        wrong = target / 'bucket/object'
        wrong.write_bytes(b'bad object')
        self.env.update(wizard_data_dir=str(target), wizard_migrate_from=str(source), SYNOPKG_PKG_STATUS='INSTALL')
        failed = self.run_script('postinst')
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('could not be verified', failed.stderr)
        self.assertEqual((self.var / 'rustfs.env').read_bytes(), original)
        self.assertEqual(wrong.read_bytes(), b'bad object')
        wrong.unlink()
        self.install()
        self.assertEqual(wrong.read_bytes(), b'old object')
        self.assertEqual((target / '.rustfs.sys/format.json').read_bytes(),
                         (source / '.rustfs.sys/format.json').read_bytes())
        self.assertFalse(marker.exists())
        self.assertEqual(self.config_values()[4], str(target.resolve()))
        self.assertEqual((source / 'bucket/object').read_bytes(), b'old object')
        migrated = (self.var / 'rustfs.env').read_bytes()
        self.assertEqual(self.install().read_bytes(), migrated)

    def test_migration_rejects_overlapping_and_unrelated_destinations(self):
        source = self.root / 'old-data'
        (source / '.rustfs.sys').mkdir(parents=True)
        (source / '.rustfs.sys/format.json').write_text('{"format":"xl-single"}')
        target = self.root / 'unrelated'
        target.mkdir()
        (target / 'keep').write_bytes(b'unrelated file')
        config = self.var / 'rustfs.env'
        for destination, error in [(source, 'separate source'), (target, 'not empty')]:
            with self.subTest(destination=destination):
                self.env.update(wizard_data_dir=str(destination), wizard_migrate_from=str(source))
                result = self.run_script('postinst')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(error, result.stderr)
                self.assertFalse(config.exists())
        self.assertEqual((target / 'keep').read_bytes(), b'unrelated file')

    def config_values(self):
        result = subprocess.run(
            ['sh', '-c', '. "$1"; printf "%s\\n" "$RUSTFS_ACCESS_KEY" "$RUSTFS_SECRET_KEY" '
             '"$RUSTFS_ADDRESS" "${RUSTFS_CONSOLE_ADDRESS:-}" "${RUSTFS_VOLUMES:-}"',
             'read-config', str(self.var / 'rustfs.env')],
            text=True, capture_output=True, check=True)
        return result.stdout.splitlines()

    def test_wizard_install_sets_ports_and_quotes_credentials_as_data(self):
        marker = self.root / 'must-not-exist'
        access = "my'key-$HOME"
        secret = "sk' " + chr(34) + f" $(touch {marker}) `touch {marker}` " + chr(92) + " $HOME"
        self.env.update(wizard_api_port='19000', wizard_web_port='19001',
                        wizard_access_key=access, wizard_secret_key=secret)
        result = self.run_script('preinst')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.var.exists())
        self.install()
        self.assertEqual(self.config_values()[:4], [access, secret, ':19000', ':19001'])
        self.assertFalse(marker.exists())
        original = (self.var / 'rustfs.env').read_bytes()
        self.assertEqual(self.run_script('postupgrade').returncode, 0)
        self.assertEqual((self.var / 'rustfs.env').read_bytes(), original)
        self.assertEqual(self.run_script('start-stop-status', 'start').returncode, 0)
        self.assertNotIn(secret, (self.var / 'logs/rustfs.log').read_text())

    def dsm_entry(self):
        """The deploy-time generated DSM app entry from target/ui/config."""
        entry = json.loads((self.target / 'ui/config').read_text())['.url']['com.rustfs.console']
        self.assertEqual(entry['type'], 'url')
        self.assertEqual(entry['icon'], 'images/rustfs_{0}.png')
        self.assertEqual(entry['title'], 'RustFS')
        self.assertEqual(entry['allUsers'], True)
        return entry

    def test_console_shortcut_tracks_install_upgrade_and_manual_restart(self):
        self.env.update(wizard_api_port='19000', wizard_web_port='19001',
                        wizard_access_key='my-access', wizard_secret_key="my' secret")
        config = self.install()
        settings = self.target / 'ui/console-settings.js'
        expected = 'window.RUSTFS_CONSOLE_PORT = 19001;\nwindow.RUSTFS_CONSOLE_PROTOCOL = "http";\n'
        self.assertEqual(settings.read_text(), expected)
        self.assertEqual(settings.stat().st_mode & 0o777, 0o644)
        self.assertNotIn('my-access', settings.read_text())
        self.assertNotIn('secret', settings.read_text())
        entry = self.dsm_entry()
        self.assertRegex(entry['url'], r'^http://[^/]+:19001/rustfs/console/$')
        self.assertNotIn('my-access', entry['url'])
        self.assertNotIn('secret', entry['url'])
        self.env['wizard_web_port'] = '29001'
        self.assertEqual(self.run_script('postupgrade').returncode, 0)
        self.assertIn('PORT = 29001;', settings.read_text())
        self.assertRegex(self.dsm_entry()['url'], r'^http://[^/]+:29001/rustfs/console/$')
        config.write_text(config.read_text() + "\nRUSTFS_CONSOLE_ADDRESS='[::]:39001'\n"
                          "RUSTFS_TLS_PATH='/private/certs'\nRUSTFS_STARTUP_SECONDS=1\n"
                          "RUSTFS_DSM_CONSOLE_HOST='nas.example.test'\n")
        settings.write_text('stale settings')
        self.assertEqual(self.run_script('start-stop-status', 'start').returncode, 0)
        self.assertEqual(settings.read_text(), 'window.RUSTFS_CONSOLE_PORT = 39001;\n'
                                              'window.RUSTFS_CONSOLE_PROTOCOL = "https";\n'
                                              'window.RUSTFS_CONSOLE_HOST = "nas.example.test";\n')
        self.assertEqual(self.dsm_entry()['url'], 'https://nas.example.test:39001/rustfs/console/')
        self.assertEqual(list((self.target / 'ui').glob('.console-settings.*')), [])
        self.assertEqual(list((self.target / 'ui').glob('.config.*')), [])

    def test_console_shortcut_rejects_script_injection_without_publishing(self):
        config = self.install()
        settings = self.target / 'ui/console-settings.js'
        original = settings.read_bytes()
        entry_config = self.target / 'ui/config'
        original_entry = entry_config.read_bytes()
        config.write_text(config.read_text() + "\nRUSTFS_CONSOLE_ADDRESS=':9001;alert(1)'\n")
        result = self.run_script('postupgrade')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('invalid Web console port', result.stderr)
        self.assertEqual(settings.read_bytes(), original)
        self.assertEqual(entry_config.read_bytes(), original_entry)
        self.assertEqual(list((self.target / 'ui').glob('.console-settings.*')), [])
        self.assertEqual(list((self.target / 'ui').glob('.config.*')), [])

    def test_custom_settings_reach_the_daemon_environment(self):
        self.env.update(wizard_api_port='19000', wizard_web_port='19001',
                        wizard_access_key='custom-access', wizard_secret_key="custom' $secret")
        self.install()
        for name, value in (
                ('ADDRESS', ':19000'), ('CONSOLE_ADDRESS', ':19001'),
                ('ACCESS_KEY', 'custom-access'), ('SECRET_KEY', "custom' $secret")):
            self.env['MOCK_EXPECT_' + name] = value
        self.env['RUSTFS_STARTUP_SECONDS'] = '1'
        result = self.run_script('start-stop-status', 'start')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.run_script('start-stop-status', 'status').returncode, 0)

    def test_upgrade_applies_only_selected_settings_and_preserves_bindings(self):
        config = self.install()
        config.write_text("# keep custom options\nRUSTFS_ACCESS_KEY='old-access'\n"
                          "RUSTFS_SECRET_KEY='old-secret'\nRUSTFS_ADDRESS='127.0.0.1:19000'\n"
                          "RUSTFS_CONSOLE_ADDRESS='[::1]:19001'\nRUSTFS_VOLUMES='/keep data'\n"
                          "RUSTFS_CONSOLE_ENABLE=false\n")
        self.env.update(wizard_api_port='29000', wizard_web_port='29001',
                        wizard_access_key='new-access', wizard_secret_key="new' secret")
        self.assertEqual(self.run_script('preupgrade').returncode, 0)
        result = self.run_script('postinst')
        self.assertEqual(result.returncode, 0, result.stderr)
        applied = config.read_bytes()
        result = self.run_script('postupgrade')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(config.read_bytes(), applied)
        self.assertEqual(self.config_values(), ['new-access', "new' secret", '127.0.0.1:29000',
                                               '[::1]:29001', '/keep data'])
        self.assertIn('RUSTFS_CONSOLE_ENABLE=false', config.read_text())
        for key in ('wizard_api_port', 'wizard_web_port', 'wizard_access_key', 'wizard_secret_key'):
            self.env[key] = ''
        original = config.read_bytes()
        self.assertEqual(self.run_script('postupgrade').returncode, 0)
        self.assertEqual(config.read_bytes(), original)
        self.assertEqual(config.stat().st_mode & 0o777, 0o600)

    def test_upgrade_one_port_preserves_other_port_and_credentials(self):
        self.install()
        before = self.config_values()
        self.env['wizard_web_port'] = '19001'
        self.assertEqual(self.run_script('postupgrade').returncode, 0)
        after = self.config_values()
        self.assertEqual(after[:3], before[:3])
        self.assertEqual(after[3], ':19001')

    def test_invalid_wizard_values_fail_before_writing_and_do_not_leak_secrets(self):
        config = self.install()
        original = config.read_bytes()
        cases = [
            {'wizard_api_port': value} for value in
            ('0', '80', '1023', '65536', '999999999999999999999999', 'abc', '09000', '9000;id')
        ] + [
            {'wizard_api_port': '19000', 'wizard_web_port': '19000'},
            {'wizard_api_port': '30901'},
            {'wizard_access_key': 'new-access'},
            {'wizard_secret_key': 'only-secret'},
            {'wizard_access_key': 'ab', 'wizard_secret_key': 'private-secret'},
            {'wizard_access_key': 'valid-access', 'wizard_secret_key': 'short'},
            {'wizard_access_key': 'valid-access', 'wizard_secret_key': 'private\nsecret'},
            {'wizard_access_key': 'rustfsadmin', 'wizard_secret_key': 'private-secret'},
            {'wizard_access_key': 'bad/access', 'wizard_secret_key': 'private-secret'},
            {'wizard_access_key': 'keystone:private-access', 'wizard_secret_key': 'private-secret'},
        ]
        self.env['SYNOPKG_TEMP_LOGFILE'] = str(self.root / 'wizard-error')
        base = self.env.copy()
        for values in cases:
            with self.subTest(values=values):
                self.env = dict(base, **values)
                for hook in ('preinst', 'preupgrade', 'postinst', 'postupgrade'):
                    result = self.run_script(hook)
                    self.assertNotEqual(result.returncode, 0, (hook, values))
                    output = result.stdout + result.stderr + (self.root / 'wizard-error').read_text()
                    self.assertNotIn('private-secret', output)
                    self.assertEqual(config.read_bytes(), original)
                self.assertEqual(list(self.var.glob('.rustfs.env.*')), [])

    def concurrent_deployments(self, web_port):
        self.install()
        stubs = self.root / 'stubs'
        stubs.mkdir()
        ready, release = self.root / 'commit-ready', self.root / 'commit-release'
        real_mv = shutil.which('mv')
        gate = stubs / 'mv'
        gate.write_text('#!' + sys.executable + '\n'
                        'import os, sys, time\nfrom pathlib import Path\n'
                        'if os.environ.get("wizard_api_port") == "19000":\n'
                        f' Path({str(ready)!r}).touch()\n'
                        ' deadline = time.monotonic() + 10\n'
                        f' while not Path({str(release)!r}).exists():\n'
                        '  if time.monotonic() >= deadline: sys.exit(73)\n'
                        '  time.sleep(0.01)\n'
                        f'os.execv({real_mv!r}, ["mv", *sys.argv[1:]])\n')
        gate.chmod(0o755)
        self.env['PATH'] = str(stubs) + os.pathsep + self.env['PATH']
        first_env = dict(self.env, wizard_api_port='19000')
        second_env = dict(self.env, wizard_web_port=web_port)

        def deploy(env):
            return subprocess.run(['sh', str(ROOT / 'templates/postinst')], env=env,
                                  text=True, capture_output=True, timeout=20)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(deploy, first_env)
            try:
                deadline = time.monotonic() + 5
                while not ready.exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(ready.exists(), 'First deployment never reached atomic commit')
                second = pool.submit(deploy, second_env)
                try:
                    second.result(timeout=0.5)
                except FutureTimeout:
                    pass  # A serialized deployment waits for the first commit.
            finally:
                release.touch()
            return first.result(timeout=15), second.result(timeout=15)

    def test_concurrent_deployments_preserve_each_selected_setting(self):
        first, second = self.concurrent_deployments('19001')
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(self.config_values()[2:4], [':19000', ':19001'])

    def test_concurrent_deployments_recheck_port_conflicts(self):
        first, second = self.concurrent_deployments('19000')
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertNotEqual(second.returncode, 0)
        self.assertIn('must be different', second.stderr)
        self.assertEqual(self.config_values()[2:4], [':19000', ':30901'])

    def test_deployment_rejects_non_regular_config_target(self):
        self.var.mkdir()
        config = self.var / 'rustfs.env'
        config.mkdir(mode=0o755)
        for hook in ('preinst', 'postinst', 'preupgrade', 'postupgrade'):
            with self.subTest(hook=hook):
                result = self.run_script(hook)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('regular file', result.stderr)
                self.assertTrue(config.is_dir())
                self.assertEqual(config.stat().st_mode & 0o777, 0o755)
                self.assertEqual(list(config.iterdir()), [])
                self.assertEqual(list(self.var.glob('.rustfs.env.*')), [])

    def test_upgrade_rejects_numerically_equal_existing_ports(self):
        config = self.install()
        for address_key, wizard_key, old_port in (
                ('RUSTFS_CONSOLE_ADDRESS', 'wizard_api_port', '09001'),
                ('RUSTFS_ADDRESS', 'wizard_web_port', '0000000000000000009001')):
            original = ("RUSTFS_ACCESS_KEY='existing-access'\n"
                        "RUSTFS_SECRET_KEY='existing-secret'\n"
                        "RUSTFS_ADDRESS='127.0.0.1:19000'\n"
                        "RUSTFS_CONSOLE_ADDRESS='[::1]:19001'\n"
                        f"{address_key}='127.0.0.1:{old_port}'\n")
            config.write_text(original)
            self.env.pop('wizard_api_port', None)
            self.env.pop('wizard_web_port', None)
            self.env[wizard_key] = '9001'
            for hook in ('preupgrade', 'postupgrade'):
                with self.subTest(hook=hook, address_key=address_key):
                    result = self.run_script(hook)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('must be different', result.stderr)
                    self.assertEqual(config.read_text(), original)

    def test_wizard_port_boundaries(self):
        self.env.update(wizard_api_port='1024', wizard_web_port='65535')
        self.install()
        self.assertEqual(self.config_values()[2:4], [':1024', ':65535'])

    def test_upgrades_unconfigured_0001_only_once(self):
        self.var.mkdir()
        config = self.var / 'rustfs.env'
        config.write_text('RUSTFS_ACCESS_KEY=\nRUSTFS_SECRET_KEY=\nRUSTFS_ADDRESS=:19000\n')
        self.install()
        migrated = config.read_text()
        self.assertIn('RUSTFS_ADDRESS=:19000', migrated)
        self.assertRegex(migrated, r"RUSTFS_SECRET_KEY='[0-9a-f]{40}'\n")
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

    def test_daemon_path_in_unrelated_arguments_never_matches(self):
        self.install()
        for argument in (str(self.daemon), str(self.daemon) + '-other'):
            unrelated = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)', argument])
            try:
                (self.var / 'rustfs.pid').write_text(str(unrelated.pid))
                self.assertEqual(self.run_script('start-stop-status', 'status').returncode, 3)
                self.assertEqual(self.run_script('start-stop-status', 'stop').returncode, 0)
                self.assertIsNone(unrelated.poll())
            finally:
                if unrelated.poll() is None:
                    unrelated.terminate()
                unrelated.wait(timeout=5)

    def wait_for_daemon_log(self):
        log = self.var / 'logs/rustfs.log'
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if log.exists() and 'mock service started' in log.read_text():
                return
            time.sleep(0.02)
        self.fail('Mock daemon did not start')

    def test_concurrent_starts_launch_exactly_one_process(self):
        self.install()
        self.env['RUSTFS_STARTUP_SECONDS'] = '1'
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.run_script('start-stop-status', 'start'), range(4)))
        self.assertEqual([r.returncode for r in results], [0] * 4,
                         [(r.stdout, r.stderr) for r in results])
        self.assertEqual((self.var / 'logs/rustfs.log').read_text().count('mock service started'), 1)
        self.assertEqual(self.run_script('start-stop-status', 'stop').returncode, 0)
        self.assertEqual(self.run_script('start-stop-status', 'status').returncode, 3)

    def test_flock_backend_serializes_and_does_not_leak_to_daemon(self):
        self.install()
        self.env['PATH'] = str(Path(self.flock_path).parent) + os.pathsep + self.env['PATH']
        self.env['RUSTFS_STARTUP_SECONDS'] = '1'
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda _: self.run_script('start-stop-status', 'start'), range(3)))
        self.assertEqual([r.returncode for r in results], [0] * 3,
                         [(r.stdout, r.stderr) for r in results])
        self.assertEqual((self.var / 'logs/rustfs.log').read_text().count('mock service started'), 1)
        self.assertEqual(self.run_script('start-stop-status', 'stop').returncode, 0)
        # A persistent flock file is correct: the kernel lock is no longer held.
        self.assertTrue((self.var / 'rustfs.lifecycle.lock').is_file())
        self.assertEqual(self.run_script('start-stop-status', 'status').returncode, 3)

    def test_stop_waits_for_in_progress_start(self):
        self.install()
        self.env['RUSTFS_STARTUP_SECONDS'] = '2'
        with ThreadPoolExecutor(max_workers=1) as pool:
            starting = pool.submit(self.run_script, 'start-stop-status', 'start')
            self.wait_for_daemon_log()
            stopped = self.run_script('start-stop-status', 'stop')
            started = starting.result(timeout=15)
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertEqual(stopped.returncode, 0, stopped.stderr)
        self.assertEqual(self.run_script('start-stop-status', 'status').returncode, 3)

    def test_killed_start_releases_lock_without_relaunching_daemon(self):
        self.install()
        self.env['RUSTFS_STARTUP_SECONDS'] = '5'
        process = subprocess.Popen(['sh', str(ROOT / 'templates/start-stop-status'), 'start'],
                                   env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, start_new_session=True)
        self.process_groups.append(process.pid)
        self.wait_for_daemon_log()
        process.kill()
        process.communicate(timeout=10)
        self.assertEqual(self.run_script('start-stop-status', 'start').returncode, 0)
        self.assertEqual((self.var / 'logs/rustfs.log').read_text().count('mock service started'), 1)
        self.assertEqual(self.run_script('start-stop-status', 'stop').returncode, 0)

    def test_signal_during_pid_commit_never_loses_daemon(self):
        config = self.install()
        config.write_text(config.read_text() + r'''
printf() {
  if [ "$#" -eq 2 ] && [ "$1" = '%s\n' ]; then
    case "$2" in
      ''|*[!0-9]*) ;;
      *) command printf '%s\n' "$2" > "$MOCK_CAPTURED_PID"
         kill "-$MOCK_START_SIGNAL" "$$" ;;
    esac
  fi
  command printf "$@"
}
''')
        captured = self.root / 'captured-start-pid'
        self.env.update(MOCK_CAPTURED_PID=str(captured), RUSTFS_STARTUP_SECONDS='1')
        for name, code in (('HUP', 129), ('INT', 130), ('TERM', 143)):
            with self.subTest(signal=name):
                self.env['MOCK_START_SIGNAL'] = name
                result = self.run_script('start-stop-status', 'start')
                self.assertEqual(result.returncode, code, result.stderr)
                pid = int(captured.read_text())
                stopped = self.run_script('start-stop-status', 'stop')
                self.assertEqual(stopped.returncode, 0, stopped.stderr)
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    state = subprocess.run(['ps', '-ww', '-p', str(pid), '-o', 'comm='],
                                           text=True, capture_output=True)
                    if not state.stdout.strip().endswith('/bin/rustfs'):
                        break
                    time.sleep(0.02)
                else:
                    self.fail(f'{name} left an unregistered fixture daemon (PID {pid})')
                self.assertFalse((self.var / 'rustfs.pid').exists())

    def test_failed_start_does_not_leave_lock_held(self):
        self.install()
        self.env['MOCK_VERSION_EXIT'] = '77'
        self.assertNotEqual(self.run_script('start-stop-status', 'start').returncode, 0)
        self.env.pop('MOCK_VERSION_EXIT')
        self.env['RUSTFS_STARTUP_SECONDS'] = '1'
        result = self.run_script('start-stop-status', 'start')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_start_stop_with_symlinked_target_and_spaces(self):
        actual = self.root / 'actual target with spaces'
        self.target.rename(actual)
        self.target.symlink_to(actual, target_is_directory=True)
        self.install()
        self.env['RUSTFS_STARTUP_SECONDS'] = '1'
        started = self.run_script('start-stop-status', 'start')
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertEqual(self.run_script('start-stop-status', 'status').returncode, 0)
        self.assertEqual(self.run_script('start-stop-status', 'stop').returncode, 0)
        self.assertEqual(self.run_script('start-stop-status', 'status').returncode, 3)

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
        # The native daemon fixture is a valid ELF on Linux; use explicit non-ELF data.
        self.daemon.write_bytes(b'#!/bin/sh\nexit 0\n')
        result = subprocess.run(['bash', str(ROOT / 'scripts/build-spk.sh'), '--binary', str(self.daemon),
                                 '--synology-arch', 'x86_64', '--output-dir', str(self.root / 'out')],
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('ELF', result.stderr)
        self.daemon.write_bytes(minimal_elf(183))
        result = subprocess.run(['bash', str(ROOT / 'scripts/build-spk.sh'), '--binary', str(self.daemon),
                                 '--synology-arch', 'x86_64', '--output-dir', str(self.root / 'out')],
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('CPU does not match', result.stderr)


class PackageArchiveTests(unittest.TestCase):
    def test_both_archives_include_working_hooks_wizards_and_icons(self):
        with tempfile.TemporaryDirectory(prefix='rustfs-archive-test-') as directory:
            root = Path(directory)
            for architecture, machine in [('x86_64', 62), ('armv8', 183)]:
                with self.subTest(architecture=architecture):
                    binary = root / f'rustfs-{architecture}'
                    binary.write_bytes(minimal_elf(machine))
                    binary.chmod(0o755)
                    result = subprocess.run(
                        ['bash', str(ROOT / 'scripts/build-spk.sh'), '--binary', str(binary),
                         '--synology-arch', architecture, '--build-date', '20261207', '--output-dir', str(root)],
                        text=True, capture_output=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    spk = root / f'rustfs-1.0.7-20261207-r01-synology-{architecture}.spk'
                    with tarfile.open(spk) as archive:
                        info = archive.extractfile('INFO').read().decode()
                        self.assertIn('version="1.0.7-2026120701"', info)
                        self.assertIn('maintainer="rustfs"', info)
                        self.assertIn('maintainer_url="https://github.com/FunkyPantsSa/rustfs-synology"', info)
                        self.assertIn('helpurl="https://github.com/rustfs/rustfs"', info)
                        self.assertIn(f'arch="{architecture}"', info)
                        self.assertIn('dsmuidir="ui"', info)
                        self.assertIn('dsmappname="com.rustfs.console"', info)
                        self.assertIn('silent_upgrade="yes"', info)
                        with tarfile.open(fileobj=io.BytesIO(archive.extractfile('package.tgz').read()),
                                          mode='r:gz') as payload:
                            ui_config = json.load(payload.extractfile('ui/config'))
                            app = ui_config['.url']['com.rustfs.console']
                            self.assertEqual(app['type'], 'url')
                            self.assertEqual(app['url'], '3rdparty/rustfs/index.html')
                            self.assertEqual(app['icon'], 'images/rustfs_{0}.png')
                            for name in ('config', 'index.html', 'launcher.js', 'launcher.css', 'console-settings.js'):
                                member = payload.getmember('ui/' + name)
                                self.assertEqual(member.mode & 0o777, 0o644)
                                destination = root / architecture / 'target/ui' / name
                                destination.parent.mkdir(parents=True, exist_ok=True)
                                destination.write_bytes(payload.extractfile(member).read())
                            for size in (16, 24, 32, 48, 64, 72, 256):
                                png = payload.extractfile(f'ui/images/rustfs_{size}.png').read()
                                self.assertEqual(png[:8], b'\x89PNG\r\n\x1a\n')
                                self.assertEqual(int.from_bytes(png[16:20], 'big'), size)
                                self.assertEqual(int.from_bytes(png[20:24], 'big'), size)
                        for name, size in [('PACKAGE_ICON.PNG', 64), ('PACKAGE_ICON_256.PNG', 256)]:
                            png = archive.extractfile(name).read()
                            self.assertEqual(png[:8], b'\x89PNG\r\n\x1a\n')
                            self.assertEqual(int.from_bytes(png[16:20], 'big'), size)
                            self.assertEqual(int.from_bytes(png[20:24], 'big'), size)
                        wizard_name = 'WIZARD_UIFILES/install_uifile.sh'
                        self.assertFalse(any(name.startswith('WIZARD_UIFILES/upgrade_uifile')
                                             for name in archive.getnames()))
                        self.assertEqual(archive.getmember(wizard_name).mode & 0o777, 0o755)
                        wizard = root / 'install_uifile.sh'
                        wizard.write_bytes(archive.extractfile(wizard_name).read())
                        wizard_log = root / 'wizard.json'
                        for volume, data_dir in [('/volume2', '/volume2/@appdata/rustfs/data'),
                                                 ('', '/var/packages/rustfs/var/data')]:
                            subprocess.run(['sh', str(wizard)], check=True, env=dict(
                                os.environ, SYNOPKG_PKGDEST_VOL=volume, SYNOPKG_TEMP_LOGFILE=str(wizard_log)))
                            steps = json.loads(wizard_log.read_text())
                            items = [item for step in steps for item in step['items']]
                            self.assertIn(data_dir, items[0]['desc'])
                            fields = {field['key']: field['defaultValue']
                                      for item in items for field in item['subitems']}
                            self.assertEqual(fields, {'wizard_api_port': '30900', 'wizard_web_port': '30901',
                                                      'wizard_access_key': '', 'wizard_secret_key': '',
                                                      'wizard_data_dir': '', 'wizard_migrate_from': ''})
                        scripts = root / architecture / 'scripts'
                        scripts.mkdir(parents=True)
                        for name in ('deploy-config', 'package-lock', 'sync-console-link', 'migrate-data', 'preinst', 'postinst', 'preupgrade',
                                     'postupgrade', 'start-stop-status', 'postuninst'):
                            member = archive.getmember(f'scripts/{name}')
                            expected_mode = 0o644 if name in ('deploy-config', 'package-lock', 'sync-console-link', 'migrate-data') else 0o755
                            self.assertEqual(member.mode & 0o777, expected_mode)
                            (scripts / name).write_bytes(archive.extractfile(member).read())
                    env = {key: value for key, value in os.environ.items()
                           if not key.startswith(('RUSTFS_', 'wizard_', 'SYNOPKG_TEMP_'))}
                    env.update(SYNOPKG_PKGVAR=str(root / architecture / 'var'),
                               SYNOPKG_PKGDEST=str(root / architecture / 'target'),
                               wizard_api_port='19000', wizard_web_port='19001',
                               wizard_access_key='archive-access', wizard_secret_key="archive' secret",
                               SYNOPKG_PKG_STATUS='INSTALL')
                    for hook in ('preinst', 'postinst'):
                        result = subprocess.run(['sh', str(scripts / hook)], env=env,
                                                text=True, capture_output=True)
                        self.assertEqual(result.returncode, 0, (hook, result.stderr))
                    config = root / architecture / 'var/rustfs.env'
                    data = root / architecture / 'var/data/object'
                    data.write_bytes(b'existing S3 data')
                    original = config.read_bytes()
                    env.update(SYNOPKG_PKG_STATUS='UPGRADE', wizard_api_port='30900', wizard_web_port='30901',
                               wizard_access_key='new-access', wizard_secret_key='new-secret',
                               wizard_data_dir='/missing/new-data', wizard_migrate_from='/missing/old-data')
                    for hook in ('preupgrade', 'preinst', 'postinst', 'postupgrade'):
                        result = subprocess.run(['sh', str(scripts / hook)], env=env,
                                                text=True, capture_output=True)
                        self.assertEqual(result.returncode, 0, (hook, result.stderr))
                    self.assertEqual(config.read_bytes(), original)
                    self.assertEqual(data.read_bytes(), b'existing S3 data')
                    self.assertIn("RUSTFS_ADDRESS=':19000'", config.read_text())
                    self.assertEqual(config.read_text().count('RUSTFS_ACCESS_KEY='), 1)
                    self.assertEqual(config.stat().st_mode & 0o777, 0o600)
                    settings = root / architecture / 'target/ui/console-settings.js'
                    self.assertIn('PORT = 19001;', settings.read_text())
                    self.assertNotIn('archive-access', settings.read_text())
                    self.assertNotIn('secret', settings.read_text())
                    entry = json.loads((root / architecture / 'target/ui/config').read_text())['.url']['com.rustfs.console']
                    self.assertRegex(entry['url'], r'^http://[^/]+:19001/rustfs/console/$')
                    self.assertNotIn('archive-access', entry['url'])
                    self.assertNotIn('secret', entry['url'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
