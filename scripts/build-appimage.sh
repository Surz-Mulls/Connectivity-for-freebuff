#!/usr/bin/env bash
# Build a genuinely self-contained x86_64 AppImage: CPython, the daemon's dependencies, PySide6/Qt
# (including the QML modules) and the app itself, all inside the image.
#
# This is the ONE canonical AppImage builder (scripts/package-linux.sh delegates to it). It works
# from a clean checkout: it provisions its own build venv, a pinned appimagetool, and a pinned
# relocatable CPython. Both downloads are checked against a hard-coded SHA-256 before anything
# downloaded is executed. A host Python on PATH is not copied into the image.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PY_VER="3.12"
PYSIDE="6.12.0"
# Whole-image minimums, measured across every bundled ELF (not just the interpreter).
# docs/PINNED_TOOLING.md and README.md must state the same values.
GLIBC_FLOOR="2.34"
GLIBCXX_FLOOR="3.4.29"
CXXABI_FLOOR="1.3.13"
OPENSSL_FLOOR="3.0.0"   # no OPENSSL_ symbols are bundled today; enforced if one appears
PLATFORM_TOOLS_VERSION="37.0.3"
PLATFORM_TOOLS_NAME="platform-tools_r37.0.3-linux.zip"
PLATFORM_TOOLS_URL="https://dl.google.com/android/repository/$PLATFORM_TOOLS_NAME"
PLATFORM_TOOLS_SHA256="214548146cadb2ca3508143d8a1d4be4c59de5bb837253e3ede89ed74cf450d1"
SCRCPY_VERSION="5.2"
SCRCPY_NAME="scrcpy-linux-x86_64-v$SCRCPY_VERSION.tar.gz"
SCRCPY_URL="https://github.com/Genymobile/scrcpy/releases/download/v$SCRCPY_VERSION/$SCRCPY_NAME"
SCRCPY_SHA256="b5a13b73dd82d39dd2816b68e28c2f1ef8944d116b29b21b7f0ffd4cda174a9d"
APPIMAGETOOL_TAG="1.9.0"
APPIMAGETOOL_URL="https://github.com/AppImage/appimagetool/releases/download/${APPIMAGETOOL_TAG}/appimagetool-x86_64.AppImage"
# Measured 2026-11-15 from the URL above. Size 12632352. The asset's own text identifies a
# continuous build; the tag is 1.9.0. Provenance: docs/PINNED_TOOLING.md.
APPIMAGETOOL_SHA256="46fdd785094c7f6e545b61afcfb0f3d98d8eab243f644b4b17698c01d06083d1"
# python-build-standalone install_only, tag 20261110. Max GLIBC symbol on the interpreter is 2.17.
CPYTHON_NAME="cpython-3.12.16+20261110-x86_64-unknown-linux-gnu-install_only.tar.gz"
CPYTHON_URL="https://github.com/astral-sh/python-build-standalone/releases/download/20261110/${CPYTHON_NAME}"
CPYTHON_SHA256="c2f87d4b4e8db3abddb0f116c6ccfc503d0cbdbb9ee8faacddad1b679ec12e99"
DIST="$ROOT/dist"
WORK="$ROOT/build/appimage"
APPDIR="$WORK/AppDir"
BUNDLE="$APPDIR/usr/lib/python$PY_VER"
OUT="$DIST/continuity-linux-x86_64.AppImage"
TOOL="$ROOT/.toolchain/appimage/squashfs-root/AppRun"
VENV="$ROOT/build/appimage-venv"

is_elf() { [ "$(head -c4 "$1" 2>/dev/null | od -An -tx1 | tr -d ' \n')" = "7f454c46" ]; }

# Regression hook only. Production builds leave this unset and use the pinned tarball below.
if [ -n "${CONTINUITY_APPIMAGE_PYTHON_OVERRIDE:-}" ]; then
  PYTHON_BIN="$(readlink -f "$CONTINUITY_APPIMAGE_PYTHON_OVERRIDE")"
  is_elf "$PYTHON_BIN" || {
    echo "python$PY_VER resolves to $PYTHON_BIN, which is not an ELF executable." >&2
    echo "Use a real CPython $PY_VER (or a relocatable python-build-standalone build)." >&2
    exit 1
  }
  echo "CONTINUITY_APPIMAGE_PYTHON_OVERRIDE is not a substitute for the pinned CPython." >&2
  exit 1
fi

USE_DEV_VENV=1
if [ ! -x "$ROOT/.venv/bin/pip" ]; then
  USE_DEV_VENV=0
  echo "== provisioning a build venv from a clean checkout"
  [ -x "$VENV/bin/pip" ] || python3 -m venv "$VENV"
  "$VENV/bin/pip" install --quiet --disable-pip-version-check cryptography zeroconf qrcode
fi
PIP="$( [ "$USE_DEV_VENV" = 1 ] && echo "$ROOT/.venv/bin/pip" || echo "$VENV/bin/pip" )"
PY="$( [ "$USE_DEV_VENV" = 1 ] && echo "$ROOT/.venv/bin/python" || echo "$VENV/bin/python" )"

verify_sha256() {
  local file="$1" expected="$2" label="$3"
  local measured
  measured="$(sha256sum "$file" | cut -d' ' -f1)"
  if [ "$measured" != "$expected" ]; then
    echo "$label checksum mismatch (pinned $expected, measured $measured)" >&2
    exit 1
  fi
  echo "$label checksum verified: $measured"
}

fetch_verified() {
  local url="$1" dest="$2" expected="$3" label="$4"
  local tmp measured
  tmp="$(mktemp)"
  curl -fL --retry 2 --max-time 180 -o "$tmp" "$url"
  measured="$(sha256sum "$tmp" | cut -d' ' -f1)"
  if [ "$measured" != "$expected" ]; then
    echo "$label checksum mismatch (pinned $expected, measured $measured)" >&2
    rm -f "$tmp"
    exit 1
  fi
  mv "$tmp" "$dest"
  echo "$label checksum verified: $measured"
}

TOOLS="$ROOT/.toolchain/appimage"
mkdir -p "$TOOLS"
if [ ! -f "$TOOLS/appimagetool.AppImage" ]; then
  echo "== provisioning pinned appimagetool ($APPIMAGETOOL_TAG)"
  fetch_verified "$APPIMAGETOOL_URL" "$TOOLS/appimagetool.AppImage" "$APPIMAGETOOL_SHA256" "appimagetool"
fi
# Verify the cached archive every time. A pre-extracted AppRun from an older download is not proof
# that the pinned tool is the one being used.
verify_sha256 "$TOOLS/appimagetool.AppImage" "$APPIMAGETOOL_SHA256" "appimagetool"
if [ ! -x "$TOOL" ]; then
  chmod +x "$TOOLS/appimagetool.AppImage"
  rm -rf "$TOOLS/squashfs-root"
  (cd "$TOOLS" && ./appimagetool.AppImage --appimage-extract >/dev/null 2>&1)
  test -x "$TOOL" || { echo "appimagetool extraction failed" >&2; exit 1; }
fi

rm -rf "$WORK"
echo "== staging Linux helper tools in an Ubuntu 22.04 build container"
bash scripts/stage-appimage-tools.sh
mkdir -p "$APPDIR/usr/bin" "$BUNDLE/site-packages" "$APPDIR/usr/share/applications" \
         "$APPDIR/usr/share/icons/hicolor/scalable/apps"

echo "== staging pinned CPython ($CPYTHON_NAME)"
CPYTHON_DIR="$ROOT/.toolchain/cpython"
mkdir -p "$CPYTHON_DIR"
if [ ! -f "$CPYTHON_DIR/$CPYTHON_NAME" ]; then
  fetch_verified "$CPYTHON_URL" "$CPYTHON_DIR/$CPYTHON_NAME" "$CPYTHON_SHA256" "cpython"
else
  verify_sha256 "$CPYTHON_DIR/$CPYTHON_NAME" "$CPYTHON_SHA256" "cpython"
fi
rm -rf "$CPYTHON_DIR/python"
tar -xzf "$CPYTHON_DIR/$CPYTHON_NAME" -C "$CPYTHON_DIR"
PYTHON_BIN="$(readlink -f "$CPYTHON_DIR/python/bin/python$PY_VER")"
is_elf "$PYTHON_BIN" || {
  echo "pinned python$PY_VER at $PYTHON_BIN is not an ELF executable" >&2
  exit 1
}
cp "$PYTHON_BIN" "$APPDIR/usr/bin/python$PY_VER"
mkdir -p "$APPDIR/usr/lib"
cp -a "$CPYTHON_DIR/python/lib/libpython$PY_VER.so"* "$APPDIR/usr/lib/"
mkdir -p "$APPDIR/usr/lib/continuity-tools"
cp -a "$ROOT/build/appimage-tools/usr/lib/continuity-tools/." "$APPDIR/usr/lib/continuity-tools/"
mkdir -p "$APPDIR/usr/share/licenses"
if [ -d "$ROOT/build/appimage-tools/usr/share/licenses/continuity-system-tools" ]; then
  cp -a "$ROOT/build/appimage-tools/usr/share/licenses/continuity-system-tools" "$APPDIR/usr/share/licenses/"
fi
mkdir -p "$APPDIR/usr/share/continuity"
cp "$ROOT/build/appimage-tools/manifest.txt" "$APPDIR/usr/share/continuity/appimage-tools-manifest.txt"

echo "== staging Google's Android platform tools ($PLATFORM_TOOLS_VERSION)"
PLATFORM_TOOLS_CACHE="$ROOT/.toolchain/platform-tools"
mkdir -p "$PLATFORM_TOOLS_CACHE"
if [ ! -f "$PLATFORM_TOOLS_CACHE/$PLATFORM_TOOLS_NAME" ]; then
  fetch_verified "$PLATFORM_TOOLS_URL" "$PLATFORM_TOOLS_CACHE/$PLATFORM_TOOLS_NAME" "$PLATFORM_TOOLS_SHA256" "Android platform tools"
else
  verify_sha256 "$PLATFORM_TOOLS_CACHE/$PLATFORM_TOOLS_NAME" "$PLATFORM_TOOLS_SHA256" "Android platform tools"
fi
rm -rf "$APPDIR/usr/lib/android-platform-tools"
mkdir -p "$APPDIR/usr/lib"
unzip -q "$PLATFORM_TOOLS_CACHE/$PLATFORM_TOOLS_NAME" -d "$APPDIR/usr/lib"
mv "$APPDIR/usr/lib/platform-tools" "$APPDIR/usr/lib/android-platform-tools"
test -x "$APPDIR/usr/lib/android-platform-tools/adb" || {
  echo "Google platform-tools archive did not contain adb" >&2
  exit 1
}

echo "== staging official static scrcpy ($SCRCPY_VERSION)"
SCRCPY_CACHE="$ROOT/.toolchain/scrcpy"
mkdir -p "$SCRCPY_CACHE"
if [ ! -f "$SCRCPY_CACHE/$SCRCPY_NAME" ]; then
  fetch_verified "$SCRCPY_URL" "$SCRCPY_CACHE/$SCRCPY_NAME" "$SCRCPY_SHA256" "scrcpy"
else
  verify_sha256 "$SCRCPY_CACHE/$SCRCPY_NAME" "$SCRCPY_SHA256" "scrcpy"
fi
SCRCPY_EXTRACT="$SCRCPY_CACHE/extracted"
rm -rf "$SCRCPY_EXTRACT"
mkdir -p "$SCRCPY_EXTRACT" "$APPDIR/usr/lib/scrcpy"
tar -xzf "$SCRCPY_CACHE/$SCRCPY_NAME" -C "$SCRCPY_EXTRACT"
SCRCPY_BIN="$(find "$SCRCPY_EXTRACT" -type f -name scrcpy -print -quit)"
test -n "$SCRCPY_BIN" || { echo "scrcpy executable missing from official archive" >&2; exit 1; }
cp -a "$(dirname "$SCRCPY_BIN")/." "$APPDIR/usr/lib/scrcpy/"
test -x "$APPDIR/usr/lib/scrcpy/scrcpy" && test -s "$APPDIR/usr/lib/scrcpy/scrcpy-server" || {
  echo "scrcpy client/server pair is incomplete" >&2
  exit 1
}

write_tool_wrapper() {
  local name="$1" target="$2" extra="${3:-}"
  cat > "$APPDIR/usr/bin/$name" <<SH
#!/bin/sh
HERE="\$(cd "\$(dirname "\$(readlink -f "\$0")")/../.." && pwd)"
export LD_LIBRARY_PATH="\$HERE/usr/lib/continuity-tools/lib\${LD_LIBRARY_PATH:+:\$LD_LIBRARY_PATH}"
$extra
exec "\$HERE/$target" "\$@"
SH
  chmod 0755 "$APPDIR/usr/bin/$name"
}

for helper in "$APPDIR"/usr/lib/continuity-tools/bin/*; do
  [ -f "$helper" ] || continue
  name="$(basename "$helper")"
  write_tool_wrapper "$name" "usr/lib/continuity-tools/bin/$name"
done
write_tool_wrapper adb "usr/lib/android-platform-tools/adb" \
  'export LD_LIBRARY_PATH="$HERE/usr/lib/android-platform-tools/lib64:$LD_LIBRARY_PATH"'
write_tool_wrapper fastboot "usr/lib/android-platform-tools/fastboot" \
  'export LD_LIBRARY_PATH="$HERE/usr/lib/android-platform-tools/lib64:$LD_LIBRARY_PATH"'
write_tool_wrapper scrcpy "usr/lib/scrcpy/scrcpy" \
  'export SCRCPY_SERVER_PATH="$HERE/usr/lib/scrcpy/scrcpy-server"'
test -e "$APPDIR/usr/lib/libpython$PY_VER.so.1.0" || {
  echo "libpython$PY_VER not found in the pinned CPython archive" >&2
  exit 1
}
cp -a "$CPYTHON_DIR/python/lib/python$PY_VER/." "$BUNDLE/"
rm -rf "$BUNDLE/site-packages" "$BUNDLE/dist-packages" "$BUNDLE/lib2to3" "$BUNDLE/test"
mkdir -p "$BUNDLE/site-packages"

echo "== installing runtime dependencies into the image (PySide6 $PYSIDE)"
"$PIP" install --quiet --disable-pip-version-check \
  --target "$BUNDLE/site-packages" \
  "cryptography>=42" "zeroconf>=0.132" "qrcode>=7.4" "dbus-fast>=2.2" \
  "PySide6-Essentials==$PYSIDE"

echo "== staging the application"
cp -r daemon/continuityd "$BUNDLE/site-packages/continuityd"
cp -r desktop/qml "$APPDIR/qml"
cp desktop/qml_launcher.py "$APPDIR/qml_launcher.py"
cp LICENSE "$APPDIR/LICENSE"
[ -f NOTICE.md ] && cp NOTICE.md "$APPDIR/NOTICE.md" || true

cat > "$APPDIR/appenv.sh" <<'SH'
HERE="$(dirname "$(readlink -f "$0")")"
export PYTHONHOME="$HERE/usr"
export PYTHONPATH="$HERE/usr/lib/python3.12:$HERE/usr/lib/python3.12/site-packages"
export PATH="$HERE/usr/bin:$PATH"
export LD_LIBRARY_PATH="$HERE/usr/lib:$HERE/usr/lib/python3.12/site-packages/PySide6/Qt/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export QT_PLUGIN_PATH="$HERE/usr/lib/python3.12/site-packages/PySide6/Qt/plugins"
export QT_QPA_PLATFORM_PLUGIN_PATH="$HERE/usr/lib/python3.12/site-packages/PySide6/Qt/plugins/platforms"
export QML2_IMPORT_PATH="$HERE/usr/lib/python3.12/site-packages/PySide6/Qt/qml"
export QML_IMPORT_PATH="$QML2_IMPORT_PATH"
SH

cat > "$APPDIR/AppRun" <<'SH'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
. "$HERE/appenv.sh"
PYTHON="$HERE/usr/bin/python3.12"

run_cli() {
  "$PYTHON" -c 'import sys; from continuityd.cli import main; raise SystemExit(main())' "$@"
}

# A normal AppImage launch owns its daemon lifecycle. Reuse a working daemon if one is already
# running for this user; otherwise start the bundled daemon and stop only that instance on exit.
run_gui() {
  daemon_pid=""
  cleanup_daemon() {
    if [ -z "$daemon_pid" ]; then return 0; fi
    kill -TERM "$daemon_pid" 2>/dev/null || true
    # Bound shutdown without polling kill -0: an exited child remains a zombie until wait(2).
    (sleep 5; kill -KILL "$daemon_pid" 2>/dev/null || true) &
    killer_pid=$!
    wait "$daemon_pid" 2>/dev/null || true
    kill "$killer_pid" 2>/dev/null || true
    wait "$killer_pid" 2>/dev/null || true
    daemon_pid=""
  }
  trap cleanup_daemon EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM

  if ! run_cli status --json >/dev/null 2>&1; then
    state_home="${XDG_STATE_HOME:-${HOME:-$PWD}/.local/state}"
    state_dir="$state_home/continuity"
    (umask 077 && mkdir -p "$state_dir") || {
      echo "Cannot create the private Continuity state directory: $state_dir" >&2
      return 1
    }
    chmod 700 "$state_dir" 2>/dev/null || true
    log_file="$state_dir/appimage-daemon.log"
    umask 077
    "$PYTHON" -c 'import sys; from continuityd.cli import main; raise SystemExit(main())' run >"$log_file" 2>&1 &
    daemon_pid=$!
    ready=0
    attempt=0
    while [ "$attempt" -lt 40 ]; do
      if run_cli status --json >/dev/null 2>&1; then
        ready=1
        break
      fi
      if ! kill -0 "$daemon_pid" 2>/dev/null; then break; fi
      sleep 0.25
      attempt=$((attempt + 1))
    done
    if [ "$ready" -ne 1 ]; then
      echo "The bundled Continuity daemon did not become ready. Log: $log_file" >&2
      if [ -r "$log_file" ]; then tail -n 80 "$log_file" >&2; fi
      cleanup_daemon
      return 1
    fi
  fi

  "$PYTHON" "$HERE/qml_launcher.py" "$@"
  return $?
}

case "${1:-}" in
  --self-test)
    exec "$PYTHON" -c 'import shutil, subprocess, sys; import PySide6.QtQml, cryptography, zeroconf, qrcode, dbus_fast; from continuityd.config import api_config_path; required = ("adb", "scrcpy", "bluetoothctl", "dunstctl", "ffmpeg", "nmcli", "notify-send", "pactl", "pw-cli", "wpa_cli", "wl-copy", "wl-paste", "xclip"); missing = [name for name in required if shutil.which(name) is None]; missing and sys.exit("missing bundled helper commands: " + ", ".join(missing)); subprocess.run([shutil.which("adb"), "version"], check=True, stdout=subprocess.DEVNULL, timeout=15); subprocess.run([shutil.which("scrcpy"), "--version"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15); print("self-test ok:", api_config_path(), "| helpers:", ", ".join(required))'
    ;;
  --qml-smoke-test)
    shift
    run_gui --smoke-test "$@"
    ;;
  daemon)
    shift
    run_cli "$@"
    ;;
  *)
    run_gui "$@"
    ;;
esac
SH
chmod 0755 "$APPDIR/AppRun"

"$PY" - "$APPDIR/usr/share/icons/hicolor/scalable/apps/continuity.svg" <<'PY'
import sys
svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
<rect width="128" height="128" rx="28" fill="#1e1e2e"/>
<rect x="26" y="20" width="38" height="72" rx="8" fill="none" stroke="#89b4fa" stroke-width="6"/>
<rect x="64" y="40" width="38" height="68" rx="8" fill="none" stroke="#a6e3a1" stroke-width="6"/>
<circle cx="45" cy="100" r="4" fill="#89b4fa"/><circle cx="83" cy="34" r="4" fill="#a6e3a1"/>
</svg>
"""
open(sys.argv[1], "w").write(svg)
PY
cp "$APPDIR/usr/share/icons/hicolor/scalable/apps/continuity.svg" "$APPDIR/continuity.svg"
cp "$APPDIR/continuity.svg" "$APPDIR/.DirIcon"

cat > "$APPDIR/continuity.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=Continuity
Comment=Clipboard, files and notifications between this desktop and your phone
Exec=AppRun
Icon=continuity
Categories=Network;FileTransfer;
Terminal=false
X-AppImage-Version=0.1.0
DESKTOP

if ! command -v desktop-file-validate >/dev/null 2>&1; then
  echo "desktop-file-validate is not installed." >&2
  echo "Install desktop-file-utils before building the AppImage." >&2
  exit 1
fi
desktop-file-validate "$APPDIR/continuity.desktop"

chmod -R a+rX "$APPDIR"
chmod a+rx "$APPDIR/AppRun"

echo "== clean-room checks on the image contents"
is_elf "$APPDIR/usr/bin/python$PY_VER" || {
  echo "bundled CPython is not an ELF executable" >&2
  exit 1
}
for wrapper in "$APPDIR"/usr/bin/*; do
  [ -x "$wrapper" ] || { echo "non-executable AppImage command: $wrapper" >&2; exit 1; }
done
if grep -rIl -e "/opt/freestyle" -e "/home/" -e "/root/" \
     "$APPDIR/AppRun" "$APPDIR/appenv.sh" "$APPDIR/usr/bin" 2>/dev/null | grep -q .; then
  echo "host-specific absolute paths found in the launcher files" >&2
  exit 1
fi

echo "== self-test inside the image"
QT_QPA_PLATFORM=offscreen "$APPDIR/AppRun" --self-test

if [ ! -x "$TOOL" ]; then
  echo "appimagetool is not extracted at $TOOL" >&2
  exit 1
fi

mkdir -p "$DIST"
rm -f "$OUT"
echo "== building AppImage"
ARCH=x86_64 "$TOOL" --no-appstream "$APPDIR" "$OUT"
test -s "$OUT" || { echo "appimagetool produced no AppImage" >&2; exit 1; }
chmod 0755 "$OUT"

# The interpreter's GLIBC symbols are not the image floor. Scan every bundled ELF and refuse to
# produce an artifact that needs a newer glibc than the documented value.
python3 scripts/check-appimage-glibc.py "$OUT" \
  --floor "$GLIBC_FLOOR" \
  --glibcxx-floor "$GLIBCXX_FLOOR" \
  --cxxabi-floor "$CXXABI_FLOOR" \
  --openssl-floor "$OPENSSL_FLOOR"

echo "appimage: $OUT ($(stat -c%s "$OUT") bytes), floors glibc $GLIBC_FLOOR / GLIBCXX $GLIBCXX_FLOOR / CXXABI $CXXABI_FLOOR / OPENSSL $OPENSSL_FLOOR"
