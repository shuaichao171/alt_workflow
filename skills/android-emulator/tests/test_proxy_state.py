"""Mock every ADB invocation; only synthetic settings and temporary files are used."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'proxy_state.py'
SPEC = importlib.util.spec_from_file_location('android_proxy_state', SCRIPT)
proxy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(proxy)

ABSENT = {'present': False, 'value': None}
TEMPORARY = '10.0.2.2:18888'


class FakeADB:
    def __init__(self, current):
        self.current = dict(current)
        self.avd = 'Synthetic_AVD'
        self.calls = []
        self.writes = []
        self.reads = 0
        self.before_read = None
        self.before_write = None
        self.list_result = None
        self.write_mode = 'ok'

    def __call__(self, command, **kwargs):
        assert command[:4] == ['fake-adb', '-s', 'emulator-5510', 'shell']
        assert kwargs.get('timeout') == 20 and not kwargs.get('shell', False)
        args = shlex.split(command[4])
        self.calls.append(args)
        stdout = ''
        if args == ['getprop', 'ro.boot.qemu.avd_name']:
            stdout = self.avd + '\n'
        elif args == ['settings', 'list', 'global']:
            self.reads += 1
            if self.before_read:
                self.before_read(self.reads)
            if self.list_result:
                return subprocess.CompletedProcess(command, *self.list_result)
            stdout = 'airplane_mode_on=0\n'
            if self.current['present']:
                stdout += 'http_proxy=' + self.current['value'] + '\n'
        elif args[:4] in (['settings', 'put', 'global', 'http_proxy'],
                           ['settings', 'delete', 'global', 'http_proxy']):
            if self.before_write:
                self.before_write(args)
            self.writes.append(args)
            if self.write_mode == 'fail':
                return subprocess.CompletedProcess(command, 1, '', 'sensitive previous proxy')
            if self.write_mode != 'ignore':
                if args[1] == 'put':
                    assert len(args) == 5
                    self.current = {'present': True, 'value': args[4]}
                else:
                    assert len(args) == 4
                    self.current = dict(ABSENT)
            if self.write_mode == 'timeout_after':
                raise subprocess.TimeoutExpired(command, 20, output='sensitive previous proxy')
        else:
            raise AssertionError('Unexpected mock ADB operation')
        return subprocess.CompletedProcess(command, 0, stdout, '')


class ProxyStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.state = self.root / 'task.json'
        self.device = proxy.Device('fake-adb', 'emulator-5510', 'Synthetic_AVD')
        self.fake = FakeADB(ABSENT)
        self.mock = patch.object(proxy.subprocess, 'run', side_effect=lambda *a, **k: self.fake(*a, **k))
        self.mock.start()
        self.addCleanup(self.mock.stop)

    def read_state(self):
        return json.loads(self.state.read_text(encoding='utf-8'))

    def cli(self, operation, *extra):
        args = [operation, '--adb', 'fake-adb', '--serial', self.device.serial,
                '--avd', self.device.avd, '--state', str(self.state), *extra]
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = proxy.main(args)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_absent_empty_literal_null_and_existing_value_restore_exactly(self):
        for original in (ABSENT, {'present': True, 'value': ''},
                         {'present': True, 'value': 'null'},
                         {'present': True, 'value': ' original.proxy:3128 '}):
            with self.subTest(original=original):
                state = self.root / ('case-' + str(len(list(self.root.iterdir()))) + '.json')
                self.fake = FakeADB(original)
                def durable_before_write(args):
                    saved = json.loads(state.read_text(encoding='utf-8'))
                    self.assertEqual(saved['schema'], 1)
                    self.assertEqual(saved['serial'], self.device.serial)
                    self.assertEqual(saved['avd'], self.device.avd)
                    self.assertEqual(saved['original'], original)
                    self.assertEqual(saved['applied'], {'present': True, 'value': TEMPORARY})
                    self.assertIn(saved['state'], ('prepared', 'restoring'))
                self.fake.before_write = durable_before_write
                proxy.apply(self.device, state, TEMPORARY)
                self.assertEqual(self.fake.current['value'], TEMPORARY)
                proxy.restore(self.device, state)
                self.assertEqual(self.fake.current, original)
                self.assertEqual(json.loads(state.read_text())['state'], 'restored')
                expected_action = 'put' if original['present'] else 'delete'
                self.assertEqual(self.fake.writes[-1][1], expected_action)

    def test_snapshot_cannot_be_overwritten(self):
        self.state.write_text('previous task recovery', encoding='utf-8')
        with self.assertRaises(proxy.ProxyError):
            proxy.apply(self.device, self.state, TEMPORARY)
        self.assertEqual(self.state.read_text(), 'previous task recovery')
        self.assertEqual(self.fake.calls, [])

    def test_read_failure_or_ambiguous_output_is_never_absence(self):
        for result in ((1, '', 'sensitive previous proxy'),
                       (0, 'Error: sensitive previous proxy', ''),
                       (0, 'http_proxy=one\nhttp_proxy=two\n', ''),
                       (0, 'other=1\n', 'sensitive previous proxy')):
            with self.subTest(result=result):
                self.fake.list_result = result
                code, stdout, stderr = self.cli('apply', '--proxy', TEMPORARY)
                self.assertEqual(code, 1)
                self.assertEqual(stdout, '')
                self.assertNotIn('sensitive previous proxy', stderr)
                self.assertFalse(self.state.exists())
                self.assertFalse(self.fake.writes)

    def test_snapshot_persistence_failure_precedes_settings_write(self):
        with patch.object(proxy.os, 'fsync', side_effect=OSError('sensitive previous proxy')):
            code, stdout, stderr = self.cli('apply', '--proxy', TEMPORARY)
        self.assertEqual(code, 1)
        self.assertEqual(stdout, '')
        self.assertNotIn('sensitive previous proxy', stderr)
        self.assertTrue(self.state.exists())
        self.assertEqual(self.fake.current, ABSENT)
        self.assertFalse(self.fake.writes)

    def test_empty_global_output_is_unconfirmed_not_proxy_absence(self):
        for output in ('', '\r\n\r\n'):
            with self.subTest(output=repr(output)):
                self.fake.list_result = (0, output, '')
                code, stdout, stderr = self.cli('apply', '--proxy', TEMPORARY)
                self.assertEqual(code, 1)
                self.assertEqual(stdout, '')
                self.assertIn('read is unconfirmed', stderr)
                self.assertFalse(self.state.exists())
                self.assertFalse(self.fake.writes)
        self.fake.list_result = (0, 'other=1\n', '')
        self.assertEqual(self.device.read_proxy(), ABSENT)

    def test_apply_rechecks_third_party_change_before_write(self):
        foreign = {'present': True, 'value': 'third.party:9999'}
        self.fake.before_read = lambda count: setattr(self.fake, 'current', foreign) if count == 2 else None
        with self.assertRaises(proxy.ProxyError):
            proxy.apply(self.device, self.state, TEMPORARY)
        self.assertFalse(self.fake.writes)
        self.assertEqual(self.fake.current, foreign)
        self.assertEqual(self.read_state()['original'], ABSENT)

    def test_apply_write_failure_and_timeout_keep_recovery_snapshot(self):
        for mode in ('fail', 'timeout_after', 'ignore'):
            with self.subTest(mode=mode):
                self.state = self.root / (mode + '.json')
                self.fake = FakeADB(ABSENT)
                self.fake.write_mode = mode
                code, stdout, stderr = self.cli('apply', '--proxy', TEMPORARY)
                self.assertEqual(code, 1)
                self.assertEqual(stdout, '')
                self.assertNotIn('sensitive previous proxy', stderr)
                self.assertEqual(self.read_state()['state'], 'prepared')
                self.fake.write_mode = 'ok'
                proxy.restore(self.device, self.state)
                self.assertEqual(self.fake.current, ABSENT)
                self.assertEqual(self.read_state()['state'], 'restored')

    def test_wrong_serial_or_recorded_avd_does_not_call_adb(self):
        proxy.apply(self.device, self.state, TEMPORARY)
        self.fake.calls.clear()
        for device in (proxy.Device('fake-adb', 'emulator-5512', self.device.avd),
                       proxy.Device('fake-adb', self.device.serial, 'Other_AVD')):
            with self.subTest(serial=device.serial, avd=device.avd), self.assertRaises(proxy.ProxyError):
                proxy.restore(device, self.state)
        self.assertEqual(self.fake.calls, [])

    def test_current_device_avd_mismatch_never_changes_settings(self):
        self.fake.avd = 'Other_AVD'
        with self.assertRaises(proxy.ProxyError):
            proxy.apply(self.device, self.state, TEMPORARY)
        self.assertFalse(self.state.exists())
        self.fake.avd = self.device.avd
        proxy.apply(self.device, self.state, TEMPORARY)
        self.fake.writes.clear()
        self.fake.avd = 'Other_AVD'
        with self.assertRaises(proxy.ProxyError):
            proxy.restore(self.device, self.state)
        self.assertFalse(self.fake.writes)

    def test_restore_refuses_third_party_value(self):
        proxy.apply(self.device, self.state, TEMPORARY)
        foreign = {'present': True, 'value': 'third.party:9999'}
        self.fake.current = foreign
        self.fake.writes.clear()
        code, stdout, stderr = self.cli('restore')
        self.assertEqual(code, 1)
        self.assertEqual(stdout, '')
        self.assertNotIn(foreign['value'], stderr)
        self.assertFalse(self.fake.writes)
        self.assertEqual(self.fake.current, foreign)
        self.assertEqual(self.read_state()['state'], 'applied')

    def test_restore_rechecks_third_party_change_after_preparation(self):
        proxy.apply(self.device, self.state, TEMPORARY)
        foreign = {'present': True, 'value': 'third.party:9999'}
        first_read = self.fake.reads + 2
        self.fake.before_read = lambda count: setattr(self.fake, 'current', foreign) if count == first_read else None
        self.fake.writes.clear()
        with self.assertRaises(proxy.ProxyError):
            proxy.restore(self.device, self.state)
        self.assertFalse(self.fake.writes)
        self.assertEqual(self.fake.current, foreign)
        self.assertEqual(self.read_state()['state'], 'restoring')

    def test_restore_failure_is_not_success_and_can_be_retried(self):
        proxy.apply(self.device, self.state, TEMPORARY)
        self.fake.write_mode = 'ignore'
        code, stdout, _ = self.cli('restore')
        self.assertEqual(code, 1)
        self.assertEqual(stdout, '')
        self.assertEqual(self.read_state()['state'], 'restoring')
        self.assertEqual(self.fake.current['value'], TEMPORARY)
        self.fake.write_mode = 'ok'
        code, stdout, _ = self.cli('restore')
        self.assertEqual(code, 0)
        self.assertIn('restored and verified', stdout)
        self.assertEqual(self.fake.current, ABSENT)

    def test_restore_command_failure_or_timeout_preserves_recovery(self):
        for mode in ('fail', 'timeout_after'):
            with self.subTest(mode=mode):
                self.state = self.root / ('restore-' + mode + '.json')
                self.fake = FakeADB(ABSENT)
                proxy.apply(self.device, self.state, TEMPORARY)
                self.fake.write_mode = mode
                code, stdout, stderr = self.cli('restore')
                self.assertEqual(code, 1)
                self.assertEqual(stdout, '')
                self.assertNotIn('sensitive previous proxy', stderr)
                self.assertEqual(self.read_state()['state'], 'restoring')
                self.fake.write_mode = 'ok'
                proxy.restore(self.device, self.state)
                self.assertEqual(self.fake.current, ABSENT)
                self.assertEqual(self.read_state()['state'], 'restored')

    def test_restored_snapshot_commit_failure_does_not_report_success(self):
        proxy.apply(self.device, self.state, TEMPORARY)
        original_save = proxy._save_state
        def save(path, state, phase):
            if phase == 'restored':
                raise OSError('sensitive previous proxy')
            original_save(path, state, phase)
        with patch.object(proxy, '_save_state', side_effect=save):
            code, stdout, stderr = self.cli('restore')
        self.assertEqual(code, 1)
        self.assertEqual(stdout, '')
        self.assertNotIn('sensitive previous proxy', stderr)
        self.assertEqual(self.fake.current, ABSENT)
        self.assertEqual(self.read_state()['state'], 'restoring')
        self.fake.writes.clear()
        proxy.restore(self.device, self.state)
        self.assertFalse(self.fake.writes)
        self.assertEqual(self.read_state()['state'], 'restored')

    def test_repeat_restore_never_reuses_completed_write_authority(self):
        proxy.apply(self.device, self.state, TEMPORARY)
        proxy.restore(self.device, self.state)
        self.fake.writes.clear()
        proxy.restore(self.device, self.state)
        self.assertFalse(self.fake.writes)
        for value in (TEMPORARY, 'third.party:9999'):
            self.fake.current = {'present': True, 'value': value}
            with self.assertRaises(proxy.ProxyError):
                proxy.restore(self.device, self.state)
            self.assertFalse(self.fake.writes)
            self.assertEqual(self.fake.current['value'], value)
            self.assertEqual(self.read_state()['state'], 'restored')

    def test_already_original_restore_and_identical_apply_need_no_remote_write(self):
        self.fake.current = {'present': True, 'value': TEMPORARY}
        proxy.apply(self.device, self.state, TEMPORARY)
        proxy.restore(self.device, self.state)
        self.assertFalse(self.fake.writes)
        self.assertEqual(self.read_state()['state'], 'restored')

    def test_remote_shell_values_are_one_argument_and_never_printed(self):
        original = "old proxy'; echo ORIGINAL_SECRET #"
        temporary = "temp'; echo TEMP_SECRET $(id) #"
        self.fake.current = {'present': True, 'value': original}
        code, stdout, stderr = self.cli('apply', '--proxy', temporary)
        self.assertEqual(code, 0, stderr)
        code, restored, error = self.cli('restore')
        self.assertEqual(code, 0, error)
        self.assertEqual(self.fake.writes[0][-1], temporary)
        self.assertEqual(self.fake.writes[1][-1], original)
        self.assertNotIn(original, stdout + stderr + restored + error)
        self.assertNotIn(temporary, stdout + stderr + restored + error)

    def test_corrupt_snapshot_fails_without_adb_or_value_disclosure(self):
        self.state.write_text('{"secret":"ORIGINAL_SECRET",broken}', encoding='utf-8')
        code, stdout, stderr = self.cli('restore')
        self.assertEqual(code, 1)
        self.assertEqual(stdout, '')
        self.assertNotIn('ORIGINAL_SECRET', stderr)
        self.assertFalse(self.fake.calls)


if __name__ == '__main__':
    unittest.main()
