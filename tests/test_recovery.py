import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from tuya_client import TuyaClient
import requests


def response(status=200, **body):
    r = Mock(status_code=status)
    r.json.return_value = body
    if status >= 400:
        r.raise_for_status.side_effect = requests.HTTPError('test status')
    return r


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.client = TuyaClient(Path(self.temp.name))
        self.client.login = {'uid': 'test', 'sid': 'test'}

    def tearDown(self):
        self.temp.cleanup()

    def test_expired_retry_has_one_login_and_two_requests(self):
        self.client.session.post = Mock(side_effect=[
            response(success=False, errorCode='USER_SESSION_LOSS'),
            response(success=True, result=[]),
        ])
        with patch.object(self.client, '_try_password_relogin', return_value=True) as renew:
            self.assertTrue(self.client._post('/test')['success'])
            self.assertEqual(renew.call_count, 1)
            self.assertEqual(self.client.session.post.call_count, 2)

    def test_failed_retry_does_not_login_twice(self):
        self.client.session.post = Mock(return_value=response(success=False, errorCode='USER_SESSION_INVALID'))
        with patch.object(self.client, '_try_password_relogin', return_value=True) as renew:
            with self.assertRaises(RuntimeError):
                self.client._post('/test')
            self.assertEqual(renew.call_count, 1)
            self.assertEqual(self.client.session.post.call_count, 2)

    def test_network_error_does_not_trigger_login(self):
        self.client.session.post = Mock(side_effect=requests.Timeout())
        with patch.object(self.client, '_try_password_relogin') as renew:
            with self.assertRaises(requests.Timeout):
                self.client.ensure_session()
            renew.assert_not_called()

    def test_permission_denied_does_not_trigger_login(self):
        self.client.session.post = Mock(return_value=response(403, success=False, errorCode='PERMISSION_DENIED'))
        with patch.object(self.client, '_try_password_relogin') as renew:
            with self.assertRaises(requests.HTTPError):
                self.client._post('/test')
            renew.assert_not_called()

    def test_failed_password_recovery_has_cooldown_and_no_secret_error(self):
        self.client._write_private(self.client._cloud_auth_path(), {'email': 'test@example.invalid', 'password': 'secret-test'})
        with patch.object(self.client, 'password_login', side_effect=RuntimeError('secret-test')) as login:
            self.assertFalse(self.client._try_password_relogin())
            self.assertFalse(self.client._try_password_relogin())
            self.assertEqual(login.call_count, 1)
            self.assertNotIn('secret-test', self.client.last_error)

    def test_private_credentials_and_logout(self):
        with patch.object(self.client, 'password_login', return_value={'sid': 'test'}):
            self.client.login_with_password('test@example.invalid', 'secret-test', auto_renew=True)
        path = self.client._cloud_auth_path()
        if os.name != 'nt':
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.client.logout()
        self.assertFalse(path.exists())

    def test_app_start_does_not_require_bashio_functions(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            for name, body in [('python3', '#!/bin/sh\nprintf app-started'), ('bashio', '#!/bin/sh\nexit 0')]:
                f = p / name
                f.write_text(body)
                f.chmod(0o755)
            env = dict(os.environ, PATH=str(p)+os.pathsep+os.environ['PATH'],
                       XDG_DATA_HOME=str(p/'data'), XDG_CONFIG_HOME=str(p/'config'),
                       TUYA_BRIDGE_ROOT=str(p/'empty-app'))
            r = subprocess.run(['bash', str(ROOT/'homeassistant/tuya_rtsp_bridge/run.sh')], env=env,
                               text=True, capture_output=True, timeout=10)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn('app-started', r.stdout)
            self.assertNotIn('command not found', r.stderr)


class WatchdogIdentityTests(unittest.TestCase):
    def test_reused_pid_does_not_suppress_watchdog(self):
        import rtsp_watchdog as wd
        with tempfile.TemporaryDirectory() as td:
            lock = Path(td) / 'watchdog.lock'
            lock.write_text('987654')
            with patch.object(wd, 'LOCK', lock), patch.object(wd, 'pids_matching', return_value=[987655]):
                self.assertFalse(wd.already_running())
            with patch.object(wd, 'LOCK', lock), patch.object(wd, 'pids_matching', return_value=[987654]):
                self.assertTrue(wd.already_running())

    def test_log_reader_survives_stop_replacing_process(self):
        from rtsp_manager import RtspManager
        manager = RtspManager(Path('.'))
        proc = Mock()
        def lines():
            manager.proc = None
            yield 'last line'
        proc.stdout = lines()
        proc.poll.return_value = 0
        manager.proc = proc
        manager._pump(proc)
        self.assertEqual(manager.log, ['last line', 'RTSP-Prozess beendet (0).'])


if __name__ == '__main__':
    unittest.main()
