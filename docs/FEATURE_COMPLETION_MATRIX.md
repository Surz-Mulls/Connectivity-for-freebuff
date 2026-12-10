# v6 feature completion matrix

Schema: `continuity.completion-matrix/1`. This file is the traceability record for the complete
v6 master prompt. Status meanings are exactly those in the completion prompt:

- `implemented-and-tested` — real implementation exists and its automated tests ran here.
- `implemented-unverified` — implementation and tests exist, but target hardware/session validation
  is still required.
- `partial` — a narrower feature exists and does not fulfil the original requirement.
- `blocked` — a specific external limitation prevents the full feature and a useful fallback exists.
- `not-implemented` — no functioning implementation exists.

A UI control, capability name or protocol constant alone is never treated as completion.

| ID | Spec | Requirement | Android | Daemon / protocol | UI / integration | Permissions / deps | Automated test | Status | Remaining work / hardware step |
|---|---|---|---|---|---|---|---|---|---|
| F-01 | §5.A, §7 | Device identity, TLS 1.3, pinned fingerprint, SAS pairing, revocation, reconnect | `Identity.kt`, `Handshake.kt`, `Session.kt`, `TrustRecords.kt` | `identity.py`, `session.py`, `trust.py`, `sas.py`, `discovery.py` | Qt Devices page, CLI `pair.*` | LAN, mDNS; no cloud | daemon core/session/discovery/reconnect suites; Android protocol/handshake tests | implemented-and-tested | Real Mi 12 pair/reboot/revoke journey in `USER_VALIDATION.md` |
| F-02 | §5.B | Text clipboard both directions, loop suppression, sensitive gate, manual fallback | `ClipboardPolicy.kt`, `ContinuityService.kt` | `clipboard.py`, `core.py` | Qt Privacy page | Android foreground read only | daemon privacy/settings tests; Android ClipboardPolicyTest | implemented-and-tested | Phone foreground read and real Wayland clipboard |
| F-03 | §5.B | Image clipboard PNG/JPEG/WebP, bounds, digest | `ClipboardImagePolicy.kt` | `clipboard.py`, `images.py` | Qt Privacy toggle | Android clipboard foreground | ClipboardImagePolicyTest, image tests | implemented-unverified | Real image copy on HyperOS |
| F-04 | §5.C | File transfer both ways, multi-file, progress, cancel, checksum, duplicate names | share sheet, `ContinuityService.kt` | `transfers.py`, `protocol.py` | Qt Transfers, Dolphin action | local disk | daemon transfer/policy tests; Android TransferPolicyTest | implemented-and-tested | Real 1 GiB/interrupted transfer |
| F-05 | §5.D, prompt §5.A | Two-way folder sync: SAF/local roots, manifests, add/edit/rename/delete, conflicts, tombstones, staging, previewed deletion, offline recovery, traversal defence | SAF root picker + manifest adapter (this pass) | `sync.py` engine this pass; `sync.*` protocol | Qt Sync page | SAF persisted URI, FileObserver/rescan | `test_sync.py` (this pass) | partial | Wire SAF manifest and resumable binary pull/push to the engine; real folder grant and offline test |
| F-06 | §5.E | Notification mirror/update/dismiss/reply, sensitive redaction | `NotificationRelay.kt`, `NotificationPolicy.kt` | `notifications.py` | Qt Activity | notification listener | Android NotificationPolicyTest; daemon notification tests | implemented-unverified | Live notification action/reply on HyperOS |
| F-07 | §5.F | Media metadata/controls, volume, honest absence | `MediaRelay.kt` | `media.py` | Qt Activity | notification listener | test_media.py; MediaBridgeTest | implemented-unverified | Real media session and volume |
| F-08 | §5.G, prompt §5.C | Phone webcam with scrcpy camera, V4L2/PipeWire probe, wizard, visible start/stop | none (desktop-driven ADB) | `peripherals.py` this pass | Qt Peripherals page | scrcpy, ADB authorization, v4l2loopback | `test_peripherals.py` fake scrcpy | implemented-unverified | Install v4l2loopback, authorize ADB, check `/dev/video*` in another app |
| F-09 | §5.G, prompt §5.D | Phone microphone / PipeWire virtual source, capture restrictions, format negotiation, cleanup | `MicCapture.kt` this pass | `peripherals.py`, `mic` protocol | Qt Peripherals page | RECORD_AUDIO, PipeWire | policy tests only | partial | Real PCM transport and virtual source; hardware capture |
| F-10 | §5.K, prompt §5.E | Real extended display: Hyprland headless output, capture, encode, Android render, input, reconnect | decode screen not implemented | `peripherals.py` probe/record only | Qt Peripherals page | Hyprland, wf-recorder, encoder, Android MediaCodec | adapter tests with fake hyprctl | blocked | Exact blocker: no Android video-decode/transport endpoint. Fallback: managed scrcpy virtual-display/mirror session in DeX page |
| F-11 | §5.L, prompt §5.F | Touchpad/keyboard, pointer crossing via InputCapture/EIS or safe uinput | touchpad UI this pass | `input.py`, `input.*` protocol | Qt Input page | ydotool/wtype or uinput group | `test_input.py` gesture translation + fake ydotool | implemented-unverified | Live pointer/keyboard on Hyprland; InputCapture remains unverified |
| F-12 | §4B-8, prompt §5.F | Cross-device pointer crossing | none | capability probe only | Qt Input page shows unavailable | xdg-desktop-portal-hyprland, EIS | probe test | blocked | Portal InputCapture/EIS absent/unverified; touchpad fallback remains usable |
| F-13 | §5.M | Wi-Fi Direct P2P transport with same TLS trust | `WifiDirect.kt` this pass | `peripherals.py` wpa_cli probe | Qt Network page | NEARBY_WIFI_DEVICES, wpa_supplicant P2P | adapter tests | partial | Real group formation/address negotiation; LAN/USB fallback remains |
| F-14 | §4B-5 | Quick Share interop via maintained adapter | none | `peripherals.py` rquickshare detection | Qt Network page | rquickshare package | detection test | partial | No stable CLI contract in detected tool; native share-sheet fallback stays |
| F-15 | §4B-9, prompt §5.I | Stylus pressure/tilt/eraser, calibration, virtual tablet | stylus capture policy this pass | `input.py` uinput tablet path | Qt Input calibration | uinput permission group | policy/geometry tests | partial | Real stylus hardware and permissioned uinput device |
| F-16 | §4B-9, prompt §5.J | Presenter allowlist: next/previous/first/last, blank, pointer | remote UI this pass | `input.py` presenter adapter | Qt Presenter page | playerctl/wtype, explicit opt-in | action allowlist tests | implemented-unverified | Real slideshow focus/action test |
| F-17 | §4B-11, §5.S | BLE proximity/presence, rotating identifiers, connected vs nearby vs last seen, opt-in lock | BLE probe this pass | presence fallback via authenticated session/mDNS | Qt Devices page | BLUETOOTH_SCAN/ADVERTISE | presence state tests | partial | BLE advertising/scanning protocol and hardware; no automatic unlock |
| F-18 | §4B-12, prompt §5.L | Local-first notes/todos, offline edits, versions, conflicts, tombstones, no cloud | notes UI this pass | `notes.py`, `notes.*` protocol | Qt Notes page | local app storage | `test_notes.py`; Android NotePolicyTest | implemented-and-tested | Real two-phone sync journey |
| F-19 | §5.N, prompt §5.M | Document scanner: edge detect, perspective, crop, cleanup, multi-page, PDF, transfer | multi-page scan/PDF this pass | camera/scan handoff | Qt camera request | CameraX/ML Kit optional | Android ScanPolicyTest | partial | Edge detection/perspective and real device capture; one-page camera fallback remains |
| F-20 | §5.O | Recent-photo shelf, scoped MediaStore, partial access, thumbnails, multi-select, privacy | photo shelf UI this pass | `photos.list` metadata only | Qt Photos page | READ_MEDIA_VISUAL_USER_SELECTED | PhotoShelfPolicyTest | implemented-unverified | Real Android 14/15 partial-access grant and multi-select send |
| F-21 | §5.Q, prompt §5.N | Dial, SMS compose, contacts, incoming/ongoing call state, real reply, call audio (separate) | dial/SMS/contacts implemented; call-state listener absent | `comms.py` | Qt Phone page | READ_CONTACTS opt-in; no CALL_PHONE/SEND_SMS | test_comms.py; CommsPolicyTest | partial | Call-state notification and call audio; no role escalation |
| F-22 | §5.R | Hotspot guidance, saved-profile activation, USB-tether detection | OEM settings button | `network.py` | Qt Network page | nmcli, sysfs | test_network.py | implemented-unverified | Real NetworkManager/tether |
| F-23 | §5.S | Ring/ping, last-seen distinction | ring desktop action | `core.py` find messages | Qt Devices page | none | daemon tests | implemented-and-tested | Real ring/ping |
| F-24 | §5.T | Quick Settings tile, safe actions | `ContinuityTile.kt` | n/a | Android tile | TileService | compile/lint only | implemented-unverified | Tile on device |
| F-25 | §5.U | Declarative rules engine, visible/off by default | none | none | none | none | none | not-implemented | No generic rule engine; no arbitrary shell |
| F-26 | §5.V | Privacy dashboard, pause, active camera/mic/control state | Privacy tab | `config.py`, `core.py` | Qt Privacy page | none | privacy tests | implemented-and-tested | Live active-session indicators |
| F-27 | DeX §1–10 | Device manager, capability probe, virtual display, app windows, supervision, fallback, USB/Wi-Fi | Android app only | `dex.py` | Qt DeX page | ADB authorization, scrcpy ≥ 3 | test_dex.py fake ADB/scrcpy | implemented-unverified | Real Mi 12 scrcpy capability/authorization, multi-window check |
| F-28 | §4B-1, §5.M | Android Direct Share target | share-sheet activity | n/a | Android share sheet | none | build/lint | implemented-unverified | Real share-sheet tap |
| F-29 | §4B-2 | Browser extension native handshake, Chromium/Firefox manifests | n/a | native messaging host | `integrations/browser` | browser install | installer tests | implemented-unverified | Real Vivaldi/Firefox session |
| F-30 | §4B-3 | Short-code/emoji SAS confirmation | pairing UI | `sas.py` | Qt/Android pairing | none | daemon/Android SAS tests | implemented-and-tested | Real mismatch/confirm |
| F-31 | §4B-4 | Live-item click-through to scrcpy app window | n/a | `dex.py` package launch | Qt Activity | ADB | test_dex.py | implemented-unverified | Real notification click |
| F-32 | §4B-6 | Verification-code handoff, opt-in, auto-clear | `OtpPolicy.kt` | `clipboard.py` auto-clear | Privacy page | sensitive notification app-op | OtpPolicyTest; clipboard tests | implemented-unverified | Real SMS/OTP notification |
| F-33 | §4B-7 | Phone recents/favourites panel | contacts only | `comms.py` contacts | Qt Phone page | READ_CONTACTS | test_comms.py | partial | Call log requires restricted permission/role; intentionally not requested |
| F-34 | §4B-10 | Bluetooth output audio handoff | n/a | `audio.py` | Qt Peripherals | BlueZ/PipeWire | test_audio.py | implemented-unverified | Real headset route |
| F-35 | §4B-Q | D-Bus + 0600 IPC + CLI single state model | n/a | `dbus_service.py`, `ipc.py`, `cli.py` | Qt/QML, Quickshell | session bus | IPC/dbus tests | implemented-unverified | Live D-Bus and Quickshell |
| F-36 | §5.M | Quickshell widget: state, transfer, clipboard, quick send, errors | n/a | same IPC | `integrations/quickshell` | Quickshell | contract test | implemented-unverified | Installed Quickshell version |
| F-37 | §5.M | Dolphin Send-to-Phone, unicode/spaces/cancel/errors | n/a | CLI | `integrations/dolphin` | Dolphin | installer test | implemented-unverified | Real Dolphin selection |
| F-38 | §9 | Full diagnostics GUI+CLI, sanitized JSON/Markdown, cancellation, capability matrix | Diagnostics tab | `diagnostics.py` | Qt Diagnostics | none | diagnostics tests | implemented-and-tested | Real environment run |
| F-39 | §10 | Five journeys + failure/cancel/permission/denied tests | UI journeys | protocol tests | all UIs | device | partial automation; hardware journeys pending | implemented-unverified | Pair, reconnect, transfer, clipboard, reply on Mi 12 |
| F-40 | §16 | One integrated APK/AppImage/portable/Arch package, hashes, manifest, validation report | build | packaging | release | CI | build + verifier scripts | pending this pass | Final build gate and one push/release |
| F-41 | §18 | Android 15/HyperOS restrictions: clipboard, redaction, FGS, MediaProjection, no silent ADB | documented/implemented | settings | onboarding | none | policy tests | implemented-and-tested | HyperOS autostart/battery live check |
| F-42 | §7 | No remote shell, no silent camera/mic, no auto trust/ADB/root/chmod 666, no cloud | code paths | all handlers | UI warnings | none | security/policy tests | implemented-and-tested | Independent review |

## Update rule

Every module commit updates the affected row(s), `FEATURE_CAMPAIGN.md`, `PROGRESS.md`,
`STATUS.json` and `docs/feature-matrix.md`. A row may move to `implemented-and-tested` only after
the named test runs successfully. Hardware-only steps stay `implemented-unverified`.
