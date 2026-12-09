# Continuity v0.1.0-test.8 — test pre-release

This is a **test pre-release**, not a production build. It is debug-signed and has not been run on
the target Xiaomi Mi 12 / HyperOS or on a live Hyprland/Quickshell session.

## What changed

- **CI reliability:** both workflows use `gradle/actions/setup-gradle@v6` with one `basic` cache
  provider. `scripts/gradle-retry.sh` retries only recognised transient dependency failures
  (HTTP 429/5xx, connection reset/refused, DNS failure, socket timeout), keeps every attempt log,
  and never retries a compile or test failure. JVM tests and APK assembly stay separate.
- **Network assistant:** the desktop lists saved NetworkManager profile names/UUIDs only, activates
  one explicitly selected saved Wi-Fi UUID through argv `nmcli`, detects USB RNDIS/CDC-ECM/NCM
  interfaces from sysfs metadata (no fixed interface name), and reports default-route state. It
  never reads stored Wi-Fi secrets and never opens a firewall port. Android keeps the user-clicked
  OEM hotspot/tethering settings button.
- **Calls, contacts and SMS:** separate `phone.dial`, `sms.send` and `phone.contacts` capabilities.
  The desktop validates the number (3–15 digits, one leading `+`) and text (≤1000 characters), then
  asks the phone to open `ACTION_DIAL` or the SMS composer. The app never requests `CALL_PHONE`,
  `SEND_SMS` or a default dialer/SMS role and never sends silently. A background phone posts a
  tap-to-open notification; it does not start an activity from the background. Contact lookup needs
  `READ_CONTACTS`, returns at most ten name/number pairs and is advertised only while granted.
- **Do Not Disturb:** the desktop uses only a detected `dunstctl` for local DND. Remote phone DND is
  a separate opt-in plus notification-policy access; the phone applies the filter, keeps the
  restore timer and restores the exact previous filter.
- **Bluetooth output audio:** lists paired/connected BlueZ devices and PipeWire/PulseAudio sinks and
  switches only to a freshly listed sink through argv `pactl set-default-sink`. It never pairs,
  trusts, connects or records audio. This is output audio only, not a microphone.
- New Qt pages for Phone and Network, and Android Phone/DND controls. QML was not executed here.

## Still missing (honest)

Two-way folder sync, the recent-photo shelf, webcam, microphone, second-screen output, Universal
Control and the touchpad fallback, Wi-Fi Direct, Quick Share, drawing-tablet input, presenter mode,
proximity/presence and local notes are **not implemented** or remain blocked. The full queue is in
`FEATURE_CAMPAIGN.md`; capability flags are not advertised when no handler exists.

## Artifacts

- `continuity-android-debug.apk` — debug-signed test APK, target SDK 35.
- `continuity-linux-x86_64.AppImage` — bundles CPython 3.12 and PySide6/Qt.
- `continuity-linux-x86_64-portable.tar.zst` — host Python/Qt required.
- `continuity-linux-x86_64.pkg.tar.zst` — **manual layout archive, not a makepkg package**. The
  genuine Arch package is built by CI (`arch-makepkg` job) from the same commit.
- `SHA256SUMS`, `BUILD-MANIFEST.json`, this file and the validation report.

## Install / try

The APK is a test build: install it only on a device you control. The AppImage is executable after
`chmod +x`. Start the daemon, then launch the QML client through the packaged launcher. Run
`docs/USER_VALIDATION.md` before treating any hardware row as tested.

## Known security boundaries

No cloud relay, telemetry, root/Shizuku requirement, arbitrary shell, automatic unlocking, silent
camera/microphone capture, hidden tethering toggle or credential scraping. Sensitive clipboard and
sensitive notifications remain opt-in. Android 15 sensitive notifications stay redacted unless the
owner applies the documented app-op manually; this project never does that for you.
