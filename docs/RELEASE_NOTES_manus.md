# Manus native-fix release branch

This branch contains the native repair set for the audited Grok `v0.1.0-test.9` scope. It is based on commit `15c23a3fa47933b20d94fdf35997d5f77b1a7837` and does not rewrite or delete any existing branch, tag, release, or asset.

## Included source fixes

- Supervise the bundled daemon during the normal AppImage GUI lifecycle.
- Register the local QML theme singleton and retain compatibility aliases for existing font-property casing.
- Propagate the browser native-host handoff result truthfully, including a nonzero exit for rejection.
- Stage SAF replacement files, verify length and SHA-256, then publish only after verification.
- Request `POST_NOTIFICATIONS` at runtime on Android 13+ and report denial clearly.
- Accept valid scoped link-local IPv6 desktop targets while rejecting malformed or non-link-local scopes.
- Exclude interface-scoped link-local addresses from QR/deep-link endpoints when an unscoped address is available; require manual interface selection otherwise.
- Correct desktop QR-reader instructions.
- Add regression coverage for the changed behavior.

## Validation recorded for this source set

- Python and integration tests: 276 passed.
- Android JVM tests: 75 passed.
- Android debug compilation and APK assembly: successful.
- APK alignment and debug v2 signature verification: passed.
- Python compilation, shell syntax, theme drift, browser handoff, and `git diff --check`: passed.

## Release limitations

- The APK produced during validation is debug-signed and is for testing, not production distribution.
- A fixed x86_64 AppImage was not emitted in the ARM64 sandbox because the pinned x86_64 CPython and `appimagetool` could not execute reliably there. The AppImage source fixes are included and statically checked; build the published x86_64 image on a compatible x86_64 Linux host.
- Physical Mi 12/HyperOS, Android 15, real-LAN pairing, and AppImage runtime journeys remain unverified in this environment.
- SAF publication is content-verified but cannot promise provider-independent atomic replacement because Android SAF has no universal atomic replace operation.

For the complete implementation report and the locally generated debug APK, consult the task artifacts associated with this branch build. Before production release, use a user-controlled release keystore and complete physical-device and x86_64-host validation.
