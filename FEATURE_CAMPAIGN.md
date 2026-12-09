# v6 feature campaign ledger

Branch: `Grok`. This ledger is the ordered queue from the v6 contract. It is deliberately honest:
a row is only `implemented-and-tested` when an automated check ran here; hardware-only acceptance
stays `implemented-unverified` with the exact manual step; absent work stays `not-implemented`.

Current campaign commit(s) are recorded at the bottom after the local commit. Nothing in this file
claims that the complete v6 queue is finished. The full queue was **not** completed in this pass.
The remaining rows are listed with their real state.

| # | Feature | Status | Evidence / precise limitation |
|---|---|---|---|
| 0 | Foundation, regression integrity and CI reliability | implemented-and-tested | Existing core suites pass (224 daemon tests). CI now uses `gradle/actions/setup-gradle@v6` with `cache-provider: basic` and `scripts/gradle-retry.sh`, which retries only HTTP 429/5xx, connection reset/refused, DNS failure and socket timeout, preserves every attempt's log, and never retries compile/test failures. Fixture `scripts/tests/test_gradle_retry.sh` passes. Android unit tests and APK assembly stay separate steps. No real phone/emulator or session bus is present here. |
| 1 | Image clipboard, both directions | implemented-unverified | Landed in the previous pass (`6440ebb`): strict PNG/JPEG/WebP sniffing, 8 MiB/40 MP/16,384 px bounds, digest, opt-in capability, FileProvider URI. No Wayland clipboard or phone in this environment. |
| 2 | Two-way folder sync (SAF roots, manifests, planner, apply loop) | **not-implemented** | No sync roots, manifest planner, tombstones, conflict copies or transfer-backed apply loop exists. `sync.folders` is not advertised and every sync request is refused. The campaign did not finish this module. |
| 3 | Desktop-triggered photo and document scanner | implemented-unverified (photo; one-page scan) | `camera.request`/`camera.result` correlation, visible phone consent, JPEG return over chunked transfer. ML Kit multi-page scan/crop is absent and labelled as such. |
| 4 | Recent-photo shelf and multi-select | **not-implemented** (system picker only) | AndroidX Photo Picker is the selected-content route. No MediaStore shelf, partial visual-media access or thumbnails exist. |
| 5 | Hotspot, USB tether and network-recovery assistant | implemented-and-tested (daemon adapter), implemented-unverified (live) | `daemon/continuityd/network.py` lists saved NetworkManager profile names/UUIDs (never secrets), activates only a freshly listed saved Wi-Fi UUID through argv `nmcli`, detects USB RNDIS/NCM/ECM interfaces from sysfs driver metadata (no fixed interface name), reports default-route presence and guidance. Android keeps the user-clicked OEM hotspot/tethering settings button; it never toggles tethering. 7 daemon cases. No NetworkManager/USB tether/phone is present here. |
| 6 | Calls, contacts and SMS continuity (separate capabilities) | implemented-and-tested (daemon validation), implemented-unverified (Android) | Separate `phone.dial`, `sms.send`, `phone.contacts` capabilities. The desktop validates the number/text and only asks the phone to open `ACTION_DIAL` or `ACTION_SENDTO`; no `CALL_PHONE`/`SEND_SMS`/role is requested. A background phone posts a tap-to-open notification instead of an illegal background activity start. Contacts require `READ_CONTACTS`, are capped at ten name/number pairs and are advertised only while granted. Call-state awareness and SMS notification-reply remain under notifications; no call log or SMS database is read. Daemon `test_comms.py` (7), Android `CommsPolicyTest` (3). No phone. |
| 7 | OTP / verification-code handoff | implemented-unverified | `6440ebb`: off by default, narrow code-only classifier, source allowlist, sensitive clipboard and daemon auto-clear. Needs a real notification/app-op run. |
| 8 | Phone as webcam | **not-implemented** | Needs scrcpy camera forwarding and v4l2loopback/PipeWire setup. Not built. |
| 9 | Phone as microphone | **not-implemented** | No virtual source or input route. Bluetooth output routing (row 13) is not a microphone. |
| 10 | Second screen / Sidecar | **not-implemented** | Needs Hyprland headless output plus encoded video transport and Android decode. Not built. |
| 11 | Universal Control / phone-as-touchpad | **blocked** (pointer crossing); fallback **not-implemented** | InputCapture/EIS availability is unverified and the phone input channel is absent. No fallback touchpad was built. |
| 12 | DeX workspace: truthful multi-app windows | implemented-unverified | `c40141e`: UUID-keyed sessions, process-group kill/reap, timeout cleanup, per-session stop, QML cards. Actual multi-window support on the Mi 12 is not tested. |
| 13 | Bluetooth output-audio handoff | implemented-and-tested (adapter), implemented-unverified (live) | `daemon/continuityd/audio.py` reads paired/connected BlueZ devices and PipeWire/PulseAudio sinks, switches only to a freshly listed sink through argv `pactl set-default-sink`, never pairs/trusts/records. 4 daemon cases. No headset/PipeWire here. Phone-as-mic stays separate and absent. |
| 14 | Wi-Fi Direct transport | **not-implemented** | No Android `WifiP2pManager` or Linux P2P path. USB tether/LAN remain the transports. |
| 15 | Quick Share interoperability | **not-implemented** | No RQuickShare adapter, license review or bidirectional handoff. |
| 16 | Drawing tablet / stylus | **not-implemented** | No uinput tablet or calibration UI. |
| 17 | Presenter remote | **not-implemented** | No allowlisted presentation adapter or event schema. |
| 18 | Do Not Disturb coordination | implemented-and-tested (local daemon + phone handler contract), implemented-unverified (Android) | Local desktop DND detects `dunstctl`, reads `is-paused`, and changes only through `set-paused true|false`. The phone exposes `dnd.control` only after both a user opt-in and notification-policy access; it applies `INTERRUPTION_FILTER_PRIORITY`/`ALL`, keeps the restore timer and restores the previous filter. `test_dnd.py` (5) and `dnd.set` protocol validation. No dunst/phone here. |
| 19 | Proximity and presence | **not-implemented** | No BLE presence, identifiers or auto-lock. |
| 20 | Shared local notes and to-dos | **not-implemented** | No record store or conflict UI. |
| 21 | Final cross-feature integration and target UX | **partial** | New Qt pages (`PhonePage.qml`, `NetworkPage.qml`) and Android Phone/DND controls are authored; Qt/Compose were not run. Android compiles and JVM tests pass. The complete integration pass and live UI review did not happen. |

## Campaign checks

```
.venv/bin/python -m pytest -q daemon/tests --disable-warnings
224 passed
```

Android `:app:testDebugUnitTest` passed locally with 60 tests, 0 failures, 0 skipped.
`scripts/tests/test_gradle_retry.sh` passes. `:app:lintDebug` is 0 errors/14 warnings and
`:app:assembleDebug` is BUILD SUCCESSFUL; debug APK 29,383,787 B, SHA-256 `34250d23…`.

## Local commits

Feature work is staged as one local commit because the shared daemon wiring files (`core.py`,
`ipc.py`, `cli.py`) contain changes for several modules; splitting them would stage incomplete
call graphs. The module commit is `be18fdb436ba7b15d57f9e6c141226893a31fc6d`; it carries CI
reliability, the network assistant, calls/contacts/SMS handoff, DND coordination and Bluetooth
output audio. A following documentation/release-preparation commit records the final candidate,
artifact hashes and any push/CI result. This ledger does not claim the full v6 queue is complete.
