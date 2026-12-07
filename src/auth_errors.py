"""Safe, localized authentication errors; never echo upstream response text."""
from i18n import t

class AuthError(RuntimeError):
    def __init__(self, code):
        self.code = code
        super().__init__(t('auth_' + code))

def rejected(body):
    code = str(body.get('errorCode') or body.get('code') or '').upper()
    message = str(body.get('errorMsg') or body.get('msg') or '')
    if any(x in code for x in ('SESSION', 'NOT_LOGIN')) or 'Not login' in message:
        return AuthError('session_expired')
    if any(x in code for x in ('CAPTCHA', 'VERIFY', 'SECUREKEY', 'CHALLENGE')):
        return AuthError('verification_required')
    if any(x in code for x in ('LIMIT', 'TOO_MANY', 'FREQUENT', 'LOCK')):
        return AuthError('rate_limited')
    if any(x in code for x in ('PASSWORD', 'PASSWD', 'ACCOUNT', 'USER_NOT', 'LOGIN_FAILED')) or any(x in message for x in ('账号或密码', '密码错误', '用户名或密码')):
        return AuthError('credentials')
    return AuthError('rejected')

def safe_error(exc):
    if isinstance(exc, AuthError):
        return str(exc)
    import requests
    if isinstance(exc, requests.RequestException):
        return t('auth_network')
    return t('auth_rejected')
