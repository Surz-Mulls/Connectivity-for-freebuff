# Optional Shizuku clipboard reads

## Scope

Continuity has an opt-in, one-shot background **text clipboard read** through the Shizuku API. It is
intended for cases where Android denies the regular app-identity clipboard read because Continuity
is not the focused app.

The bridge runs only after the user explicitly presses **Push clipboard** (or taps the Continuity
Quick Settings action). It does not add a clipboard watcher, polling loop, boot-time clipboard job or
silent forwarding. Existing clipboard policy still enforces direction, privacy mode, maximum UTF-8
size, sensitive-content heuristics and the separate sensitive-sharing opt-in before text is sent.

## Setup

1. Install Shizuku from its [official download page](https://shizuku.rikka.app/download/).
2. On a non-rooted Android device, start Shizuku using Wireless debugging.
3. In Continuity → Privacy, enable **Shizuku background text reads (experimental)**.
4. Tap **Request / refresh Shizuku access** and grant Continuity access in Shizuku.
5. Confirm that the status reports the **ADB shell backend (UID 2000)**.
6. Copy non-sensitive test text in another app, then explicitly tap **Push clipboard**.

If Shizuku is not running, permission is denied, the backend is root/Sui instead of ADB shell, or the
Android clipboard Binder interface changes, Continuity reports an unavailable result and does not
claim the text was read or sent.

## Why it is text-only

Android's public ClipboardManager read path is focus-restricted. Shizuku's Binder wrapper forwards a
narrowly selected call to Android's clipboard system service using the shell (UID 2000) identity.
Continuity reads only ClipData text and the platform sensitive flag. URI-backed/image items are not
resolved through this path.

Clipboard writes continue using Android's public ClipboardManager.setPrimaryClip API. Shizuku is
not needed for writes; incoming desktop-to-phone clipboard writes stay on the public API.

## Background reliability on Xiaomi / HyperOS

The Continuity Privacy tab reports `PowerManager.isIgnoringBatteryOptimizations()` and opens the
standard Android battery-optimization allowlist. The status is refreshed when you tap **Re-check**.
Being on the allowlist reduces many Doze/App Standby restrictions, but is not a guarantee against
all system or OEM process management.

On Xiaomi / HyperOS, separately enable **Settings → Apps → Permissions → Background autostart**
for Continuity, then open **Settings → Apps → Manage apps → Continuity → Battery saver** and select
**No restrictions**. Lock the app in Recents if your ROM offers that option. Menu names can vary
by HyperOS build. Continuity cannot set these OEM controls silently.

The app uses its existing user-visible connected-device foreground service and boot receiver;
Shizuku is not used as a process keeper.

## Keep-alive and reboot behavior

This integration does not use a permanent Shizuku UserService and does not keep Continuity or Shizuku
alive against Android battery management. Shizuku runs independently. On a non-rooted setup its
ADB-backed service must be started again after reboot; Continuity cannot silently re-enable Wireless
debugging or restart Shizuku. The existing Continuity foreground service, boot receiver and Xiaomi
battery/autostart instructions remain separate.

## Security boundaries

- No READ_CLIPBOARD_IN_BACKGROUND permission is added to Continuity's manifest.
- No new Android runtime permission is requested. Shizuku's own per-app permission is granted
  explicitly by the user.
- Only UID 2000 (ADB shell backend) is accepted. A root/Sui backend is not treated as equivalent.
- Clipboard values are never written to logs, activity history or diagnostics.
- The bridge requests only the clipboard system Binder service; it does not access contacts,
  notifications, files, package installation or arbitrary system services.
- This path is experimental until its real background read is tested on the Mi 12 / HyperOS build.
  OEM clipboard modifications may reject it.

## Implementation and tests

- android/app/src/main/java/dev/continuity/app/core/ShizukuClipboardBridge.kt
- android/app/src/main/java/dev/continuity/app/core/ShizukuClipboardPolicy.kt
- android/app/src/test/java/dev/continuity/app/core/ShizukuClipboardPolicyTest.kt
