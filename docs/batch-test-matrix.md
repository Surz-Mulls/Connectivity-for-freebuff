# Batch-test matrix

Reproduce the automated rows with:

```bash
cd daemon && ../.venv/bin/python -m pytest -q
.venv/bin/python scripts/generate-theme.py --check
./scripts/build-android.sh
```

"Actual result" is what happened **in this environment** (Ubuntu 24.04 cloud VM, no phone, no
Hyprland, no Qt). Hardware rows are marked blocked/not verified, never pass.

## A. Automated (executed here)

| ID | Test | Procedure | Expected | Actual | Status |
|---|---|---|---|---|---|
| A01 | Framing | `pytest test_core.py` | round-trip, reject >1 MiB/unknown/truncated | 63/63 pass | **pass** |
| A02 | Identity persistence | temp dir twice | same fingerprint, key 0600 | pass | **pass** |
| A03 | Signature tamper | sign, flip data | verify false | pass | **pass** |
| A04 | SAS symmetry | derive both sides | identical, changes with any input | pass | **pass** |
| A05 | Trust store | add/revoke/reload | persists, revoked not trusted | pass | **pass** |
| A06 | Envelope validation | malformed envelopes | typed protocol errors | pass | **pass** |
| A07 | Path safety | 13 hostile names | all rejected | pass | **pass** |
| A08 | URL handoff safety | `file:`, `javascript:`, `intent:` | rejected | pass | **pass** |
| A09 | TLS pairing round-trip | two identities over loopback TLS 1.3 | both pin, SAS shown, trusted reconnect | pass | **pass** |
| A10 | Declined pairing | approver false | no trust on either side | pass | **pass** |
| A11 | Pin mismatch | wrong expected fingerprint | handshake refused, no trust | pass | **pass** |
| A12 | Revoked identity | revoke then connect | connection refused | pass | **pass** |
| A13 | File round-trip | send 110 KiB over TLS | bytes identical at receiver | pass | **pass** |
| A14 | Integrity failure | wrong sha256 | file not published, temp removed | pass | **pass** |
| A15 | Duplicate names | existing `report.pdf` | new file becomes `report-1.pdf` | pass | **pass** |
| A16 | Clipboard policy | directions + privacy mode | send/receive gates correct | pass | **pass** |
| A17 | Clipboard sensitive | `123456` | `privacy.blocked` | pass | **pass** |
| A18 | Capability ceiling | peer without `files.send` | `capability.denied` | pass | **pass** |
| A19 | Unpaired peer scope | untrusted session, file offer | `auth.required` | pass | **pass** |
| A20 | IPC socket | request `status` | snapshot `continuity.state/1` | pass | **pass** |
| A21 | IPC allowlist | `root.shell`, privileged setting | `protocol.unsupported` | pass | **pass** |
| A22 | HTTP bridge auth | no token / wrong token | 401 | pass | **pass** |
| A23 | HTTP command | `privacy.set` | state changes, 200 | pass | **pass** |
| A24 | Diagnostics sections | run | required check ids present, Android `blocked` | pass | **pass** |
| A25 | Diagnostics redaction | run + serialise | home path absent, JSON+MD written | pass | **pass** |
| A26 | Theme drift | `generate-theme.py --check` | no drift | pass | **pass** |
| A27 | Android build | `gradle :app:assembleDebug` | APK produced, debug-signed | see `docs/implementation-validation.md` | **pass/fail recorded there** |
| A28 | Android reconnect budget | `gradle :app:testDebugUnitTest` (`ReconnectPolicyTest`) | scheduled retries reserve exactly `maxAttempts`, then stop | 36 JVM tests, 0 failures; the policy test reserves 1..10 then returns null | **pass** |
| A29 | Desktop reconnect re-arm | `pytest daemon/tests/test_reconnect.py daemon/tests/test_periodic_discovery.py` | a periodic discovery tick after exhaustion starts exactly one bounded loop; untrusted/revoked/unknown -> none; stop cancels cleanly | 16 passed (8 reconnect + 8 periodic discovery) | **pass** |
| A30 | Android desktop target + migration | `gradle :app:testDebugUnitTest` (`DesktopTargetTest`, `DesktopTargetMigrationTest`) | every reviewed malformed host rejected; valid IPv4/bracketed/bare IPv6 accepted; migration runs once, removes the legacy key, leaves trust keys untouched | 36 JVM tests, 0 failures (5 + 5 in these suites) | **pass** |
| A31 | Firefox/Zen native host | `python3 scripts/tests/test_browser_extension_install.py` | Firefox `allowed_extensions` exact; Chromium manifests unchanged; uninstall removes both | pass | **pass** |
| A32 | Runtime symbol families, fail-closed | `python3 scripts/tests/test_check_appimage_glibc.py` | missing readelf, timeout, non-zero exit, empty output with version sections, unparseable output and declared-but-unparsed entries each FAIL with the file path; only clean files count toward floors | 11 cases pass; unreadable-file fixture makes `main()` exit 1 | **pass** |
| A33 | Release verifier duplicates and integrity | `python3 scripts/tests/test_verify_release.py`; `tools/verify_release.py v0.1.0-test.3` | duplicate asset names fail before download; duplicate SHA256SUMS entries fail; missing/extra/traversal/absolute names, malformed manifest, commit mismatch and checksum mismatch covered; real release 0 FAIL/0 WARN | pass | **pass** |
| A34 | Real AppImage symbol scan | `python3 scripts/check-appimage-glibc.py continuity-linux-x86_64.AppImage` on the published `v0.1.0-test.4` asset (`f8cbad51…`) | every ELF inspected; four-family floors reported | **312 inspected, 0 failed** on both v0.1.0-test.4 and v0.1.0-test.5 (`b561192e…`): GLIBC 2.34, GLIBCXX 3.4.29, CXXABI 1.3.13, no OPENSSL | **pass** |
| A35 | Privacy pauses, auto-clear, retention, typed settings | `pytest daemon/tests/test_privacy_and_settings.py` | paused clipboard/notifications/files reject traffic; unknown pause names rejected; sensitive clipboard clears after the timer without wiping newer text; pushed digest suppresses the echo; expired notifications are trimmed on post and snapshot; `settings.set` rejects wrong types, out-of-range integers and unimplemented keys; a discovery restart closes the previous Zeroconf instance | 10 tests pass | **pass** |
| A36 | Trusted endpoint refresh | `pytest daemon/tests/test_endpoint_refresh.py` | a trusted peer returning at the same address, a new IPv4/IPv6 address or a new port moves a *candidate* only; a mismatched fingerprint, revoked or unknown peer and malformed address/port change nothing; concurrent advertisements start exactly one loop; a wrong-fingerprint TLS server is rejected and leaves no connection; a dead candidate is never reported connected and falls back to the authenticated endpoint; a successful pinned connection records the new endpoint | 22 tests pass (full suite 169 passed) | **pass** |
| A37 | Media state and transport policy | `pytest daemon/tests/test_media.py` | state requires a non-empty app and a real boolean `playing`; metadata/positions are bounded; unknown actions are filtered; the command allowlist rejects anything but the six transport actions before the session is touched; state is attributed to the authenticated fingerprint and blocked when `media` is paused; capabilities appear only when enabled; `sync.folders` is never advertised | 10 functions / 18 cases pass | **pass** |
| A38 | Activity shelf | `pytest daemon/tests/test_activity.py` | disabled history writes nothing; a transfer start/done pair yields one row; clipboard rows carry length only (no text or preview); handoff direction is recorded; retention and the 200-row cap trim; restart reloads and clear stays cleared; malformed JSON is ignored; IPC list/clear work | 8 functions pass | **pass** |

## B. Requires the phone (blocked here)

| ID | Journey | Preconditions | Procedure | Expected | Status |
|---|---|---|---|---|---|
| B01 | Pair once | Android app installed, same LAN | scan/link from desktop, compare SAS on both | both pin; desktop shows connected | blocked — no device |
| B02 | Reconnect | B01 done | restart app / toggle Wi-Fi | manual reconnect succeeds; states honest | blocked |
| B03 | Send file → phone | B01 | share sheet → Continuity | file in Downloads/Continuity, checksum ok | blocked |
| B04 | Receive file ← phone | B01 | `continuityctl send-file` | file in daemon receive dir | blocked |
| B05 | Clipboard → phone | B01 | copy desktop text, push | text on phone clipboard | blocked |
| B06 | Clipboard ← phone | B01 | Quick Settings / app action | text on desktop clipboard | blocked |
| B07 | Notification mirror + reply | notification access granted | receive message, reply from desktop | reply delivered by the app's RemoteInput | blocked |
| B08 | Handoff URL | B01 | browser extension "send tab" | phone notification opens URL after confirmation | blocked |
| B09 | Ring phone | B01 | `continuityctl ring` | phone rings ≤10 s then stops | blocked |
| B10 | Sensitive notification redaction | Android 15 | mirror OTP notification | content hidden unless app-op granted | blocked |
| B11 | HyperOS autostart/battery | device | set Autostart on, battery unrestricted | service survives | blocked |
| B12 | Share target appears | B01 | share a photo | Continuity in share sheet | blocked |

## C. Requires DeX tooling/device (blocked here)

| ID | Capability | Procedure | Expected | Status |
|---|---|---|---|---|
| C01 | adb device detection | `adb devices -l` with phone authorized | serial + `device` state | blocked — no adb/scrcpy |
| C02 | scrcpy capability probe | `scrcpy --help` | `--new-display` support recorded | blocked |
| C03 | Virtual display session | `continuityctl dex start --mode virtual_display` | window opens, stop cleans up | blocked |
| C04 | Independent app windows | `dex start --app <pkg>` | per-app window; else explicit refusal | blocked |
| C05 | Native desktop mode | — | reported unavailable on Android 15 | not implemented |

## D. Compositor/shell (blocked here)

| ID | Item | Procedure | Expected | Status |
|---|---|---|---|---|
| D01 | Desktop QML UI launches | `desktop/run-continuity.sh` | window renders live snapshot | blocked — no Qt runtime on host |
| D02 | Quickshell panel | include module in shell | status + battery + privacy toggle | blocked — no Quickshell |
| D03 | Dolphin menu | install service menu, right-click file | sends to phone | blocked — no Dolphin session |
| D04 | KDE Connect remote input baseline | prompt §0.4 procedure | evidence table filled | blocked — see `baseline-remote-input.md` |
| D05 | Universal Control | portal InputCapture test | input crosses displays | blocked — depends on D04 evidence |

## E. Repair-pass ledger (2026-11-08) — not a claim that hardware passed

| Item | Classification |
|---|---|
| B01 pair on Mi 12 / HyperOS | implemented-unverified; device run blocked |
| B02 reconnect after Wi-Fi toggle | implemented-unverified; device run blocked |
| B03 file to phone | implemented-unverified; device run blocked |
| B04 file from phone | implemented-unverified; device run blocked |
| B05 clipboard to phone | implemented-unverified; device run blocked |
| B06 clipboard from phone | implemented-unverified; device run blocked |
| B07 notification mirror + reply | implemented-unverified; device run blocked |
| Wi-Fi reconnect and sleep/wake recovery | implemented-unverified; no sleep cycle was run |
| Notification reply and dismissal | implemented-unverified |
| Quickshell on Hyprland | implemented-unverified; live shell blocked |
| Dolphin on Hyprland | implemented-unverified; live Dolphin blocked |
| AppImage launch on Arch, path containing spaces | not run on Arch |
| KDE Connect remote-input baseline | blocked (procedure only) |
| DeX C01–C04 | implemented-unverified; no adb/scrcpy/phone |
| DeX C05 native desktop mode | not-implemented for this Android 15 target |

