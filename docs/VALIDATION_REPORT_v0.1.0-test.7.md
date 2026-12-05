# Validation report — v0.1.0-test.7

Commit/tag: `v0.1.0-test.7` (see the Git tag on branch `Grok`).

## Executed here

| Check | Command | Result |
|---|---|---|
| Daemon suite | `.venv/bin/python -m pytest -q` in `daemon/` | **172 passed** in 9.8 s |
| Android JVM | `gradle :app:testDebugUnitTest --no-daemon` | **52 tests, 0 failures, 0 skipped** |
| Android build | `gradle :app:assembleDebug --no-daemon` | **BUILD SUCCESSFUL** |
| Android lint | `gradle :app:lintDebug --no-daemon` | **0 errors, 14 warnings** |
| AppImage build | `scripts/build-appimage.sh` | built, 137,828,856 B; extracted self-test OK; 321 ELFs scanned, glibc 2.34 / GLIBCXX 3.4.29 / CXXABI 1.3.13 / no OpenSSL |
| AppImage extraction | `--appimage-extract` + `squashfs-root/AppRun --self-test` | `self-test ok` |
| STATUS JSON | `python -m json.tool STATUS.json` | valid |

Environment note: the image was built with the extracted Ubuntu `libglib-2.0.so.0` on the
`LD_LIBRARY_PATH`; Qt has a host glib dependency, and this VM does not ship one. The AppImage
itself contains the pinned CPython, PySide6, `cryptography`, `zeroconf`, `qrcode` and `dbus-fast`.

## Not executed / blocked

- **Physical device**: no Xiaomi Mi 12 here. Fresh pairing, QR/scan, reboot reconnect, share,
  clipboard and notification tests are BLOCKED.
- **Android emulator**: an API 33 x86_64 AVD was created, but `/dev/kvm` is absent and the emulator
  binary cannot load `libX11.so.6`; no boot or install was attempted.
- **D-Bus**: no `dbus-daemon` or `gdbus` in this VM; only the no-session-bus branch is tested.
- **Quickshell / Hyprland / Qt UI**: no runtime; QML changes were not visually verified.
- **AppImage direct FUSE launch**: FUSE is unavailable here; the image was verified by extraction
  and AppRun self-test, not by mounting it.

These are limitations, not passes.
