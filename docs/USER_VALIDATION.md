# User validation — what only you can run

The automated gates cover Linux packaging, Python/Kotlin tests, a KVM-accelerated Android emulator, the AppImage, the makepkg metadata
and a `pacman -U` install in a container. The new Android emulator job exercises installation,
launch and the pairing handshake against a local daemon, and enables hosted-runner KVM explicitly, but it does **not** replace validation on
the Mi 12/HyperOS, a real Hyprland session, Quickshell, Dolphin or the user's Arch desktop. This
page is the checklist for those target-hardware rows. Record each result and send back the files
named at the end.

Use the assets from the same release; do not mix versions. Start with `sha256sum -c SHA256SUMS`.

The newest published pre-release is **`v0.1.0-test.10`** (tag target `74d0ba1c887e19857a38b2744923c429580a0108`). It contains the Android debug APK, Linux AppImage, portable archive and genuine Arch `makepkg` package, with nine published assets in total. The APK is debug-signed, not a production-signed release. The `ChatGPT` branch has commits newer than this release; when testing branch code, use artifacts from the same successful Actions run and do not mix them with test.10 assets.

## 1. Install the Android APK (Mi 12, HyperOS)

```sh
adb install -r continuity-android-debug.apk
```

On the phone:

1. Open **Continuity**. Grant the notification permission when asked.
2. HyperOS may block notification access for a sideloaded app:
   **Settings → Apps → Continuity → Allow restricted settings**, then
   **Settings → Notifications → Notification access → Continuity**.
3. Set **Autostart** on and battery saver to **No restrictions** for Continuity.
4. Do not enable USB debugging for normal Continuity features; it is only for the optional DeX
   Workspace mode.

Expected: the app opens without a crash and shows a connection screen. Send back a screenshot and
`adb shell dumpsys package dev.continuity.app | grep versionName`.

## 2. Pair once (B01)

On the laptop, from the unpacked portable tree or an installed package:

```sh
continuityd run
# second terminal
continuityctl pair begin
```

The command prints the host/port, a QR/SVG, a 6-digit code and four emoji. On the phone, enter the
host/port or scan the QR, compare the code and emoji **on both screens**, then approve on both.

Expected: both sides show the same code/emoji; pairing is refused if they differ; after approval
`continuityctl devices --json` contains one trusted device. Send back `continuityctl status --json`
and a photo of both confirmation screens (redact fingerprints if you prefer).

## 3. Journeys B01–B07

| ID | Step | Expected result |
|---|---|---|
| B01 | Pair once, as above | one pinned device; no re-pair prompt on reconnect |
| B02 | Toggle Wi-Fi off/on, then sleep the laptop and wake it | the app reconnects with bounded backoff; `status` shows `idle/backoff/connecting/offline` honestly, then connected |
| B03 | Send a file from phone to laptop | laptop shows the sender, filename and size; **Accept** writes it under `~/.local/share/continuity/received/`; the SHA-256 matches |
| B04 | Send a file from laptop to phone (`continuityctl file send <fingerprint> <path>`) | phone asks before writing; decline leaves no file; accept writes one file |
| B05 | Copy text on laptop, push clipboard to phone | phone clipboard contains exactly the text; sensitive/disabled settings are respected |
| B06 | Copy text on phone, send to laptop | foreground clipboard path works; background access remains blocked unless the optional Shizuku path in section 10 is enabled |
| B07 | Trigger a notification on the phone while connected | laptop mirrors it; reply and dismiss actions work; redacted content is not reconstructed |

For each journey record: start time, phone state, laptop state, result, and the last 100 lines of
`continuityd` output. For a failure, also send `continuityctl diagnostics` (it writes a sanitized
JSON/Markdown report path).

## 4. Reconnect after Wi-Fi toggle and sleep/wake

1. Connect, confirm `continuityctl status --json` says connected.
2. Toggle phone Wi-Fi off for 10 seconds, then on.
3. Close the laptop lid for 30 seconds, then wake it.
4. Watch `continuityctl status --json` and the app for two minutes.

Expected: reconnect attempts are bounded and visible; revoked peers are never silently re-linked;
the final state is connected or an explicit offline state, never a false "connected". Send the
status snapshots taken immediately after each step.

IP-change variant (only possible where the peer advertises its fingerprint): set
`"discovery_broadcast_fingerprint": true` in `~/.config/continuity/settings.json` on both sides,
restart the daemon, move the phone to a different DHCP lease or Wi-Fi network so its address
changes, and watch `continuityctl status --json`. The `reconnects` entry should show a target with
`"verified": false, "source": "discovery"` while it is only a candidate, then either
`"verified": true` after a successful pinned connection, or a fall back to the last authenticated
endpoint with a `reconnect.endpoint_rejected` event after a failed one. A wrong fingerprint must
never move the target, and the peer must never be reported connected without the handshake.
This flag is a privacy trade-off: the certificate fingerprint is a stable identifier that every
listener on every joined network can log. It is off by default; only enable it for this test if you
accept that.

## 5. QML window, Quickshell and Dolphin (Hyprland)

```sh
desktop/run-continuity.sh          # QML client
# Quickshell: add the include line documented in integrations/quickshell/README.md
integrations/dolphin/install.sh    # then open Dolphin
```

Expected:

* the QML window opens on Hyprland, shows the daemon state and does not crash when the daemon stops;
* the Quickshell panel shows connection/status values from the same API;
* Dolphin's **Continuity → Send to phone** action appears for a selected file and hands the path to
  the helper without shell interpolation.

Send a screen recording or screenshots, `hyprctl version`, `qs --version` (or the Quickshell
version), and the exact error text if an action fails.

## 6. AppImage from a path with spaces, and pacman install

```sh
mkdir -p "$HOME/Continuity Test"
cp continuity-linux-x86_64.AppImage "$HOME/Continuity Test/Continuity.AppImage"
chmod +x "$HOME/Continuity Test/Continuity.AppImage"
QT_QPA_PLATFORM=offscreen "$HOME/Continuity Test/Continuity.AppImage" --appimage-extract-and-run --self-test
"$HOME/Continuity Test/Continuity.AppImage" daemon run
```

Expected: the self-test prints `self-test ok`; the daemon starts; the UI starts in a second terminal.
This is the specific Arch + spaces path the automated Ubuntu job cannot prove.

For the Arch package:

```sh
sudo pacman -U continuity-0.1.0.test.10-1-x86_64.pkg.tar.zst  # v0.1.0-test.10 release asset
continuityd --help
continuityctl paths --json
```

Expected: `pacman` reports the package as installed; both commands exit 0; `pacman -Ql continuity`
lists `/usr/bin/continuityd`, `/usr/lib/continuity/qml/Main.qml` and the desktop entry. Send
`pacman -Q continuity`, the install transcript and `continuityctl paths --json`.

## 7. KDE Connect remote-input baseline (§0.4)

The failure could not be reproduced in the cloud workspace. On the real laptop:

1. Install KDE Connect on the phone and desktop; pair.
2. Enable **Remote input** and try pointer/keyboard input from the phone.
3. Record whether input works, the KDE Connect versions, the session type (`echo $XDG_SESSION_TYPE`),
   and any error from `journalctl --user -u kdeconnectd` around the attempt.

Expected/recorded: either input works (then the baseline is not reproduced) or it fails with a
specific error. Send the versions, session type and journal excerpt; this row stays **blocked**
until then.

## 8. Camera, photo picker, image clipboard and OTP (new pass)

On the paired Mi 12 with the daemon and QML client running:

1. **Image clipboard:** enable **Image clipboard** on the phone Privacy tab and push an image from
   the desktop (`Push image` on the device card), then copy a PNG/JPEG/WebP on the phone and press
   **Push clipboard to desktop**. Expected: a preview/paste works on the receiving side; a text-only
   clip still works with the setting off; a >8 MiB or malformed image is rejected with a visible
   error. Record the MIME type and whether the clipboard owner advertises it.
2. **Camera photo:** press **Take photo…**, confirm the consent card on the phone, take one photo
   in the system camera, accept the incoming file on the desktop, and verify the saved JPEG opens.
   Then repeat and press **Cancel** in the consent card: no file may arrive.
3. **Scan:** press **Scan page…**; this build takes one photo (no automatic crop/multi-page). Record
   that limitation; do not report it as an ML Kit scan.
4. **Photo picker:** in the Share tab press **Send a photo (system picker)**, select one image, and
   verify it arrives through the normal transfer prompt. Deny the picker and verify nothing is sent.
5. **OTP:** enable **Verification-code handoff** only for a test sender, trigger a real OTP, and
   verify the desktop clipboard receives only the code, that it is marked sensitive and auto-clears,
   and that the code never appears in `continuityctl history --json`, logs or the activity shelf.
   Repeat with a non-OTP message and with the sensitive-notification app-op absent.

## 9. Calls/SMS, network assistant, DND and Bluetooth audio (new pass)

1. **Dial handoff:** with the phone locked and the app in the background, run
   `continuityctl comms dial <fingerprint> --number "+15550100100"`. Expected: the phone posts a
   notification "Open dialer"; tapping it opens the system dialer with the number. No call starts.
   Repeat with the app visible: the dialer opens directly. Try `abc123`, a 20-digit number and a
   number with a newline; each must be refused on the desktop before anything is sent.
2. **SMS compose:** run `continuityctl comms sms <fingerprint> --number "+15550100100" --text "test"`.
   Expected: the SMS composer opens with the number and text; the message is not sent until you
   tap send in the app. Deny/cancel and confirm nothing was sent.
3. **Contacts:** grant **Contacts** in the phone Phone tab, reconnect, then run
   `continuityctl comms contacts <fingerprint> --query "Ada"`. Expected: at most ten name/number
   pairs. Revoke the permission, reconnect, and confirm the request is refused with
   `capability.denied` and `phone.contacts` is no longer advertised.
4. **Hotspot/network:** on the phone open **Open hotspot / tethering settings**; confirm the OEM
   screen appears (or Wireless settings). On the laptop enable a saved hotspot profile yourself,
   then run `continuityctl network status --json`: expect names/UUIDs only and no password/PSK.
   Run `continuityctl network activate --uuid <uuid>` and confirm NetworkManager connects. Attach
   USB tethering and confirm the interface appears under `usb_tether` without guessing a name.
5. **DND:** install/run dunst; `continuityctl dnd status` must report it, and
   `continuityctl dnd local --on/--off` must change only dunst. On the phone enable **Allow the
   computer to set phone Do Not Disturb**, grant policy access, reconnect, then run
   `continuityctl dnd phone <fingerprint> --on --duration 60`. Expected: phone DND turns on, then
   the previous filter returns after 60 s. Try with access denied: the request must be refused.
6. **Bluetooth audio:** pair a headset, run `continuityctl audio status --json`, then
   `continuityctl audio route --sink <listed bluez sink>`; the default output must move. Confirm
   the adapter never pairs/trusts a device and that no microphone source appears. Failure of any
   of these modules must not break pairing or file transfer.

## 10. Background reliability on Mi 12 / HyperOS

1. Open Continuity → Privacy → **Background reliability**.
2. Check whether Android reports the app as exempt from battery optimization.
3. Open **Battery optimization settings**, locate Continuity and choose the user-approved state
   appropriate for continuous device connectivity; return and press **Re-check**.
4. Separately enable **Settings → Apps → Permissions → Background autostart** for Continuity.
5. Open **Settings → Apps → Manage apps → Continuity → Battery saver** and choose **No
   restrictions**. Optionally lock the app in Recents.
6. Reboot, confirm Shizuku is restarted manually if used, then verify that Continuity's foreground
   service resumes only for an already-trusted desktop. Check reconnect and battery drain over a
   30-minute idle period.

Record HyperOS build, exemption status, service status, autostart state and reconnect snapshots.
The Android allowlist is not proof that Xiaomi's independent autostart policy is enabled.

## 11. Optional Shizuku clipboard path (experimental)

This is a one-shot **text read**, not continuous clipboard monitoring.

1. Install Shizuku from the [official download page](https://shizuku.rikka.app/download/).
2. On the non-rooted phone, start Shizuku using Wireless debugging.
3. In Continuity → Privacy, enable **Shizuku background text reads (experimental)**.
4. Tap **Request / refresh Shizuku access** and approve Continuity inside Shizuku.
5. Confirm Continuity reports the ADB shell backend (UID 2000).
6. Copy harmless test text in another app and explicitly tap **Push clipboard**. Confirm the desktop
   receives it. Try a six-digit test value and verify it remains blocked unless sensitive sharing
   is separately enabled.
7. Disable Shizuku or revoke its permission. Foreground reads must continue; a failed background
   read must be reported honestly.

Record the phone OS build, Shizuku version/backend, whether Continuity was foreground/background,
status message and redacted logs. Never use real passwords, OTPs or private clipboard contents.
Non-root Shizuku started with Wireless debugging must be started again after reboot. Continuity does
not keep Shizuku alive or bypass Xiaomi battery management.

## 12. Local Arch Podman/Distrobox setup

Podman and Distrobox were installed and exercised on the GitHub runner, not on your laptop. To
install them on the Arch host, run:

```sh
sudo pacman -S --needed podman distrobox
podman info --format '{{.Host.Security.Rootless}}'  # expected: true
```

From the repository root, build and install the current ChatGPT checkout inside a real Arch
Distrobox (use a fresh box name so an older box without the source mount is not silently reused):

```sh
BOX=continuity-arch-test IMAGE=ghcr.io/archlinux/archlinux:latest \
  bash scripts/build-arch-distrobox.sh
```

The package is built from the current Git commit and copied to `dist/makepkg/`. Distrobox shares
parts of the host environment and is not a security sandbox; use the rootless Podman setup above.
The separate `packaging/PKGBUILD` is intentionally pinned to historical test.6 sources. For a
native build of the current checkout, generate a candidate recipe first:

```sh
mkdir -p /tmp/continuity-candidate
CONTINUITY_PKGVER=0.1.0.test10.local1 \
  scripts/prepare-candidate-pkgbuild.sh /tmp/continuity-candidate
(cd /tmp/continuity-candidate && makepkg -sfC --noconfirm)
```

## 13. What to send back

* `continuityctl status --json` before/after each journey.
* `continuityctl diagnostics` output path or file.
* `adb logcat -d -s Continuity:*` after an Android failure.
* The release tag and `sha256sum -c SHA256SUMS` result.
* Phone model/ROM build, laptop GPU/compositor versions, and exact commands.

Do not send private clipboard contents or files; redact them. These results are the only way the
hardware rows move from `implemented-unverified` to `implemented-and-tested`.
