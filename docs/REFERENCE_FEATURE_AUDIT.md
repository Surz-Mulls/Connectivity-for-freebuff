# Reference repository feature audit

Audit date: 2026-12-16  
Target: `Surz-Mulls/Connectivity-for-freebuff`, branch `ChatGPT`  
Baseline: `835f969223cde72f152eea6d7d42ec17edc1612b`

This audit compares current public default-branch tips and their READMEs/source trees against
Continuity's implementation and `docs/FEATURE_COMPLETION_MATRIX.md`. Feature names in a README
are treated as a project claim, not as independent proof that the feature works on our target
Xiaomi/HyperOS + Arch/Hyprland setup. Code is only copied when its licence, provenance and design
fit the project's requirements; this audit does not copy upstream source.

## Repository references and licence boundaries

| Project | Ref checked | Licence | Useful reference areas | Continuity assessment |
|---|---|---|---|---|
| Vortex | `zoir-dev/vortex` `31995f2d5970f6e3fffa13dc48a68a0c088f1dc1` | GPL-3.0 | BLE advertiser/GATT, call controller/events/call log, clipboard history, earbuds/audio switch orchestrator, notes/reminders, LAN + Wi-Fi Direct, screen mirror | Source/design reference. Its README reports the five extras below; our completion matrix shows they are absent or partial. |
| Linux Link | `ArvinKavaskov/linux-link` `229725221ee7224acc4759b433cbd0617bb68e3f` | GPL-3.0 | Shizuku clipboard, folder watcher/sync, webcam/mic, second-screen activity, BLE, media/volume | Useful continuity design reference. Our SAF sync lacks a watcher; webcam exists via scrcpy; mic and true second display remain blocked. |
| LinLink | `THARUN-BART/linlink` `e53fe15e57eed63a6f140b6e179ce39efd3810da` | MIT | QR P2P file transfer and incoming cellular call event handling | Call-event ideas are relevant. Remote terminal/shell functionality is explicitly excluded from Continuity's security model. |
| Sefirah Android | `shrimqy/Sefirah-Android` `6596ffc4df97305282f4b55a5c5517382430b2e5` | GPL-3.0 | Android phone-link workflows and notification integration | Behavioural reference; no claim of full parity. |
| Android-Dex | `Shrey113/Android-Dex` `ef55167816898142183cb3a4c52112c49c7b82a4` | No clear licence (`NOASSERTION`) | Universal DeX alternative, per-app/resizable window concepts, wireless ADB mirroring | Reference only. Do not copy code/assets while the repository has no clear reusable licence. |
| Android DeX toolkit | `Misael-art/android-dex` `8c9501042e4ba69a0a4b7d846928d23008367578` | MIT | scrcpy/ADB desktop launch and maintenance tooling | Reference for capability detection and safe dry-run workflows. |
| KDE Connect Android | `KDE/kdeconnect-android` `46dcdb12b122b3a57d91432c25213378f35d15ce` | GPL-2.0 | Clipboard, notifications/replies, share, virtual touchpad, presenter, digitizer | Plugin architecture and UX reference; no direct code import. |
| KDE Connect desktop | `KDE/kdeconnect-kde` `master` (checked 2026-12-16) | GPL family | D-Bus/core separation, plugins, portal input capture, file share and SMS | Architecture/integration reference; no direct code import. |
| RQuickShare | `Martichou/rquickshare` `378d8ae969941bee4bf60ad34ac9cf8bb7005eb7` | GPL-3.0 | Quick Share discovery and receive/send workflow | Our probe finds no stable non-interactive send contract. Keep native Android share-sheet fallback; do not wrap the GUI blindly or redistribute it. |
| scrcpy | `Genymobile/scrcpy` (master checked 2026-12-16) | Apache-2.0 | DeX/virtual display, camera forwarding, input and ADB sessions | Already used by desktop DeX and webcam adapters; true second-screen streaming still needs a separate authenticated Android decoder/transport. |
| LocalSend | `LocalSend/LocalSend` (main checked 2026-12-16) | Apache-2.0 | Local network discovery and user-facing transfer flow | UX/protocol comparison only; Continuity keeps its own paired TLS identities and approval policy. |

## Existing Continuity coverage against the references

- Pairing, pinned identities, encrypted LAN sessions, auto-reconnect, notifications, text/image
  clipboard, files, handoff, media metadata/control, DND, notes, presenter, photo shelf, webcam
  forwarding, DeX/scrcpy sessions, folder-sync engine, Dolphin and Quickshell integrations have
  implementation paths in the current tree. Their exact evidence and verification levels are in
  `docs/FEATURE_COMPLETION_MATRIX.md`; target-device paths remain unverified where stated.
- Folder sync has a tested manifest/plan/chunk transport and Android SAF store, but currently
  requires an explicit sync run; it does not have Linux Link's continuous watcher loop. Deletion
  and conflict policy must remain previewed and fail-safe.
- Phone microphone and real extended display are not implemented end-to-end. A probe or UI page
  is not a microphone stream or a second monitor. The current blockers are recorded in F-09/F-10.
- Wi-Fi Direct is a desktop discovery probe only; it does not form an authenticated P2P group.
  Quick Share is detection-only until a stable CLI/API can be used.
- BLE proximity is not implemented. mDNS and an authenticated active session provide last-seen
  and connected state, not proximity detection.
- Android-Dex concepts from the no-licence repository are not copied. Remote shell from LinLink
  and KDE Connect's Run Commands is excluded because this app forbids arbitrary remote shell
  execution.

## Five additional reference-inspired features required

These are additive goals beyond the baseline v6 feature list. They are tracked as F-43–F-47 and
are **not yet implemented**; they must not be treated as complete in the current release.

1. **BLE low-power presence** — privacy-preserving rotating identifiers, nearby/connected/last-seen
   distinction, visible opt-in. BLE is a signalling/presence path; TLS over LAN/USB remains the
   authenticated bulk-data path. No automatic unlock by default.
2. **Local clipboard history** — user opt-in, bounded encrypted local storage, sensitive/OTP
   exclusion, retention expiry and one-tap clear. Current ActivityStore records metadata only.
3. **Notes/to-do reminders** — backwards-compatible due timestamps, timezone-safe merge and
   restart-safe local notifications. Existing notes support CRUD, revisions, tombstones and
   conflict copies, but no due-date scheduler.
4. **Smart audio handoff** — opt-in call/media transition state machine and return-to-prior-route
   with failure rollback. Current Linux code manually selects an existing Bluetooth sink only.
5. **Incoming/ongoing call events + recent calls** — permission/role-aware event surface and
   call-history panel. Existing dial/SMS/contact actions are not call-state monitoring; answer or
   reject is available only when Android explicitly grants the necessary role/API.

## Security and compatibility rules

No cloud relay, telemetry, arbitrary remote shell, silent camera/microphone capture, automatic trust,
silent Bluetooth pairing, automatic unlock, or broad storage permission is introduced to achieve
feature parity. Upstream feature concepts must be adapted to the existing capability negotiation,
pinned TLS identity, privacy pause controls and explicit consent model. Preserve attribution and
license notices for any future code reuse; prefer an independent implementation when licence
compatibility is unclear.

## Build and verification limitation

The connected GitHub API and Actions runners are available in this task. A direct clone attempt
failed because this runtime could not resolve GitHub's host, and no Codespaces terminal/control
action is exposed in the connected tool set. Therefore this report uses GitHub REST tree/file
reads for inspection and Actions for build/test execution; it does not claim a local git checkout
or interactive Codespaces session.
