# Upstream issue audit

Reviewed 2026-12-13 against fork commit 5bec64a. This is a verification ledger,
not a claim that every upstream report has been reproduced or resolved.

| Upstream issue | Fork status | Evidence and remaining work |
| --- | --- | --- |
| #6: App startup requires bashio functions | Fixed; regression passes | run.sh uses printf rather than bashio functions. test_app_start_does_not_require_bashio_functions passes. Reporter-specific HA Green installation not tested. |
| #8: Camera does not recover after power restoration | Partial; existing repairs tested | Failed streams disconnect viewers, partially started peers release resources, and stalled video is detected after 45 seconds. RTSP/WebRTC tests pass. Actual power-loss recovery on the reporter's camera remains unverified; review retry/logging and UI requirements next. |
| #5: HACS rejects repository | Installation mismatch documented | This is a Supervisor app, not a HACS integration. README gives the App store repository installation route. Do not add a dummy HACS integration. |
| #3: Hombli Bulb Cam has controls but no video | Unresolved | Reporter additionally shows go2rtc failing to bind port 8554. Fixing that conflict alone does not prove video compatibility. Inspect the attached bridge log and negotiation before proposing a code repair. |
| #7: Home Assistant PTZ gesture example | Pending | Review the linked example, API compatibility and attribution before adding documentation. |
| #2: QR code resized | Closed upstream; not revalidated here | Upstream fix is present in fork history. Rendered Windows QR workflow needs verification before claiming current visual validation. |
| #1: Home Assistant app | Implemented | Fork contains app packaging; Jean runs fork version 1.3.18. This does not prove every supported architecture builds. |

## Authentication acceptance criteria

User requires QR and email/password sign-in for both Smart Life and Tuya Smart.
Do not equate presence of a UI option or mocked API test with successful account
authentication. Identify service restrictions honestly; never bypass challenges.

## Checks run

- Python unittest discovery: 44 tests passed.
- Go tests: ./pkg/rtsp/... and ./pkg/webrtc/... passed.
- No cameras power-cycled, accounts signed out, or live installations restarted.
- No upstream replies posted and no new release published during this audit.

Upstream: https://github.com/DanEng1982/tuya-rtsp-bridge/issues
