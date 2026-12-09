# Feature matrix — what is real in this build

Status vocabulary, used strictly:

* **implemented-and-tested** — code exists *and* an automated test executed here.
* **implemented-unverified** — code exists, compiles, but the path needs the phone/live compositor.
* **blocked** — a specific external limitation prevents it; the reason is stated.
* **not-implemented** — deliberately absent in this build; the app returns an explicit error.

Nothing below is marked passing because it compiled.

## Foundation, identity and pairing

| Feature | Status | Evidence / note |
|---|---|---|
| Device identity (self-signed ECDSA P-256, 0600 key) | implemented-and-tested | `test_core.py::test_identity_*`, `test_session.py` |
| TLS 1.3 confidentiality + pinned-fingerprint authentication + nonce signatures | implemented-and-tested | `test_session.py` pairing/pin/revoke tests |
| SAS pairing (6 digits + 4 emoji, HKDF over both fingerprints + both nonces) | implemented-and-tested | `test_core.py::test_sas_*`, pairing round-trip test |
| QR payload + SVG generation | implemented-and-tested | `test_ipc.py::test_qr_payload_contains_fingerprint` |
| Pairing declined / SAS mismatch refused | implemented-and-tested | `test_declined_pairing_*`, `sas_matches` tests |
| Trust revocation refused at handshake | implemented-and-tested | `test_revoked_identity_cannot_connect` |
| Capability ceiling per message | implemented-and-tested | `test_capability_is_enforced` |
| Untrusted peer limited to pairing messages | implemented-and-tested | `test_untrusted_peer_is_limited_to_pairing` |
| mDNS discovery | implemented-unverified | Zeroconf advertisement plus one periodic browse task, owned by a single task handle and cancelled on restart/stop. Local advertisement enumerates usable IPv4 and IPv6 interface addresses directly (`/proc/net/if_inet6` + ioctl), no longer depends on a UDP route to 8.8.8.8 and never falls back to loopback; IPv6 scope IDs and quoted pairing URIs are covered. It browses every 30 s with an active session/reconnect series and every 120 s when idle; peer addresses are decoded by length and IPv6 entries are kept. An advertisement without the opt-in fingerprint is never used as a target. `test_discovery.py` + periodic tests cover no-internet, IPv4-only, IPv6-only, dual-stack and multiple adapters. Live multicast between two hosts remains unverified. |
| Automatic reconnect/backoff after link loss | **implemented-unverified** (Linux side) | Desktop daemon: bounded exponential backoff with jitter, reset on success, revoked peers never re-linked, honest `backoff/connecting/offline` states in the snapshot; policy + loop unit tests (`test_reconnect.py`). A periodic browse loop (30 s active / 120 s idle) feeds those results without a user `discover` command, so an exhausted loop re-arms automatically when a trusted, non-revoked peer reappears; untrusted/revoked, unknown and inbound-only peers never re-arm. Android side: bounded backoff toward the last paired desktop (`ReconnectPolicy.kt`), pinned fingerprint required; every scheduled retry reserves an attempt before it runs, so a TCP-level connect failure also exhausts at `maxAttempts` instead of looping forever. A successful SAS now pins the *authenticated* desktop fingerprint (not the optional typed field), remembers host/port only after authentication, supports one endpoint pin per trusted desktop, and a boot receiver resumes only an already-trusted target. 52 JVM tests total, including `TrustRecordsTest` and `ClipboardPolicyTest`. **not-verified on real Wi-Fi/sleep-wake: needs a phone and compositor session; see docs/batch-test-matrix.md** |
| Trusted endpoint refresh after an address change | implemented-and-tested (daemon, loopback TLS) | When a trusted peer's mDNS advertisement carries the opt-in fingerprint, its IPv4/IPv6 address and port become a *candidate* for the reconnect target of that exact fingerprint only; a mismatched fingerprint, a missing fingerprint, a revoked or unknown peer, or a malformed address/port is ignored, and a name/device-id match can never redirect a connection. The candidate is not proof: `connect()` still requires the pinned TLS handshake, only a successful handshake records the new endpoint, and a failed candidate is dropped in favour of the last authenticated endpoint. One loop per peer is enforced; discovery cannot start a second. `test_endpoint_refresh.py` covers same address, new IPv4, new IPv6, new port, fingerprint mismatch, revocation, unknown peer, invalid endpoint, concurrent advertisements, wrong-fingerprint TLS rejection, failed candidate, successful pinned update and single-loop counts. **Live mDNS between two hosts and a real phone IP change remain unverified.** Privacy: `discovery_broadcast_fingerprint` stays off by default because the fingerprint is a stable, trackable identifier on every network; without it, refresh cannot match a peer and the last authenticated endpoint is reused. |
| Android pairing UI + pinned connect | implemented-unverified | APK builds; needs device. Last desktop is stored as separate host/port fields with a one-time migration from the old combined string; bracketed IPv6 and bare-IPv6 legacy values are parsed without splitting the address. Hosts with leftover brackets, whitespace or a colon that is not a strict IPv6 literal are rejected, host-only IPv6 is accepted only through the structured fields, and the migration is JVM-tested for idempotency with trust keys untouched (`DesktopTargetTest`, `DesktopTargetMigrationTest`). Empty optional pin is covered: after SAS the authenticated fingerprint and endpoint are stored (`TrustRecordsTest`). `continuity://pair?host=…&port=…&fpr=…` is parsed and shown for confirmation, then runs the normal SAS handshake — a QR/deep link never bypasses consent. A `BOOT_COMPLETED` receiver resumes only an existing trusted target and pin. |

## Clipboard

| Feature | Status | Evidence / note |
|---|---|---|
| Desktop→phone text sync | implemented-unverified | daemon policy tested; the phone now validates `kind`, type, UTF-8 size, SHA-256 digest and the sensitive flag before calling `setPrimaryClip`, and marks sensitive writes with Android's `EXTRA_IS_SENSITIVE` (`ClipboardPolicyTest`, 7 JVM cases). Real clipboard/provider behaviour still needs the phone. |
| Phone→desktop text sync | implemented-and-tested (daemon side) | digest verification, duplicate suppression, direction gating |
| Background phone clipboard read | **blocked** | Android 10/API 29 and later restrict background clipboard reads (Android 13 additionally shows a clipboard preview). Only a visible foreground action or the share/Quick Settings flow can read it; this app never polls in the background. |
| Sensitive content blocked by default | implemented-and-tested | `looks_sensitive` + policy tests on both sides. Android now honours the platform's own sensitive flag, applies `clipboardAllowSensitive` to both directions and blocks before writing. Sensitive previews never enter logs (`ClipboardPolicyTest`). |
| Sensitive text auto-clear | implemented-and-tested (daemon) | `clipboard_auto_clear_s` was never read before; a forwarded or received sensitive item now schedules a local clear, and the timer refuses to wipe newer content. `test_privacy_and_settings.py` covers fire and no-op-at-zero |
| Image clipboard | **implemented-unverified** | Off by default. Both endpoints negotiate `clipboard.images` only when the setting and a working handler exist. Desktop enumerates `wl-paste --list-types`/reads one allowlisted MIME (`image/png`, `image/jpeg`, `image/webp`) through argument arrays; bytes are sniffed, bounded to 8 MiB/40 MP/16,384 px, hashed and sent as an authenticated chunked `file.offer` with `purpose=clipboard-image` (never base64). Android reads only a foreground `ClipData` URI, re-validates it, and publishes through an app-private `FileProvider` URI; outgoing images are validated before the offer. Tests: `test_images.py` (12), `ClipboardImagePolicyTest` (3). **No phone/clipboard tool runtime here; live echo, URI-grant and Wayland/X11 MIME behaviour remain unverified.** |
| Loop suppression | implemented-and-tested | inbound digest `duplicate` test, plus the desktop now records the digest it pushed so the phone echoing it back is suppressed too. Android keeps the last applied/sent digest and refuses to push an unchanged clipboard back. |

## Files, sharing and sync

| Feature | Status | Evidence / note |
|---|---|---|
| Send/receive files, chunked, resumable offset | implemented-and-tested (daemon) | round-trip over real TLS in `test_session.py` |
| SHA-256 + size verification before publish | implemented-and-tested | `test_chunk_integrity_failure_leaves_no_file` |
| Path safety / traversal / reserved names | implemented-and-tested | `sanitize_filename` + transfer tests |
| No silent overwrite (numeric suffix) | implemented-and-tested | `test_duplicate_names_do_not_overwrite` |
| Android share-sheet target (Direct Share intent) | implemented-unverified | `ACTION_SEND` and `ACTION_SEND_MULTIPLE` are parsed into a confirmation card; the user selects the currently connected trusted desktop, then the existing chunked transfer service sends each content URI. Progress (bytes/percentage), failure and a Cancel action are exposed in the Share tab. File names/sizes/MIME are read through `ContentResolver`; size is capped at 8 GiB. Compiles and JVM suites pass; no device/emulator run yet. |
| Dolphin "Send to phone" | implemented-unverified | `integrations/dolphin/` |
| Two-way folder sync | **not-implemented** (deliberately deferred) | Returns `capability.denied` and `sync.folders` is not advertised. No manifest planner, SAF root flow, tombstones, conflict copies or transfer-backed apply loop exists, so claiming sync would be false. Viable path: Android `ACTION_OPEN_DOCUMENT_TREE`/`DocumentFile` roots plus canonical desktop roots; versioned per-root manifests bound to the peer fingerprint; SHA-256 staging, no-clobber/atomic publish, keep-both conflicts, explicit delete preview and tombstones. Existing `sync_folders` is inert and must not be treated as enabled support. |
| Transfer history UI | implemented-and-tested (daemon snapshot) | `TransfersPage.qml` |
| Local activity shelf (files, links, clipboard metadata) | implemented-and-tested (daemon) | `daemon/continuityd/history.py` persists metadata-only rows to a 0600 JSON file under the data directory, newest first, capped at 200 and trimmed by `history_retention_days` on every write and read. Clipboard rows store direction and character count, never text; notification bodies are never recorded; file rows update in place by transfer id. `history_enabled` off writes nothing. IPC `history.list`/`history.clear`, CLI `continuityctl history [--clear]`, Qt `ActivityPage.qml`, and Quickshell consume the same snapshot. `test_activity.py` (8 functions) covers disabled writes, transfer upsert, no-content clipboard rows, handoff direction, retention and cap, restart persistence, clear durability, malformed files and IPC. **The UI page was not executed here (no Qt runtime).** |

## Notifications, media, calls

| Feature | Status | Evidence / note |
|---|---|---|
| Mirror notifications (dedupe, actions, retention) | implemented-unverified | daemon store + Android listener; retention (`notifications_retention_days`) is now actually applied on post and on snapshot (`test_privacy_and_settings.py`). Android redacts private notifications before serialization unless `notificationsIncludeSensitive` is on, never recovers secret content, and excludes its own package. `NotificationPolicyTest` covers redaction. The listener itself still needs a device |
| Reply through the notification's own RemoteInput | implemented-unverified | `NotificationRelay.reply` accepts only the exact `a<index>` action that carries a RemoteInput; an invalid/stale id returns false instead of falling back to another conversation's reply action (`NotificationPolicyTest`). |
| Sensitive notification redaction handling | implemented-unverified | honours opt-in on the phone before forwarding, so content never leaves the device when the setting is off; the sensitive app-op is user-applied, never automated |
| Media metadata/control | implemented-unverified | The daemon validates and attributes `media.state` per connected fingerprint (`media.py`, strict app/playing/metadata/position checks, action allowlist), exposes it in `devices[].media`, and routes `media.command` through an exact allowlist (`play`, `pause`, `play_pause`, `next`, `previous`, `stop`). Android reads the real active `MediaSession` through `MediaSessionManager`/`MediaController` (requires the notification access the app already asks for), reports metadata and playback changes, and executes commands through `TransportControls`; a missing session or permission is reported as unavailable, never faked. Privacy: `media_enabled` + the pausable `media` feature gate both directions. Tests: daemon 10 functions / 18 cases in `test_media.py`; Android `MediaBridgeTest` (3 JVM cases). **No phone was available, so a real session and per-app behaviour are unverified.** |
| Calls / SMS / contacts | **implemented-unverified** (separate capabilities; device run needed) | Desktop `comms.dial`/`comms.sms`/`comms.contacts` validate a number (3–15 digits, one leading `+`), text (≤1000) and query (≤64) and require the exact phone capability. Android opens `ACTION_DIAL` or `ACTION_SENDTO smsto:` with `sms_body`; there is no `CALL_PHONE`, `SEND_SMS` or default-role request and no silent send. A background phone posts a tap-to-open notification instead of an illegal background activity start. Contact lookup needs `READ_CONTACTS`, is capped at ten name/number pairs and is advertised only while granted; a grant/revoke applies to the next session. Call-state awareness and SMS notification reply remain the notification capabilities; no call log or SMS database is read. Tests: daemon `test_comms.py` (7), Android `CommsPolicyTest` (3). No phone was available. |
| Do Not Disturb coordination | **implemented-unverified** (Android); local adapter implemented-and-tested | Local desktop DND uses only a detected `dunstctl` (`is-paused`, `set-paused`); an absent daemon is reported with manual guidance, never a fake toggle. Remote phone DND is a separate opt-in plus notification-policy access; `dnd.control` is advertised only when both are true (re-evaluated for the next session). The phone applies `INTERRUPTION_FILTER_PRIORITY`/`ALL`, keeps the auto-restore timer and restores the exact previous filter. `test_dnd.py` covers absence, exact argv, unexpected output, capability and bounds. No dunst/phone here. |
| Verification-code handoff with auto-clear | **implemented-unverified** | Off by default. Requires the existing NotificationListener; a narrow `OtpPolicy` extracts only 4–8 digits from an OTP-shaped notification and sends only the code on the sensitive clipboard path with `source=otp`. The daemon independently requires `verification_code_handoff`, marks it sensitive and schedules its normal auto-clear; the code is never logged, stored in history or previewed. Android 15 may redact content unless the user applies the documented sensitive-notification app-op manually. Tests: `OtpPolicyTest` (2), `test_features.py` opt-in/unknown-source cases. **No device notification/app-op run yet.** |

## Continuity experiences

| Feature | Status | Evidence / note |
|---|---|---|
| URL handoff (desktop→phone, phone→desktop) | implemented-and-tested (validation) / unverified delivery | only http(s); receiver confirmation |
| Browser tab handoff extension | implemented-unverified | MV3 + native-messaging host in `integrations/browser-extension/`. Chromium-family manifests use the key-derived ID; Firefox/Zen uses a separate `allowed_extensions` manifest with the pinned Gecko ID `dev.continuity.handoff@continuity.local`. Installer/uninstaller tested; no browser or phone session, and Firefox MV3 event-page behavior is unverified. |
| Find phone / ring desktop / ping | implemented-unverified | daemon + APK wiring; no device test |
| Device status + battery over the wire | implemented-unverified | `status.battery` capability |
| Phone camera capture / document scan | **implemented-unverified** (photo; basic one-page scan) | Desktop `camera.request` is exposed through IPC/QML; Android raises a visible consent card and launches the system camera with a FileProvider output. The returned JPEG is re-inspected, sent over the authenticated transfer path (`purpose=camera-photo`, correlated request ID) and the desktop must still accept the file. The scan mode is honestly a one-page camera capture; ML Kit/CameraX multi-page cropping is **not** included. Tests: `test_camera.py` (2) + daemon suite; **live capture, retake, preview/save UX and permission behaviour need the phone.** |
| Recent photos shelf | **implemented-unverified** (system picker only) | The Share tab launches AndroidX `PickVisualMedia` (no broad media permission). Desktop-requested shelf browsing and Android 14 partial-library access are **not implemented**; no gallery cache/thumbnails are kept. The selected URI goes through the existing verified transfer path. Needs a device run. |
| Phone as webcam/mic | **not-implemented** | needs v4l2loopback/PipeWire and root-adjacent setup |
| Hotspot/tethering and network assistant | **implemented-and-tested** (daemon adapter); **implemented-unverified** (live) | Android exposes a user-clicked button that opens the OEM tethering settings, falling back to Wireless settings. It never calls privileged `TetheringManager`/hidden APIs and never claims `startLocalOnlyHotspot()` is internet tethering. Desktop `daemon/continuityd/network.py` lists saved NetworkManager profile names/UUIDs only (never `--show-secrets`), activates a freshly listed saved Wi-Fi UUID through argv `nmcli`, detects USB RNDIS/CDC-ECM/NCM interfaces from sysfs driver metadata without assuming an interface name, and reports default-route presence plus guidance. Tests: `test_network.py` (7, including a real temporary `nmcli` executable). No NetworkManager, USB tether or phone here. |
| Second screen / Sidecar | **not-implemented** | needs Hyprland headless output + wf-recorder + input injection |
| Universal Control (pointer crossing) | **blocked** | `xdg-desktop-portal-hyprland` InputCapture unverified; see `baseline-remote-input.md` |
| Bluetooth output-audio handoff | **implemented-and-tested** (adapter); **implemented-unverified** (live) | `daemon/continuityd/audio.py` reads paired/connected BlueZ devices and PipeWire/PulseAudio sinks, switches only to a freshly listed sink via argv `pactl set-default-sink`, and never pairs, trusts, disconnects or records audio. This is output audio only; it is not phone-as-microphone. Tests: `test_audio.py` (4). No headset/PipeWire here. |
| Wi-Fi Direct transport | **not-implemented** | No Android `WifiP2pManager` or Linux P2P path; LAN and USB tether remain the transports. |
| Quick Share interop (RQuickShare) | **not-implemented** | optional adapter, not integrated |

## DeX Workspace (first-class requirement)

| Capability | Status | Evidence / note |
|---|---|---|
| Device/adb/scrcpy discovery + capability probe | implemented-unverified | `dex.probe`; no adb/scrcpy on this host |
| Session supervision (start/stop/exit, argv allowlist, no shell) | implemented-unverified | `dex.start/stop`; package-name validation |
| Virtual display (`--new-display`) | implemented-unverified | requires scrcpy ≥ 3.0, checked at runtime |
| Independent app windows (`--start-app` + `--flex-display`) | implemented-unverified | only offered when the installed scrcpy reports support |
| Native Android desktop mode (Android 16 QPR3) | **not-implemented** | never assumed on Android 15/HyperOS; reported as unavailable |
| Wireless ADB | implemented-unverified | uses existing adb authorization only; never enables debugging |
| Audio forwarding / per-app audio / recording | **not-implemented** | not exposed without on-device verification |

## Shell and system integration

| Feature | Status | Evidence / note |
|---|---|---|
| Unix-socket IPC + loopback HTTP bridge + schema | implemented-and-tested | `test_ipc.py` (auth, commands, snapshot) |
| Session D-Bus `io.continuity.Daemon` | implemented-unverified | Read-only JSON methods (`Snapshot`, `Devices`, `Transfers`, `Clipboard`, `Dex`, `Privacy`, `Diagnostics`) plus a `Changed` signal; no mutate path. Started only when a session bus exists; otherwise `snapshot.dbus` records the exact reason and startup continues (`test_dbus.py`, 2 cases). No `dbus-daemon`/session bus exists in this VM, so a live bus round-trip is unverified; see `docs/dbus.md`. |
| CLI (`continuityd`, `continuityctl`) | implemented-and-tested (IPC path) | command tests |
| Quickshell panel consuming real backend state | implemented-unverified | `integrations/quickshell/`; no Quickshell here |
| Qt 6/QML desktop UI | implemented-unverified | QML authored; no Qt runtime installed on this host. The file dialog now converts selected URLs with `toLocalFile`-equivalent decoding and sends multiple selections; `file:///…` is never handed to daemon filesystem APIs. |
| Privacy dashboard (both platforms) | implemented-unverified | daemon tested via IPC; UIs need devices |
| Feature pause (`clipboard`, `notifications`, `files`) | implemented-and-tested (daemon) | `paused_features` was stored and shown but never enforced; every gate now consults `feature_allowed`, and unknown names are rejected. Android dismissal events obey the mirroring/privacy gates (device test outstanding) |
| Full diagnostics + JSON/Markdown export + redaction | implemented-and-tested | `test_diagnostics.py` |
| Design tokens → generated QML/Compose + drift check | implemented-and-tested | `scripts/generate-theme.py --check` |
| Shevery/Shizuku modules | **not-implemented** | documented decision: privilege/maintenance cost not justified for core paths |

## Security posture

Tested here: pin mismatch, revoked identity, declined pairing, SAS mismatch, unknown/malformed
frames, oversized frames, truncated frames, unsafe file names, digest mismatch, out-of-order and
oversized chunks, clipboard sensitive-content block and auto-clear, feature pauses, typed settings
rejection (wrong JSON types and out-of-range integers), settings allowlist, IPC peer-UID check, HTTP
bearer requirement.

Not tested here (needs real peers/hardware): hostile-peer fuzzing beyond the frame/name cases,
TLS renegotiation, long-running soak, Android permission bypass attempts, malicious notification
payloads.

**Security-relevant defaults:** no root, no telemetry, no cloud, no arbitrary shell, no automatic
unlock, no silent capture, privacy mode off by default but one click away, ADB integration off by
default, sensitive clipboard and notifications off by default.
