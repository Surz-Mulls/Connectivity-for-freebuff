# Continuity `manus` native repair branch

This branch combines the latest ChatGPT native implementation with the verified safety repairs from the previous `manus` base. It is source-first and does not retag, replace, or delete any existing GitHub release or asset.

## Repairs retained or added

- Android SAF imports stage into a uniquely named document, verify byte length and SHA-256, then publish only after verification; failed transfers do not overwrite the prior document.
- The daemon owns a single `daemon.lock` with non-blocking `fcntl.flock`; a second daemon fails before touching the first daemon's socket or token file. Endpoint cleanup is performed only by the lock owner.
- QR/deep-link endpoint selection rejects interface-scoped IPv6 addresses when no unscoped address is available, while normal discovery still retains valid scoped IPv6 peer addresses.
- Scoped-IPv6 discovery, IPC ownership, Android manifest, and native-host behavior have regression coverage.
- The browser native host remains executable in Git and retains strict URL, fingerprint, and explicit-acceptance validation.
- The QML `Theme` singleton and compatibility font aliases are packaged with the desktop client.
- The AppImage builder bundles relocatable CPython, Python dependencies, PySide6/Qt/QML modules, the daemon, QML client, launcher lifecycle, and in-image self-test. The GUI launcher starts the daemon through the bundled runtime rather than relying on host Python.

## Validation performed in this sandbox

- `python3 -m pytest daemon/tests -q`: **285 passed**.
- Python compilation, shell syntax, `git diff --check`: **passed**.
- Release workflow, browser native-host, and mocked Distrobox wrapper tests: **passed**.
- Android `:app:testDebugUnitTest`: **passed**.
- Android `:app:assembleDebug`: **passed**; output is debug-signed and intended for testing.
- Android configuration: compile/target SDK 35, minimum SDK 33.

## Validation limits

- Android API 25 is not a compatible test target because this app declares `minSdk = 33`; the minimum SDK was not lowered merely to satisfy an incompatible emulator request.
- No usable local Android emulator is available in this ARM64 sandbox: the available emulator binary is x86_64 and cannot run here. Physical Mi 12/HyperOS, Android 15 hardware, and LAN pairing remain unverified.
- The AppImage target is x86_64 and depends on x86_64 CPython, PySide6/Qt, and appimagetool. It was not built or launched locally on this ARM64 sandbox. The source builder performs an in-image self-test and must be run on a supported x86_64 Linux runner before publishing an AppImage asset.
- A real ARM64 Arch Distrobox was created with a create-time source mount, but rootless Distrobox entry failed because this sandbox maps only the host UID and does not map container UID 0. The wrapper's mocked contract tests pass; no ARM64 package is claimed as an x86_64 release.
- Android SAF has no provider-independent atomic replace API; staging and content verification protect against partial writes, but provider-level publish semantics remain provider-dependent.

## User-facing release guidance

Do not claim that an AppImage is fully validated until a compatible x86_64 CI runner has built it, run `AppRun --self-test`, exercised `--qml-smoke-test`, and launched the bundled daemon and GUI from the image itself. Use a production release keystore for any non-test Android distribution.
