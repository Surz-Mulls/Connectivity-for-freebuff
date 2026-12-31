# Continuity @TAG@ — verified pre-release

Local-first Android ↔ Linux companion. No account, no cloud relay: devices find each other on the
LAN, pair by comparing a 6-digit code and four emoji, and pin each other's certificate fingerprint.
This is a **test pre-release**: the Android APK is **debug-signed**. The Android 15 emulator passes
install/launch, mutual SAS pairing approval, trusted/connected status and an authenticated ping.
A physical phone, HyperOS/MIUI power management and real wireless range/interference are not tested.

Built by GitHub Actions from commit [`@COMMIT_SHORT@`](https://github.com/Surz-Mulls/Connectivity-for-freebuff/commit/@COMMIT@)
on branch `release/@TAG@`.

* Release-candidate run: [`@RUN_ID@`](@RUN_URL@)
* Branch CI on the same commit: @CI_RUN_TEXT@

## Download

| Platform | Asset | Notes |
|---|---|---|
| Android 13+ | `continuity-android-debug.apk` | debug-signed; sideload only |
| Linux x86_64 | `continuity-linux-x86_64.AppImage` | bundles the daemon, CPython 3.12, PySide6/Qt 6, QML, ADB, scrcpy and implemented Linux integration clients; needs **glibc @GLIBC@+** |
| Arch Linux x86_64 | `@ARCH_ASSET@` | genuine `makepkg` package; install with `sudo pacman -U @ARCH_ASSET@` |
| Linux (host Python) | `continuity-linux-x86_64-portable.tar.zst` | needs Python 3.11+, `python-cryptography`, `python-zeroconf`, `python-qrcode` and PySide6 |

Verify every download with `sha256sum -c SHA256SUMS`; provenance is in `BUILD-MANIFEST.json`, which
names the exact tag and commit. The full check record is in `VALIDATION_REPORT_@TAG@.md`.

@ASSET_TABLE@

## Run

Run the AppImage directly. It starts its bundled daemon, opens the Qt/QML client, and shuts down
only the daemon instance it started when the window closes. An already-running Continuity daemon
is reused.

```sh
chmod +x continuity-linux-x86_64.AppImage
./continuity-linux-x86_64.AppImage
```

No separately installed Continuity daemon, CPython, Qt/QML runtime, ADB, scrcpy, clipboard or
notification command-line client is required. The host still supplies the Linux kernel, display
server/compositor, D-Bus, BlueZ, NetworkManager and PipeWire/PulseAudio services; these are OS
services and are not installed or started by the AppImage. USB ADB still requires the host's
normal device permissions; wireless ADB can be used once authorised.`

The release-candidate AppImage is checked by the in-image helper self-test, the isolated daemon
autostart/QML/API round-trip/shutdown test, and the release verifier. The same-source CI AppImage is
also exercised on `ubuntu:22.04` and `archlinux:latest` by the `appimage-images` job;
`appimagetool` is not byte-reproducible, so those are not the same bytes, but they come from the
same source and the same pinned interpreter/tool. The measured whole-image floor is **glibc
@GLIBC@**; older distributions are unsupported.

## Corrections to older releases

The `v0.1.0-test.1` and `v0.1.0-test.2` AppImages are **defective** and must not be used: their
`usr/bin/python3.12` was a wrapper that execs `/opt/freestyle/python/bin/python3` from the build
machine, so they are not self-contained. Their Arch assets are manually assembled layout archives,
not `makepkg` packages. See `docs/RELEASE_CORRECTIONS.md`. Those releases and tags are unchanged.
`v0.1.0-test.3` stays published as-is; this pre-release does not replace or re-upload its assets.

## Changes in this build

- Desktop window: page buttons now reach the daemon, "Stop all" uses the right command, and the controls follow the app theme.
- Packaged installs (Arch and portable) open the window through `qml_launcher.py` and need PySide6.
- This computer no longer appears in its own device discovery.
- Diagnostics reports are written to the state directory, so they work from the AppImage.
- Disconnects, unanswered camera requests and a missing daemon now return clear errors.
- The pairing dialog no longer says the Android app can scan the QR code itself.
- The pairing dialog shows the host and port to type into the phone, and hides the QR when this computer has no address the phone can open.

The module-by-module change record for the exact tagged commit is
[`PROGRESS.md`](https://github.com/Surz-Mulls/Connectivity-for-freebuff/blob/@COMMIT@/PROGRESS.md):
status vocabulary, test evidence and anything deliberately left unimplemented or unverified.

## What is not verified

Android 15 emulator pairing, mutual approval, trusted state and ping are tested. Physical Mi-device
pairing/reconnect, file transfer, clipboard, notification reply, Wi-Fi/sleep-wake recovery, a full
Hyprland desktop session, Quickshell, the Dolphin action and the KDE Connect §0.4 baseline still
need validation on the Mi 12 and the target Linux desktop. The exact steps and what to
send back are in [`docs/USER_VALIDATION.md`](https://github.com/Surz-Mulls/Connectivity-for-freebuff/blob/@COMMIT@/docs/USER_VALIDATION.md).
