# Continuity — Complete Feature Scope

**Document type:** Product requirements and feature checklist  
**Project:** Connectivity for FreeBuff  
**Specification source:** v6 implementation handoff, feature-gap research, and the later Vortex/Linux Link/KDE Connect parity additions  
**Purpose:** Define the complete feature set the product is expected to provide. This is a requirements document, **not a statement that every feature is already implemented or verified**.

## 1. Product goals

Continuity is a local-first bridge between an Android phone and a Linux desktop, with two equally important experiences:

1. **Phone/PC Continuity:** devices discover each other, pair securely, and share useful state and actions.
2. **Android DeX Workspace:** the phone can be operated from the desktop through the best real desktop, virtual-display, or mirroring mode supported by the connected device.

The target desktop environment is **Arch Linux with Hyprland and Quickshell**. The Android target is Android 15 / Xiaomi HyperOS, while device-specific capabilities must be detected rather than assumed.

Core operation must work on a local network without an internet connection, cloud account, remote relay, or telemetry. Wi-Fi/LAN and explicitly authorised USB tethering should be usable as local transports. BLE may be used for low-power discovery or presence; it must not be treated as a bulk-data transport unless a tested implementation proves that suitable.

## 2. Secure connection foundation

- Discover compatible devices on the local network and show accurate discovery/connection states.
- Support QR pairing and a short authentication string (digits and/or symbols) derived from the two device identities.
- Require both devices' users to confirm the same pairing code before establishing trust.
- Use authenticated, encrypted transport (TLS 1.3 with pinned peer identity); do not trust devices merely because they share a LAN.
- Persist trust securely; allow explicit device revocation and re-pairing.
- Support multiple paired devices and identify each device's capabilities and permissions separately.
- Reconnect safely after sleep/wake, reboot, Wi-Fi/address changes, temporary network loss, and daemon restarts where the OS permits.
- Show real states such as discovering, pairing, connected, reconnecting, offline, permission required, unavailable, and error.
- Use bounded retries/backoff and avoid wasteful polling or battery-draining background loops.
- Preserve the same identity and trust model across LAN and explicitly enabled USB-tether routes. No internet access should be needed for local operation.

## 3. Clipboard continuity

- Synchronise text in both directions when Android's foreground/background rules permit it.
- Provide clear direction, last-sync result, pause/resume, and manual push/pull actions.
- Prevent feedback loops and duplicate events; handle Unicode, large values, reconnects, and stale clipboard state.
- Support image clipboard transfer (PNG/JPEG/WebP) only with real bounds checking, integrity verification, and end-to-end tests.
- Keep sensitive clipboard forwarding opt-in and visibly configurable.
- Do not retain clipboard content by default.
- Provide an optional, narrowly scoped Shizuku-assisted one-shot text read where needed. Shizuku must be opt-in, permission-gated, revocable, and documented; it must not silently become a polling clipboard monitor.
- Support optional verification-code/OTP handoff from an eligible SMS or notification source to the desktop clipboard, with explicit permission disclosure and automatic clearing after a short configured timeout.

## 4. File sharing, folder sync, and content shelf

### File transfer

- Transfer one or multiple files in both directions.
- Accept Android share intents and provide a native-feeling desktop **Send to phone** action.
- Integrate with Dolphin through a service menu where practical.
- Show transfer progress, destination, completion, errors, cancellation, and retry state.
- Handle interrupted connections, timeouts, duplicate names, and explicit overwrite/destination decisions.
- Verify transfer size and cryptographic digest; encrypt transfers and keep them local.
- Prevent path traversal, unsafe filenames, symlink escapes, and silent overwrites.
- Make transfer history optional, transparent, and clearable.

### Two-way folder synchronization

- Let the user explicitly select a sync folder and any additional roots.
- Support additions, edits, renames, and deletions in both directions where safe.
- Handle offline edits, reconnects, manifests, chunking, resume, and integrity checks.
- Detect conflicts and provide deterministic, understandable resolution. Never silently overwrite a different or newer file.
- Require an understandable preview/approval for destructive deletion operations.
- Enforce scoped roots, persisted Android SAF grants, path validation, symlink protection, and clear per-folder sync status.
- Use efficient watching where available; otherwise clearly label manual/periodic sync behavior. Test deletion, conflict, cancellation, and offline recovery before calling folder sync complete.

### Photos and activity shelf

- Offer an optional recent-photo shelf using scoped MediaStore/URI access and Android's partial media permission model.
- Support bounded thumbnails, multi-select, preview, and sending selected photos to either device.
- Provide a local-only shelf for recent transfers, URLs, handoff actions, and selected activity metadata.
- Show timestamps and outcomes; allow configurable retention and clear-history controls.
- Do not store full clipboard text or notification bodies by default.

## 5. Notifications, calls, messages, and contacts

- Mirror Android notifications only after the user grants notification access.
- Preserve notification identity and handle updates and dismissals without duplicate storms.
- Offer replies only when the actual notification exposes a supported reply action; report unsupported actions honestly.
- Make sensitive notification content configurable and respect Android 15 notification redaction.
- Provide an optional phone panel for supported contact lookup, dial actions, SMS-compose actions, and incoming/ongoing call awareness.
- Keep contact and call-related permissions opt-in, minimal, and clearly explained. Do not silently request default dialer/SMS roles or restricted permissions.
- Treat call state, caller identity, call log/history, answer/reject controls, and call-audio routing as separate capabilities. Never claim one implies another.
- Provide recent-call history only through a supported, explicitly authorised Android API/role.
- Do not scrape private messaging databases or claim access to RCS/private third-party message content without a supported API or visible notification action.
- Call Screening, Hold Assist, and visual voicemail are out of scope unless official system/carrier APIs make them genuinely available.

## 6. Media, volume, audio, and Do Not Disturb

- Show real media metadata and playback state from supported Android/Linux APIs.
- Provide supported play/pause/next/previous controls and synchronise volume only where valid APIs exist.
- Integrate with Linux audio services such as PipeWire and BlueZ where available.
- Provide an optional Bluetooth audio route switch and investigate smart handoff between phone and desktop.
- Smart handoff should preserve/restore the previous route safely, require explicit device selection/opt-in, and handle disconnect or failure rollback.
- Distinguish manual output-route selection from genuine cross-device handoff.
- Investigate DND coordination where permitted and show the real state on each device.
- Respect Android playback-capture restrictions and applications that prohibit capture. Do not report audio streaming or call-audio relay as working until end-to-end tested.

## 7. Handoff and browser integration

- Send URLs and supported text between phone and desktop in either direction.
- Provide a Chromium/Vivaldi WebExtension with native messaging for **Send this tab to phone**.
- Let the Android share sheet send a URL to the desktop/browser.
- Show the receiving user exactly what will open and require confirmation where appropriate.
- Validate URLs and schemes; reject unsafe or unsupported destinations.
- Never execute arbitrary commands or scripts received through handoff.
- Add click-through from a Quickshell ongoing item (for example, media, timer, call, or delivery notification) to its corresponding app in a managed DeX/mirrored window when authorised. Otherwise provide a clear phone-side “open this” fallback.
- Include an Android Direct Share target so the desktop appears by name in the native Android share sheet where the platform supports it.

## 8. Camera, microphone, scanning, and photos

- Support a desktop-triggered **Take photo / scan document with phone** action.
- The phone must show a foreground consent UI before camera activation; support capture, preview, retake, cancel, and secure return to a chosen desktop destination.
- Provide multi-page document capture and PDF export. Investigate edge detection, crop, perspective correction, rotation handling, and contrast cleanup; do not claim scanner-quality processing unless implemented and tested.
- Keep one-shot photo/document capture distinct from continuous webcam streaming.
- Support phone-as-webcam through a real, supervised camera path and the appropriate Linux virtual video device integration.
- Support phone-as-microphone only with a real authenticated audio-capture transport, explicit Android microphone consent, Linux virtual-source setup, visible activity state, and reliable teardown. Bluetooth output routing is not a microphone implementation.
- Never activate the camera or microphone silently. Show an obvious active indicator and a stop action.
- Keep large-file, disconnect, cancellation, and cleanup paths tested.

## 9. Screen mirroring, DeX Workspace, and extended display

### DeX Workspace — first-class product mode

- Provide a clearly visible **DeX Workspace / Android Desktop** entry, separate from ordinary Continuity features.
- Detect USB-connected and authorised wireless-ADB devices; show device identity, transport, permissions, and connection state.
- Guide the user through Android debugging authorisation without bypassing confirmation or silently enabling debugging.
- Probe the phone's actual native desktop-mode and virtual-display capabilities.
- Use a real virtual-display/app-window path where supported. Independent app windows are not equivalent to one full-screen mirrored display.
- Where possible, support launching selected Android apps in resizable windows, focus/switching, keyboard/mouse input, display sizing, orientation, and DPI.
- Supervise scrcpy/ADB (or a validated equivalent) as child processes through a narrow allowlisted backend API. Handle startup readiness, retries, disconnects, reconnects, stop, cleanup, and session restoration.
- Support USB and explicitly authorised wireless debugging. Keep ADB/DeX permissions separate from ordinary Continuity pairing.
- Provide honest fallback to managed screen mirroring/control when independent windows or native desktop mode are unsupported.
- Expose a capability matrix for native desktop mode, virtual display, independent app windows, mirroring, keyboard/mouse, audio, clipboard, screenshots, recording, screen-off, and wireless reconnection.
- Never label ordinary mirroring as native DeX.

### Extended monitor and screen controls

- Investigate a real extended display, not just mirroring: virtual monitor creation/teardown, video transport/decoding, resolution/orientation, touch, pointer, keyboard, stylus, and reconnects.
- Use compositor-specific capability detection for Hyprland/Wayland and test the actual input/video path.
- If an authenticated Android video decode/transport endpoint or required hardware support is absent, report the exact blocker and provide the best working DeX/mirroring fallback instead of a fake control.
- Keep screenshots and screen recording user-triggered and visibly active.

## 10. Remote input, Universal Control, stylus, and presenter

- Provide supported touchpad and keyboard control with explicit authorisation and visible active state.
- Investigate pointer/keyboard crossing between desktop and phone using supported Wayland InputCapture/EIS or another tested method; do not assume Hyprland supports an unverified portal feature.
- Keep a touchpad fallback where full pointer crossing is unavailable.
- Investigate phone/tablet-as-drawing-tablet support, including calibrated coordinates, pressure, tilt, and eraser data, through a permissioned input path.
- Provide a presenter/media remote with a small allowlist of real actions (for example next/previous slide and supported playback controls).
- Never offer controls that have no functioning backend implementation.
- Do not require root for routine use; privileged input setup must be explicit, documented, and revocable.

## 11. Network and presence assistance

- Provide guided hotspot assistance and open the appropriate phone settings where needed.
- Detect relevant NetworkManager and USB-tether interfaces. Connect to a previously configured hotspot only after the user explicitly requests it.
- Investigate Wi-Fi Direct/P2P as an optional local fast path. Only call it supported after group formation, address negotiation, authenticated transport reuse, and Android pairing are tested.
- Keep LAN and authorised USB tethering as practical fallbacks. Never scrape hotspot passwords or silently enable tethering.
- Provide **Ring phone / Find phone** from desktop and **Ping desktop / Find computer** from Android using user-visible sound, vibration, or notification where allowed.
- Distinguish authenticated connected, BLE-nearby, and last-seen/stale states.
- Add low-power BLE presence/discovery with rotating privacy-preserving identifiers as an optional enhancement, not a replacement for authenticated data transport.
- Proximity-based screen locking may be opt-in after reliability and threat testing. Automatic unlocking must remain off by default and must never weaken device authentication.

## 12. Android quick controls and safe automation

- Provide an Android Quick Settings tile for connection state and safe actions such as opening the app, pausing/resuming clipboard sync, or starting a user-approved share.
- Use a foreground service/ongoing notification only when Android requires it; keep it low-noise and accurate rather than faking a persistent connection.
- Provide desktop shortcuts and Quickshell quick actions, with conflict-safe installation and removal.
- Consider a small declarative, local rules engine for visible, explainable, user-enabled rules (for example pause sync in privacy mode or ask before accepting files).
- Rules must be off until enabled and must not perform destructive/system-changing operations from untrusted network events.
- Any optional Shevery/Shizuku-style module integration must be manually invoked or tightly policy-gated, audited, least-privilege, and independently revocable. It must not become unrestricted remote shell execution.

## 13. Desktop, Android, and Quickshell interfaces

- Provide a cohesive Qt 6/QML desktop application and a Kotlin/Jetpack Compose Android application.
- Keep one authoritative backend state model; UI controls must reflect real daemon/device state.
- Expose a documented session D-Bus API (io.continuity.Daemon) and a same-user JSON-lines Unix socket under the runtime directory with restrictive permissions (mode 0600).
- Provide a CLI (continuityd / continuityctl) over the same API for status, pairing, diagnostics, and supported actions.
- Provide a real Quickshell integration (not a Waybar-specific design) showing device state, battery when available, pairing/service state, transfer progress, clipboard/quick-send actions, privacy controls, and actionable errors.
- Keep the Quickshell module installable/removable without overwriting the user's existing Quickshell configuration.
- Integrate Dolphin Send-to-Phone where practical.
- Provide clear permission onboarding, privacy settings, device management, transfer views, DeX controls, diagnostics, and capability explanations.
- Include dark/light themes from the canonical design tokens, with consistent layouts and no clipped, overlapping, misleading, or inert controls.

## 14. Privacy and security requirements

- Local-first by default: no cloud account, remote relay, telemetry, or routine internet dependency.
- Use authenticated encrypted transport, pinned identities, least privilege, scoped file/media permissions, and explicit user consent.
- Ordinary Continuity must not require ADB, Shizuku, root, or developer options. Sensitive DeX/automation capabilities may use separately authorised ADB.
- No arbitrary remote shell, arbitrary network-triggered scripts, silent trust, silent camera/microphone activation, silent screen capture, automatic permission escalation, or world-writable device nodes.
- Never silently change firewall, udev, polkit, system services, Android app-ops, debugging settings, or system configuration.
- Make privacy mode, pause, per-feature permissions, paired-device revocation, notification categories, folder grants, content retention, and active camera/mic/control sessions visible and controllable.
- Show a fast stop action for active sensitive sessions.
- Keep sensitive notification bodies and clipboard contents out of logs and history by default.

## 15. Additional parity features to preserve in the roadmap

The following additions come from the Vortex, Linux Link, KDE Connect, and related-project review. They are part of the full target scope, but remain subject to platform feasibility and the evidence rules in this document:

1. **Direct Share and browser tab handoff** with the receiving-side confirmation flow.
2. **Verification-code handoff** with permission disclosure and clipboard auto-clear.
3. **Shared local notes and to-dos**, including offline edits, conflict handling, due dates, and local reminders that survive restart/reboot where the OS permits.
4. **Smart Bluetooth audio handoff**, including return-to-previous-route behavior rather than only a manual sink selector.
5. **Incoming/ongoing call events and recent-call information**, separately permissioned and clearly distinguished from call controls or call-audio relay.
6. **Privacy-preserving BLE presence**, using low-duty scanning/advertising and rotating identifiers.
7. **Optional encrypted clipboard history**, strictly local, disabled by default, bounded by item/byte count and retention time, excluding sensitive/OTP entries, and clearable by the user.
8. **Presenter remote, drawing-tablet input, Universal Control, Quick Share interop, and Wi-Fi Direct** as capability-detected optional integrations.

## 16. Packaging, installation, and delivery

- Publish an Android APK and Linux AppImage. Also provide a portable archive and a genuine Arch package where the build pipeline supports them.
- The AppImage must be a usable standalone application: bundle the Continuity daemon, its user-space runtime/dependencies, Qt/QML, Python components, ADB/scrcpy and other redistributable helper binaries required by the advertised features. The user must not need to separately install another Continuity component or helper application to make the AppImage work.
- Do not claim that an AppImage can supply kernel drivers, a Wayland compositor, or system services that only the host OS can provide. Detect host services such as the display session, D-Bus, BlueZ, NetworkManager, and PipeWire; explain unavailable integrations clearly and keep unrelated core features working.
- The AppImage must start the bundled application/daemon together, connect its UI, clean up only the process it started, and reuse an already-running Continuity daemon safely.
- Build artifacts reproducibly in CI. Publish source, release notes, build manifest, validation report, and SHA-256 checksums with each release.
- State whether an APK is debug- or production-signed. Never present a debug APK as a production-signed release.
- Preserve all third-party licences and notices. Do not reuse proprietary or unlicensed code; record upstream provenance and the exact reused components.

## 17. Quality gates and definition of complete

- Every feature must have a real backend path, UI state, permission model, error handling, teardown behavior, and relevant automated tests.
- No fake buttons, placeholder success states, hard-coded connection indicators, or capability claims based only on a UI element or protocol constant.
- Run daemon/unit tests, Android unit tests and lint, theme drift checks, Linux packaging/AppImage smoke tests, and integration tests in CI.
- Use an Android 15 emulator for supported software journeys and an Arch/Distrobox environment for the Arch package path when available.
- Validate real-device-only behavior on the target Xiaomi/HyperOS phone and real-session behavior on Hyprland/Quickshell. If those environments are unavailable, mark the result **implemented-unverified**, not passed.
- Test pairing/mismatch/revocation, reconnect, bidirectional file transfer, clipboard permission/fallbacks, notification actions, privacy pause, DeX session lifecycle, and failure/cancellation paths.
- Run full diagnostics from both GUI and CLI; export sanitised JSON and readable Markdown reports.
- Check visual quality: layout, scaling, theme consistency, accessibility, empty/error/loading states, and every visible control.
- Track status per feature using these meanings:
  - **implemented-and-tested:** implementation exists and named automated/integration tests passed.
  - **implemented-unverified:** implementation exists, but required target-device/session validation is pending.
  - **partial:** a narrower implementation exists but does not satisfy the complete requirement.
  - **blocked:** a specific external/platform/hardware limitation prevents completion; document the reason and best fallback.
  - **not-implemented:** no functioning implementation exists.
- P1/P2/P3 priorities may guide sequencing, but must not silently remove lower-priority requirements from the final scope. Every item must be implemented, or have a specific evidence-based blocker and honest fallback.

## 18. Explicit exclusions and boundaries

- Do not attempt to reproduce proprietary Apple services such as iMessage, FaceTime, Apple Pay, iCloud Keychain, or Apple-only internals.
- Do not promise RCS/private third-party messaging access, carrier-only call features, or phone call audio without a supported API and verified end-to-end path.
- Do not include proprietary Android-Dex code or unlicensed reference code.
- Do not bundle firmware-flashing, bootloader-unlock, rooting, or device-bricking maintenance workflows into normal Continuity/DeX operation.
- Do not silently enable debugging, grant permissions, change system settings, or install system-level dependencies.

---

**Implementation/status source of truth:** The branch-specific completion matrix, campaign ledger, progress log, and CI/test artifacts. Update those records as work proceeds. This file defines the complete intended product scope and must remain useful across agents and branches.
