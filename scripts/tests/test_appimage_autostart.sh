#!/usr/bin/env bash
# Exercise the real AppImage entry point with isolated user state. The QML smoke path must
# autostart its bundled daemon and shut down only the instance it created.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
IMAGE="${1:-$ROOT/dist/continuity-linux-x86_64.AppImage}"
IMAGE="$(readlink -f "$IMAGE")"
if [ ! -x "$IMAGE" ]; then
  echo "AppImage is missing or not executable: $IMAGE" >&2
  exit 1
fi

TEMP_HOME="$(mktemp -d)"
cleanup() { rm -rf "$TEMP_HOME"; }
trap cleanup EXIT
export HOME="$TEMP_HOME/home"
export XDG_CONFIG_HOME="$TEMP_HOME/config"
export XDG_DATA_HOME="$TEMP_HOME/data"
export XDG_STATE_HOME="$TEMP_HOME/state"
unset XDG_RUNTIME_DIR || true
mkdir -p "$HOME" "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_STATE_HOME"

if "$IMAGE" daemon status --json >/dev/null 2>&1; then
  echo "unexpected pre-existing daemon in isolated AppImage test state" >&2
  exit 1
fi

QT_QPA_PLATFORM=offscreen "$IMAGE" --qml-smoke-test

if "$IMAGE" daemon status --json >/dev/null 2>&1; then
  echo "AppImage left its owned daemon running after the GUI exited" >&2
  exit 1
fi

echo "PASS: AppImage launched the QML UI with an auto-started bundled daemon and cleaned it up."
