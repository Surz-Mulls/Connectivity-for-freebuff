# Continuity

A local-first, privacy-first bridge between an **Android phone (Android 15 / HyperOS)** and a
**Linux desktop (Hyprland + Quickshell)**: trusted pairing, clipboard, files, notifications,
handoff, find/ring, a live status API for Quickshell — plus a first-class **DeX Workspace** mode.

There is **no cloud account, no relay, no telemetry**. Everything runs on the LAN with pinned
device identities, and every UI is a client of one daemon API.

This repository is the implementation of `MASTER_AGENT_PROMPT_v6.md` (the handoff prompt is kept at
the repository root). The research pack that the prompt references is preserved unmodified in
[`docs/research/`](docs/research/README.md), with upstream commit SHAs in `docs/research/REPO_SHAS.tsv`.

---

## What is here

| Component | Path | Status |
|---|---|---|
| Daemon (protocol, pairing, text/image clipboard, files, notifications, media, OTP handoff, activity shelf, diagnostics, DeX supervision, session D-Bus) | `daemon/` | implemented; test results are reported by CI for each branch (protocol v2) |
| Wire protocol specification v2 | `protocol/PROTOCOL.md` | normative |
| Local IPC: Unix socket + loopback HTTP bridge, schema | `daemon/continuityd/ipc.py`, `docs/ipc-schema.md` | implemented + tested |
| Session D-Bus (`io.continuity.Daemon`) | `daemon/continuityd/dbus_service.py`, `docs/dbus.md` | read-only JSON snapshot; started only with a session bus |
| CLI (`continuityd`, `continuityctl`) | `daemon/continuityd/cli.py` | implemented |
| Desktop UI (Qt 6 / QML) | `desktop/qml/` | Packaged QML launch smoke-tested; live Hyprland/Quickshell appearance and interaction remain target-session checks |
| Quickshell status panel | `integrations/quickshell/` | sample module, unverified on a live shell |
| Android app (Kotlin + Compose) | `android/` | built to a debug APK (see `artifacts/`) |
| Browser tab handoff (Chromium/Vivaldi MV3 + native host) | `integrations/browser-extension/` | implemented |
| Dolphin "Send to phone" service menu | `integrations/dolphin/` | implemented |
| Design tokens + generators (QML + Compose) | `design/tokens.json`, `scripts/generate-theme.py` | implemented, drift-checked |

Full per-feature status, including what is blocked and why: **[`docs/FEATURE_COMPLETION_MATRIX.md`](docs/FEATURE_COMPLETION_MATRIX.md)**.
Test matrix: **[`docs/batch-test-matrix.md`](docs/batch-test-matrix.md)**.

## Quick start (desktop)

```bash
python3 -m venv .venv
.venv/bin/pip install -e daemon[dev]        # cryptography, zeroconf, qrcode, dbus-fast
.venv/bin/continuityd run                   # foreground daemon; writes IPC socket + state
```

In another terminal:

```bash
.venv/bin/continuityctl status              # full state snapshot
.venv/bin/continuityctl pair begin          # pairing URI + QR SVG path
.venv/bin/continuityctl devices
.venv/bin/continuityctl diagnostics         # sanitized JSON + Markdown report
.venv/bin/continuityctl dex probe           # scrcpy/adb capability report
```

Launch the Qt UI (needs a Qt 6 QML runtime — see `docs/install.md`):

```bash
desktop/run-continuity.sh
```

For Linux users, the release **AppImage** bundles the Continuity daemon, CPython, its Python
dependencies, PySide6/Qt, QML, Google's Android platform tools, scrcpy, and the command-line clients
used by the implemented clipboard, notification, Bluetooth, audio, Wi-Fi and NetworkManager
integrations. Run the AppImage directly; it starts the bundled daemon automatically, connects the UI,
and stops only the daemon instance it started when the window closes. An already-running Continuity
daemon is reused. No separate Continuity daemon, Python, Qt/QML, ADB, scrcpy, clipboard or notification
client installation is required. The host still supplies its normal Linux kernel, graphics/display
session, D-Bus, Wayland/X11 compositor, BlueZ, NetworkManager and PipeWire/PulseAudio services, plus
USB permissions if you use USB ADB; the image does not install or start system services.

## Quick start (Android)

```bash
cd android && ./gradlew :app:assembleDebug     # or use the toolchain script below
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Then: open the app → **Connection** → enter the host/port shown by `continuityctl pair begin`
(the QR payload contains the desktop fingerprint) → both devices must show the same **6 digits and
4 symbols** → approve on both sides. Pairing is refused unless both confirmations match.

Android permissions the app asks for, and what each is for, are listed in
[`docs/install.md`](docs/install.md). Notification access and "Allow restricted settings" are
user-initiated; the app never toggles developer settings or app-ops through ADB.

Optional Shizuku clipboard reads are disabled by default and documented in
[`docs/shizuku.md`](docs/shizuku.md). They use a narrowly scoped ADB-shell Binder call for
one-shot text reads only; Continuity never watches or polls the clipboard. The Android Privacy tab
also reports the platform battery-optimization exemption and links to HyperOS autostart guidance.

## Security model (short version)

* Each device generates a **self-signed ECDSA P-256 certificate** on first run; its SHA-256
  fingerprint *is* the identity.
* TCP + **TLS 1.3** gives confidentiality. Peer authentication is a **pinned fingerprint** plus an
  ECDSA signature over both nonces — the SSH host-key model. A self-signed certificate cannot be
  chain-verified, so TLS alone could never establish trust.
* First pairing additionally derives a **SAS** (6 digits + 4 emoji) from both fingerprints and both
  fresh nonces. Both humans must confirm the same code.
* Unpaired peers may only exchange `pair.*` and are disconnected after 60 s. Capabilities are a
  ceiling, privacy settings are the grant. A peer can never change this device's privacy policy.
* No arbitrary shell execution, no unauthenticated ADB, no world-writable device nodes, no silent
  camera/mic/screen activation. DeX is opt-in and drives allowlisted `scrcpy`/`adb` argv only.
* mDNS discovery is unauthenticated and therefore advisory. The TXT record omits the certificate
  fingerprint by default (`discovery_broadcast_fingerprint`); enabling it only changes what is
  advertised, never what is trusted. With it enabled, a paired peer that changes address can be
  rediscovered: its advertised address/port is only a candidate for that exact trusted fingerprint,
  and is used only after the pinned TLS handshake authenticates the peer. Broadcasting a stable
  fingerprint is a privacy trade-off (it is a trackable identifier on every network you join), which
  is why it stays off by default.

Details: `protocol/PROTOCOL.md` §1, §6, §9 and `docs/FEATURE_COMPLETION_MATRIX.md` (security section).

## Repository layout

```
daemon/       Python 3.11+ backend (asyncio, TLS, mDNS, IPC, diagnostics, DeX supervision)
protocol/     normative wire protocol
desktop/      Qt 6 / QML client (+ generated Theme.qml)
android/      Kotlin + Jetpack Compose client (+ generated Theme.kt)
design/       canonical tokens (Catppuccin Mocha/Latte) + concept reference
integrations/ Quickshell module, browser extension, Dolphin service menu
scripts/      theme generation, environment/build helpers
docs/         research provenance, feature matrix, test matrix, CLI/IPC schema, install guide
artifacts/    built APK, checksums, diagnostics reports, build logs
```

## Building

```bash
# daemon tests
cd daemon && ../.venv/bin/python -m pytest -q

# theme drift check
.venv/bin/python scripts/generate-theme.py --check

# Android APK (unprivileged toolchain, no root needed)
./scripts/build-android.sh
```

`scripts/build-android.sh` downloads a pinned JDK 21 and the pinned Android command-line tools into
`.toolchain/` (gitignored) if they are missing, verifies their SHA-256, then runs the Gradle build
and copies the APK plus a SHA-256 checksum into `artifacts/android/`. It never touches system
directories and never writes a signing key.

The AppImage requires **glibc 2.35 or newer** (Ubuntu 22.04+, Debian 12+, current Arch). That is the
whole-image floor measured across every bundled ELF, not just the interpreter; the builder fails if
a rebuild needs more. The bundled Qt libraries also require **GLIBCXX 3.4.30** and **CXXABI
1.3.13** and **OPENSSL 3.0.3** (from the bundled `libcrypto.so.3`). It bundles CPython 3.12,
PySide6/Qt 6, the daemon, QML client, ADB, scrcpy and common helper clients used by implemented
Linux integrations.

## Known limitations (honest)

* Everything phone-side and compositor-side is **unverified on the target hardware**: the cloud
  build host has no Mi 12, no Hyprland session and no Quickshell. Those rows are marked
  `not_verified` / `blocked` in `docs/FEATURE_COMPLETION_MATRIX.md`, never "passing".
* The desktop QML UI was authored here but **not executed** in this environment (no Qt 6 package
  installable without root). The daemon, CLI, IPC and Android build were executed.
* Media metadata/control and the local activity shelf are **implemented but unverified on a
  device**: the daemon validates/routes them and the Android app reads the real active
  `MediaSession`, but no phone was available here.
* Camera photo/scan handoff, OTP code handoff, the system photo picker, an image clipboard, the
  phone dialer/SMS-composer handoff with bounded contact lookup, and remote phone DND are
  implemented and compile-tested; they still need the Mi 12 for live acceptance. The desktop
  NetworkManager/USB-tether assistant and the Bluetooth output-route adapter are tested against
  fake CLIs here; live NetworkManager, USB tether and PipeWire/BlueZ remain unverified.
* Folder sync, the recent-photo shelf, second-screen output, webcam/mic, Universal Control,
  Wi-Fi Direct, Quick Share, drawing-tablet input, presenter mode, proximity and local notes
  remain **not implemented or blocked** with explicit reasons in `docs/FEATURE_COMPLETION_MATRIX.md` and
  `FEATURE_CAMPAIGN.md`; none is a fake control.
* KDE Connect's remote-input failure (`§0.4` of the prompt) could not be reproduced here; the
  evidence-collection procedure is in `docs/baseline-remote-input.md` and is marked blocked.

## Licence

GPL-3.0-only for this repository. Third-party components, their licences and the upstream projects
that informed the design are listed in [`NOTICE.md`](NOTICE.md). No code was copied from
proprietary or unlicensed projects.
