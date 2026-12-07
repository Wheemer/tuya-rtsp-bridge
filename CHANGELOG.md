# Changelog

## 1.3.18

- Serialize explicit sign-out with in-flight authorization renewal, so a finishing background request cannot recreate credentials after sign-out.

## 1.3.17

- Keep automatic authorization maintenance independent of the optional camera-probing watchdog. A dedicated five-minute maintenance loop validates the saved session and performs scheduled native/web renewal even when media probing is disabled.

## 1.3.16

- Add automatic Smart Life and Tuya Smart mobile-app authorization. An initial app approval creates a private bridge-owned session; every 12 hours it renews its own mobile authority and the short-lived camera-web login using only locally generated, account-bound tokens. No password or periodic QR scan is needed for normal renewal.
- Keep authorized app sessions private and atomic, preserve them across restarts, and delete them on sign-out. Reject account/region changes and never accept externally supplied tokens for automatic approval.
- Reload updated credentials for new RTSP connections without restarting established camera streams. Preserve the existing 1080p forwarding and socket cleanup.
- Offer an explicit initial approval-complete button and home selection for accounts with multiple homes.

## 1.3.15

- Distinguish the QR-only web portal from the upstream IPC SDK app-account password API. Use the SDK token/RSA login for scan-only portals instead of the disabled public-web password endpoint.
- Route phone accounts to phone/login and email accounts to email/login, matching the upstream SDK.

## 1.3.14

- Read the portal’s actual loginConfig before offering password verification. QR-only portals reject unsupported password requests before any puzzle, show a localized explanation and select QR sign-in.

## 1.3.13

- Keep the user-solved verification and password login on the same regional session and network connection, with the browser’s User-Agent. The verification relay is restricted to Tuya’s fixed CAPTCHA service and expires with the login attempt.

## 1.3.12

- Accept the public-cloud cookie-based login contract without requiring the private-cloud sid result field. Set the browser identity cookies and validate the authenticated app-info request before saving the session.

## 1.3.11

- Replace the calling-code text field with a fixed numeric-code selector so browser autofill cannot insert a country name or full phone number.
- Restore the Auto-renew session checkbox label; keep the verification caveat in its tooltip.

## 1.3.10

- Use the regional public-cloud password endpoint with Tuya’s genuine browser verification widget; retain the separate private-cloud flow.
- Show localized, privacy-safe errors instead of raw upstream messages. Explain numeric telephone country codes and prevent country-name autofill.
- Validate and persist sessions periodically, show expired sessions as requiring sign-in, and avoid restarting the engine when authentication is unavailable. Public-cloud reauthentication may require user verification; no automatic challenge bypass is attempted.
- Recognize watchdog processes by identity rather than a persisted PID, and keep log readers attached to their original engine process across restarts.

## 1.3.9

- Release ICE peer connections, MQTT clients and forwarding resources after failed camera startup or remote disconnect, even when the stream never became connected.
- Keep teardown idempotent and reject reuse of a stopped bridge, so repeated offline-camera retries cannot retain UDP/IPv6 sockets.
- Add regression coverage for partially started and disconnected peer cleanup.

## 1.3.8

- Release failed camera sessions even when viewers remain connected, allowing fresh WebRTC signaling after an outage.
- Reconnect stalled H.264 video after 45 seconds without usable frames, watching the existing transport.
- Optional external watchdog probes HD only to preserve camera clarity.


## 1.3.7

- Wait for native H.264 codec headers before answering RTSP DESCRIBE, preventing incorrect MSE track proportions on startup. Cache headers before viewer SETUP. Original video passes through unchanged.


## 1.3.6

- Bootstrap new RTSP viewers with the camera's actual H.264 SPS/PPS and a keyframe, without modifying encoded video.
- Advertise actual codec parameters instead of a hard-coded Baseline profile.

## 1.3.1 - Wheemer maintenance

- Incorporate upstream authentication PR #4 while retaining fork-owned build sources.
- Limit session recovery to one retry, rate-limit failed renewals and avoid password logins on network/permission errors.
- Write credentials and sessions atomically with private file permissions; logout removes saved renewal credentials.
- Fix startup without bashio functions (upstream #6); clarify Apps versus HACS installation (#5).
- Disable active camera-probing watchdog by default to avoid unnecessary sessions.
- Add regression tests for authentication failures, credential cleanup and app startup.

## 1.3.0 (fork: JuanmanDev/tuya-rtsp-bridge)

Fork of [DanEng1982/tuya-rtsp-bridge](https://github.com/DanEng1982/tuya-rtsp-bridge) — upstream [PR #4](https://github.com/DanEng1982/tuya-rtsp-bridge/pull/4) was not merged.

- Email / password login (`POST /api/login/password`) next to QR, with optional **auto-renew** on `USER_SESSION_LOSS` / `USER_SESSION_INVALID` (fixes streams dying after Tuya's 72 h session)
- Startup falls back to cached camera list if cloud discovery fails; `/proc` fallback when `pgrep` / `pkill` are missing; `procps` in images
- New login strings translated for all 18 UI languages
- `cryptography` added to requirements (password login needed it but it was missing)
- Docker: prebuilt multi-arch images on GHCR (`ghcr.io/wheemer/tuya-rtsp-bridge`, amd64 + arm64), engine cross-compiled
- Docker: entrypoint chowns `/data` and `/config` then drops to uid 1000 (`PUID` / `PGID`) — fixes `PermissionError` with fresh bind mounts on Linux
- HA add-on: prebuilt images (`ghcr.io/wheemer/tuya-rtsp-bridge-addon-{arch}`), Debian trixie base; armv7 dropped (no Pillow wheels; HA dropped 32-bit)
- Updated: Go 1.27 (module needs 1.26+), pion/webrtc 4.2.26, x/net 0.63, Python 3.14, requests 2.34, pillow 13, tinytuya 1.21, cryptography 50, python-vlc 3.0.21203
- CI: runs all tests + engine build; GitHub Actions bumped to current majors

## 1.2.6

- HA add-on: bust Docker git-clone cache (stale 1.2.4 image after “update”)
- Discover cameras via login `extras.homeId` when homeList is empty
- Do not print session JSON (`sid`) in the web log
- Windows preview still uses SD; a black tile with VLC 3 + HEVC is not a dead RTSP stream

## 1.2.5

- Fix empty camera list after login (#1): more Tuya categories (doorbells, `sp_*`, p2p), keep devices if jarvis/config fails, show `homes=`/`skipped=` in the UI
- HA add-on README: troubleshooting for Session-active / 0 cameras

## 1.2.4

- Fix Windows QR display: Canvas + fixed 320×320 NEAREST (no Tk Label slit) — #2
- Windows DPI awareness; API reconnects if backend was down (WinError 10061)
- Home Assistant OS add-on skeleton (`homeassistant/tuya_rtsp_bridge`) — #1
- Cloud PTZ fallback + protect password auto-relogin (local builds)
- Docs parity: 17 locales each have faq / getting-started / why / windows / api / docker / nvr

## 1.2.3

- Honest licenses: bundled ffmpeg is GPL-3 (Gyan essentials), VLC zip is GPL-2 / libVLC LGPL
- Short legal notes: [docs/legal.md](docs/legal.md), [docs/rechtliches.md](docs/rechtliches.md)
- Same app as 1.2.2

## 1.2.2

- App UI and docs in 18 languages (added Japanese, Korean, Hebrew, Yiddish)
- Windows Setup wizard: Japanese, Korean, Hebrew (Yiddish stays in the app menu)
- Project mark on the installer and desktop shortcut
- Docs no longer ask Windows users to install Python / VLC / ffmpeg

## 1.2.1

- Same bundled runtime as 1.2.0
- App icon on Setup.exe and shortcuts

## 1.2.0

- Foolproof Setup: private CPython, VLC, ffmpeg, RTSP engine
- No system Python, no extra installers

## 1.1.0

- Arch packaging, more languages, no Windows EXE on that tag

## 1.0.0

- First public release (small Setup, no bundled runtime)
