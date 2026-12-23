# Install, build, permissions and uninstall

## Build host used for this delivery

Ubuntu 24.04.5 LTS, x86_64, 2 vCPU, 3 GB RAM, unprivileged container (**no root, no sudo**). JDK 21
and the Android SDK were installed into `.toolchain/` (gitignored). No Qt 6, `scrcpy`, `adb` or
`kdeconnect` could be installed from distro packages here; see `docs/implementation-validation.md`.

## Desktop: daemon + CLI

```bash
python3 -m venv .venv
.venv/bin/pip install -e "daemon[dev]"
.venv/bin/continuityd run          # foreground; Ctrl+C stops it
```

State and secrets live in the user's XDG directories, never in the repository:

| Path | Contents | Mode |
|---|---|---|
| `~/.config/continuity/identity/` | device certificate + private key | 0700 / key 0600 |
| `~/.config/continuity/trusted-peers.json` | pinned peer fingerprints | 0600 |
| `~/.config/continuity/settings.json` | privacy and feature settings, including `discovery_broadcast_fingerprint` (default `false`) | 0600 |
| `$XDG_RUNTIME_DIR/continuity/ipc.sock` | local API socket | 0600 |
| `$XDG_RUNTIME_DIR/continuity/http.token` | loopback bridge port + bearer token | 0600 |
| `~/.local/share/continuity/received/` | received files (0600) | 0700 |

Run it as a user service if you like (do **not** run as root):

```ini
# ~/.config/systemd/user/continuity.service
[Unit]
Description=Continuity daemon
After=graphical-session.target
[Service]
ExecStart=%h/.venv/bin/continuityd run
Restart=on-failure
[Install]
WantedBy=default.target
```

`systemctl --user enable --now continuity` is optional and not installed by any script.

## Linux packages: AppImage runtime floors

The AppImage bundles CPython, Python dependencies, PySide6/Qt, the QML client, Google's
Android platform tools, scrcpy, and the command-line clients used by the implemented clipboard,
notification, Bluetooth, audio, Wi-Fi and NetworkManager integrations. It starts its own bundled
daemon and connects the UI automatically. It requires **glibc 2.35 or newer** (Ubuntu 22.04+,
Debian 12+, current Arch), plus the bundled Qt libraries' **GLIBCXX 3.4.30** and **CXXABI 1.3.13**
and **OPENSSL 3.0.3** floors. The builder measures and enforces symbol floors across every bundled ELF file.


### Optional DND helper in the AppImage

The Ubuntu 22.04 helper stage currently supplies `dunstctl` as a non-ELF script, so the AppImage omits that helper rather than wrapping a script as though it were a bundled native executable. DND controls that use `dunstctl` are therefore capability-detected and may require the host's Dunst client; this does not affect the daemon, QML UI, clipboard, file transfer or other bundled helper clients.

The AppImage does not install or start the host OS's D-Bus, Wayland/X11 compositor, BlueZ,
NetworkManager, PipeWire/PulseAudio, kernel or udev rules. Those services and USB permissions are
part of the Linux desktop environment. Wireless ADB avoids USB udev permissions when Android
wireless debugging is already authorised. Optional host-specific integrations (such as Hyprland's
`hyprctl`, RQuickShare and notification-daemon-specific controls) remain capability-detected rather
than installing or launching third-party desktop services. The exact helper package versions and
third-party licence notices are recorded inside the AppImage build manifest.

The defective `v0.1.0-test.1`/`v0.1.0-test.2` AppImages should not be used (see
`docs/RELEASE_CORRECTIONS.md`).

## Desktop: Qt 6 QML UI

The UI is pure QML and binds to the daemon's loopback bridge. Arch packages (pacman itself needs
your approval — nothing here installs them for you):

```
sudo pacman -S --needed qt6-declarative qt6-base qt6-wayland
```

Then:

```bash
desktop/run-continuity.sh          # reads the 0600 token, launches qml6/qml
```

KDE Frameworks/Kirigami are **not** required; the QML uses Qt Quick Controls only, so it also runs
under `pyside6-qml` if you prefer. The packaged AppImage's QML launch smoke test now loads the UI,
receives authenticated daemon status and treats every QML runtime warning as a failure. A live
interactive Hyprland/Quickshell session and visual acceptance on the target desktop remain manual
checks; see the feature matrix.

## Desktop: Quickshell (optional, unverified)

```bash
# review integrations/quickshell/README.md first; integration is a single include line you add
```

Nothing under `~/.config/quickshell` is modified by any script in this repo.

## Desktop: Hyprland (Arch, Wayland)

The desktop client is an ordinary Qt 6 window; on Hyprland it runs natively on Wayland and needs the
Wayland platform plugin (`qt6-wayland`), the Wayland clipboard tools (`wl-clipboard`) and
`libnotify` for `notify-send` in the Arch package and portable archive. The AppImage bundles those clients. The Arch package `continuity` declares all of them as dependencies:

```
sudo pacman -S --needed qt6-declarative qt6-base qt6-wayland wl-clipboard libnotify
```

Without those clients the portable/Arch package has no clipboard or desktop-notification backend;
the AppImage bundles `wl-copy`, `wl-paste`, `notify-send` and `xclip`. `xclip` is used only on X11.

The session D-Bus surface (`io.continuity.Daemon`) needs `python-dbus-fast`; without it, the
snapshot reports `dbus.available: false` and the Unix socket/CLI keep working. Arch may not carry
that package in the official repositories, in which case install it with
`pip install --user dbus-fast` or use the portable/AppImage build, which bundles it.

Optional window rules — this is your own `~/.config/hypr/hyprland.conf`, no script here edits it:

```ini
# app_id/WM_CLASS comes from packaging/continuity.desktop (StartupWMClass=continuity)
windowrulev2 = float,class:^(continuity)$
windowrulev2 = size 1020 700,class:^(continuity)$
windowrulev2 = center,class:^(continuity)$
```

Start the daemon as the user service shown above (it does not need the compositor), then run
`continuity` from a terminal or `hyprctl dispatch exec continuity`. Second-screen and screen-capture
features are not implemented, so no portal or `wf-recorder` wiring is required today.

## Desktop: Dolphin

```bash
integrations/dolphin/install.sh          # copies a service menu into ~/.local/share/kio/servicemenus
integrations/dolphin/uninstall.sh        # removes exactly that file
```

## Desktop: Chromium/Vivaldi tab handoff

```bash
integrations/browser-extension/install.sh   # registers the native-messaging host + prints the unpacked-extension path
```

Load the printed directory via `chrome://extensions` → *Load unpacked*. The installer derives the
same deterministic extension ID Chromium assigns from the pinned key in `manifest.json` and writes
it into every native-messaging manifest, so there is no ID to copy by hand. The host binary is a
small Python script that calls `continuityctl handoff <fingerprint> <url>`; it accepts only
`http(s)`.

## Android: build the APK

```bash
./scripts/build-android.sh
```

The script reuses `.toolchain/jdk` and `.toolchain/sdk`, installing (into `.toolchain/` only) the
command-line tools, `platforms;android-35` and `build-tools;35.0.0` when missing, then runs
`gradle :app:assembleDebug` and copies `app-debug.apk` + a SHA-256 file into `artifacts/android/`.

The app targets **Android 15 (API 35)**: `compileSdk = 35`, `targetSdk = 35`, `minSdk = 33`. Because
API 35 enforces edge-to-edge, `MainActivity` calls `enableEdgeToEdge()` and pads the app bar with
`WindowInsets.statusBars`; the content column keeps the `Scaffold` insets so nothing sits under the
status or gesture bar on Android 15 (or on API 33/34, which look the same). The app ships no native
code, so the Android 15 16 KB page-size requirement does not apply to it.

Manual equivalent:

```bash
export JAVA_HOME="$PWD/.toolchain/jdk" ANDROID_HOME="$PWD/.toolchain/sdk"
cd android && ../.toolchain/gradle-8.11.1/bin/gradle :app:assembleDebug
```

The debug APK is **debug-signed**; it is not a production release. Release signing requires your own
keystore (`keystore.properties`, gitignored) — no key is created or committed here.

Install:

```bash
adb install -r artifacts/android/app-debug.apk
```

## Android permissions and onboarding

| Permission / setting | Why | When |
|---|---|---|
| `INTERNET`, `ACCESS_NETWORK_STATE`, `ACCESS_WIFI_STATE` | LAN TLS connection, connection state | first launch |
| `FOREGROUND_SERVICE` + `FOREGROUND_SERVICE_CONNECTED_DEVICE` | keep the paired connection alive; **not** `dataSync` | start service |
| `POST_NOTIFICATIONS` | foreground service notice + mirrored "open link" notifications | Android 13+ prompt |
| `READ_MEDIA_IMAGES` | only when you share photos through the share sheet | on action |
| Notification access (`NotificationListenerService`) | mirror notifications and reply via the app's own RemoteInput; also lets the app read the active `MediaSession` for now-playing metadata and transport controls | you enable it in Settings |
| "Allow restricted settings" | required for sideloaded builds before notification access can be granted | Android 13+/HyperOS |
| `RECEIVE_SENSITIVE_NOTIFICATIONS` app-op | Android 15 redacts sensitive notifications; **optional and never automated** | you decide, via `adb shell appops set dev.continuity.app RECEIVE_SENSITIVE_NOTIFICATIONS allow` |
| HyperOS: Autostart = on, battery = "No restrictions" | keep the service alive on Xiaomi ROMs | verify on the device |
| USB debugging (+ Xiaomi "USB debugging (Security settings)" + reboot) | **only** for DeX Workspace (scrcpy), not for Continuity features | opt-in |

Continuity never enables developer settings, never grants permissions through ADB/Shizuku, and never
runs `chmod 666 /dev/uinput`. On a Xiaomi device, scrcpy input may additionally need the security
debugging toggle and a reboot — the app tells you, it does not toggle it.

## Firewall

The daemon deliberately binds its TLS listener to **`0.0.0.0`** (all interfaces) on port **47820**
(or the first free port; the actual port is in `status`), because a phone must be able to reach the
laptop on the LAN. The local IPC HTTP bridge is separate and binds `127.0.0.1` only. Keep the TLS
port LAN-only; if you do not want it reachable on a public interface, firewall it. Example nftables
advice (you apply it):

```
nft add rule inet filter input tcp dport 47820 ip saddr 192.168.0.0/16 accept
nft add rule inet filter input tcp dport 47820 drop
```

No other ports are opened. The loopback HTTP bridge binds `127.0.0.1` only.

## Uninstall / cleanup

```bash
systemctl --user disable --now continuity 2>/dev/null || true
rm -rf ~/.config/continuity ~/.local/share/continuity "$XDG_RUNTIME_DIR/continuity"
integrations/dolphin/uninstall.sh
integrations/browser-extension/uninstall.sh
adb uninstall dev.continuity.app
```

Removing the daemon's config directory deletes the device identity and every pinned peer; the phone
must then re-pair.

## Distrobox (Arch desktop component)

If your host is not Arch, a user-owned Arch distrobox is a reasonable way to get Qt 6 and `scrcpy`
for testing the *desktop* side. It does not reproduce a Hyprland/Quickshell session, GPU video,
PipeWire devices or USB/Bluetooth access. Nothing in this repo requires it.

## Discovery, trusted endpoint refresh and privacy

`discovery_enabled` (default `true`) advertises the daemon as `_continuity._tcp.local.` and browses
for peers. The TXT record always carries the device id, friendly name, platform and protocol; the
certificate fingerprint is only added when `discovery_broadcast_fingerprint` is `true`.

That flag stays **off by default** for a specific reason: a certificate fingerprint never changes,
so broadcasting it turns mDNS into a cross-network presence beacon. Anyone who can receive multicast
on any network the device joins — café Wi-Fi, a hotel LAN, a shared office VLAN — can record the same
identifier, tell that this device is present, and log when it appears at a new address. The record
is unauthenticated, so it proves nothing about who sent it.

Enabling the flag changes what is *advertised*, never what is *trusted*:

* A discovered peer is only a reconnect candidate when its advertised fingerprint exactly matches a
  peer that is already in `trusted-peers.json` and is not revoked. A matching name or device id is
  not accepted, and no advertisement can create trust.
* The advertised address and port are treated as untrusted input. Malformed addresses, host names,
  out-of-range ports and unspecified addresses (`0.0.0.0`, `::`) are discarded, and IPv4/IPv6
  literals (including IPv6 zone ids) are normalised before use.
* Nothing is "connected" until the pinned TLS handshake authenticates that fingerprint. Only a
  successful handshake updates the remembered endpoint; a failed candidate is dropped and the last
  authenticated endpoint is retried within the same bounded, jittered series.

With the flag off, a peer that changes address is not rediscovered; reconnect keeps using the last
authenticated endpoint and reports `offline` when it stops working. Pair again manually (or enable
the flag) in that case.
