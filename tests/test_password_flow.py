import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import requests
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from auth_errors import AuthError, rejected, safe_error
from tuya_client import TuyaClient


def response(body):
    r = Mock(status_code=200)
    r.json.return_value = body
    return r


class PublicLoginTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.client = TuyaClient(Path(self.temp.name))
        self.client.set_region('us')
        self.fresh = Mock()
        self.fresh.headers = {}
        self.fresh.cookies = requests.cookies.RequestsCookieJar()
        page = Mock()
        page.text = '<script id="__NEXT_DATA__" type="application/json">' + json.dumps({'props': {'config': {'cloudEnv': 'public'}}}) + '</script>'
        self.fresh.get.return_value = page
        self.fresh.request.return_value = response({"success": True, "result": {"loginConfig": 2}})
        self.challenge = {'challenge': 'test-challenge', 'apiServer': 'https://captcha.cdn5th.com'}
        self.fresh.post.side_effect = [response({'success': True, 'result': self.challenge}),
            response({'success': True, 'result': {'sid': 'new-session', 'uid': 'test-user'}}),
            response({'success': True, 'result': {}})]
        self.factory = patch('tuya_client.requests.Session', return_value=self.fresh)
        self.factory.start()
        self.addCleanup(self.factory.stop)
        self.addCleanup(self.temp.cleanup)

    def prepare(self):
        return self.client.prepare_password_login()

    def test_public_login_uses_real_browser_verification_and_public_endpoint(self):
        prepared = self.prepare()
        self.assertEqual(prepared['verification'], self.challenge)
        with patch.object(self.client, 'save_session'):
            result = self.client.password_login('test@example.invalid', 'test-password', '1',
                attempt_id=prepared['attemptId'], secure_key='browser-verification-result')
        self.assertEqual(result['sid'], 'new-session')
        call = self.fresh.post.call_args_list[1]
        self.assertEqual(call.args[0], 'https://protect-us.ismartlife.me/api/password/login')
        self.assertEqual(call.kwargs['json'], {'countryCode': '1', 'userName': 'test@example.invalid',
            'password': hashlib.md5(b'test-password').hexdigest(),
            'securekey': 'browser-verification-result', 'domain': 'protect-us.ismartlife.me'})
        self.assertIsNone(self.client._prepared_login)

    def test_public_cookie_session_does_not_require_private_sid(self):
        self.fresh.post.side_effect = [response({'success': True, 'result': self.challenge}),
            response({'success': True, 'result': {'uid': 'test-user', 'clientId': 'test-client'}}),
            response({'success': True, 'result': {}})]
        prepared = self.prepare()
        with patch.object(self.client, 'save_session'):
            result = self.client.password_login('test@example.invalid', 'test-password', '1',
                attempt_id=prepared['attemptId'], secure_key='verified')
        self.assertEqual(result['uid'], 'test-user')
        self.assertEqual(self.fresh.cookies.get('uid'), 'test-user')
        self.assertTrue(self.fresh.post.call_args.args[0].endswith('/api/customized/web/app/info'))

    def test_successful_password_with_invalid_cookie_session_is_not_saved(self):
        self.fresh.post.side_effect = [response({'success': True, 'result': self.challenge}),
            response({'success': True, 'result': {'uid': 'test-user'}}),
            response({'success': False, 'errorCode': 'USER_SESSION_LOSS'})]
        prepared = self.prepare()
        with patch.object(self.client, 'save_session') as save:
            with self.assertRaises(AuthError):
                self.client.password_login('test@example.invalid', 'test-password', '1',
                    attempt_id=prepared['attemptId'], secure_key='verified')
        save.assert_not_called()

    def test_verification_relay_uses_same_session_and_fixed_provider(self):
        prepared = self.client.prepare_password_login('browser-test-agent')
        upstream = Mock(status_code=200, content=b'{"success":true}', headers={'Content-Type': 'application/json'})
        self.fresh.request.return_value = upstream
        result = self.client.relay_verification(prepared['attemptId'], 'POST', '/v1/verify?test=1', b'{}', 'application/json')
        self.assertEqual(result[2], b'{"success":true}')
        self.assertEqual(self.fresh.headers['User-Agent'], 'browser-test-agent')
        self.assertEqual(self.fresh.request.call_args.args, ('POST', 'https://captcha.cdn5th.com/v1/verify?test=1'))
        self.assertFalse(self.fresh.request.call_args.kwargs['allow_redirects'])

    def test_verification_relay_rejects_arbitrary_hosts_paths_and_old_attempts(self):
        prepared = self.prepare()
        for path in ('https://example.invalid/x', '//127.0.0.1/x', '/../admin'):
            with self.assertRaises(AuthError):
                self.client.relay_verification(prepared['attemptId'], 'GET', path)
        with self.assertRaises(AuthError):
            self.client.relay_verification('old-attempt', 'GET', '/v1/verify')
        self.client._prepared_login['verification_server'] = 'http://127.0.0.1'
        with self.assertRaises(AuthError):
            self.client.relay_verification(prepared['attemptId'], 'GET', '/v1/verify')
        self.assertTrue(all("/api/config/info" in c.args[1] for c in self.fresh.request.call_args_list))

    def test_scan_only_web_portal_uses_documented_sdk_app_login_without_puzzle(self):
        self.fresh.request.return_value = response({'success': True, 'result': {}})
        prepared = self.client.prepare_password_login()
        self.assertEqual(prepared['mode'], 'app')
        self.assertIsNone(prepared['verification'])
        self.fresh.post.assert_not_called()

    def test_sdk_app_login_supports_phone_accounts_and_real_rsa_format(self):
        from cryptography.hazmat.primitives.asymmetric import rsa, padding
        from cryptography.hazmat.primitives import serialization
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
        self.fresh.request.return_value = response({'success': True, 'result': {}})
        self.fresh.post.side_effect = [response({'success': True, 'result': {'token': 'app-token', 'pbKey': pem}}),
            response({'success': True, 'result': {'sid': 'app-session', 'uid': 'test-user'}})]
        prepared = self.prepare()
        with patch.object(self.client, 'save_session'):
            self.client.password_login('+1 555 555 1234', 'test-password', '1', attempt_id=prepared['attemptId'])
        call = self.fresh.post.call_args_list[1]
        self.assertTrue(call.args[0].endswith('/api/private/phone/login'))
        payload = call.kwargs['json']
        self.assertEqual(payload['mobile'], '5555551234')
        self.assertEqual(self.fresh.post.call_args_list[0].kwargs['json']['username'], '5555551234')
        self.assertNotIn('email', payload)
        self.assertEqual(payload['ifencrypt'], 1)
        decrypted = key.decrypt(bytes.fromhex(payload['passwd']), padding.PKCS1v15()).decode()
        self.assertEqual(decrypted, hashlib.md5(b'test-password').hexdigest())

    def test_no_silent_public_login_without_verification(self):
        with self.assertRaises(AuthError) as caught:
            self.client.password_login('test@example.invalid', 'test-password', '1')
        self.assertEqual(caught.exception.code, 'verification_required')
        self.assertEqual(self.fresh.post.call_count, 1)
        self.fresh.close.assert_called()

    def test_attempt_cannot_be_replayed(self):
        prepared = self.prepare()
        with patch.object(self.client, 'save_session'):
            self.client.password_login('test@example.invalid', 'test-password', '1',
                attempt_id=prepared['attemptId'], secure_key='verified')
        with self.assertRaises(AuthError):
            self.client.password_login('test@example.invalid', 'test-password', '1',
                attempt_id=prepared['attemptId'], secure_key='verified')
        self.assertEqual(self.fresh.post.call_count, 3)

    def test_attempt_for_other_region_is_rejected(self):
        prepared = self.prepare()
        self.client.set_region('ue')
        with self.assertRaises(AuthError):
            self.client.password_login('test@example.invalid', 'test-password', '1',
                attempt_id=prepared['attemptId'], secure_key='verified')
        self.assertEqual(self.fresh.post.call_count, 1)

    def test_invalid_country_does_not_make_network_requests(self):
        for country in ('Canada', '+1', '１', ''):
            with self.assertRaises(AuthError):
                self.client.password_login('test@example.invalid', 'test-password', country)
        self.fresh.post.assert_not_called()

    def test_chinese_rejection_does_not_escape_or_replace_working_session(self):
        old_session = self.client.session
        self.client.login = {'sid': 'previous-session'}
        self.fresh.post.side_effect = [response({'success': True, 'result': self.challenge}),
            response({'success': False, 'errorMsg': '账号或密码错误！ secret-sensitive-value'})]
        prepared = self.prepare()
        with self.assertRaises(AuthError) as caught:
            self.client.password_login('test@example.invalid', 'test-password', '1',
                attempt_id=prepared['attemptId'], secure_key='verified')
        self.assertEqual(caught.exception.code, 'credentials')
        self.assertTrue(str(caught.exception).isascii())
        self.assertNotIn('secret-sensitive-value', str(caught.exception))
        self.assertIs(self.client.session, old_session)
        self.assertEqual(self.client.login['sid'], 'previous-session')
        self.fresh.close.assert_called()

    def test_private_deployment_keeps_private_login_format(self):
        self.fresh.get.return_value.text = '<script id="__NEXT_DATA__">{"cloudEnv":"private"}</script>'
        self.fresh.post.side_effect = [response({'success': True, 'result': {'token': 'private-token'}}),
            response({'success': True, 'result': {'sid': 'private-session', 'uid': 'test-user'}})]
        prepared = self.prepare()
        self.assertIsNone(prepared['verification'])
        with patch.object(self.client, 'save_session'):
            self.client.password_login('test@example.invalid', 'test-password', '1', attempt_id=prepared['attemptId'])
        call = self.fresh.post.call_args_list[1]
        self.assertTrue(call.args[0].endswith('/api/private/email/login'))
        self.assertEqual(call.kwargs['json']['ifencrypt'], 0)
        self.assertEqual(call.kwargs['json']['passwd'], hashlib.md5(b'test-password').hexdigest())

    def test_network_error_is_readable_without_exception_details(self):
        self.assertNotIn('sensitive', safe_error(requests.Timeout('sensitive')))
        self.assertIn('network', safe_error(requests.Timeout()).lower())

    def test_unknown_chinese_error_is_safe(self):
        error = rejected({'errorMsg': '未知错误 sensitive'})
        self.assertNotIn('sensitive', str(error))
        self.assertTrue(str(error).isascii())

    def test_confirmed_session_expiry_changes_validity(self):
        self.client.login = {'sid': 'old-session'}
        self.client.session.post = Mock(return_value=response({'success': False, 'errorCode': 'USER_SESSION_LOSS'}))
        with self.assertRaises(AuthError):
            self.client.ensure_session()
        self.assertTrue(self.client.session_expired)

    def test_network_failure_does_not_mark_session_expired(self):
        self.client.login = {'sid': 'old-session'}
        self.client.session.post = Mock(side_effect=requests.Timeout())
        with self.assertRaises(requests.Timeout):
            self.client.ensure_session()
        self.assertFalse(self.client.session_expired)

    def test_watchdog_does_not_restart_engine_when_auth_unavailable(self):
        import rtsp_watchdog as wd
        with patch.object(wd.urllib.request, 'urlopen', side_effect=OSError()), patch.object(wd, 'restart_engine') as restart, patch.object(wd, 'log'):
            wd.tick()
        restart.assert_not_called()


class LoginFormTests(unittest.TestCase):
    def test_calling_code_is_a_closed_choice_not_a_phone_text_field(self):
        from html.parser import HTMLParser
        class FormParser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.in_codes = False
                self.codes = []
                self.tag = None
                self.attrs = {}
            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if attrs.get('id') == 'countryInput':
                    self.tag, self.attrs, self.in_codes = tag, attrs, True
                if tag == 'option' and self.in_codes:
                    self.codes.append(attrs.get('value', ''))
            def handle_endtag(self, tag):
                if tag == 'select':
                    self.in_codes = False
        path = Path(__file__).resolve().parents[1] / 'web/index.html'
        parser = FormParser()
        parser.feed(path.read_text())
        self.assertEqual(parser.tag, 'select')
        self.assertEqual(parser.attrs['autocomplete'], 'off')
        self.assertIn('1', parser.codes)
        self.assertGreater(len(parser.codes), 150)
        self.assertTrue(all(not c or c.isascii() and c.isdigit() and len(c) <= 7 for c in parser.codes))
        self.assertIn('Auto-renew session</div>', path.read_text())
