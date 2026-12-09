# Validation report — v0.1.0-test.8 candidate

Host: isolated Linux cloud workspace (no phone, emulator, session bus, Qt/Quickshell, Hyprland,
NetworkManager, PipeWire/BlueZ, Docker or makepkg). Date: 2026-12-09.

## Source

- Branch `Grok`.
- Module commit: `be18fdb436ba7b15d57f9e6c141226893a31fc6d`.
- Starting local HEAD: `e49552c83ff07c8d31c4977b683ca0d46155051d`.
- Remote `origin/Grok` before this pass: `be9a0ca8ba2773b6d2a4e973fd53217450487142`.
- `git diff --check`: clean.
- Recovery bundle and patch: `artifacts/recovery/grok-all-refs.bundle`
  (`7eea7749…`) and `artifacts/recovery/grok-be9a0ca-e49552c.patch` (`db76d19…`).

## Commands and results

| Command | Result |
|---|---|
| `.venv/bin/python -m pytest -q daemon/tests --disable-warnings` | **224 passed** |
| `bash scripts/tests/test_gradle_retry.sh` | pass: 3-attempt transient retry, compile failure not retried, exhausted series red |
| `./gradlew :app:testDebugUnitTest` | **60 tests, 0 failures, 0 skipped** |
| `./gradlew :app:lintDebug` | **BUILD SUCCESSFUL**, 0 errors, 14 warnings |
| `./gradlew :app:assembleDebug` | **BUILD SUCCESSFUL** |
| `.venv/bin/python scripts/generate-theme.py --check` | no drift |
| `bash scripts/package-linux.sh` | pass: portable, manual Arch layout, AppImage; self-test inside the image passed; glibc 2.34 / GLIBCXX 3.4.29 / CXXABI 1.3.13 / OPENSSL 3.0.0 floors hold |

## Artifacts measured here

| Asset | Size (B) | SHA-256 |
|---|---:|---|
| `continuity-android-debug.apk` (debug signing) | 29,383,787 | `34250d236177e38010952ed4c9b282788825a8d20cc89dc7b39f79fe7d5b7d1b` |
| `continuity-linux-x86_64.AppImage` | 137,927,160 | `408dfbad186488af17b31c5ea5f51c773260e983fc051619f32eb93bfbee95dd` |
| `continuity-linux-x86_64-portable.tar.zst` | 240,020 | `7aa813407fa71017ca4609cde862cfec72310504408a99c6f1ee6a56a2fc1beb` |
| `continuity-linux-x86_64.pkg.tar.zst` (manual layout, not published) | 238,327 | local layout archive only; CI makepkg output is the published Arch asset |

The final `SHA256SUMS` is generated from the candidate files. The binaries were rebuilt after the
module commit; a later documentation-only commit does not change their application content. The
BUILD-MANIFEST is regenerated for the final documentation HEAD. The genuine Arch package is built
by CI on that same HEAD and its hash is added to the published SHA256SUMS.

## Not verified here

- Real Mi 12: pairing, clipboard (text/image), transfers, notifications/replies, OTP, camera,
  contacts/dial/SMS, DND policy access, media and DeX multi-window.
- Real Hyprland/Wayland: QML pages, clipboard tools, Quickshell, Dolphin.
- NetworkManager saved-profile activation, USB tether interface and route change.
- PipeWire/PulseAudio + BlueZ route switching on a real headset.
- dunst local DND and the phone's notification-policy grant.
- Genuine `makepkg`: no Docker/Podman/Distrobox/makepkg/fakeroot in this host. The CI
  `arch-makepkg` job builds and installs the real package from the same commit; this report does
  not claim a local makepkg product. `dist/continuity-linux-x86_64.pkg.tar.zst` is labelled a
  manual layout archive in `BUILD-MANIFEST.json`.
- Firefox/Zen extension runtime and every Android permission dialog.

All hardware rows stay `implemented-unverified` until `docs/USER_VALIDATION.md` is executed and its
evidence returned.
