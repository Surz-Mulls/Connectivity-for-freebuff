#!/usr/bin/env bash
# Post-install checks for a package produced by packaging/PKGBUILD via makepkg.
# Any failure is fatal. This script does not accept the manually assembled
# dist/continuity-linux-x86_64.pkg.tar.zst layout archive.
set -euo pipefail

need() {
  command -v "$1" >/dev/null 2>&1 || { echo "missing command: $1" >&2; exit 1; }
}

need continuityd
need continuityctl
need continuity
test -x /usr/lib/continuity/run-continuity.sh
test -f /usr/share/applications/continuity.desktop
test -f /usr/lib/continuity/qml/Main.qml
test -d /usr/lib/continuity/continuityd

continuityd --help >/dev/null
continuityctl paths --json | python3 -c \
  'import json,sys; d=json.load(sys.stdin); assert {"api_config","runtime_dir","ipc"} <= d.keys()'

pacman -Q python python-cryptography python-zeroconf python-qrcode qt6-declarative \
  qt6-wayland wl-clipboard libnotify >/dev/null
# Hyprland is a Wayland session, so the daemon shells out to wl-copy/wl-paste for the
# clipboard and to notify-send for desktop notifications. Assert those exist after install.
need wl-copy
need wl-paste
need notify-send

qml_bin=""
for c in qml6 qml /usr/lib/qt6/bin/qml; do
  if command -v "$c" >/dev/null 2>&1 || [ -x "$c" ]; then
    qml_bin="$c"
    break
  fi
done
if [ -z "$qml_bin" ]; then
  echo "qt6-declarative did not provide a qml runtime" >&2
  exit 1
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
cat > "$tmp/depcheck.qml" <<'QML'
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window
QtObject { Component.onCompleted: Qt.quit() }
QML
QT_QPA_PLATFORM=offscreen "$qml_bin" "$tmp/depcheck.qml"

spaced="$tmp/path with spaces"
mkdir -p "$spaced"
ln -s /usr/bin/continuity "$spaced/continuity"
set +e
msg="$("$spaced/continuity" 2>&1)"
rc=$?
set -e
if [ "$rc" -eq 0 ]; then
  echo "continuity exited 0 without a daemon" >&2
  exit 1
fi
printf '%s\n' "$msg" | grep -q "daemon is not running"

echo "verify-arch-install: ok (makepkg package, qml=$qml_bin)"

# Open the installed desktop app (offscreen) against the installed daemon.
export XDG_RUNTIME_DIR="$tmp/run" XDG_STATE_HOME="$tmp/state" XDG_CONFIG_HOME="$tmp/config"
mkdir -m 700 "$XDG_RUNTIME_DIR" "$XDG_STATE_HOME" "$XDG_CONFIG_HOME"
continuityd run >"$tmp/daemon.log" 2>&1 &
gui_daemon=$!
for _ in $(seq 1 40); do
  continuityctl status --json >/dev/null 2>&1 && break
  sleep 0.25
done
QT_QPA_PLATFORM=offscreen timeout 90 continuity --smoke-test || { cat "$tmp/daemon.log" >&2; exit 1; }
kill "$gui_daemon"
wait "$gui_daemon" 2>/dev/null || true
echo "installed desktop app opened and reached the daemon"
