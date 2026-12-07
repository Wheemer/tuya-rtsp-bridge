"""Tuya IPC-Terminal Web-API (QR-Login, Kameras, Session)."""
from __future__ import annotations

import json
import random
import secrets
import re
import time
import os
import tempfile
import threading
from urllib.parse import urlsplit, urlunsplit
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import requests
from auth_errors import AuthError, rejected, safe_error
from smartlife_session import SmartLifeAuthorization

REGIONS = {
    "eu": {
        "key": "eu-central",
        "host": "protect-eu.ismartlife.me",
        "label": "Western Europe (EU)",
    },
    "we": {
        "key": "eu-east",
        "host": "protect-we.ismartlife.me",
        "label": "Eastern Europe (WE)",
    },
    "us": {
        "key": "us-west",
        "host": "protect-us.ismartlife.me",
        "label": "USA West",
    },
    "ue": {
        "key": "us-east",
        "host": "protect-ue.ismartlife.me",
        "label": "USA East",
    },
    "cn": {
        "key": "china",
        "host": "protect.ismartlife.me",
        "label": "China",
    },
    "in": {
        "key": "india",
        "host": "protect-in.ismartlife.me",
        "label": "India",
    },
}

CAMERA_CATEGORIES = {
    "sp",
    "dghsxj",
    "videolock",
    "wfcon",
    "sp_wnq",
    "sp_dpc",
    "hpsj",
    "sj",
    "cat1",
    "ipc",
    "camera",
}
QR_PAYLOAD_PREFIX = "tuyaSmart--qrLogin?token="


def _utc_iso(ts: Optional[float] = None) -> str:
    if ts is None:
        return datetime.now(timezone.utc).isoformat()
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _user_key(region_key: str, email: str) -> str:
    safe = email.replace("@", "_at_").replace(".", "_")
    return f"{region_key}_{safe}"


def _rtsp_path(name: str, device_id: str) -> str:
    # Collapse tabs/newlines from Smart Life names; keep unicode for path match with engine.
    clean = " ".join((name or "").replace("\t", " ").split())
    safe = re.sub(r"[\s/\\]+", "_", clean).strip("_")
    if not safe:
        safe = device_id
    return f"/{safe}"


def _clean_name(name: str, device_id: str) -> str:
    s = " ".join((name or device_id or "").replace("\t", " ").split())
    return s or device_id or "camera"


def as_dict_list(result: Any) -> list[dict]:
    """homeList/roomList sometimes wrap the array in an object."""
    if isinstance(result, list):
        return [x for x in result if isinstance(x, dict)]
    if isinstance(result, dict):
        for key in ("homeList", "homes", "roomList", "rooms", "list", "result"):
            inner = result.get(key)
            if isinstance(inner, list):
                return [x for x in inner if isinstance(x, dict)]
    return []


def home_gid(home: dict) -> Any:
    for key in ("gid", "groupId", "id", "homeId"):
        val = home.get(key)
        if val is not None and val != "":
            return val
    return None


def room_devices(room: dict) -> list[dict]:
    if not isinstance(room, dict):
        return []
    for key in ("deviceList", "devices", "deviceInfoList"):
        inner = room.get(key)
        if isinstance(inner, list):
            return [x for x in inner if isinstance(x, dict)]
    return []


def looks_like_camera(device: dict) -> bool:
    """sp/dghsxj are the common IPC codes; doorbells and p2p devices too."""
    if not isinstance(device, dict):
        return False
    cat = str(device.get("category") or "")
    if cat in CAMERA_CATEGORIES or cat.startswith("sp") or "video" in cat.lower():
        return True
    if device.get("p2pType") or device.get("supportCloudStorage"):
        return True
    return False


def extra_homes(login: Any) -> list[dict]:
    """Some accounts only put the home id on login extras, not in homeList."""
    if not isinstance(login, dict):
        return []
    extras = login.get("extras") if isinstance(login.get("extras"), dict) else {}
    out: list[dict] = []
    for key in ("homeId", "gid", "groupId"):
        val = extras.get(key)
        if val not in (None, ""):
            out.append({"gid": val, "homeId": val, "name": "extras"})
            break
    return out


def safe_poll_text(raw: Any) -> str:
    """Never put session cookies / sid into the UI log."""
    text = "" if raw is None else str(raw)
    if not text:
        return ""
    lowered = text.lower()
    if any(k in lowered for k in ('"sid"', "fast-sid", "s-sid", "ecode", "localkey")):
        return "Login ok (session details hidden)."
    return text[:400]


class TuyaClient:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.session = requests.Session()
        self.region_id = "eu"
        self.host = REGIONS["eu"]["host"]
        self.region_key = REGIONS["eu"]["key"]
        self.token: Optional[str] = None
        self.login: Optional[dict] = None
        self.cameras: list[dict] = []
        self.discovery: dict[str, Any] = {}
        self.last_error: Optional[str] = None
        self.last_poll: Optional[str] = None
        self.poll_count = 0
        self.generation = 0
        self.smartlife = SmartLifeAuthorization(self.data_dir)
        self._renew_lock = threading.RLock()
        self._login_generation = 0
        self._renew_after = 0.0
        self.session_expired = False
        self._prepared_login = None
        self.last_auth_diagnostic = {}
        self.password_login_available = None

    def set_region(self, region_id: str) -> None:
        if region_id not in REGIONS:
            raise ValueError(f"Unbekannte Region: {region_id}")
        info = REGIONS[region_id]
        self.password_login_available = None
        self.region_id = region_id
        self.host = info["host"]
        self.region_key = info["key"]
        self.session = requests.Session()
        self.token = None
        self.login = None
        self.cameras = []

    def _url(self, path: str) -> str:
        return f"https://{self.host}{path}"

    def _headers(self, referer: str = "/login") -> dict:
        origin = f"https://{self.host}"
        return {
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "*/*",
            "Origin": origin,
            "Referer": origin + referer,
            "X-Requested-With": "XMLHttpRequest",
        }

    def _post(self, path: str, payload: Any = None, referer: str = "/login") -> dict:
        # Serialize cookie-jar changes and coalesce expired-session recovery.
        with self._renew_lock:
            data = None if payload is None else json.dumps(payload)
            for attempt in range(2):
                resp = self.session.post(self._url(path), data=data,
                    headers=self._headers(referer), timeout=30)
                try:
                    body = resp.json()
                except ValueError:
                    body = {}
                if not isinstance(body, dict):
                    body = {}
                code = str(body.get("errorCode") or "")
                msg = str(body.get("errorMsg") or body.get("msg") or "")
                expired = resp.status_code == 401 or any(
                    marker in code or marker in msg
                    for marker in ("USER_SESSION_INVALID", "USER_SESSION_LOSS", "Not login")
                )
                if expired and attempt == 0 and self._try_password_relogin():
                    continue
                if expired:
                    self.session_expired = True
                    self.last_error = str(AuthError('session_expired'))
                    raise AuthError('session_expired')
                resp.raise_for_status()
                if not body.get("success"):
                    # Never expose arbitrary response text containing tokens.
                    raise rejected(body)
                self.session_expired = False
                self.last_error = None
                return body
        raise RuntimeError("Tuya session expired")

    @staticmethod
    def _write_private(path: Path, data: dict) -> None:
        # Restrict permissions before writing, then atomically replace old data.
        fd, tmp = tempfile.mkstemp(prefix=".session-", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(data, stream, indent=2, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def _cloud_auth_path(self) -> Path:
        return self.data_dir / "cloud_auth.json"

    def _load_cloud_password(self) -> tuple[Optional[str], Optional[str], str]:
        p = self._cloud_auth_path()
        if not p.exists():
            return None, None, "49"
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None, None, "49"
        if not isinstance(data, dict):
            return None, None, "49"
        email = (data.get("email") or "").strip() or None
        password = data.get("password") or None
        country = str(data.get("countryCode") or "49")
        return email, password, country

    def prepare_password_login(self, user_agent: str = "") -> dict:
        """Initialize the same regional public/private flow as Tuya's web UI."""
        with self._renew_lock:
            fresh = requests.Session()
            if user_agent:
                fresh.headers['User-Agent'] = user_agent
            try:
                page = fresh.get(self._url('/login'), timeout=20)
                page.raise_for_status()
                match = re.search(r'<script[^>]*id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>', page.text, re.S)
                if not match:
                    raise AuthError('rejected')
                data = json.loads(match.group(1))
                def env(obj):
                    if isinstance(obj, dict):
                        if obj.get('cloudEnv') in ('public', 'private'):
                            return obj['cloudEnv']
                        for value in obj.values():
                            result = env(value)
                            if result:
                                return result
                    return None
                mode = env(data)
                if mode not in ('public', 'private'):
                    raise AuthError('rejected')
                config_endpoint = '/api/private/config/info' if mode == 'private' else '/api/config/info'
                config_response = fresh.request('POST', self._url(config_endpoint),
                    json={'domain': self.host}, headers=self._headers(), timeout=20)
                config_response.raise_for_status()
                config_body = config_response.json()
                if not config_body.get('success'):
                    raise rejected(config_body)
                config = config_body.get('result') or {}
                # Tuya's native UI defaults missing loginConfig to scan (0).
                self.password_login_available = config.get('loginConfig', 0) in (1, 2, 3)
                if not self.password_login_available:
                    # The native portal is scan-only, but the upstream IPC SDK
                    # also documents the separate token/RSA app-account API.
                    mode = 'app'
                    self.password_login_available = True
                challenge = None
                if mode == 'public':
                    res = fresh.post(self._url('/api/jy/init'), json={}, headers=self._headers(), timeout=20)
                    res.raise_for_status()
                    body = res.json()
                    if not body.get('success'):
                        raise rejected(body)
                    challenge = body.get('result')
                    if not isinstance(challenge, dict) or not challenge.get('challenge'):
                        raise AuthError('rejected')
                previous = self._prepared_login
                self._prepared_login = {'id': secrets.token_urlsafe(24), 'session': fresh,
                    'host': self.host, 'mode': mode, 'verification_server': (challenge or {}).get('apiServer'), 'expires': time.monotonic() + 540}
                if previous:
                    previous['session'].close()
                return {'attemptId': self._prepared_login['id'], 'mode': mode,
                    'verification': challenge,
                    'scriptUrl': ('https://static1.tuyacn.com/static/th-lib/yrule/v1/loader.js'
                        if self.region_id == 'cn' else 'https://eustatic7f2e65.cdn5th.com/static/th-lib/yrule/v1/loader.js')}
            except Exception:
                fresh.close()
                raise

    def relay_verification(self, attempt_id: str, method: str, resource: str, body: bytes = b'', content_type: str = ''):
        """Keep the user-solved verification and login on the same network/session.

        Only relay to the exact CAPTCHA service named by Tuya; this is not an
        arbitrary URL proxy and does not solve or skip the verification.
        """
        with self._renew_lock:
            attempt = self._prepared_login
            if not attempt or not secrets.compare_digest(attempt['id'], attempt_id) or attempt['expires'] < time.monotonic():
                raise AuthError('verification_expired')
            base = urlsplit(attempt.get('verification_server') or '')
            parsed = urlsplit(resource)
            if base.scheme != 'https' or base.hostname != 'captcha.cdn5th.com' or base.port not in (None, 443):
                raise AuthError('rejected')
            if method not in ('GET', 'POST') or parsed.scheme or parsed.netloc or not parsed.path.startswith('/') or '..' in parsed.path.split('/') or len(body) > 131072:
                raise AuthError('rejected')
            url = urlunsplit(('https', base.netloc, parsed.path, parsed.query, ''))
            headers = {'Origin': 'https://' + self.host, 'Referer': self._url('/login')}
            if content_type:
                headers['Content-Type'] = content_type
            response = attempt['session'].request(method, url, data=body if method == 'POST' else None,
                headers=headers, timeout=20, allow_redirects=False)
            response.raise_for_status()
            if 300 <= response.status_code < 400 or len(response.content) > 5 * 1024 * 1024:
                raise AuthError('rejected')
            return response.status_code, response.headers.get('Content-Type', 'application/json'), response.content

    def password_login(self, email: str, password: str, country_code: str = '1',
                       *, attempt_id: str = '', secure_key: str = '') -> dict:
        """Use the regional web login and genuine browser verification token."""
        import hashlib
        email = (email or '').strip()
        country_code = str(country_code).strip()
        if '@' not in email:
            email = re.sub(r'[ ()-]', '', email)
            if email.startswith('+' + country_code):
                email = email[len(country_code) + 1:]
        if not country_code.isascii() or not country_code.isdigit():
            raise AuthError('country')
        if not email or not password:
            raise AuthError('missing')
        with self._renew_lock:
            if not attempt_id:
                prepared = self.prepare_password_login()
                if prepared['mode'] == 'public':
                    # A background renewal must never fabricate a verification token.
                    self._prepared_login['session'].close()
                    self._prepared_login = None
                    raise AuthError('verification_required')
                attempt_id = prepared['attemptId']
            attempt = self._prepared_login
            if not attempt or not secrets.compare_digest(attempt['id'], str(attempt_id)) or attempt['host'] != self.host or attempt['expires'] < time.monotonic():
                raise AuthError('verification_expired')
            if attempt['mode'] == 'public' and not secure_key:
                raise AuthError('verification_required')
            self._prepared_login = None
            fresh = attempt['session']
            try:
                hashed = hashlib.md5(password.encode()).hexdigest()
                if attempt['mode'] == 'public':
                    endpoint = '/api/password/login'
                    payload = {'countryCode': country_code, 'userName': email, 'password': hashed,
                        'securekey': secure_key, 'domain': self.host}
                else:
                    token_response = fresh.post(self._url('/api/login/token'),
                        json={'countryCode': country_code, 'username': email, 'isUid': False},
                        headers=self._headers(), timeout=20)
                    token_response.raise_for_status()
                    token_body = token_response.json()
                    if not token_body.get('success'):
                        raise rejected(token_body)
                    encrypted = hashed
                    encryption_mode = 0
                    if attempt['mode'] == 'app':
                        from cryptography.hazmat.primitives import serialization
                        from cryptography.hazmat.primitives.asymmetric import padding
                        key = token_body['result'].get('pbKey') or ''
                        pem = key if 'BEGIN' in key else '-----BEGIN PUBLIC KEY-----\n' + key + '\n-----END PUBLIC KEY-----'
                        public_key = serialization.load_pem_public_key(pem.encode())
                        encrypted = public_key.encrypt(hashed.encode(), padding.PKCS1v15()).hex()
                        encryption_mode = 1
                    is_email = '@' in email
                    endpoint = '/api/private/email/login' if is_email else '/api/private/phone/login'
                    payload = {'countryCode': country_code, 'passwd': encrypted,
                        'token': token_body['result']['token'], 'ifencrypt': encryption_mode, 'options': '{"group":1}'}
                    identifier = email
                    if not is_email:
                        identifier = re.sub(r'[ ()-]', '', identifier)
                        if identifier.startswith('+' + country_code):
                            identifier = identifier[len(country_code) + 1:]
                    payload['email' if is_email else 'mobile'] = identifier
                response = fresh.post(self._url(endpoint), json=payload, headers=self._headers(), timeout=20)
                body = response.json()
                result = body.get('result')
                upstream_code = str(body.get('errorCode') or body.get('code') or '')
                self.last_auth_diagnostic = {
                    'stage': 'public_password' if attempt['mode'] == 'public' else 'private_password',
                    'http_status': response.status_code,
                    'provider_code': upstream_code if re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', upstream_code) else 'unclassified',
                    'success': body.get('success') is True,
                    'result_keys': sorted(result) if isinstance(result, dict) else [],
                    'cookie_names': sorted({c.name for c in fresh.cookies}),
                }
                if not body.get('success'):
                    raise rejected(body)
                response.raise_for_status()
                login = body.get('result')
                # The public web flow authenticates with HTTP cookies and returns
                # uid/clientId. Unlike private email login, sid is not required.
                if not isinstance(login, dict) or not login.get('uid'):
                    raise AuthError('rejected')
                if attempt['mode'] in ('private', 'app') and not login.get('sid'):
                    raise AuthError('rejected')
                for name in ('uid', 'clientId'):
                    if login.get(name):
                        fresh.cookies.set(name, str(login[name]), domain=self.host, path='/')
                if attempt['mode'] == 'public':
                    validation = fresh.post(self._url('/api/customized/web/app/info'),
                        headers=self._headers('/playback'), timeout=20)
                    validation_body = validation.json()
                    self.last_auth_diagnostic['stage'] = 'public_session_validation'
                    self.last_auth_diagnostic['http_status'] = validation.status_code
                    if not validation_body.get('success'):
                        code = str(validation_body.get('errorCode') or '')
                        self.last_auth_diagnostic['provider_code'] = code if re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', code) else 'unclassified'
                        raise rejected(validation_body)
                    validation.raise_for_status()
                old = self.session
                self.session = fresh
                self.login = login
                self.token = None
                self.session_expired = False
                self.last_error = None
                self.save_session()
                self._login_generation += 1
                self._renew_after = 0.0
                old.close()
                return login
            except Exception:
                fresh.close()
                raise

    def login_with_password(self, email: str, password: str, country_code: str = '1', auto_renew: bool = False, **verification) -> dict:
        login_result = self.password_login(email, password, country_code, **verification)
        if auto_renew:
            self._write_private(self._cloud_auth_path(), {'email': email, 'password': password, 'countryCode': country_code})
        else:
            self._cloud_auth_path().unlink(missing_ok=True)
        return login_result

    def _try_password_relogin(self) -> bool:
        with self._renew_lock:
            if time.monotonic() < self._renew_after:
                return False
            if self.smartlife.configured():
                self._renew_after = time.monotonic() + 60
                try:
                    self.smartlife.authorize_web(self)
                    self._renew_after = 0.0
                    return True
                except Exception as exc:
                    self.last_error = safe_error(exc)
                    return False
            email, password, country = self._load_cloud_password()
            if not email or not password:
                return False
            self._renew_after = time.monotonic() + 60
            try:
                self.password_login(email, password, country)
                self._renew_after = 0.0
                return True
            except AuthError as exc:
                self.last_error = str(exc)
                if exc.code == "verification_required":
                    self._renew_after = float("inf")
                return False
            except Exception:
                self.last_error = "Session renewal failed; retry is rate limited."
                return False

    def ensure_session(self) -> None:
        """Network errors must not trigger an additional password login."""
        if self.smartlife.configured() and self.smartlife.due():
            self._try_password_relogin()
        if not self.login and not self.load_latest_session():
            if not self._try_password_relogin():
                raise RuntimeError("Not logged in")
        self._post("/api/customized/web/app/info", payload=None, referer="/playback")

    def generate_qr(self) -> str:
        self.session.get(self._url("/login"), timeout=20)
        body = self._post("/api/login/security/QCtoken", payload=None)
        token = body.get("result")
        if not token or not isinstance(token, str):
            raise RuntimeError("Kein QR-Token erhalten")
        self.token = token
        self.login = None
        self.last_error = None
        self.last_poll = "QR erzeugt, warte auf Scan …"
        self.poll_count = 0
        self.generation += 1
        return token

    def qr_payload(self) -> str:
        if not self.token:
            raise RuntimeError("Kein QR-Token")
        return QR_PAYLOAD_PREFIX + self.token

    def _as_login(self, result) -> Optional[dict]:
        if isinstance(result, str):
            try:
                result = json.loads(result)
            except Exception:
                return None
        if isinstance(result, dict) and (
            result.get("uid")
            or result.get("sid")
            or result.get("ecode")
            or result.get("username")
            or result.get("email")
        ):
            return result
        return None

    def fetch_user_info(self) -> Optional[dict]:
        for path, payload in (
            ("/api/common/user/info", {}),
            ("/api/customized/web/app/info", None),
        ):
            try:
                body = self._post(path, payload=payload, referer="/playback")
            except Exception:
                continue
            login = self._as_login(body.get("result"))
            if login:
                return login
        return None

    def poll_once(self) -> Optional[dict]:
        if not self.token:
            return None
        url = self._url("/api/login/poll")
        resp = self.session.post(
            url,
            data=json.dumps({"token": self.token}),
            headers=self._headers("/login"),
            timeout=30,
        )
        raw = resp.text
        self.poll_count += 1
        self.last_poll = safe_poll_text(raw)
        resp.raise_for_status()
        body = resp.json()
        login = self._as_login(body.get("result"))
        if login:
            self.login = login
            return login
        if body.get("success"):
            via_session = self.fetch_user_info()
            if via_session:
                self.login = via_session
                return via_session
        return None

    def wait_login(self, timeout_s: int = 300, interval_s: float = 1.0, generation: Optional[int] = None) -> Optional[dict]:
        deadline = time.time() + timeout_s
        gen = self.generation if generation is None else generation
        while time.time() < deadline:
            if self.generation != gen:
                return None
            try:
                got = self.poll_once()
            except Exception as exc:
                self.last_error = str(exc)
                self.last_poll = f"poll-fehler: {exc}"
                time.sleep(interval_s)
                continue
            if got:
                return got
            time.sleep(interval_s)
        return None

    def _cookie_dump(self) -> list[dict]:
        out = []
        for c in self.session.cookies:
            rest = getattr(c, "rest", None) or getattr(c, "_rest", None) or {}
            if not isinstance(rest, dict):
                rest = {}
            expires = "0001-01-01T00:00:00Z"
            if getattr(c, "expires", None):
                try:
                    expires = _utc_iso(float(c.expires))
                except Exception:
                    pass
            out.append(
                {
                    "name": getattr(c, "name", ""),
                    "value": getattr(c, "value", ""),
                    "domain": getattr(c, "domain", None) or self.host,
                    "path": getattr(c, "path", None) or "/",
                    "expires": expires,
                    "secure": bool(getattr(c, "secure", False)),
                    "httpOnly": bool(rest.get("HttpOnly") or rest.get("httponly")),
                }
            )
        return out

    def save_session(self) -> Path:
        if not self.login:
            raise RuntimeError("Nicht eingeloggt")
        email = self.login.get("email") or self.login.get("username") or self.login.get("uid")
        try:
            cookies = self._cookie_dump()
        except Exception:
            cookies = []
        session = {
            "region": self.region_key,
            "email": email,
            "lastRefresh": _utc_iso(),
            "userKey": _user_key(self.region_key, email),
            "sessionData": {
                "loginResult": self.login,
                "cookies": cookies,
                "lastValidated": _utc_iso(),
                "serverHost": self.host,
                "region": self.region_key,
                "userEmail": email,
            },
        }
        path = self.data_dir / f"user_{session['userKey']}.json"
        self._write_private(path, session)
        return path

    def load_latest_session(self) -> bool:
        files = sorted(self.data_dir.glob("user_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not files:
            return False
        data = json.loads(files[0].read_text(encoding="utf-8"))
        sd = data.get("sessionData") or {}
        host = sd.get("serverHost")
        if not host:
            return False
        self.host = host
        self.region_key = data.get("region") or sd.get("region") or self.region_key
        for rid, info in REGIONS.items():
            if info["host"] == host or info["key"] == self.region_key:
                self.region_id = rid
                break
        self.login = sd.get("loginResult")
        self.session = requests.Session()
        for c in sd.get("cookies") or []:
            self.session.cookies.set(
                c.get("name", ""),
                c.get("value", ""),
                domain=(c.get("domain") or host).lstrip("."),
                path=c.get("path") or "/",
            )
        cam_file = self.data_dir / "cameras.json"
        if cam_file.exists():
            registry = json.loads(cam_file.read_text(encoding="utf-8"))
            self.cameras = registry.get("cameras") or []
        return bool(self.login)

    def discover_cameras(self) -> list[dict]:
        self.ensure_session()
        if not self.login:
            raise RuntimeError("Nicht eingeloggt")
        self._post("/api/customized/web/app/info", payload=None, referer="/playback")
        devices: list[dict] = []
        seen: set[str] = set()
        skipped: dict[str, int] = {}
        errors: list[str] = []
        homes_n = 0

        try:
            homes_body = self._post("/api/new/common/homeList", payload=None, referer="/playback")
        except Exception as exc:
            homes_body = {"result": []}
            errors.append(f"homeList: {exc}")

        homes = as_dict_list(homes_body.get("result"))
        seen_gids = {str(home_gid(h)) for h in homes if home_gid(h) is not None}
        for extra in extra_homes(self.login):
            gid = home_gid(extra)
            if gid is not None and str(gid) not in seen_gids:
                homes.append(extra)
                seen_gids.add(str(gid))
        homes_n = len(homes)
        for home in homes:
            gid = home_gid(home)
            if gid is None:
                continue
            try:
                rooms_body = self._post(
                    "/api/new/common/roomList",
                    payload={"homeId": str(gid)},
                    referer="/playback",
                )
            except Exception as exc:
                errors.append(f"roomList {gid}: {exc}")
                continue
            for room in as_dict_list(rooms_body.get("result")):
                for device in room_devices(room):
                    did = device.get("deviceId")
                    if not did or did in seen:
                        continue
                    if looks_like_camera(device):
                        seen.add(did)
                        devices.append(device)
                    else:
                        cat = str(device.get("category") or "?")
                        skipped[cat] = skipped.get(cat, 0) + 1

        try:
            shared = self._post("/api/new/playback/shareList", payload=None, referer="/playback")
        except Exception as exc:
            shared = {}
            errors.append(f"shareList: {exc}")
        share_root = shared.get("result")
        share_homes = []
        if isinstance(share_root, dict):
            share_homes = share_root.get("securityWebCShareInfoList") or []
        elif isinstance(share_root, list):
            share_homes = share_root
        for sh in share_homes:
            if not isinstance(sh, dict):
                continue
            for device in sh.get("deviceInfoList") or room_devices(sh):
                did = device.get("deviceId") if isinstance(device, dict) else None
                if not did or did in seen:
                    continue
                if looks_like_camera(device):
                    seen.add(did)
                    devices.append(device)
                else:
                    cat = str(device.get("category") or "?")
                    skipped[cat] = skipped.get(cat, 0) + 1

        email = self.login.get("email") or self.login.get("username") or self.login.get("uid")
        user_key = _user_key(self.region_key, email)
        cameras = []
        for device in devices:
            did = device["deviceId"]
            skill = ""
            try:
                cfg = self._post(
                    "/api/jarvis/config",
                    payload={
                        "devId": did,
                        "clientTraceId": f"{random.randrange(1 << 62):x}",
                    },
                    referer="/playback",
                )
                skill = (cfg.get("result") or {}).get("skill") or ""
            except Exception as exc:
                errors.append(f"jarvis {did[-6:]}: {type(exc).__name__}")
            name = _clean_name(device.get("deviceName") or "", did)
            cameras.append(
                {
                    "userKey": user_key,
                    "deviceId": did,
                    "deviceName": name,
                    "category": device.get("category") or "",
                    "rtspPath": _rtsp_path(name, did),
                    "productId": device.get("productId") or "",
                    "uuid": device.get("uuid") or "",
                    "skill": skill,
                }
            )
        self.cameras = cameras
        note = f"{len(cameras)} camera(s) from {homes_n} home(s)."
        if not cameras:
            bits = [f"homes={homes_n}", f"candidates={len(devices)}"]
            if skipped:
                bits.append("skipped=" + ",".join(f"{k}:{v}" for k, v in sorted(skipped.items())))
            if errors:
                bits.append("errors=" + "; ".join(errors[:4]))
            note = (
                "No cameras. "
                + " ".join(bits)
                + " Try Refresh cameras, or the other EU/WE region."
            )
        self.discovery = {
            "homes": homes_n,
            "candidates": len(devices),
            "cameras": len(cameras),
            "skipped": skipped,
            "errors": errors[:8],
            "note": note,
        }
        registry = {"cameras": cameras, "lastUpdated": _utc_iso(), "discovery": self.discovery}
        (self.data_dir / "cameras.json").write_text(
            json.dumps(registry, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        return cameras

    def logout(self) -> None:
        with self._renew_lock:
            self._cloud_auth_path().unlink(missing_ok=True)
            for f in self.data_dir.glob("user_*.json"):
                f.unlink(missing_ok=True)
            cam = self.data_dir / "cameras.json"
            if cam.exists():
                cam.unlink()
            self.session = requests.Session()
            self.token = None
            self.smartlife.clear()
            self.login = None
            self.cameras = []
            self.discovery = {}
            self.last_error = None

def slug(name: str) -> str:
    s = (name or "").replace("\t", " ").replace("\r", " ").replace("\n", " ").strip()
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", s)
    return s.strip("_") or "kamera"
