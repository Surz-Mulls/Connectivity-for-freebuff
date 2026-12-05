# Continuity v0.1.0-test.7 — audit fixes

This is a **prerelease** on top of `v0.1.0-test.6`. It follows the master correction audit and
fixes the Phase 2 privacy, pairing and sharing defects found in the actual source.

## Fixed

- **Android clipboard privacy/integrity.** Incoming `clipboard.set` is rejected unless the kind,
  string type, 1 MiB size, SHA-256 digest, direction and privacy mode all pass. Sensitive content
  is blocked by default in both directions; the platform `EXTRA_IS_SENSITIVE` flag and
  `clipboardAllowSensitive` are honoured. Sensitive writes are marked, echoes are suppressed by
  digest, and clipboard text never appears in logs.
- **Pairing and reconnect.** A successful SAS now persists the *authenticated* desktop fingerprint
  instead of trusting the optional field the user typed. The endpoint is remembered only after
  authentication, each trusted desktop keeps its own endpoint pin, and `ACTION_CONNECT` no longer
  erases a pin before the handshake. A boot receiver resumes an already-trusted target without
  re-pairing. Duplicate connect attempts are rejected.
- **Share sheet and deep links.** `ACTION_SEND` and `ACTION_SEND_MULTIPLE` show a confirmation card
  for the connected trusted desktop, then transfer each content URI through the existing chunked
  service with byte progress and cancellation. `continuity://pair` is validated and prefilled; it
  cannot bypass the SAS comparison.
- **Notification privacy.** Secret notifications are never recovered. Private notifications are
  redacted before serialization unless `notificationsIncludeSensitive` is explicitly enabled.
  Replies run only the exact `a<index>` action that carries a RemoteInput; an invalid id cannot
  fall back to another conversation.
- **Daemon clipboard result.** `write_local` now returns the clipboard tool's real exit status.
- **Session D-Bus.** `io.continuity.Daemon` at `/io/continuity/Daemon` exposes read-only JSON
  `Snapshot`, `Devices`, `Transfers`, `Clipboard`, `Dex`, `Privacy`, `Diagnostics` and a `Changed`
  signal; no mutation path. It starts only with a session bus and reports the exact reason when
  unavailable.
- **Qt file dialog.** Selected URLs are decoded to local paths before the daemon call; multiple
  files and names with spaces/Unicode are supported.

## Verification

- Daemon: `170 passed` before this release, now **172 passed** (`pytest -q`), including
  `test_dbus.py` and the clipboard exit-code test.
- Android: **52 JVM tests, 0 failures/0 skipped**; `assembleDebug` and `lintDebug` succeed
  (0 lint errors, 14 warnings).
- AppImage built from the pinned CPython and PySide6; self-test passed from the extracted image.
  GLIBC floor 2.34, GLIBCXX 3.4.29, CXXABI 1.3.13, no OpenSSL symbols.
- Debug APK: 29,487,879 bytes, `f85c87fb8e0de97d…` (debug-signed; not a production key).
- AppImage: 137,828,856 bytes, `7a98f3722cb1ff98…`.

## Limitations (not claimed as passing)

- No physical phone and **no emulator**: this host has no `/dev/kvm`, and the emulator cannot load
  `libX11.so.6`. Clipboard, share, SAS and notification device paths remain unverified.
- No session bus (`dbus-daemon`/`gdbus` absent), so the live D-Bus round-trip is unverified; only
  the honest no-bus branch is unit-tested.
- No Qt runtime or Quickshell session; QML was not executed.
- The APK is debug-signed. Use it for testing only; do not distribute it as a production build.
- Still not implemented: folder sync, camera/document scan, calls/SMS/contacts, second screen,
  webcam/mic, hotspot and Universal control.

## Install

- Android: install `continuity-android-debug.apk` (allow the unknown-source install for testing),
  start the service, pair with the desktop and confirm the same 6 digits + 4 emoji on both sides.
- Linux: `chmod +x continuity-linux-x86_64.AppImage`, run it, or run the daemon with
  `./continuity-linux-x86_64.AppImage daemon run`.
- Verify downloads with `sha256sum -c SHA256SUMS`.
