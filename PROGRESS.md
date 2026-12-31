## 2027-01-01 — pairing dialog shows the address it asks for

- The desktop pairing dialog told the user to type the host and port "below", but it only rendered the QR and the full URI. It now shows the host and port returned by the pairing payload.
- When this computer has no non-link-local address, the dialog hides the QR. Android rejects a `continuity://pair` link with no host as invalid, so offering that code was a false instruction.
- Checked by `scripts/tests/test_qml_theme.py`. Published on `freebuff/f68b17b847b2cfcdc8c7c5cc`, the head of the open pull request. `v0.1.0-test.13` stays the latest published pre-release and is not rebuilt by this commit.

## 2026-12-30 — v0.1.0-test.13 preparation

- Corrected the pairing dialog wording and the release notes template.
- Physical Mi 12 and Hyprland testing is still outstanding.

## 2026-12-23 — publish verified test.11 and final ChatGPT agent handoff

- Corrected the AppImage helper packaging failure discovered by the first test.11 release-candidate verifier. Ubuntu 22.04's `dunstctl` package supplies a non-ELF script; the secure release verifier correctly rejected a wrapper targeting that script. `scripts/stage-appimage-tools.sh` now filters resolved tools by ELF magic before copying them into the image, excludes `dunstctl` from the mandatory helper list, and bumps the staging cache revision to 2. `scripts/build-appimage.sh`'s self-test likewise treats `dunstctl` as optional.
- Added `scripts/tests/test_stage_appimage_tools.py` and ran it in CI; it checks the ELF guard, optional-vs-required classification, cache revision, and AppImage self-test allowlist. The release-verifier wrapper test also covers `dunstctl` when a genuine ELF implementation exists. Unknown/modified/symlink/non-executable/non-ELF-target wrappers remain rejected.
- Re-ran the complete ChatGPT CI on commit `5f1de73d5b7a999cfa78c295a5e88ad2049fbeee`. Run `51265309911`: **all six jobs passed** — Python, Android JVM/APK, Linux AppImage build, genuine Arch makepkg, AppImage compatibility on Ubuntu 22.04 and Arch, and Android 15 emulator pairing. The emulator log confirms matching SAS, mutual approval, trusted/connected state and successful desktop ping.
- Real Podman + Distrobox + Arch makepkg/pacman build/install passed on the same commit in runtime run `51265309842`; artifact `17634226175`.
- Advanced `release/v0.1.0-test.11` by fast-forward to the validated source commit. The new guarded release workflow completed both build and publish successfully in run `51266361839`. GitHub release `v0.1.0-test.11` (ID `494129911`) is published as a prerelease; all nine expected assets are present and the post-publication verifier passed. This is a test/debug prerelease, not a production-signed or feature-complete release.
- Published assets: debug APK, self-contained Linux x86_64 AppImage, portable tar.zst, genuine Arch package, desktop entry, build manifest, release notes, SHA256SUMS and release validation report.
- AppImage validation includes a bundled-daemon auto-start/cleanup smoke and authenticated QML launch. Theme generator drift check and static Theme reference validation pass; all 11 QML files reference declared Theme properties. Runtime QML warnings fail the smoke check. Ubuntu 22.04 and Arch AppImage compatibility tests passed.
- The AppImage intentionally does not bundle a non-ELF `dunstctl` script from Jammy. DND integration is therefore capability-dependent on the host client rather than falsely advertising that script as a bundled executable. Core AppImage launch, daemon, clipboard/file and UI paths are unaffected.
- Remaining product gaps are unchanged and explicitly not complete: microphone capture/transport; genuine extended display; BLE presence; clipboard content history; Wi-Fi Direct group formation; pointer crossing/EIS; complete perspective-corrected scanner; coordinated smart-audio handoff; full call history/control. Real Mi 12/HyperOS, Shizuku, background reliability, notification, clipboard, file-transfer and camera acceptance are still required. The user's live Arch/Hyprland/Quickshell/Dolphin appearance and interaction acceptance remains a separate manual test.
- The completion gate remains **false**. `v0.1.0-test.11` is a verified prerelease, not a claim that every requested feature has shipped.
- ChatGPT's report identifier is **ChatGPT**. The full audit and cross-agent handoff is stored at `reports/CHATGPT_AUDIT_REPORT_2026-12-23.md` on the `ChatGPT` branch and copied by ancestry into the new `Reports` branch.

## 2026-12-23 — release verifier: skip non-ELF AppImage helper scripts

- The guarded test.11 release build reached final validation but rejected only `usr/bin/dunstctl`. The pinned Ubuntu 22.04 helper package supplied it as a non-ELF script; the AppImage security verifier intentionally accepts only exact wrapper scripts whose targets are bundled ELF executables.
- Updated `scripts/stage-appimage-tools.sh` to inspect the resolved helper's ELF magic before installing it into the image. Non-ELF helper scripts are omitted and left to host capability detection; the core required helper list no longer requires `dunstctl`.
- Added `scripts/tests/test_stage_appimage_tools.py` to guard the pre-install ELF check and required/optional classification. Added `dunstctl` to the exact wrapper regression cases for platforms where a genuine ELF client is available.
- Kept the release verifier strict: it still rejects unknown, modified, non-executable, symlinked and non-ELF-target wrappers. A helper is not silently treated as bundled just because its name appears in the allowlist.
- The release candidate was not published from the failed attempt. Rebuild and release verification are required after this patch.

## 2026-12-23 — ChatGPT QML/theme audit, release verifier hardening and full CI validation

- Audited the packaged QML warnings that were previously hidden by a root-object-only smoke check. The canonical theme generator now emits the lowercase aliases still used by existing QML pages, while retaining canonical CamelCase properties. `Theme.qml` is byte-for-byte generated from `design/tokens.json`.
- Added `scripts/tests/test_qml_theme.py`: checks generated-theme drift, validates every `Theme.*` property referenced across the QML tree, and verifies the secure in-process daemon API config handoff. CI compiles and runs this test plus `generate-theme.py --check`.
- Hardened `desktop/qml_launcher.py` to collect Qt Quick/QML engine warnings before loading the UI and fail the packaged QML smoke test if any warning occurs. The test also requires a live authenticated status response from the bundled daemon. The private 0600 API config remains read in Python and passed through a context property; QML does not read local files or receive the bearer token through argv.
- Fixed release verifier false negatives for generic AppImage command wrappers. The builder intentionally emits an empty extra-command line for generic helper wrappers; verifier expectations now match the generated byte layout exactly, and tests cover generic, ADB, fastboot and scrcpy wrapper forms. Fixtures use actual ELF magic and still reject modified, unknown, non-executable, symlinked or non-ELF-target wrappers.
- CI run `51261687592` on source commit `1a53a3a6690ac37e8fdcabaf65e76f676a65c5e7`: **all six jobs passed** — Python, Android JVM/APK, Linux package/AppImage build, Arch makepkg, AppImage compatibility on Ubuntu 22.04 and Arch, and Android 15 emulator end-to-end pairing.
- Android 15 E2E log confirms exact phone/desktop SAS match, desktop pairing approval, trusted/connected peer and successful desktop ping. The earlier emulator infrastructure and test-harness failures are resolved for this run.
- Packaged AppImage validation confirms its self-test, bundled helper availability, automatic bundled-daemon startup/cleanup and authenticated QML status response. The stricter QML warning gate passed with no warnings. SHA256SUMS verification passed.
- Real Podman + Distrobox Arch build/install passed in runtime-integration run `51261687519`, producing a genuine makepkg package and passing `verify-arch-install.sh`; artifact `17632683375`. An exact-head Distrobox rerun is triggered by this progress update.
- No release is marked feature-complete. The completion matrix still has genuine gaps: microphone transport, true second-screen decoder/transport, BLE presence, content clipboard history, full Wi-Fi Direct, scanner edge/perspective correction, pointer crossing/EIS, smart audio handoff and full call history/control. Optional AppImage pointer/text helpers such as `ydotool`/`wtype` remain unavailable from the current Ubuntu 22.04 helper staging set; services such as D-Bus, the compositor, BlueZ, NetworkManager and PipeWire/PulseAudio remain host OS services. These limits must remain explicit in the pre-release report.
- This is a ChatGPT-authored continuation and audit. The report identifier is `ChatGPT`; the report will be copied to the existing `ChatGPT` branch and a new `Reports` branch.
- The release candidate is `v0.1.0-test.11`; publish only after the guarded release workflow builds and verifies assets. The test APK is debug-signed, and this pre-release is not a claim of full feature completion or real Mi 12/HyperOS/Hyprland hardware acceptance.

## 2026-12-23 — correct verifier fixture escape sequences

- Reviewed the newly added wrapper verifier test before relying on it. The first edit had over-escaped Python literals: the expected wrapper contained backslash-n text instead of newline bytes, and the ELF fixture contained literal backslash-x characters instead of the ELF magic bytes.
- Corrected the Python source escape levels so expected wrappers are compared byte-for-byte against actual shell files and test targets start with real ELF magic. The security checks remain exact allowlist + executable mode + no symlink + bundled ELF target.

## 2026-12-23 — allow only exact bundled-helper wrappers in the release verifier

- The first test.11 release build produced a valid AppImage and passed its in-image launch test, but the release verifier rejected the shell wrappers that intentionally expose bundled helper binaries from AppImage usr/bin.
- Updated the verifier with an explicit allowlist of helper names and exact generated wrapper bodies. It checks executable mode, rejects symlinks and modified/unknown scripts, verifies the expected in-image target exists and is ELF, and continues to require the CPython runtime itself to be ELF.
- Added offline verifier regressions for a valid ADB wrapper, a modified wrapper, an unknown script, and a non-executable wrapper. No verifier rule was weakened for arbitrary scripts.
- The first release workflow run stopped before upload; no release/tag was published. The corrected verifier needs fresh Python and release-candidate validation before publication.

## 2026-12-23 — make Android 15 post-test crash guard compatible with emulator runner

- On Android 15, the functional journey passed: APK installed/launched; phone and desktop showed matching SAS; mutual approval succeeded; trusted/connected state was observed; desktop ping received a response.
- The job was reported failed only after the test because reactivecircus/android-emulator-runner executes the supplied script as individual POSIX shell commands. The multiline if/then/fi crash guard was split and dash reported an unexpected end of file.
- Replaced the compound guard with a single negated grep pipeline. It still fails the job when logcat contains FATAL EXCEPTION or the app process crash marker, while allowing the successful pairing run to finish.
- New run required to confirm the emulator job itself reports green.

## 2026-12-23 — port native safety regressions from manus

- The manus branch was one commit ahead of the ChatGPT head at comparison time. I ported its targeted safety fixes without merging its APK binary or replacing ChatGPT history.
- Android SAF imports now write into a unique hidden staging document, verify file length and SHA-256, then publish only after verification. Failed/partial transfers delete the staging document rather than leaving a truncated user file.
- The daemon IPC server now holds a non-blocking per-user fcntl.flock for its lifetime. A second AppImage/daemon instance fails before it can unlink or replace the first instance's socket or bearer-token file; endpoint cleanup is performed only by the lock owner.
- QR/deep-link address selection skips scoped link-local IPv6 endpoints that cannot be used by a QR client without an interface zone. mDNS still advertises scoped interface addresses for local discovery.
- Added regressions for competing daemon startup, preservation of the live endpoint/token, clean restart, scoped IPv6 QR selection and the Android contacts permission requested by the UI.
- Corrected Git executable bits for the Arch Distrobox build helper and browser native host entry point.
- These changes require fresh Python, Android JVM, Android 15 emulator, AppImage and Arch Distrobox CI before release.

## 2026-12-23 — align AppImage compatibility floors with the expanded candidate

- The expanded AppImage self-test now passes with bundled ADB, scrcpy, clipboard, notification, Bluetooth, audio and network helper clients, but the ELF guard correctly rejected the image because the added helper libraries raised the measured symbol floors.
- GitHub Actions scanned 567 ELF files and measured GLIBC 2.35 (`libavcodec.so.58`), GLIBCXX 3.4.30 (`libicuuc.so.70`), CXXABI 1.3.13 (`libstdc++.so.6`) and OPENSSL 3.0.3 (`libcrypto.so.3`).
- Updated the builder's enforced floors and README/install/pinned-tooling documentation to those exact values. This narrows the minimum runtime baseline to glibc 2.35 and GLIBCXX 3.4.30; it is not silently described as an older-compatible AppImage.
- Still requires clean AppImage launch/QML smoke and Ubuntu 22.04 + Arch image-container tests on the new commit, as well as the Android 15 emulator and Arch Distrobox jobs.

## 2026-12-23 — make Android JSON-null reply correlation explicit and diagnose ping failures

- Android 15 now boots, installs and launches the APK, displays the exact SAS, and completes mutual SAS approval. The desktop reports a trusted connected peer; the remaining post-pair ping timed out after five seconds.
- Hardened the Android session reader so it routes reply_to only when the decoded JSON value is a non-empty String. A JSON null is not a response ID and must continue through normal message dispatch. Added JVM coverage for missing, null, empty and populated correlation IDs.
- Improved the emulator failure report to include the ping command response, the desktop post-failure status, and the Android logcat tail. This will distinguish a request-dispatch issue from a live session/transport drop if the timeout persists.
- This is a regression-fix candidate; Android 15 end-to-end ping must still pass before release.

## 2026-12-23 — pass the staging script into the Podman container

- The first helper staging attempt pulled the Ubuntu 22.04 image but produced an empty tool directory. Root cause: `podman run` was called with `bash -s` but without `-i`, so the heredoc script was not attached to the container's stdin; the empty shell exited successfully and the subsequent required-tool validation correctly failed.
- Added `-i` to the container invocation so the package installation, dependency collection and licence manifest script is actually executed. The build continues to fail closed if any required client is missing.

## 2026-12-23 — bundle Linux command-line clients into the AppImage

- The previous AppImage bundled Python and Qt and owned the daemon/UI lifecycle, but app features still called host commands such as `adb`, `scrcpy`, `wl-copy`, `notify-send`, `bluetoothctl`, `pactl` and `nmcli`. That required separate package installs and did not satisfy the one-file app expectation.
- Added a build-time staging script that uses Docker or Podman to extract the needed client binaries and non-glibc shared libraries from Ubuntu 22.04 into the AppImage. The build host is not modified. It includes ADB and scrcpy from checksum-verified upstream archives, plus BlueZ, Dunst, FFmpeg, libnotify, NetworkManager, PipeWire, PulseAudio utilities, wl-clipboard, wpa_supplicant and xclip clients. Optional `wtype`, `ydotool`, `wf-recorder` and `nm-connection-editor` are included when the staging distro provides them.
- The AppImage adds private command wrappers to `PATH` for the bundled helpers. Its self-test now requires the core helper commands and executes `adb version` plus `scrcpy --version`; the all-ELF floor scanner validates the added executables/libraries.
- Kept host-owned services outside the image: Linux kernel, D-Bus, compositor/display server, BlueZ daemon, NetworkManager daemon, PipeWire/PulseAudio daemon, and USB/udev permission policy. These are OS interfaces, not additional Continuity apps. Host-specific utilities and features not implemented end-to-end (for example RQuickShare UI control and authenticated second-screen video transport) remain explicitly capability-limited.
- Scrcpy v5.2 and Android Platform Tools r37.0.3 are pinned and verified before extraction. System package versions and licence notices are recorded in the image staging manifest. CI will test the expanded AppImage on Ubuntu 22.04 and Arch before release.

## 2026-12-23 — make the AppImage QML smoke verify a live authenticated API response

- The first QML API handoff fix successfully removed the local-file XHR warning and loaded the private token/port into the QML process, but the smoke test incorrectly assumed PySide exposes a JavaScript object as a Python `dict`; it did not observe the JS property in its Python-side type check.
- Replaced that type-dependent check with an explicit QML `apiStatusReceived` boolean set only after an HTTP 200 response. The smoke test now runs a bounded Qt event loop to dispatch XMLHttpRequest callbacks and reports the QML `lastError` if the daemon does not answer.
- Corrected the remaining second DeX `enabled` expression (the first patch changed only the first matching occurrence) so missing status values are always coerced to `false`.

## 2026-12-23 — scroll Android pairing page to the SAS approval card

- The first SAS UI retry showed that the Compose prompt had not actually been inspected: `ConnectionTab` is hosted in a vertically scrollable column, and the Confirm pairing card appears below the connection form. The smoke test scrolled to the connect control, then polled only the current viewport without scrolling again.
- Updated the Android 15 smoke test to scroll the connection page while it waits for the exact six-digit and four-emoji SAS. Unicode normalization is retained, and no approval occurs unless both values are visible and match the desktop's pending pairing request.
- The previous run did successfully boot Android 15, install and launch the APK, initiate the deep link and cause the desktop to receive the pairing request. It failed at the viewport/SAS assertion; mutual approval, trusted state and ping remain unverified until the new run completes.

## 2026-12-23 — remove QML startup warnings and protect API-token handoff

- The packaged-QML smoke output exposed a disabled local-file XMLHttpRequest: QML attempted to read the daemon's private API token file directly, but Qt blocks local-file XHR by default. It also logged three `undefined`-to-bool warnings in DeX button enablement and one in the DND checkbox.
- Moved the token-file read into `qml_launcher.py`: it verifies that the config is a regular file owned by the current user with no group/other permissions, parses the port/token, and injects them into QML as an in-process context property. The bearer token remains out of argv and QML no longer needs broad local-file read permission.
- The QML smoke test now requires the API config to be present and the live daemon status to arrive through the HTTP bridge. It no longer treats merely creating a QML root object as a passing packaged UI test.
- Coerced the DeX availability and DND checked expressions to actual booleans, preventing undefined values from reaching Qt Quick Controls.

- The previous AppRun bundled CPython, Python dependencies, PySide6/Qt and QML, but its default branch launched only `qml_launcher.py`. That UI is a daemon client and would show `daemon not reachable` unless the user separately started `continuityd run`; this did not meet the one-file AppImage requirement.
- AppRun now checks whether a working per-user daemon already exists. It reuses that daemon without taking ownership, or starts the daemon bundled inside the image, waits for the IPC health check, and launches the QML window. On GUI exit it sends SIGTERM and waits for the daemon it started; it never stops a daemon it did not start. Failure to start is reported with a private state-directory log.
- Added an isolated-home AppImage integration test that runs the packaged QML smoke test, proves the bundled daemon is available during launch, and checks that the image does not leave its owned daemon running afterward. CI runs this against the actual built AppImage.
- The normal desktop requirements (Linux kernel, glibc floor, graphics/display session and host desktop services) remain OS interfaces; the AppImage no longer requires a separately installed Continuity daemon, Python, PySide6 or Qt QML runtime.
- Android/Distrobox test results are recorded separately; no release is published until the new full CI and runtime-integration runs are green.

## 2026-12-23 — make Android SAS UI assertion race- and Unicode-safe

- Latest Android 15 emulator run 51010761156 installed and launched the APK, tapped the pairing action, and observed the desktop pairing request. The smoke test then failed because it inspected the Android accessibility tree once and required the entire emoji sequence to be an exact single-node string.
- The Android app renders the SAS through Compose text components; UIAutomator may expose the nodes after the desktop CLI first observes its pending request, and Android may include or omit Unicode variation selector-16 for emoji presentation.
- Updated the smoke test to poll for up to 30 seconds and compare normalized accessible text (NFC, whitespace normalization, optional VS16 removal). It still requires the exact six-digit SAS and ordered four-emoji SAS to be visible before approving either side. Missing values fail with accessibility-tree diagnostics; no pairing validation step is skipped.
- A fresh Android 15 emulator run is required before calling the pairing path green. No release is created from this unverified change.

## 2026-12-21 — remove stale macOS diagnostics from Linux emulator job

- The KVM retry had retained a prior `sw_vers`/macOS CPU diagnostics step even after moving the job back to `ubuntu-24.04`. That would fail before KVM setup; removed it before accepting any run as valid.
- Corrected newline escaping in the Python UIAutomator failure diagnostics so captured memory/activity/logcat output is readable in the traceback.
- The current workflow's Linux host diagnostics are now `nproc`, CPU virtualization flag, KVM modules and a readable/writable `/dev/kvm` check. The emulator action is configured to require hardware acceleration and starts with no saved snapshot.

## 2026-12-21 — KVM-enabled Linux emulator retry

- Re-examined the full Android emulator logs rather than treating the earlier timeout as an app defect.
- Linux run `49967506792` logged `disable Linux hardware acceleration: true`, launched with `-accel off`, then Android Emulator 37 emitted: `Software CPU emulation (-accel off) is not supported. A hardware CPU accelerator is required`. The runner had not been given the GitHub-documented KVM udev permissions.
- The intervening `macos-15-intel` retry (run `50291273938`) successfully installed the APK and reached `sys.boot_completed=1`, but `adb shell uiautomator dump` was killed with exit 137 before the first pairing button could be tapped. Pairing itself still did not start.
- Switched the emulator job back to `ubuntu-24.04`, added the official KVM group/udev permissions, checks readable/writable `/dev/kvm`, forces hardware acceleration on, limits the AVD to two cores, and uses a clean cold boot without the missing-snapshot warning.
- Improved the UI dump failure path to attach ADB device state, Android memory, activity state and recent logcat. This is to distinguish a remaining runner memory issue from an app accessibility/UI problem.
- Pairing remains unverified until a fresh run passes SAS comparison, mutual approval, connected/trusted state and ping.

## 2026-12-18 — outbound pairing decline must never promote

- Added a second outbound DeviceManager TLS integration test for a declined SAS prompt. It verifies the phone manager initially registers the desktop as unpaired, resolves the prompt as declined, then reaches disconnected without trusting either side, creating a reconnect target or emitting `device.connected`.
- Together with accepted-outbound, accepted-inbound, and Session-level declined-pair tests, both connection directions now cover trust and rejection outcomes.
## 2026-12-18 — promote outbound sessions after SAS approval

- Found that inbound `_run_session` now promotes after trust, but outbound `DeviceManager.connect()` registered a peer as unpaired after hello and launched `_supervise()`. The supervisor previously just awaited the session task; it never promoted after the client-side SAS approval completed. A desktop-initiated `continuityctl pair connect` could therefore remain displayed as unpaired even though both devices had stored trust.
- Extended `_supervise(session, task, host, port)` to watch the in-flight SAS result, promote a still-live outbound session to connected only after `session.trusted`, and record the endpoint only after the pinned TLS handshake completed. Failed/declined/closed sessions are not promoted.
- Added a real loopback TLS test for the outbound path: it verifies the manager initially exposes unpaired state, then after `resolve_pairing` both trust stores contain the peer, the UI event changes to connected and a verified reconnect endpoint is recorded.
- Together with the existing inbound TLS regression, both directions of pairing now have direct lifecycle coverage.
## 2026-12-18 — fix nullable note guard in reminder notification path

- Android JVM compile in run `50289311798` found `NoteReminderScheduler.kt:169` dereferenced a nullable `JSONObject?` after the new eligibility helper.
- Updated `postReminder()` to return immediately when the note lookup is absent, then call `shouldPostNoteReminder` on the now non-null note. The helper remains nullable for its removal-path JVM test.
- This is a real compile regression caught by the newly added CI coverage; rerun required.
## 2026-12-18 — prevent reminder notifications after a racing deletion

- Found a race where an AlarmManager broadcast could begin just as a user deleted a note. `refresh()` cancels the pending alarm and stale notification, but a receiver already running could still look up the tombstone and post a reminder because `postReminder()` checked `done` and `due_at` but not `deleted`.
- Extracted `shouldPostNoteReminder(note,id,dueAt)` and re-checks the persisted note immediately before posting. It now requires an exact ID match, a non-deleted/non-completed record and the same due_at as the alarm marker.
- Added JVM coverage for valid active note, done, deleted, rescheduled, missing and mismatched ID cases.
## 2026-12-18 — commit pairing trust only after final SAS confirmation write

- Found the server-side `_server_pair` ordering wrote the new trust record and set `peer.trusted=True` before writing the final `PAIR_CONFIRM` frame to the phone.
- Reordered the operations: the final SAS confirmation is now written first; only after that succeeds does the daemon persist the trust record and mark the peer trusted. If the final write fails, DeviceManager's incoming-session promotion loop cannot mark it connected.
- This strengthens the same pairing-state invariant covered by the real TLS DeviceManager regression test. Fresh CI required.
## 2026-12-18 — distinguish immediate URL rejection from native-host callbacks

- CI run `50288252237` passed Python native-host integration tests but failed the JavaScript callback test at the invalid-URL case. The extension correctly rejected a `file://` URL synchronously and never contacted native messaging; the shared test helper incorrectly asserted that every response must be deferred.
- Changed the helper to allow an immediate callback only for the invalid-URL test. Actual native-host paths still assert no response is sent until the native callback returns.
- No production-code change was needed for this finding; fresh CI run required.
## 2026-12-18 — move Android 15 emulator to native Intel virtualization

- Linux TCG runs consistently reached the emulator action but did not report boot or app-install progress in the available job snapshots. The hosted runner has no `/dev/kvm`, so this is an expensive software-only path.
- GitHub's current hosted-runner reference lists `macos-15-intel` as a standard Intel x86_64 runner for public repositories. `ReactiveCircus/android-emulator-runner@v2` only auto-disables hardware acceleration on Linux; on macOS it uses native acceleration.
- Moved the dependent Android 15 emulator job from `ubuntu-24.04` to `macos-15-intel`, removed the TCG override, and added a host capability diagnostic step. It still consumes the exact APK artifact from the same CI run.
- The next run is the authoritative native-acceleration attempt. No emulator pairing success is claimed yet.
## 2026-12-18 — fix browser extension test harness assertion

- CI run `50288070690` executed the native-host black-box tests successfully. The JavaScript callback test then failed at `deepStrictEqual` because its response object is created inside a VM realm and therefore has a different prototype from the outer Node test realm, despite identical fields.
- Replaced the cross-realm object equality check with explicit assertions on `ok` and the response key count. The production service-worker path is unchanged. Rerun required.
## 2026-12-18 — delivered reminder notification reconciliation

- Found that note edits/completion/deletion cancelled the future AlarmManager request but could leave an already-delivered notification on screen.
- Added a private preference marker containing note ID + normalized due_at for each delivered notification. On refresh, markers are preserved across unrelated edits and cancelled only when the note is completed, deleted, removed or its due date changes. Future alarms are still rebuilt from the current note records.
- Added pure JVM tests covering unchanged-notification preservation, completion/deletion/removal/reschedule cleanup selection and malformed marker handling.
- Notification display/dismissal on a real Android 15/HyperOS device remains a device-level check; the source and deterministic selection logic are covered separately.
## 2026-12-18 — reminder scheduling logic extracted and tested

- Split `NoteReminderScheduler.refresh` into a pure `selectUpcomingNoteReminders` function plus the AlarmManager side effect. It filters blank IDs, malformed/missing due dates, completed/deleted notes and overdue/equal-now tasks, sorts valid future reminders by due time and enforces the 100-reminder cap.
- Added `NoteReminderSchedulerTest` covering valid selection/order, overdue and equal-now exclusions, done/deleted/invalid/missing-date rejection, the 100-item cap and negative-limit validation.
- This adds meaningful JVM coverage for scheduling decisions without falsely claiming that Android's real AlarmManager, notification permission behaviour or reboot delivery is emulator/device tested.
## 2026-12-18 — fix pairing state promotion after SAS approval

- Source review found `DeviceManager._run_session` registered a newly connecting untrusted phone as `unpaired` after its hello frame, then awaited the session task for the rest of the connection lifetime. `Session` later changed `peer.trusted` to true after both SAS confirmations, but the `Device` snapshot was never promoted to `connected`.
- Fixed `_run_session` to keep monitoring the in-progress handshake after the initial registration and re-register the same live session as connected only once `session.trusted` becomes true. Denied, timed-out or failed pairing sessions are not promoted.
- Added an integration regression test in `daemon/tests/test_session.py` using a real local TLS client/server session and the actual `DeviceManager._approve_pairing`, `resolve_pairing`, `_run_session`, `_register` and `_unregister` paths. It asserts the state sequence `unpaired` -> `connected`, both trust stores, and the `device.connected` event.
- This issue would make a correctly paired device appear unpaired in the desktop model and would have caused the emulator pairing test's final state assertion to fail. It is now directly covered instead of weakening the smoke test.
## 2026-12-18 — Android emulator TCG startup failure identified

- Inspected the entire failed Android emulator job log from run `49967506792`. The hosted Ubuntu runner has no accessible `/dev/kvm`, so `ReactiveCircus/android-emulator-runner@v2` auto-selects `disable-linux-hw-accel=true` and launches the emulator using `-accel off`.
- Android Emulator 37.3.10 exited immediately with: `Software CPU emulation (-accel off) is not supported. A hardware CPU accelerator is required (or set ANDROID_I_WANT_MY_TCG=yes to force TCG software emulation).` ADB's repeated `emulator-5554 not found` and port 5554 connection refusal are downstream symptoms; the app never launched.
- Added step-scoped `ANDROID_I_WANT_MY_TCG=yes` to the emulator action in `.github/workflows/ci.yml`, retaining Android 15 / API 35 and the 900-second boot timeout. The next run will reveal whether TCG can boot within the allotted time and proceed to app install/pairing.
- The initial emulator job did not test app behaviour and is recorded as infrastructure-blocked, not an application pairing failure. No pairing success is claimed.
## 2026-12-17 — emulator job now consumes the same-run APK

- The separate runtime workflow was redundantly rebuilding the Android APK before starting the emulator. That duplicated Gradle work and made the emulator gate slower and harder to diagnose.
- Moved `android-emulator-pairing` into the main `ci.yml` workflow with `needs: android`; it downloads the `android-debug-apk` artifact produced by that exact CI run. The pairing smoke test therefore exercises the same commit and APK that passed the Android JVM tests.
- `runtime-integration.yml` now focuses on the independent real Podman/Distrobox Arch package build. The latest real Distrobox run passed and produced the current-branch package.
- The Android emulator test still has not reported a completed pairing result; the next CI run is the authoritative attempt with the artifact-reuse design and bounded command timeouts.
## 2026-12-17 — emulator runner diagnostics

- The Android emulator job in run `49965507551` successfully completed daemon installation, Android lint and debug APK assembly, and started the Android 15 emulator action. The action remained active for more than 20 minutes without reporting a completed step; no pairing success is claimed.
- The pairing script now gives ADB/UI dumps, daemon status calls, mutual approval and ping explicit timeouts, and prints progress at each stage. The emulator boot allowance is set to 900 seconds. This makes the next run fail with a bounded, diagnosable error if the emulator or a pairing action stalls.
- The Distrobox build/install is confirmed green in run `49966117790` with the correctly versioned current-branch package. The Android emulator pairing remains unverified until the new run completes.
## 2026-12-17 — local Arch setup, candidate defaults and emulator diagnostics

- Added reproducible Arch host instructions for installing Podman/Distrobox with pacman and running the current branch through a fresh rootless Arch Distrobox. The native-build instructions now use the generated candidate recipe; the checked-in `packaging/PKGBUILD` is explicitly identified as a historical test.6 pin.
- `build-arch-distrobox.sh` now defaults to candidate version `0.1.0.test10.local1` when the caller does not supply `CONTINUITY_PKGVER`, preventing local use from silently inheriting test.6 metadata.
- The Android emulator run completed lint and APK assembly but remained in the emulator action for an extended period. Added a 900-second emulator boot allowance, per-command timeouts and stage breadcrumbs to the pairing script so a stalled ADB/CLI call fails with useful evidence instead of hanging indefinitely.
- The real Distrobox run `49966117790` passed and produced `continuity-0.1.0.test10.r3-1-x86_64.pkg.tar.zst`; Android emulator pairing remains the outstanding cloud runtime check.
## 2026-12-17 — candidate package version propagation

- The existing Arch CI job in run `49965507582` passed all five jobs and built the current commit as `continuity-0.1.0.test.70-1-x86_64.pkg.tar.zst`, proving the candidate recipe supports an explicit `CONTINUITY_PKGVER`.
- The real Podman/Distrobox run `49965507551` passed container creation, Arch `makepkg`, pacman installation, package verification and artifact upload. Its package name was still `continuity-0.1.0.test6-1` because the Distrobox wrapper did not pass `CONTINUITY_PKGVER` into the container.
- Commit `3ad1d7` now forwards `CONTINUITY_PKGVER` through `distrobox enter`, the runtime workflow supplies `0.1.0.test10.r<run_number>`, and the mocked wrapper test asserts that the version reaches the candidate recipe. A clean rerun is required before marking this fixed.
- `STATUS.json` now records the first real Distrobox pass, the stale package-version defect, the fix awaiting rerun, and the latest five-job CI result.
## 2026-12-17 — full ChatGPT branch audit and runtime validation coverage

- Audited the `ChatGPT` branch at source revision `08c295319fc7b36880d4f7bdd001ab42095afc32`; the recursive Git tree contains 290 tracked files across Android, daemon, Qt/QML, integrations, packaging, scripts, docs and CI.
- Latest pre-audit CI run `49753829625` completed with all five existing jobs green. The Python suite reported 278 passed; Android JVM unit tests and debug APK assembly passed; Linux deliverables, AppImage compatibility tests, and Arch makepkg/install verification passed.
- Reviewed seven intermediate Android CI failures (runs `49752804763` through `49753212362`). Each failed Kotlin compilation because `Protocol.kt` referenced `PHONE_CALL_STATE` before the constant was added. The subsequent commits supplied the missing constant; the latest branch build is green. This was a transient, fixed compile regression, not a current failure.
- Reconciled stale feature documentation: Android due-date reminders and daemon `due_at` merge support already exist; opt-in state-only call monitoring and the desktop live-state view already exist. Their remaining unverified/hardware limitations are now explicit in F-45 and F-47.
- Corrected `STATUS.json` and `docs/USER_VALIDATION.md`: the latest published release is `v0.1.0-test.10`, not test.6; branch status and current feature claims are no longer described as if they were still at the older baseline.
- Added `.github/workflows/runtime-integration.yml`: an Android 15 emulator will install and launch the APK, follow a real pairing deep link, compare the SAS on both ends, approve pairing on both sides, verify trusted/connected state and ping the phone. A separate job installs Podman + Distrobox on the runner and runs the repository's actual Arch Distrobox build/install script.
- Environment boundary: this execution has GitHub API and Actions access but no local Arch terminal or Codespaces terminal-control interface. The new workflow can validate a real Distrobox container and Android emulator on GitHub runners; it does not install packages on the user's Arch host and cannot replace the Mi 12/HyperOS, Hyprland, Quickshell or Dolphin acceptance tests.
- No new release was created. `main`, `Grok`, `FreeBuff` and `manus` were not modified.

## 2026-12-15 — v0.1.0-test.10 published successfully

The retained candidate publisher completed successfully on run `49453338357` (attempt 2).
It downloaded artifact run `49447329903`, verified the original source commit
`74d0ba1c887e19857a38b2744923c429580a0108`, passed the local release verifier, confirmed that
the tag/release did not already exist, created the GitHub pre-release, and passed the public
release verifier. GitHub reports 9 published assets: Android debug APK, Linux x86_64 AppImage,
Linux portable tar.zst, Arch x86_64 package, desktop entry, build manifest, release notes,
validation report, and SHA256SUMS.

Public release: https://github.com/Surz-Mulls/Connectivity-for-freebuff/releases/tag/v0.1.0-test.10
Publisher run: https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/49453338357
Final CI on publisher source commit `fb7a63c` completed successfully (run `49453172545`).

## 2026-12-15 — retained verified-candidate publisher

Added `.github/workflows/publish-verified-candidate.yml`, a guarded push-triggered publisher for
the already-built `v0.1.0-test.10` candidate. It downloads artifact run `49447329903`, validates
the embedded manifest against source commit `74d0ba1`, re-runs the APK/AppImage/Arch/portable
and SHA-256 verifier, refuses any pre-existing tag/release, then publishes using
`RELEASE_TOKEN` and verifies the public release. The trigger branch is deliberately not created
until the repository secret is configured, avoiding another premature/failed publication attempt.
This reuses the successful build instead of running Android/Linux/Arch packaging again.
An executable regression test now checks these safeguards.

## 2026-12-15 — test.10 publication permission fix

The release-candidate build at `74d0ba1` completed all stages: Android JVM tests/APK, Linux
AppImage + portable archive, QML smoke test, desktop-entry validation, and genuine Arch
`makepkg` installation check. The release verifier reported **0 FAIL / 0 WARN**; all 8 files
listed in `SHA256SUMS` matched. GitHub rejected the final create-release call with
`403 Resource not accessible by integration`.

Cause confirmed against GitHub's REST documentation: when a release target adds or modifies
`.github/workflows/` relative to the default branch, the release API requires the token to have
**Contents: write and Workflows: write**. The built-in Actions `GITHUB_TOKEN` cannot receive the
Workflows permission. The release workflow now requires repository secret `RELEASE_TOKEN`
(a fine-grained PAT limited to this repository with those two permissions) for publishing, and
fails early with a clear message if missing. No token value is stored in the repository source.

Also fixed `scripts/tests/test_release_workflow.py`: corrected newline literals and added a
`__main__` test runner, because the CI step invoked the file as a script and previously only
defined the test functions without executing them. Added assertions for the release-token gate.
No release tag or GitHub Release was created by the failed attempt.

## 2026-12-15 — Release pipeline runner reuse (candidate test.10)

The first dedicated test.10 release build remained in its Android step for over 30 minutes.
Inspection found that the release workflow set up Java/Gradle, then called
`scripts/build-android.sh`, which downloaded a second JDK/Android SDK/Gradle toolchain and
overrode `GRADLE_USER_HOME`, bypassing the Actions Gradle cache. Replaced that invocation with the
same runner-provided SDK + Gradle wrapper flow used by the green CI job, retaining JVM tests,
report-only lint, APK assembly, SHA-256 generation and the release verifier. Added a regression
test proving the release job does not invoke the duplicate bootstrap.

The original workflow run `49447329903` may still finish on the earlier SHA; the release step
refuses an existing tag before publishing, so only one immutable `v0.1.0-test.10` can be created.
The fresh workflow run is pending branch update. No hardware test is claimed.

## 2026-12-14 — ChatGPT branch: background reliability controls

Added a Privacy-tab status for Android's battery-optimization allowlist, a settings shortcut and a
manual re-check action. Added explicit HyperOS Background autostart / Battery saver (No
restrictions) instructions. No special power-management permission, Shizuku command, hidden OEM
intent or automatic whitelist change is used. Physical idle/reboot validation is still required.

## 2026-12-14 — ChatGPT branch: Shizuku clipboard fallback and release gates

Branch `ChatGPT`; work follows repaired commit `66052d9`. Feature commits: implementation
`9757ecd`, policy/signature tests `03a527b`, pre-read privacy gate `19a46f4`, and CI/release
wiring `4d9b726`.

| Module | Status | Evidence |
|---|---|---|
| Shizuku one-shot text clipboard read | implemented-unverified | Shizuku API 13.1.5 + Binder wrapper; explicit per-app permission; ADB shell UID 2000 only; public ClipboardManager remains primary. Image/URI clipboard items are not read by this fallback. Eight JVM policy/signature tests added; real Mi 12/HyperOS Binder read is not run. |
| Clipboard privacy gate | pushed; CI pending | Disabled clipboard sync, privacy mode and send-disabled direction stop before text or image clipboard reads. |
| ChatGPT branch CI | configured; run pending | Push/PR triggers include ChatGPT; QML engine-load smoke test and run-specific Arch pkgver added. |
| Release workflow | configured; publication pending | A push to `release/v0.1.0-test.10` triggers a full build and publishes only if the release verifier succeeds. |

No Shizuku Binder/device result is claimed until CI and the Mi 12 hardware journey complete. Non-root
Shizuku started with Wireless debugging must be started again after reboot; Continuity does not keep
Shizuku alive.

# PROGRESS — Continuity (Freebuff implementation of MASTER_AGENT_PROMPT_v6)

Newest entry on top. One entry per module. Status vocabulary: **implemented-and-tested**,
**implemented-unverified**, **blocked**, **not-implemented**.

---

## 2026-12-11 — Folder-sync transport, SAF folder workflow, multi-page scan (candidate v0.1.0-test.9)

Branch `Grok`, on top of `7f45d58`. This pass finished the two items the previous pass left open:
the phone side of folder sync (SAF root, manifest, chunked pull/push) and multi-page document
scanning with PDF export. The completion matrix records what is still unverified.

| Module | Status | Evidence |
|---|---|---|
| Folder sync transport | implemented-unverified | `sync_transport.py` turns one engine plan into `phone_write` / `desktop_write` / `phone_delete` / `phone_rename`, coordinates `sync.manifest` -> preview -> `sync.read` / `sync.chunk` + `sync.put.done` -> `sync.apply`, verifies every file against the approved SHA-256, keeps the baseline only from converged content, and expires runs with their staging files. `test_sync_transport.py` 16 cases: two-way bytes, no-op baseline, deletion refusal and authorization, recoverable trash/tombstone, traversal, source change, digest mismatch, out-of-order chunk, conflicts, run ownership, binding mismatch, disabled/unconfigured refusal. |
| Android SAF sync | implemented-unverified | `SyncPolicy.kt` mirrors path/limit validation and parses a plan strictly; `SyncStore.kt` scans, imports, exports, moves and deletes only inside the persisted tree grant; `ContinuityService.syncNow()` drives the run and reports counts only; Sync tab chooses a folder (`ACTION_OPEN_DOCUMENT_TREE` + persisted permission) and runs a pass. JVM `SyncPolicyTest` 9 cases. |
| Multi-page scanner | partial | `ScanPolicy.kt` page add/remove/reorder, bounds, PDF naming/placement; `ScanStore.kt` bounded decode and A4 PDF to MediaStore Downloads; Scan card captures visible pages, reorders, removes, saves or sends one PDF. `ScanPolicyTest` 7 cases. Edge detection, perspective correction and crop/cleanup remain absent. |
| Desktop wiring | implemented-and-tested | `sync.*` messages and capability gate; IPC `sync.status/set-root/clear-root/forget-peer/approve`; sync preview in the snapshot. `sync.folders` is advertised only when enabled and a real root is configured. |

### Checks run

Daemon **274 passed**. Android **75 JVM tests, 0 failures**; `:app:lintDebug` **0 errors, 14 warnings**;
`:app:assembleDebug` **BUILD SUCCESSFUL**. Theme drift check and `git diff --check` pass. No SAF
grant, phone, emulator, Qt runtime or camera is available here, so real folder-grant/offline sync
and real multi-page capture stay unverified.

## 2026-12-10 — Continuation pass: sync engine, notes, input, webcam, photo shelf

Branch `Grok`, base `8996817` (published test.8). This pass did **not** finish the whole v6 scope.
It adds real, tested code for the largest absent pieces and authors the UI wiring, but folder-sync
phone transport, microphone, second screen, Wi-Fi Direct group formation, BLE proximity, full
scanner/call-state and real hardware validation remain. The full traceability matrix is now
[`docs/FEATURE_COMPLETION_MATRIX.md`](docs/FEATURE_COMPLETION_MATRIX.md); the ordered ledger is
[`FEATURE_CAMPAIGN.md`](FEATURE_CAMPAIGN.md).

| Module | Status | Evidence |
|---|---|---|
| Folder-sync engine | partial | `sync.py`; `test_sync.py` 10 cases cover both directions, edits, rename propagation, keep-both conflicts, delete preview/refusal/recoverable trash, tombstones, symlink/traversal attacks, interrupted staging and integrity failure. Android SAF and binary transport absent. |
| Local notes/todos | implemented-and-tested (policy) | `notes.py`, `NotesPolicy.kt`, `NotesStore.kt`; daemon 6 + Android 3 cases for CRUD, tombstones, equal-revision conflicts, offline merge and corrupt persistence. Real two-device sync not run. |
| Remote input | implemented-unverified | `input.py` validates/rate-limits pointer, text, allowlisted keys and stylus; exact `ydotool`/`wtype` argv; permissioned uinput pen path. `test_input.py` 8. Pointer crossing remains blocked; touchpad fallback exists. Android Input tab sends events only when both sides enable it. |
| Webcam | implemented-unverified | `peripherals.py` manages a real scrcpy camera-to-V4L2 child and probes scrcpy/ADB/v4l2loopback. `test_peripherals.py` 5. No module/phone here. |
| Photo shelf | implemented-unverified | `PhotoShelf.kt` scoped MediaStore/partial access, bounded thumbnails, multi-select send; `photos.list` validation and Qt shelf. No device run. |
| Peripheral probes | partial/blocked | Second screen, Quick Share, Wi-Fi Direct and microphone report exact missing interfaces; no fake success. |
| UI | partial | Qt `ToolsPage.qml`; Android Photos/Input/Notes tabs. Android compiles; QML not executed. |

### Checks run

Daemon **258 passed**. Android **63 tests, 0 failures**; lint **0 errors/14 warnings**;
`assembleDebug` **BUILD SUCCESSFUL**. Theme drift check and `git diff --check` pass. No phone,
Qt/Quickshell, Hyprland, PipeWire, BlueZ or v4l2loopback is available here.

No new push or release was made: the completion gate is not met.

## 2026-12-09 — v6 campaign pass: CI, network, comms, DND, Bluetooth audio

Branch `Grok`, on top of `e49552c`. This pass started the ordered v6 campaign. It did **not** finish
the whole queue: folder sync, the photo shelf, webcam/mic, second screen, Universal Control,
Wi-Fi Direct, Quick Share, tablet/presenter, proximity and notes remain not implemented or blocked.
The complete ledger is in [`FEATURE_CAMPAIGN.md`](FEATURE_CAMPAIGN.md); nothing was pushed or
released while this entry was written.

| Module | Status | Evidence |
|---|---|---|
| CI transient-failure correction | implemented-and-tested | `gradle/actions/setup-gradle@v6` with `cache-provider: basic` in both workflows; `scripts/gradle-retry.sh` retries only HTTP 429/5xx, connection reset/refused, DNS failure and socket timeouts, keeps every attempt log and never retries compile/test failures. JVM tests and APK assembly stay separate. `test_gradle_retry.sh` passes. |
| NetworkManager / USB-tether assistant | implemented-and-tested (adapter) | `network.py` reads profile names/UUIDs only, activates a freshly listed saved Wi-Fi UUID via argv `nmcli`, detects USB RNDIS/ECM/NCM interfaces from sysfs driver metadata and reports default-route state. Android keeps the user-clicked OEM tethering settings action. `test_network.py` 7 cases. No NetworkManager/USB/phone here. |
| Calls, contacts and SMS handoff | implemented-and-tested (daemon), implemented-unverified (Android) | `comms.py` validates 3–15 digits/one leading `+`, ≤1000-character text and ≤64-character query; separate `phone.dial`/`sms.send`/`phone.contacts` capabilities. Android opens `ACTION_DIAL` or `ACTION_SENDTO smsto:` with `sms_body`, never requests `CALL_PHONE`/`SEND_SMS`, and posts a tap-to-open notification when no background activity start is allowed. Contacts return ≤10 pairs and are advertised only while `READ_CONTACTS` is granted. `test_comms.py` 7 + `CommsPolicyTest` 3. |
| Do Not Disturb coordination | implemented-and-tested (local adapter), implemented-unverified (phone) | Local DND uses only detected `dunstctl`; absent daemon → manual guidance, never a fake toggle. Phone DND requires user opt-in + notification-policy access, keeps the restore timer and restores the previous filter. `test_dnd.py` 5. |
| Bluetooth output audio | implemented-and-tested (adapter) | `audio.py` lists paired/connected BlueZ devices and PipeWire/PulseAudio sinks and switches only to a listed sink via argv `pactl set-default-sink`. Output only; it never pairs, trusts or records, and is not a microphone. `test_audio.py` 4. No headset/PipeWire here. |
| Desktop/Android UI | implemented-unverified | New `PhonePage.qml` and `NetworkPage.qml`, DND controls in `PrivacyPage.qml`, Android Phone tab and DND switches. QML was not executed (no Qt runtime); Android compiles and the JVM suite passes. |

### Checks run for this pass

Daemon suite **224 passed** (`.venv/bin/python -m pytest -q daemon/tests --disable-warnings`).
Android `:app:testDebugUnitTest` **60 tests, 0 failures**; `CommsPolicyTest` 3 cases. No phone,
emulator, session bus, Qt/Quickshell runtime, NetworkManager, PipeWire or BlueZ is available here.

## 2026-12-05 — Master-correction audit: privacy, pairing, sharing, D-Bus (published as v0.1.0-test.7)

Branch `Grok`, on top of the published `v0.1.0-test.6` (`ee93803`) and the media/activity work.
This pass followed `continuity_master_correction_prompt.md` and fixed the Phase 2 defects it names.
It is published as the prerelease `v0.1.0-test.7` from `aef19e6` (tag target), with five assets:
debug APK, AppImage, release notes, validation report and SHA256SUMS. Every uploaded GitHub
sha256 digest matches the local artifact. No GitHub Actions run was made for this tag.

| Fix | Commit | Status | Evidence |
|---|---|---|---|
| Android clipboard integrity and privacy | `670a65f` | implemented-and-tested (JVM) | `ClipboardPolicy` validates `kind`, field types, UTF-8 size (1 MiB), SHA-256, direction, privacy mode and the sensitive flag **before** `setPrimaryClip`. Outgoing pushes honour the platform `EXTRA_IS_SENSITIVE` flag and `clipboardAllowSensitive`; incoming sensitive writes set that flag. The digest of the last applied/sent text suppresses an echo, and no clipboard text reaches logs/status. 7 JVM cases in `ClipboardPolicyTest`. Real Android clipboard/provider behaviour still needs a device. |
| Pairing, trust and reconnect | `670a65f` | implemented-and-tested (JVM) | SAS success now pins the authenticated desktop fingerprint (not the optional typed field), remembers host/port only after authentication, keeps one endpoint pin per trusted desktop and supports multiple desktops. `ACTION_CONNECT` no longer erases a pin before authentication; duplicate connects are rejected. A `BOOT_COMPLETED` receiver resumes only an existing trusted target/pin. 5 cases in `TrustRecordsTest`, plus the existing `ReconnectPolicyTest`. Real reboot/Wi-Fi change behaviour is unverified. |
| Android share sheet and pairing deep links | `670a65f` | implemented-unverified | `ACTION_SEND` and `ACTION_SEND_MULTIPLE` are parsed into a confirmation card with the connected destination; each content URI goes through the existing chunked transfer with progress (bytes/percent), failure and a Cancel action. `continuity://pair?host=…&port=…&fpr=…` is validated and prefills a confirmation card; it cannot bypass the SAS handshake. Compiles, 52 JVM tests pass; no device run yet. |
| Android notification privacy and reply routing | `670a65f` | implemented-unverified | Secret notifications are never recovered; private notifications are redacted before serialization unless `notificationsIncludeSensitive` is on; own-package notifications are skipped. Replies accept only the exact `a<index>` action that carries a RemoteInput — no fallback to another conversation. 4 JVM cases in `NotificationPolicyTest`; the listener itself needs a device. |
| Qt file-dialog paths | `8b8ffe4` | implemented-unverified | `FileDialog.selectedFiles` URLs are decoded to local paths (spaces/Unicode included), multi-select sends one command per file, and `QtQuick.Dialogs` is imported explicitly. QML was not executed (no Qt runtime here). |
| Session D-Bus | `1eefda4` | implemented-unverified | `io.continuity.Daemon` at `/io/continuity/Daemon` exposes read-only JSON methods `Snapshot`, `Devices`, `Transfers`, `Clipboard`, `Dex`, `Privacy`, `Diagnostics` and a `Changed` signal. No mutation path. Without a session bus or `dbus-fast`, `snapshot.dbus.available=false` records the reason and startup continues (`test_dbus.py`, 2 cases). This VM has no `dbus-daemon`, so a live bus round-trip is unverified. |
| Daemon clipboard write result | `337105b` | implemented-and-tested | `write_local` now returns the clipboard tool's exit status instead of `true` merely because the command was invoked; `test_features.py` covers both `true` and non-zero (`false`). |

### Checks run for this pass

Daemon suite **172 passed** (`.venv/bin/python -m pytest daemon/tests -q`). Android
`:app:testDebugUnitTest` **52 tests, 0 failures/0 skipped**, `:app:assembleDebug` **BUILD SUCCESSFUL**,
and `:app:lintDebug` **0 errors, 14 warnings** (dependency/icon warnings plus the intentional
custom `X509TrustManager` used with pinned-fingerprint authentication). APK **29,487,879 B**,
sha256 `f85c87fb…` (debug-signed).

**Emulator blocked:** an API 33 x86_64 AVD was created, but this host has no `/dev/kvm` and the
emulator binary cannot load `libX11.so.6`; no emulator boot, install or UI test was performed.
`dbus-daemon`/`gdbus` are also absent, so the D-Bus service is code-reviewed and unit-tested only.

Published assets (verified by GitHub's sha256 digest):
`continuity-android-debug.apk` 29,487,879 B `f85c87fb…`; `continuity-linux-x86_64.AppImage`
137,828,856 B `7a98f372…`; `SHA256SUMS`; release notes; validation report. The AppImage was
built from the pinned CPython/PySide6, its extracted `AppRun --self-test` passed, and 321 ELFs
were scanned at glibc 2.34 / GLIBCXX 3.4.29 / CXXABI 1.3.13 with no OpenSSL.

Still missing after this pass: folder sync, camera capture/document scan, calls/SMS/contacts,
second-screen output, webcam/mic, hotspot and Universal Control. They remain `not-implemented` or
`blocked` with exact reasons in `docs/feature-matrix.md`; no fake handlers were added.

## 2026-12-04 — Media metadata/control and the local activity shelf (unreleased)

Branch `Grok`, on top of the published `v0.1.0-test.6` (`ee93803`). Code and tests are in
`0b52fe3`, with the media reply-type fix in `0c28310`; this entry and the documentation record
follow them. Nothing was pushed, tagged or published in this pass.

| Feature / fix | Commit | Status | Evidence |
|---|---|---|---|
| Media metadata and transport control | `0b52fe3`, `0c28310` | implemented-unverified | `daemon/continuityd/media.py` validates `media.state` (non-empty package, real boolean `playing`, bounded title/artist/album, integer positions, filtered action list) and attributes it to the authenticated fingerprint in `devices[].media`. `media.command` is restricted to `play`, `pause`, `play_pause`, `next`, `previous`, `stop` before a session is touched, and is refused when the peer did not advertise `media.control`. Android reads the real active `MediaSession` through `MediaSessionManager`/`MediaController` and executes commands through `TransportControls`; a missing notification grant or no active session reports unavailable instead of faking playback. `media_enabled` and the pausable `media` feature gate both directions. Tests: 10 daemon functions / 18 cases (`test_media.py`) and 3 JVM cases (`MediaBridgeTest`). A real phone session is still unverified |
| Local activity shelf | `0b52fe3` | implemented-and-tested (daemon) | `history_enabled` and `history_retention_days` previously had no implementation. `daemon/continuityd/history.py` stores metadata-only rows (file name/size/peer/result, link, clipboard direction + character count) in a 0600 atomically-written JSON file, updates a transfer row in place by id, trims by retention and a 200-row cap on every write/read, and keeps nothing when disabled. Clipboard text and notification bodies are never recorded; the old `clipboard.updated` preview field was removed so content no longer leaves the service. Exposed by IPC `history.list`/`history.clear`, `continuityctl history [--clear]`, a new Qt `ActivityPage.qml`, and the snapshot. Tests: `test_activity.py`, 8 functions incl. restart persistence, malformed file and IPC |
| Capability advertisement tells the truth | `0b52fe3` | implemented-and-tested | `advertised_capabilities()` advertised `sync.folders` whenever the old `sync_folders` setting was non-empty even though both sync handlers answer `capability.denied`. It is no longer advertised; media capabilities appear only when media is enabled. Regression test added to `test_binding.py` and `test_media.py` |
| Supervision task retention and CLI exit codes | `0b52fe3` | implemented-and-tested | The fire-and-forget `_supervise()` task created by an outbound connect was not retained, so asyncio's weak reference could let it disappear; it is now held in `_background` and cancelled/awaited on shutdown. `continuityctl` raised `SystemExit` for a missing socket, contradicting the documented exit code 2; transport failures now return 2 (including `events` and `diagnostics`), while structured daemon errors remain 1 |

### Checks run for this pass

Daemon suite **169 passed** (140 before; +10 media, +8 activity shelf functions, +parametrised
media rejection cases). Android `:app:testDebugUnitTest` **36 tests, 0 failures/0 skipped** (33
before; `MediaBridgeTest` adds 3) and `:app:assembleDebug` **BUILD SUCCESSFUL**, APK
**29,390,919 B** (debug-signed), rebuilt after the `media.result` reply mapping fix (`0c28310`). Theme files were not touched. The Qt Activity page and the media
controls in `DevicesPage.qml`/the Quickshell panel were authored but **not executed**: this host has
no Qt 6 runtime, no Quickshell and no Hyprland session. A real MediaSession and the Android media
permission path need the phone.

Still missing from the goal application after this pass: folder sync, desktop-triggered camera
capture/document scan, call/SMS bridging and second-screen output. The session D-Bus service was
added in the 2026-12-05 entry above; the other gaps remain recorded as not-implemented/blocked in
`docs/feature-matrix.md`, with no fake handlers.

## 2026-12-04 — Trusted endpoint refresh (published as v0.1.0-test.6)

The periodic discovery loop existed, but a trusted peer that came back at a new address was still
contacted at the stale remembered host/port: `on_discovered_peers()` checked only the advertised
fingerprint and then reused the old target, and the fingerprint field is off by default. This entry
is on branch `Grok`, on top of the published `v0.1.0-test.5` (tag `11ab786`), and is published as
`v0.1.0-test.6` from `ee93803`.

| Fix | Commit | Status | Evidence |
|---|---|---|---|
| Advertised endpoints are untrusted candidates | `b7760e9` | implemented-and-tested (daemon, loopback TLS) | A discovered IPv4/IPv6 address and port may move the reconnect target only when the advertised fingerprint exactly and fully matches a non-revoked trust-store entry. Name/device-id matches, missing or different fingerprints, revoked/unknown peers and malformed values change nothing; no advertisement can create trust |
| Pinned handshake is the only proof | `b7760e9` | implemented-and-tested (daemon, loopback TLS) | The candidate is recorded with `endpoint.verified=false` and `source=discovery`; `connect(expected_fingerprint=…)` must complete the pinned TLS handshake before the endpoint is remembered or the device is shown connected. A failed candidate is dropped (`reconnect.endpoint_rejected`) and the last authenticated endpoint is retried inside the same bounded, jittered series |
| Endpoint input validation and one loop per peer | `b7760e9` | implemented-and-tested | Addresses are normalised as IPv4/IPv6 literals (zone ids kept for IPv6), host names/whitespace/out-of-range octets/unspecified addresses are rejected, ports must be integers (or all-digit strings) in 1–65535, and a poisoned advertisement is ignored rather than falling back. Repeated and concurrent advertisements start exactly one reconnect loop; cancellation and shutdown still cancel the single task |
| Privacy default made explicit | `b7760e9` | implemented-and-tested (documented) | `discovery_broadcast_fingerprint` remains **false** by default. A stable fingerprint in mDNS is a trackable identifier on every network; without the flag a moved peer is not rediscovered and the last authenticated endpoint is reused. README, `docs/install.md` and the feature matrix now say this, and the setting's comment explains the trade-off |

### Checks run for this pass

Daemon suite **140 passed** (22 new in `daemon/tests/test_endpoint_refresh.py`: same address, new
IPv4, new IPv6, new port, fingerprint mismatch, revoked, unknown, invalid endpoints, concurrent
advertisements, wrong-fingerprint TLS rejection, failed candidate, successful pinned update and
single-loop counts). Android `:app:testDebugUnitTest` **33 tests, 0 failures** and
`:app:assembleDebug` **BUILD SUCCESSFUL**. Theme drift check clean; release verifier, AppImage
scanner (11 fail-closed cases) and browser-extension installer tests pass; desktop entries and
`scripts/tests/test_build_arch_distrobox.sh` pass. No real second host, so live mDNS and an actual
phone IP change stay unverified.

### Published as v0.1.0-test.6

CI [47307507009](https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/47307507009) on
`ee93803` is green and every job was checked individually: `python`, `android`, `linux`,
`arch-makepkg` and `appimage-images` all **success** with no failed step. The dispatch-only release
run [47308029505](https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/47308029505)
built the candidate, ran `tools/verify_release.py --local --expect-commit ee93803`, published and
re-verified the tag: **build success, publish success**.

Tag `v0.1.0-test.6` -> `ee93803`, pre-release with 9 assets: AppImage 136,833,528 B `a1a7cbae…`;
APK 29,219,163 B `abf03d56…` (debug-signed); Arch `continuity-0.1.0.test.6-1-x86_64` 85,042 B
`62b70510…` (genuine `makepkg`, `pacman -U` installed in the Arch container); portable 165,345 B
`044c0510…`; desktop 319 B `1089105b…`; plus BUILD-MANIFEST (commit `ee93803`), notes, validation
report and SHA256SUMS. `main` is untouched; test.1–test.5 are unchanged.

Independent check in this VM: all 8 files downloaded from the release and `sha256sum -c SHA256SUMS`
**OK**; `tools/verify_release.py --local --expect-commit ee93803` reported **16 PASS, 1 FAIL**. The
single FAIL is the AppImage self-test, which still cannot start here because `libglib-2.0.so.0` is
absent and `sudo` is blocked by `no_new_privs`; it passed in the publish job on the same bytes (the
publish job refuses to publish if it fails). `packaging/PKGBUILD` now pins `0.1.0.test6` to the
tag archive sha256 `034bf42d…` (445,536 B, measured from the tag URL), and the documentation record
commit follows the tag.

## 2026-12-03 — Android 15 edge-to-edge and the Arch/Hyprland release recipe

The user asked to confirm the app is built for Android 15 and the Linux client for Arch/Hyprland.
Android already compiled and targeted API 35; the Arch recipe and the edge-to-edge handling did not
hold up.

| Fix | Status | Evidence |
|---|---|---|
| Android 15 edge-to-edge insets | implemented-and-tested (build + JVM) | `targetSdk = 35` makes API 35 draw the app behind the status and gesture bars, and the custom `topBar` Column in `MainActivity` had no inset handling, so the title and tabs would sit under the status bar on Android 15. `enableEdgeToEdge()` is now called explicitly (so API 33/34 match) and the app bar is padded with `WindowInsets.statusBars`; the content column keeps `Scaffold`'s insets. No native code is shipped, so the 16 KB page-size requirement does not apply |
| Arch recipe moved to the published tag | implemented-and-tested (generated recipe) | `packaging/PKGBUILD` still pinned `pkgver=0.1.0.test2` and sourced the v0.1.0-test.2 archive, so a `makepkg -sfC` from the repo built the superseded tag. It now pins `0.1.0.test5` / `v0.1.0-test.5` with the measured archive sha256 (`4a5971bd…`, 431353 B) |
| Arch/Hyprland runtime dependencies | implemented-and-tested (recipe) | The recipe depended on `qt6-declarative` but not `qt6-wayland`, and neither Wayland clipboard nor notifications had a provider, so a fresh Arch install had no clipboard backend and no desktop notifications. `depends` now adds `qt6-wayland`, `wl-clipboard` and `libnotify`; `xclip` is an optdepend for X11 sessions |
| Candidate recipe no longer hardcodes a tag | implemented-and-tested (generated recipe) | `scripts/prepare-candidate-pkgbuild.sh`, `scripts/build-arch-distrobox.sh` and both workflows matched the literal `v0.1.0-test.2` marker; the script now rewrites `_srcdir_name` by pattern and every guard refuses any remaining `refs/tags/` source, so the recipe can be bumped without breaking candidate builds |
| Hyprland desktop note and window rules | implemented-unverified (no Hyprland session here) | `docs/install.md` documents the Qt Wayland plugin, `wl-clipboard`/`libnotify`, and optional float/size/center `windowrulev2` rules; `packaging/continuity.desktop` gained `StartupWMClass=continuity` so the app matches those rules |

### Checks run for this pass

Android `:app:testDebugUnitTest` (33 tests, 0 failures) and `:app:assembleDebug` on the changed
`MainActivity`; `scripts/prepare-candidate-pkgbuild.sh` run against a temp dir to confirm the
generated recipe carries no tag archive; `scripts/validate-desktop-entries.py` after the
`StartupWMClass` addition; `bash -n` on the edited scripts. No Arch container or Hyprland session is
available in this VM, so the makepkg build and the live window rules stay unverified here (CI runs
`arch-makepkg` on the pushed commit).

## 2026-12-03 — Audit pass: dead settings wired, policy gaps closed

Branch `Grok`, on top of the four post-test.4 review fixes. This pass looked for settings and
policy surfaces that existed but were never read, plus the remaining leak found while re-reading
discovery and the Android listener.

| Fix | Commit | Status | Evidence |
|---|---|---|---|
| Paused features are enforced | `511517f` | implemented-and-tested (daemon) | `paused_features` was accepted, stored and shown in the snapshot but no gate consulted it, so pausing clipboard, notifications or files did nothing. Every gate now calls `Settings.feature_allowed`, `privacy.set` rejects unknown names (and non-lists), and duplicates are collapsed. 4 tests |
| Clipboard auto-clear and push loop suppression | `511517f` | implemented-and-tested (daemon) | `clipboard_auto_clear_s` was never read: forwarded and received sensitive text now schedules a local clear, skips clearing if newer content arrived, and 0 disables it. `push_local` now records the digest it sent (previously only inbound text did), so the phone echoing a pushed item is suppressed instead of bouncing it back. 3 tests |
| Notification retention applied | `511517f` | implemented-and-tested (daemon) | `notifications_retention_days` had no effect because `trim()` was never called; it now runs on every post and snapshot. Test ages an item three days with a one-day retention |
| `settings.set` validates types and bounds | `511517f` | implemented-and-tested | `setattr` accepted any JSON: `notifications_enabled: "false"` is a truthy string and silently enabled mirroring. Values are now checked against the existing field type, integer settings honour documented bounds, lists must be lists of strings, and the unimplemented `verification_code_handoff` flag is refused instead of stored. 2 tests |
| Discovery restart closes the previous Zeroconf instance | `511517f` | implemented-and-tested (unit) | `start()` cancelled the periodic browser but overwrote `_azc`, leaking a live advertisement socket. A restart now unregisters and closes it first; the test starts twice and asserts the first instance is closed and the second registered |
| Daemon shutdown awaits cancelled reconnect loops | `511517f` | implemented-and-tested (unit) | Tasks were cancelled but never gathered, so shutdown could leave a pending task error behind. `stop()` now gathers them |
| Android dismissal events obey privacy gates | `511517f` | implemented-unverified (Android) | `onNotificationRemoved` sent every dismissal key even with mirroring disabled, privacy mode on, or for our own package. It now applies the same gates as `onNotificationPosted`. JVM tests cannot exercise a `NotificationListenerService` here; device check outstanding |

### Checks run for this pass

Daemon suite **118 passed** (`test_privacy_and_settings.py` adds 10). Android
`:app:testDebugUnitTest` **33 tests, 0 failures**, `BUILD SUCCESSFUL` in 2m29s. Theme drift check
clean. Release tooling fixtures pass: `test_verify_release.py`, `test_check_appimage_glibc.py`
(11 fail-closed cases) and `test_browser_extension_install.py`.

### Published as v0.1.0-test.5

CI [47063693444](https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/47063693444) on
`11ab786` is green (python, android, linux, arch-makepkg, appimage-images). The dispatch-only release
run [47064151163](https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/47064151163)
built the candidate, ran `tools/verify_release.py --local --expect-commit 11ab786`, published the
pre-release and ran the published-tag verifier: **build success, publish success**. Both jobs ran on
the exact commit the tag points at.

Tag `v0.1.0-test.5` -> `11ab786`, pre-release with 9 assets:
AppImage 136,833,528 B `b561192e…`; APK 29,219,163 B `dcf59b95…` (debug-signed); Arch
`continuity-0.1.0.test.5-1` 82,150 B `95429a57…` (makepkg, installed and checked in the Arch
container); portable 161,671 B `8e3c7c89…`; desktop 208 B `c77eb75d…`; plus BUILD-MANIFEST, notes,
validation report and SHA256SUMS. `main` is untouched and test.1–test.4 are unchanged.

Independent local verifier on the published tag: **17 PASS, 1 FAIL**. Every content check passes
(SHA256SUMS, manifest commit, AppImage extract/ELF/host paths, APK v2 signature, Arch metadata,
portable layout, report hashes). The one FAIL is the AppImage self-test, which cannot start in this
cloud VM because `libglib-2.0.so.0` is absent and `sudo` is blocked by `no_new_privs`; it passed in
the publish job on the same bytes. That is recorded as an environment limitation, not a pass.
Symbol scan of the published test.5 AppImage: **312 inspected, 0 failed** — GLIBC 2.34, GLIBCXX
3.4.29, CXXABI 1.3.13, no OPENSSL.

Still unimplemented and now recorded as such rather than silently accepted: verification-code
handoff, media control, camera, folder sync, DeX on Android. The `history_enabled` and
`history_retention_days` settings remain unused; they are not exposed through `settings.set`, and
the transfer history is in-memory only.

## 2026-11-27 — Post-test.4 review pass: four remaining findings fixed

Branch `Grok`, four code commits on top of `06b98c8`. No tag was moved and no release was published;
`v0.1.0-test.4` and all older tags/assets are untouched.

| Fix | Commit | Status | Evidence |
|---|---|---|---|
| Periodic discovery drives the reconnect re-arm | `d7772da` | implemented-and-tested (unit) | `Discovery` owns one periodic browse task (30 s while a session/reconnect series is active, 120 s idle), cancelled on restart and `stop()`. IPv4/IPv6 addresses are decoded by length, not `inet_ntoa`. `test_periodic_discovery.py`: 8 tests incl. exhausted-trusted re-arm, untrusted/revoked/unknown rejection, duplicate-start single task, clean shutdown, 16-byte IPv6 capture. Full daemon suite **107 passed**. No live mDNS host, so live multicast remains unverified |
| ELF scanner fails closed per file | `4f06979` | implemented-and-tested | Missing readelf, timeout, non-zero exit, empty output with `.gnu.version*` sections, unparseable output and declared-but-unparsed entries each FAIL with the file path; only fully inspected files contribute to floors. 11 test cases. Real `v0.1.0-test.4` AppImage (`f8cbad51…`): **312 inspected, 0 failed**, GLIBC 2.34, GLIBCXX 3.4.29, CXXABI 1.3.13, no OPENSSL |
| Verifier rejects duplicates | `9c4a960` | implemented-and-tested | Duplicate asset names fail before any download; a duplicate `SHA256SUMS` entry fails on the second line instead of overwriting. Tests also cover missing/extra files, `..`/absolute names, malformed manifest JSON, commit mismatch and checksum mismatch; `main()` exits 1 on the duplicate-sums fixture |
| Desktop target validation + migration idempotency | `b68d453` | implemented-and-tested (JVM) | `DesktopTarget` rejects leftover brackets, whitespace and colon-containing hosts that are not strict IPv6 literals; host-only IPv6 is accepted only via `fromParts`, documented in KDoc. Migration moved behind a fakeable preference surface. Android **33 JVM tests, 0 failures**, `testDebugUnitTest BUILD SUCCESSFUL` in 2m03s; the migration suites prove the second read does not re-run/write migration, the legacy key is gone, and trust/fingerprint keys are untouched |

### v0.1.0-test.5 candidate prepared, not published

Branch CI [45935541196](https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/45935541196)
on `e20ea15`: `python`, `android`, `linux`, `arch-makepkg` and `appimage-images` all **success**.
The dispatch-only release-candidate run
[45936221210](https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/45936221210)
built the candidate, ran `scripts/assemble-release.py` (which invokes `tools/verify_release.py`) and
**skipped publish** because `confirm` was empty. The first dispatch, run 45935815320, failed before
any build artifact was produced because Maven Central returned HTTP 429 while resolving the Kotlin
Gradle plugin; it was retried, not worked around. **No `v0.1.0-test.5` tag or release exists.**

Candidate assets (artifact 147,315,998 B): AppImage 136,677,880 B `314801a6…`; APK 29,219,163 B
`de9eb0fa…` (debug-signed); Arch `continuity-0.1.0.test.5-1` 80,512 B `c2f2c552…`; portable 158,639 B
`d595e698…`; desktop 208 B `c77eb75d…`. A second, independent local
`tools/verify_release.py --local --expect-commit e20ea15` reported **16 PASS, 1 FAIL**: every content
check passed, but the AppImage self-test could not load `libglib-2.0.so.0` in this VM (no system Qt
runtime, and sudo is blocked by `no_new_privs`). The same self-test passed in the CI build and
`linux` jobs. The local symbol scan of the candidate AppImage was **312 inspected, 0 failed**: GLIBC
2.34, GLIBCXX 3.4.29, CXXABI 1.3.13, no OPENSSL. Publication was waiting for explicit owner approval; that candidate was superseded by v0.1.0-test.5, published on 2026-12-03 (see the entry above).

Not verified (device/browser-bound, unchanged): real Mi 12 Wi-Fi/sleep-wake/IPv6 reconnect, the
`SharedPreferences` migration through a real Android `Context` (no Robolectric; the pure migration
is tested), a live Firefox/Zen session, and live mDNS between two hosts. Debian/RPM packaging still
has no infrastructure in this repo; nothing placeholder was produced.

## 2026-11-26 — v0.1.0-test.4 published

Tag `v0.1.0-test.4` -> `b96fccfa6fe4d2419eb6673c38d7d67cd89bbe7d`. Pre-release published
`2026-11-26T03:52:48Z`:
[release](https://github.com/Surz-Mulls/Connectivity-for-freebuff/releases/tag/v0.1.0-test.4).
`main` remains `3ee3a9c3…`. `FreeBuff` remains `fdc9842…`. Tags and assets for test.1, test.2 and
test.3 were not modified.

| Item | Status | Evidence |
|---|---|---|
| CI on the tagged commit | implemented-and-tested | [45750925326](https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/45750925326): python 99 passed, android, linux, arch-makepkg, appimage-images all success |
| Release build and publish | implemented-and-tested | [45751208542](https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/45751208542): build and publish success; `arch pkgver 0.1.0.test.4`; `verify-arch-install: ok (makepkg package, qml=qml6)` |
| Independent verifier | implemented-and-tested | Downloaded assets; `sha256sum -c SHA256SUMS` OK; `tools/verify_release.py --local` **0 FAIL, 0 WARN**. A second online verifier call hit GitHub 403 rate limit after the download and is not a content failure |
| Local unsigned release APK | implemented-and-tested | `assembleRelease` produced `app-release-unsigned.apk` (24,390,699 B, `586129aa…`). No production keystore exists, so it was not published |
| Local makepkg | blocked | This sandbox cannot `setgroups` or drop uid, and apt cannot install podman. The published Arch package is the CI `makepkg` build, not the local layout archive |
| Device journeys | implemented-unverified | No Mi 12 / Hyprland session in this run |

Published installable assets (SHA-256):

| Asset | Size | SHA-256 |
|---|---:|---|
| `continuity-android-debug.apk` | 29,202,779 | `2fbeef430d067deeac4bd063fb171143f987df426b8d8001e2d99611510bbf27` |
| `continuity-linux-x86_64.AppImage` | 136,673,784 | `f8cbad51c35a1fd2d7d42eb00e8064da897b9c647c78ef7a79112cc46972ac4c` |
| `continuity-0.1.0.test.4-1-x86_64.pkg.tar.zst` | 78,703 | `29e7eaad539b4cf87ee273815ea25ee557f95f777bac40174ffa731adf959bca` |
| `continuity-linux-x86_64-portable.tar.zst` | 154,519 | `42b948cc6a7d36f587ecc048ef60886d3f7c0ace14040937cd8a253cd790dc09` |
| `continuity.desktop` | 208 | `c77eb75d8a3138a4730920fc2271c57b5821f075ce5929f1307fee4193480914` |

The APK is debug-signed (v2, Android debug certificate), not production-signed, and was not installed
on a phone.

---

## 2026-11-21 — Post-release fix pass verification

Branch `Grok`, code head `4c3d97c210f0c9e8017d8b7a32742eac831ec70d`. CI run
[44881944727](https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/44881944727)
on that commit: `python`, `android`, `linux`, `arch-makepkg` and `appimage-images` all **success**.
Dispatch-only release-candidate dry build
[44882179185](https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/44882179185):
build **success**, publish **skipped**, candidate verifier **0 FAIL/0 WARN**. No tag or release
`v0.1.0-test.4` was created; `v0.1.0-test.3` remains at `d9bad85…`, and `main` remains
`3ee3a9c3…`.

Local evidence after all five fixes: daemon **99 passed**; Android **27 JVM tests, 0 failures**,
`lintDebug` and `assembleDebug` successful; theme drift check clean; browser-extension installer
test pass; `tools/verify_release.py v0.1.0-test.3` **0 FAIL/0 WARN** against the published assets;
simulated dead-host loop emitted `reconnect.gave_up` with `attempts=3` and stopped `offline`.

Not verified: real phone Wi-Fi/IPv6 reconnect, the Android `SharedPreferences` migration through a
real `Context`, a live Firefox/Zen session, and a real mDNS peer. These are recorded as
`implemented-unverified` in `STATUS.json`; no hardware claim is made.

## 2026-11-21 — Release verifier and symbol-floor hardening (fix 5)

`tools/verify_release.py` resolves the tag once in `main()` and passes the SHA into
`check_manifest`; there is no second `tag_commit()` call. GitHub asset names, `SHA256SUMS`
entries and manifest asset names are rejected if they contain `/`, `\\`, `..` or are not a plain
file name, before any join onto the download directory. `check_report` now scans every
`VALIDATION_REPORT_*.md`, not only the first.

`scripts/check-appimage-glibc.py` now scans four version families and enforces four documented
floors. Measured against the published `v0.1.0-test.3` image (312 ELF files): **GLIBC 2.34**,
**GLIBCXX 3.4.29**, **CXXABI 1.3.13**, no `OPENSSL_` symbols. Constants in
`scripts/build-appimage.sh`: `GLIBC_FLOOR=2.34`, `GLIBCXX_FLOOR=3.4.29`, `CXXABI_FLOOR=1.3.13`,
`OPENSSL_FLOOR=3.0.0`; the builder passes all four. README, `docs/install.md`,
`docs/PINNED_TOOLING.md` and the release-report template state the same floors.

Evidence: `.venv/bin/python -m pytest daemon/tests -q` -> **99 passed**; new
`scripts/tests/test_check_appimage_glibc.py` -> fixture `GLIBCXX_3.4.29` fails a 3.4.20 floor and
passes 3.4.29; new `scripts/tests/test_verify_release.py` -> unsafe names rejected, both reports
scanned, manifest commit checked; ShellCheck clean; `tools/verify_release.py v0.1.0-test.3` ->
**0 FAIL, 0 WARN** against the existing release. The four-family scanner was run against the
published image, not a fresh local build; a rebuild is left to CI.

## 2026-11-21 — Firefox/Zen native messaging (fix 4)

`manifest.json` declares the pinned Gecko ID `dev.continuity.handoff@continuity.local` under
`browser_specific_settings.gecko`. `install.sh` writes the Firefox/Zen host manifest to
`$HOME/.mozilla/native-messaging-hosts/dev.continuity.handoff.json` with
`allowed_extensions: [that ID]`; it deliberately does not reuse the Chromium key-derived ID or
`allowed_origins`. The Chromium-family manifests are unchanged. `uninstall.sh` removes the Firefox
manifest as well as the four Chromium manifests and the helper. The README documents the
`about:debugging` temporary-add-on path and notes that Firefox MV3 may use an event page instead of
the Chromium service worker.

Evidence: `python3 scripts/tests/test_browser_extension_install.py` -> **pass** (Firefox
`allowed_extensions` exact, Chromium allow-list unchanged, no key-derived ID in the Firefox file,
uninstall removes both); ShellCheck `-x -S warning` clean on install/uninstall; manifest JSON valid.
No Firefox/Zen browser session was available: native-messaging registration is tested, the browser
runtime remains **implemented-unverified**.

## 2026-11-21 — Structured desktop target, IPv6-safe (fix 3)

`Store` now persists `last_desktop_host` and `last_desktop_port` separately and exposes
`lastDesktopTarget`, `lastDesktopHost` and `lastDesktopPort`. `lastDesktopTarget` migrates the old
combined `last_desktop` string once, writes the split fields and removes the old key. Reads fall
back to the old string only when the split fields are absent. `ContinuityService` reconnects to the
structured target instead of `substringBeforeLast(":")`, and the connection form reads the split
fields. `DesktopTarget.parse` handles `[::1]:9`, bare `::1:9`, hostnames and IPv4; malformed values
are refused rather than guessed, and brackets are stripped before the address reaches a socket.

Evidence (JVM, no device): `./gradlew :app:testDebugUnitTest` -> **27 tests, 0 failures**,
`BUILD SUCCESSFUL` in 28s. The store migration itself was not exercised through an Android
`Context` (no Robolectric in this project); the pure parser and validation are unit-tested. Live
IPv6 reconnect remains **implemented-unverified**; no phone or IPv6 peer was available.

## 2026-11-21 — Desktop reconnect re-arms on trusted rediscovery (fix 2)

`DeviceManager.on_discovered_peers()` is wired to `Discovery.browse()` results. If a service
advertises the opt-in `fp` and it matches a trusted, non-revoked peer whose reconnect state is
`offline`/`idle` with no running task, one new bounded loop starts with attempt reset to 0. The
loop connects only to the address remembered from the authenticated session; mDNS cannot replace
that target. Untrusted/revoked peers, unknown peers and inbound-only sessions with no remembered
target are ignored. `discovery_broadcast_fingerprint` remains opt-in and off by default, so an
unidentified advertisement cannot re-arm anything.

Evidence: `.venv/bin/python -m pytest daemon/tests/test_reconnect.py -q` -> **8 passed** (new
trusted-rediscovery and untrusted/revoked tests; the existing dead-host test now also asserts the
emitted `reconnect.gave_up` event with `attempts=3`). No real mDNS peer or network was available; the
re-arm trigger itself is unit-tested, the live mDNS path remains **implemented-unverified**.

## 2026-11-21 — Android reconnect exhausts on TCP failure (fix 1)

`ContinuityService.scheduleReconnect()` now reserves the next attempt through
`ReconnectPolicy.reserveAttempt()` before scheduling it. The old code incremented only in
`attach()`'s `onClosed`, so a host that refused TCP connections retried forever. The explicit
user-initiated connect is not a retry; after it fails, retries 1..`maxAttempts` are attempted, then
`reconnect gave up after 10 attempts` is logged and nothing is scheduled until a user action or a
trusted session resets the counter.

Evidence (JVM, no device): `./gradlew :app:testDebugUnitTest` -> **23 tests, 0 failures**,
`BUILD SUCCESSFUL` in 2m21s. The new test reserves exactly `1..maxAttempts` and asserts the next
reservation is null. Real Wi-Fi/sleep-wake reconnect remains **implemented-unverified**; no phone
was available.

## 2026-11-16 — v0.1.0-test.3 published

Tag `v0.1.0-test.3` -> `d9bad85b587f84a1c417815630561fbec2f8a901`; release
[here](https://github.com/Surz-Mulls/Connectivity-for-freebuff/releases/tag/v0.1.0-test.3),
pre-release, published `2026-11-16T09:46:25Z`. `main` remains `3ee3a9c3…`; test.1/test.2 tags and
releases are unchanged. Full record: `docs/RELEASE_v0.1.0-test.3.md`.

| Item | Status | Evidence |
|---|---|---|
| W1 real local builds | implemented-and-tested | 97 Python tests; Android 22 JVM tests + lint + APK; Linux portable/AppImage built from pinned tools; self-test and spaced path passed. Real Distrobox still blocked (no root/daemon) |
| W2 glibc + other images | implemented-and-tested | floor 2.34 over 312 ELF files; builder fails above it; `appimage-images` on ubuntu:22.04 and archlinux:latest passed in run 43840044190 |
| W3 release workflow | implemented-and-tested | dry build 43840458415; publish run 43841944574 build+publish success; manifest commit checked against tag |
| W4 corrections/docs | implemented-and-tested | correction banners, unapplied old-release notice, generated notes/report; published report attached |
| W5 extension ID | implemented-and-tested (installer) | pinned key -> `pocpmobopjgeddenbhlieogenkjfldjn`; no placeholder; browser runtime unverified |
| W6 re-checks | implemented-and-tested | mDNS fingerprint off by default; neutral packager; unused `dbus-next` removed; 0.0.0.0 documented |
| W7 toolchain pins | implemented-and-tested | JDK SHA pinned; Google rotated the cmdline-tools ZIP and CI failed closed; digest updated to `2d2d508…` and CI green |

CI on the released commit: [43840044190](https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/43840044190)
(`python`, `android`, `linux`, `arch-makepkg`, `appimage-images` all success). Release run:
[43841944574](https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/43841944574)
(build success in 4m24s, publish success in 1m5s). Published verifier: **0 FAIL, 0 WARN**.

Arch package `continuity-0.1.0.test3-1-x86_64.pkg.tar.zst` (78,300 B,
`43ab03e7…`) contains `.PKGINFO/.BUILDINFO/.MTREE`; `pacman -U` installed it and
`verify-arch-install: ok (qml=qml6)`. AppImage is `ba5153b4…` (136,673,784 B, glibc 2.34); APK is
`090297a4…` (29,202,779 B, debug-signed).

## 2026-11-15 — C3 pin appimagetool and CPython

Parent: `7b9fe64bc2b3a72cba8c482f3e69713df1b85e6c`.

C1 CI on that parent: [run 43712106056](https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/43712106056).
python success (the job log's pytest line is the suite of 95), android success,
linux success (the non-ELF step ran, then the AppImage self-test passed),
arch-makepkg success. Sync of `fdc9842` onto Grok was
[run 43711905315](https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/43711905315),
also all four jobs success.

This commit stops copying `python3.12` from `PATH`. The image gets
python-build-standalone `cpython-3.12.16+20261110` (`c2f87d4b…c12e99`), and
appimagetool 1.9.0 is pinned to `46fdd785…083d1` (measured here 2026-11-15;
details in `docs/PINNED_TOOLING.md`). A mismatched download exits before the
file is executed.

Local, not CI: `bash scripts/tests/test_appimage_elf_guard.sh` and
`bash scripts/tests/test_appimage_tool_pin.sh` both exited 0 after the builder
exited 1 with the expected message. ShellCheck 0.10.0 `-x -S warning` was clean.
The good-path image that contains this CPython is **implemented-unverified**
until this commit's linux job is read. Interpreter GLIBC symbols stop at 2.17;
PySide6's own libraries are not covered by that number.

## 2026-11-15 — C1 AppImage interpreter must be ELF

Parent of this commit: `fdc98423cba77b1d457efd6fd99f67c2cd935823` (Grok fast-forwarded
to FreeBuff; that sync's CI is run 43711905315, still in progress when this was written).

`scripts/build-appimage.sh` now refuses a `python3.12` that is not an ELF file,
requires every file in the image's `usr/bin` to be ELF, and fails if launcher
text contains `/opt/freestyle`, `/home/` or `/root/`.

Local evidence, not CI: `bash scripts/tests/test_appimage_elf_guard.sh` printed
`elf-guard rejected a non-ELF python3.12 (exit 1)`. ShellCheck 0.10.0
`-x -S warning` on `scripts/build-appimage.sh` and the new test was clean.
The good-path AppImage build is **implemented-unverified** until this commit's
linux job is read. The published v0.1.0-test.1 and v0.1.0-test.2 AppImages
are unchanged and still contain the wrapper defect.

## 2026-11-11 — makepkg of the Grok commit actually ran

[Run 42949932184](https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/42949932184)
on `6cbbf4123b0d8e942caf21d8ad6af0ca1d7444ba` is the one that counts.

- `arch-makepkg`: **success**. Log shows `Finished making: continuity 0.1.0.test2-1`,
  source `continuity-candidate.tar.gz` for that commit (not the v0.1.0-test.2 tag),
  `verify-arch-install: ok (makepkg package, qml=qml6)`, and an uploaded
  `continuity-0.1.0.test2-1-x86_64.pkg.tar.zst` (78081 bytes) containing
  `.PKGINFO`, `.BUILDINFO` and `.MTREE`. `libfakeroot` printed
  `payload not recognized` and the build still finished under fakeroot 1.37.2.
- python: **95 passed**. linux: desktop validation and AppImage self-test passed,
  including a path with spaces. android: `testDebugUnitTest` and `assembleDebug`
  `BUILD SUCCESSFUL`. The log still does not print a numeric Android count;
  the tree has 22 `@Test` methods.
- Earlier Grok runs do not count as makepkg: 42949083052 never started the
  recipe (`docker run` without `-i`), and 42949506073 stopped at git
  "dubious ownership" after installing packages.
- Device journeys remain **implemented-unverified** or **blocked**. No phone,
  Hyprland, or Arch desktop was used. The published `v0.1.0-test.2` release
  was not modified. Its Arch asset is still the manual archive.

## 2026-11-11 — Grok pushed; first arch job was a false green

[Run 42949083052](https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/42949083052)
on `6827818` finished green, but `arch-makepkg` did not build a package.
`docker run` was missing `-i`, so the container's `bash -s` read an empty
stdin, exited 0, and the artifact upload only warned that no
`.pkg.tar.zst` was present. That run is **not** a makepkg result.
Python on that run: **95 passed**. Linux desktop validation and the
AppImage self-test, including a path with spaces, passed. Android
`testDebugUnitTest` and `assembleDebug` were `BUILD SUCCESSFUL`; the log
did not print a numeric test count.

The follow-up gives `docker run` stdin and fails the job if the host has
no package. Genuine makepkg remains **implemented-unverified** until a
later run's log shows `makepkg` output and an uploaded package.

## 2026-11-09 — Grok review fixes (release still untouched)

Branch `Grok` is cut from `FreeBuff` `36c46a3efc09e828b320b576f6176cecdf098916`.
`main`, `FreeBuff`, and the published `v0.1.0-test.2` release are not modified.

- Python: `python -m pytest daemon/tests -q` from the repo root and
  `python -m pytest -q` from `daemon/` both passed **95** tests
  (2026-11-09, local CPython 3.12). `python -m continuityd.cli --help` and
  `continuityd --help` both succeeded. This is not a GitHub Actions result.
- Linux CI installs `desktop-file-utils`, `file`, `curl`, `ca-certificates`,
  `libfuse2t64` and `zstd` explicitly. Application `.desktop` files are validated
  with `desktop-file-validate`. A missing tool fails the build. The Dolphin file
  stays a KDE `Type=Service` template; desktop-file-utils rejects that type, so
  it is checked as a template rather than claimed to pass the freedesktop validator.
- Distrobox remains optional. The project mount is set only on `distrobox create`.
  `distrobox enter` is not passed `--volume`. An existing container without the
  mount is not deleted; the script prints recovery steps and exits.
- `packaging/PKGBUILD` stays pinned to the `v0.1.0-test.2` tag archive and its
  measured SHA-256. Candidate builds use `scripts/prepare-candidate-pkgbuild.sh`,
  which `git archive`s `HEAD` and refuses a recipe that still points at the tag.
- makepkg itself was **not** executed in this environment (no Docker, no Distrobox,
  privilege drop blocked). The `arch-makepkg` CI job is what has to prove it.
- Device journeys stay **implemented-unverified** or **blocked**. Nothing here was
  run on a Mi 12, HyperOS, Hyprland, Quickshell, Dolphin, or an Arch desktop.

## 2026-11-08 — post-release repair (branch `Grok`, release not mutated)

v0.1.0-test.2 **is published** (2026-11-05T06:20:42Z, tag `8db808a7c70513f545f1eb8656579911ce4c59b1`).
The previous `STATUS.json` still said it was unpublished; that file was wrong, not the release.

- CI on the tag was red: `python -m pytest daemon/tests` could not import `tests.test_transfer_policy`
  (pytest importlib mode from the repo root), and the linux job died because `desktop-file-validate`
  was not installed. Both are fixed on `Grok`. Tests were not deleted or weakened.
- Published asset ledger (re-downloaded, `sha256sum`, matches GitHub digests and `SHA256SUMS`):
  APK `3c4f37cf…8406` (same as the old report), AppImage `91de5e55…75f4`, manual Arch archive
  `8b4248b2…24cd`, portable `57a89e3e…269c`. The Linux mismatch is a publish-time rebuild
  (`builddate` 2026-11-05T06:19:30Z), not a corrupt APK. The published `.pkg.tar.zst` is **not**
  makepkg output (no `.BUILDINFO` / `.MTREE`).
- `packaging/PKGBUILD` now sources the v0.1.0-test.2 tag archive with sha256
  `aa817ab138cca16efecb15f59def0cfe59845fad852c0e989b015f69ed1e3698`.
  `scripts/build-arch-distrobox.sh` bind-mounts the repo at `/mnt/continuity-src`, always installs
  the build packages, and treats verify failures as fatal. CI job `arch-makepkg` runs `makepkg`
  in a clean `archlinux` container. The manual archive from `scripts/package-linux.sh` stays a
  separate artifact.
- Hardware, recorded only at the level of evidence:
  - B01–B07: **implemented-unverified**, device runs **blocked** (no Mi 12 / HyperOS here).
  - Wi-Fi reconnect and sleep/wake: **implemented-unverified** (policy unit tests only).
  - Notification reply and dismissal: **implemented-unverified**.
  - Quickshell and Dolphin on Hyprland: **implemented-unverified**, live session **blocked**.
  - AppImage on Arch from a path with spaces: **not run on Arch**.
  - KDE Connect remote-input baseline: **blocked**.
  - DeX journeys: **implemented-unverified**; native desktop mode on Android 15: **not-implemented**.
- No tag, no release asset, and no edit to `main` or the existing release.

## 2026-11-04 — continuation pass (v0.1.0-test.2 candidate, NOT published)

- **Automatic reconnect implemented** (§A): desktop `DeviceManager` bounded-backoff loop with
  jitter/reset/offline honesty + `ReconnectPolicy`/`ReconnectState` (tests in `test_reconnect.py`);
  Android side `ReconnectPolicy.kt` + schedule/reset/cancel in `ContinuityService` (5 JVM tests).
- Phase-0 §1 audit fixed: notification relay actually wired (`notify.action` reply/dismiss,
  secret-visibility redaction, own-package skip), `staging.setReadable(false,false)` removed,
  peer-validated-before-destructive finalisation, Android/Python pre-approval reservations, cap
  incl. pending, required `file.done` digest, per-transfer lock around finalisation, staging
  startup/shutdown cleanup, fail-closed `_same_uid`, constant-time token compare, real daemon
  shutdown path, CLI exit codes + unwrapped `--json` schema (docs/cli-schema.md), DeX honest
  capabilities + explicit serial choice, measured Android network/foreground/clipboard result,
  single canonical AppImage pipeline (fatal on failure, clean-checkout venv, pinned tool,
  measured-hash record), stale v1 labels fixed, fresh APK + 3 Linux assets rebuilt (see
  docs/VALIDATION_REPORT_v0.1.0-test.2.md for sizes/SHAs).
- **Distrobox/makepkg and device tests stay blocked** in this environment (no distrobox/podman,
  docker socket root-only, no phone/compositor); exact user steps in STATUS.json `needs_user`.
- Repeat test counts measured this pass: **Python 95 passed**, Android JVM tests ok (incl. new
  reconnect tests), `assembleDebug` ok, AppImage in-image self-test ok, `sha256sum -c` ok.
- CI not yet run; **nothing pushed, tagged or released** — awaiting approval for
  `v0.1.0-test.2`.

## 2026-10-31 — published

- Pre-release `v0.1.0-test.1` published at the tagged commit with APK, AppImage, Arch and
  portable archives, `SHA256SUMS`, `BUILD-MANIFEST.json` and `VALIDATION_REPORT.md`.
  Downloaded again from GitHub and verified: all four checksums OK, `prerelease=true`, `draft=false`.

## 2026-10-31 — v0.1.0-test.1 correction pass

- Protocol doc rewritten as normative v2 (TLS-bound transcript, no downgrade).
- Python receiver: canonical UUIDs, peer binding, metadata-verified resume, 4-transfer cap,
  hard-link no-clobber finalisation, no state left by rejected offers — `test_transfer_policy.py`.
- Android: per-transfer Accept/Reject notification (45 s), peer-bound `Incoming`, no-clobber
  finalisation, `files_auto_accept` opt-in default off.
- Token path now comes from `continuityd paths`; no `/tmp` fallback in the launcher.
- Packaging no longer needs a developer `.venv`; real self-contained AppImage (CPython + PySide6/Qt)
  with an in-image self-test; maintained `packaging/PKGBUILD`.
- Measured again: 82 Python tests, 17 JVM tests, APK + three Linux assets built.

## 2026-10-31 — audit pass (prompt v2)

- Re-scanned the tree at `59360a9`. Findings A–K reproduced in the current source.
- P0: removed `setReadable(false, false)` (C) and replaced the fixed-offset DER parser with a
  structural codec (D). 64 shared vectors + 17 JVM tests.
- P1: protocol v2 transcript with TLS-certificate binding, envelope version enforcement, real
  inbound + relay tests (A/B); Android transfer hardening (E); bearer token out of argv, 0600
  diagnostics, private runtime dir (G); Dolphin exec without a shell (H); `READ_MEDIA_IMAGES`
  removed (F); tracked bootstrap script, Gradle wrapper with checksum, LICENSE (J).
- Built `dist/continuity-android-debug.apk`; portable and Arch archives built and inspected.
  AppImage failed (no Qt/mksquashfs on this host) — see `artifacts/logs/appimage.log`.
- Pre-release **not** published: no GitHub API token in this environment.

## 2026-10-30T03:40Z — M6 branch pushed

- Branch `FreeBuff` pushed to `Surz-Mulls/Connectivity-for-freebuff` (`2505682`).
- 63 tests passing · theme drift clean · debug APK in `artifacts/android/`.
- Remaining work is hardware/compositor-bound (see `STATUS.json` → `needs_user`).

## 2026-10-30T00:00Z — M5 batch testing, docs and artifacts (in progress)

- **Daemon: 63 automated tests passing** (`pytest -q`): framing limits, identity, signature tamper,
  trust store, SAS symmetry, envelope validation, 13 hostile file names, URL scheme safety, real
  loopback TLS 1.3 pairing, declined pairing, pin mismatch, revoked identity, file round-trip with
  checksum, integrity failure, duplicate-name policy, clipboard policy + sensitive block, capability
  ceiling, untrusted-scope, IPC socket round-trip, IPC allowlist, HTTP bridge 401/200, diagnostics
  sections + redaction/export.
- **IPC**: Unix socket (0600 + `SO_PEERCRED`) and a loopback HTTP bridge guarded by a 0600 bearer
  token; both dispatch through one allowlisted command function. Schema in `docs/ipc-schema.md`.
- **Diagnostics**: `continuityctl diagnostics` writes sanitized JSON + Markdown, marks Android as
  `blocked` (never pass), redacts home paths, and never mutates state.
- **Android**: Kotlin + Compose app (identity, TLS server/client, SAS pairing, clipboard push,
  share target, file receive with SHA-256 verification, notification relay with RemoteInput replies,
  QS tile, privacy + diagnostics screens). APK build executed with the unprivileged toolchain;
  result recorded in `artifacts/`.
- **Desktop**: QML client with Devices/Transfers/DeX/Privacy/Diagnostics, generated `Theme.qml`.
  Not executed here — no Qt 6 installable without root; marked unverified.
- **Docs delivered**: `README.md`, `NOTICE.md`, `docs/feature-matrix.md`,
  `docs/batch-test-matrix.md`, `docs/install.md`, `docs/ipc-schema.md`,
  `docs/implementation-validation.md`, `docs/baseline-remote-input.md`.
- **Still open / needs the real machines**: device journeys B01–B12, DeX C01–C05, Qt/Quickshell
  D01–D05, KDE Connect baseline evidence (§0.4), branch push (credentials).

## 2026-10-29T09:30Z — M0 workspace + environment inspection (done)

- Cloned `Surz-Mulls/Connectivity-for-freebuff` (handoff pack only — **no product source existed**).
- Host: Ubuntu 24.04.5 LTS, x86_64, 2 vCPU, 3 GB RAM, **no root/sudo** (`no_new_privs`), so distro
  packages (Qt 6, scrcpy, android-tools) could not be installed.
- Fetched a user-space JDK 21 + Android cmdline-tools into `.toolchain/` (gitignored) so a real APK
  build was possible.
- Baseline KDE Connect remote-input reproduction is **blocked** (needs the laptop + phone); a
  procedure and evidence template live in `docs/baseline-remote-input.md`.

### Recheck pass (same day, before shipping)
- Re-ran: Python suite (**95 passed**), Android JVM tests (exit 0), `compileall` clean; scripts
  syntax-checked (`bash -n`).
- Found + fixed a real pre-existing bug: `integrations/browser-extension/install.sh` had doubled
  line-continuation backslashes, so the registration script never parsed at all; rewritten with an
  array loop and `bash -n` green.
- Broadened v7.1 audit source re-reads (transfers/integration/refactor layers), added
  `scripts/build-arch-distrobox.sh` (the reproducible user-side distrobox build path; impossible in
  this VM: no distrobox/podman, root-only docker socket, sudo prohibited by the sandbox).
- Cross-checked the `main`-branch (v6 handoff) deliverables against the branch: baseline
  remote-input doc, batch-test matrix, docs/research + design tokens, diagnostics CLI + QML page,
  `paths`/`--json` schema — all present; no missed item.

## Shipped — v0.1.0-test.2
Published https://github.com/Surz-Mulls/Connectivity-for-freebuff/releases/tag/v0.1.0-test.2
(prerelease, tag at `8db808a`). Assets uploaded: debug APK, AppImage, Arch `.tar.zst`, portable
`.tar.zst`, `SHA256SUMS`, `BUILD-MANIFEST.json`, validation report. **Every asset was re-downloaded
from the release URL and its SHA-256 was re-verified.** `main` and `v0.1.0-test.1` untouched.

## 2026-11-11 — Grok work taken over, finished and published on FreeBuff

`origin/Grok` (`9f74b6a`) was a strict descendant of `origin/FreeBuff` (`36c46a3`), so the handoff was
a fast-forward: no history rewritten, no force-push, `Grok` left untouched. The remaining repairs
were then applied on `FreeBuff`.

- **Distrobox wrapper** (`scripts/build-arch-distrobox.sh`): full `pacman -Syu` instead of the
  unsupported partial `-Sy`; every scripted step uses `distrobox enter --no-tty`; exit codes are
  captured and re-propagated; the volume is create-time only; an existing container without the
  mount is never deleted — the script prints exact recovery steps; the `NOPASSWD: ALL` sudoers rule
  and `useradd builder` are gone and the script refuses to build as root.
- **Wrapper tests** (`scripts/tests/test_build_arch_distrobox.sh`): 29 mocked assertions — syntax,
  create-time volume, `--no-tty`, reuse, missing-mount recovery, no sudoers rule, root refusal,
  exit-code propagation, paths with spaces, heredoc execution. No container or system change is
  made. Real Distrobox integration remains **implemented-unverified**.
- **Arch package verification** (`scripts/verify-arch-package.sh`): requires `.PKGINFO`,
  `.BUILDINFO` and `.MTREE`, rejects the manually assembled layout archive, and is called by the
  makepkg CI job and the Distrobox wrapper. `packaging/PKGBUILD` stays pinned to the published tag;
  `scripts/prepare-candidate-pkgbuild.sh` still generates the candidate recipe from the commit.
- **Desktop entries**: `Categories=Utility;Network;` (two main categories, invalid) is now
  `Network;FileTransfer;` in the package, portable and AppImage entries.
  `scripts/validate-desktop-entries.py` validates application entries with the freedesktop rules and
  the Dolphin file with the KDE service-menu rules, because `desktop-file-validate` rejects
  `Type=Service` outright.
- **CI**: `checkout@v7`, `setup-python@v7`, `setup-java@v6`, `upload-artifact@v7` (Node 24 majors);
  new ShellCheck step, mocked Distrobox wrapper tests, desktop validator and package-metadata check.
  ShellCheck found and fixed a real `printf` format bug in
  `integrations/browser-extension/install.sh` (two `%q`, one argument).
- **Verified locally**: Python 95 passed, CLI smoke ok, Android JVM + assembleDebug successful,
  desktop-file-validate 0.28 clean, ShellCheck 0.10.0 clean, full Linux packaging exit 0,
  AppImage extract-and-run self-test passed. FUSE mode cannot run in this container (no `/dev/fuse`);
  CI covers it. Docker/real makepkg and real Distrobox are unavailable here.

## 2026-11-11 — FreeBuff CI green

[Run 42955481424](https://github.com/Surz-Mulls/Connectivity-for-freebuff/actions/runs/42955481424) on
`2bb8a85194f8092a68df043d31451416ed3e5af2`: python, android, linux and arch-makepkg all **success**. The linux job ran the mocked
Distrobox wrapper tests (29 assertions), ShellCheck, the desktop-entry validator and both AppImage
self-test modes. arch-makepkg built and verified a genuine package with `.PKGINFO`, `.BUILDINFO`
and `.MTREE`. This is the final validation for the published FreeBuff code commit; the following
docs-only commit does not change artifacts.

## 2026-12-08 — v6 implementation pass on `Grok` (uncommitted at time of writing)

Starting tip: `be9a0ca`. Branch `Grok` only; `main`, tags and the published `v0.1.0-test.7`
release were not changed. No push, commit or release had been made at the point this entry was
written.

Implemented and build/test-checked:

- **Image clipboard (opt-in):** strict PNG/JPEG/WebP sniffing with 8 MiB, 40 MP and 16,384 px
  bounds (`daemon/continuityd/images.py`); Wayland MIME enumeration/read/write through argument
  arrays; authenticated chunked `file.offer` with `purpose=clipboard-image` and digest/header
  verification; Android foreground `ClipData` read, app-private `FileProvider` URI and a dynamic
  `clipboard.images` capability. Never base64, never a saved file on the receiving side.
  `test_images.py` 12 passed; `ClipboardImagePolicyTest` 3 passed.
- **Camera/photo handoff:** desktop `camera.request` through IPC/QML; Android visible consent card,
  system camera via FileProvider, bounded JPEG verification and correlated `camera-photo` return
  transfer. Scan mode is explicitly a one-page camera fallback, not ML Kit cropping.
  `test_camera.py` 2 passed.
- **Photo picker:** AndroidX `PickVisualMedia` in the Share tab; no broad storage/media permission.
- **OTP handoff:** off by default, narrow `OtpPolicy`, code-only sensitive clipboard write with
  `source=otp`; daemon independently requires `verification_code_handoff` and auto-clears. No code
  is logged, previewed or put in history. `OtpPolicyTest` 2 and daemon opt-in tests passed.
- **Media stale state:** `media.clear` protocol message, Android sends it when no session/disabled/
  disconnected, daemon clears `Device.media` and never restores old metadata on reconnect.
- **DeX:** multiple UUID-keyed sessions (`MAX_SESSIONS=4`), per-session argv/PID/exit state,
  package probe, stop-one/stop-all, and timeout/cancel process-group kill + reap. QML now selects
  device/package/mode/audio and shows per-session cards. **Independent-window support remains
  unverified until the real phone/scrcpy server permits it.**
- **Discovery:** local IPv4/IPv6 interface enumeration; no `8.8.8.8` route dependency, no loopback
  advertisement, scoped IPv6 pairing URIs.
- **D-Bus:** verify `request_name()` result; a name conflict records `available=false` and exports
  nothing.
- **Hotspot guidance:** Android button opens OEM tethering settings with a Wireless-settings
  fallback; it never toggles tethering. Desktop NetworkManager assistance is not implemented.
- **Settings:** `verification_code_handoff` is now allowlisted and drives behavior; unknown keys
  still fail closed.

Fresh checks: **201 daemon tests passed**; **57 Android JVM tests passed with 0 failures**;
`:app:assembleDebug` succeeded. No physical Mi 12, emulator, session D-Bus, Qt/Quickshell or
Hyprland runtime was available, so those paths are `implemented-unverified`.

Not implemented / blocked (no fake UI): two-way folder sync (manifest/SAF/conflict engine absent;
`sync.folders` not advertised), calls/SMS/contacts, second screen, webcam/mic, Universal Control,
Bluetooth audio/Wi-Fi Direct/Quick Share, desktop NetworkManager hotspot adapter, and the full ML Kit
document scanner. Each has a concrete route and reason in `docs/feature-matrix.md`.

Module commits on `Grok` (no push, tag or release):

- `a2ec5fe` — discovery and session D-Bus correctness.
- `c40141e` — multi-session DeX supervision and child-process cleanup.
- `6440ebb` — image clipboard, camera/photo handoff, photo picker, OTP, media clear and docs.

The working tree was clean after these commits except for this status bookkeeping. `main`,
`v0.1.0-test.7` and every prior release remain untouched.


## 2026-12-16 — upstream feature parity and telemetry audit

- Rechecked the actual default-branch trees/READMEs for Vortex, Linux Link, LinLink, Sefirah,
  Android-Dex, the MIT Android-Dex toolkit, KDE Connect Android/desktop, RQuickShare, scrcpy and
  LocalSend. The latest inspected revisions, licence caveats and feature-by-feature comparison are
  recorded in `docs/REFERENCE_FEATURE_AUDIT.md`.
- Confirmed that the repository's `main` branch is only an 11-entry research/handoff bundle and
  has no common Git ancestor with the application branch `ChatGPT`. The source, specification
  and research handoff have been retained on `ChatGPT`; a history rewrite or unrelated-root merge
  would be unsafe. `main` was not changed.
- Found and patched stale Android status telemetry: trusted-session setup sent battery/network
  values once, leaving the desktop card stale on a long-lived session. Added a five-minute,
  trusted-session-only refresh loop with no wake lock and shutdown cancellation. The code change
  is pending the next CI build/test.
- Corrected the F-09 microphone row: `MicCapture.kt` is not present; neither Android PCM capture
  nor an authenticated mic transport exists. The capability remains blocked rather than being
  reported as partial implementation.
- Updated F-40 to reference the real `v0.1.0-test.10` publication (9 public assets, verifier
  passed, final baseline CI `49454396700` green on all five jobs).
- Added F-43–F-47 for BLE presence, local clipboard history, due-date reminders, smart audio
  handoff, and incoming/recent calls. These five add-ons are explicitly not complete and are not
  being counted as shipped. Remaining original v6 blockers are unchanged.
- Tool boundary: direct cloning failed because the runtime cannot resolve GitHub; no Codespaces
  terminal/control method is exposed. Repository reads/writes use GitHub APIs and builds/tests use
  GitHub Actions. No physical HyperOS, Shizuku, Hyprland or Quickshell validation was claimed.
