# v6 feature campaign ledger

Branch `ChatGPT`. This is the ordered queue from the v6 contract. Statuses are limited to the five
meanings in `docs/FEATURE_COMPLETION_MATRIX.md`. A row never becomes complete because a control,
capability name or mock exists.

**The complete v6 product is still not finished.** This pass added real notes, remote-input,
webcam, photo-shelf and peripheral-probe code plus a tested folder-sync engine. The remaining gaps
are listed below and are not hidden.

| # | Feature | Status | Evidence / precise limitation |
|---|---|---|---|
| 0 | Foundation, regression integrity, CI reliability | implemented-and-tested | 274 daemon tests pass, 75 Android JVM tests, lint 0 errors. Gradle retry fixture and Android build checks pass. No phone/session bus/Qt runtime here. |
| 1 | Image clipboard | implemented-unverified | Previous implementation and tests. No Wayland or phone run. |
| 2 | Two-way folder sync | implemented-unverified | Engine plus transport: `sync.py` and `sync_transport.py` plan, preview, chunk and verify both directions; Android `SyncPolicy`/`SyncStore` use a persisted SAF tree; `test_sync.py` 10 + `test_sync_transport.py` 16 + `SyncPolicyTest` 9. **Limits:** 3,000 entries, 2 GiB per file, 64 KiB chunks, no watcher, phone-side delete permanent after approval. No real SAF grant or offline cycle was run. |
| 3 | Camera / document scan | **partial** | Multi-page capture, reorder/remove, bounded decode, A4 PDF to Downloads and send-as-file are implemented (`ScanPolicy`, `ScanStore`, 7 tests). Edge detection, perspective correction and crop/cleanup are absent; no device capture was run. |
| 4 | Recent-photo shelf | implemented-unverified | Android `PhotoShelf.kt` uses scoped MediaStore, partial visual-media permission, bounded thumbnails and multi-select send through the existing verified transfer. `photos.list` metadata is validated by the desktop. No device grant/thumbnail run. |
| 5 | Network/tether assistant | implemented-and-tested (adapter) | `test_network.py` 7 cases. No live NetworkManager. |
| 6 | Calls/contacts/SMS | **partial** | Dial/SMS compose/contacts are implemented; incoming/ongoing call state and call audio are not. `test_comms.py` 7, `CommsPolicyTest` 3. |
| 7 | OTP handoff | implemented-unverified | Previous implementation. No sensitive-notification run. |
| 8 | Phone as webcam | implemented-unverified | `peripherals.py` manages a real `scrcpy --video-source=camera --v4l2-sink=…` child with explicit start/stop, version/ADB/v4l2loopback probes and cleanup. `test_peripherals.py` covers refusal and teardown. No v4l2loopback or phone here. |
| 9 | Phone microphone | **blocked** | Exact blocker: no capture transport and no virtual-source endpoint. `ProbeService.microphone()` reports the absence and is explicitly not Bluetooth output. Fallback: Bluetooth output routing only. |
| 10 | Second screen / extended desktop | **blocked** | Exact blocker: no authenticated Android video-decode/transport endpoint; a recorded Hyprland headless output alone is not an extended display. `ProbeService.second_screen()` probes `hyprctl`/`wf-recorder` and reports `blocked`. Fallback: managed scrcpy DeX/mirror session. |
| 11 | Universal Control / touchpad | **partial** | Touchpad/keyboard/stylus/presenter backend `input.py` with strict event validation, rate limit, ydotool/wtype argv and a permissioned uinput tablet. Android touchpad UI sends real events. Pointer crossing is **blocked** by unverified InputCapture/EIS; touchpad fallback is implemented. `test_input.py` 8 cases. |
| 12 | DeX workspace | implemented-unverified | Sessions, capability probing and fake ADB/scrcpy tests. Real Mi 12 multi-window unverified. |
| 13 | Bluetooth output audio | implemented-unverified | `test_audio.py` 4. No headset. |
| 14 | Wi-Fi Direct | **partial** | `ProbeService.wifi_direct()` can start `wpa_cli p2p_find`; no group formation, address negotiation, Android P2P UI or authenticated transport reuse. LAN/USB remains the fallback. |
| 15 | Quick Share interoperability | **blocked** | No stable non-interactive RQuickShare send contract was found; Continuity does not wrap the GUI blindly or redistribute it. Android share-sheet fallback remains. |
| 16 | Drawing tablet / stylus | **partial** | Calibrated coordinate mapping, pressure/tilt/eraser fields and a real uinput pen path when `/dev/uinput` is already writable. No permissioned device or stylus hardware here. |
| 17 | Presenter remote | implemented-unverified | Allowlisted previous/next/first/last/start/exit actions through wtype; blank/unblank is explicitly unsupported. Android presenter buttons check the desktop capability. `test_input.py`. |
| 18 | DND coordination | implemented-unverified | Local dunst adapter and phone DND; no live run. |
| 19 | Proximity/presence | **partial** | BLE identifiers/advertising are not implemented. Authenticated session and mDNS last-seen remain the fallback; automatic unlock is absent. |
| 20 | Shared local notes/to-dos | implemented-and-tested (policy/store) | Daemon `notes.py` and Android `NotesPolicy.kt`/`NotesStore.kt`: local-only CRUD, versions, tombstones, keep-both conflict copies, offline merge and corrupted-store recovery. `test_notes.py` 6, `NotesPolicyTest` 3. Real two-device sync journey unverified. |
| 21 | Integration/UI | **partial** | New Qt `ToolsPage.qml` for webcam, probes, notes and photo shelf; Android Photos/Input/Notes tabs. Android compiles, JVM tests and lint pass. QML was not executed (no Qt runtime). Folder-sync UI is absent. |

## Checks run this pass

```
.venv/bin/python -m pytest -q daemon/tests --disable-warnings
258 passed
```

Android `:app:testDebugUnitTest` → 63 tests, 0 failures, 0 skipped. `:app:lintDebug` → 0 errors,
14 warnings. `:app:assembleDebug` → BUILD SUCCESSFUL.

## Not finished, therefore not released

The completion gate in the prompt is not met. Folder-sync phone transport, the full scanner,
call state/audio, microphone, second screen, Wi-Fi Direct group formation, BLE proximity and real
device/session validation remain. No new branch push or release was made for this local pass.


## 2026-12-16 — reference parity audit and telemetry freshness patch

The latest public Vortex, Linux Link, LinLink, Sefirah, Android-Dex, KDE Connect, RQuickShare,
scrcpy and LocalSend source revisions were reviewed. Exact SHAs, licence boundaries, implementation
comparisons and five additional feature requirements are in `docs/REFERENCE_FEATURE_AUDIT.md`.

A stale-state issue was found in Android: battery/network status was sent only when a trusted
session first became ready (or a desktop explicitly requested status). The Android service now
schedules a five-minute refresh while at least one trusted session remains connected. It does not
hold a wake lock, does not run without a trusted session, and is cancelled on service shutdown.
This change is pending CI compilation/test and still needs a real Mi 12 idle-session check.

The v0.1.0-test.10 release bookkeeping has been corrected in `STATUS.json` and F-40 of the
completion matrix. The five additional features are tracked as F-43–F-47 and remain open; no
release is being represented as satisfying them yet.
