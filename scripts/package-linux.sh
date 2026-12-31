#!/usr/bin/env bash
# Build the Linux x86_64 deliverables: portable .tar.zst and Arch .pkg.tar.zst.
#
# The AppImage is NOT built here: scripts/build-appimage.sh is the one canonical AppImage builder
# (self-contained CPython + PySide6). This script can delegate to it and — unless explicitly skipped
# with CONTINUITY_SKIP_APPIMAGE=1 — treats its failure as fatal for the whole packaging run, so CI
# can never print a green line while the AppImage deliverable is missing.
#
# What is bundled: the daemon package, the QML client, launchers, desktop entry, icon, licence.
# What is NOT bundled (portable/Arch): Qt 6 / a Python interpreter; those are declared host
# dependencies. See dist/BUILD-MANIFEST.json.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
VERSION="0.1.0"
ARCH="x86_64"
DIST="$ROOT/dist"
WORK="$ROOT/build/linux"
PORTABLE_NAME="continuity-linux-$ARCH-portable"
STAGE="$WORK/$PORTABLE_NAME"
mkdir -p "$DIST" "$WORK"
rm -rf "$WORK"
mkdir -p "$WORK"

require_desktop_file_validate() {
  if ! command -v desktop-file-validate >/dev/null 2>&1; then
    echo "desktop-file-validate is not installed." >&2
    echo "Install desktop-file-utils (Ubuntu: apt-get install desktop-file-utils)." >&2
    exit 1
  fi
}

PYTHON_BIN="${PYTHON:-python3}"
if ! command -v zstd >/dev/null 2>&1; then
  if ! "$PYTHON_BIN" -c "import zstandard" 2>/dev/null; then
    BUILD_VENV="$ROOT/build/packaging-venv"
    echo "== creating a build-only venv for zstandard"
    "$PYTHON_BIN" -m venv "$BUILD_VENV"
    "$BUILD_VENV/bin/pip" install -q zstandard
    PYTHON_BIN="$BUILD_VENV/bin/python"
  fi
fi

zstd_tar() {  # zstd_tar <dir> <out.tar.zst>
  if command -v zstd >/dev/null 2>&1; then
    tar -C "$1" -cf - . | zstd -q -19 -T0 -o "$2" -f
  else
    "$PYTHON_BIN" - "$1" "$2" <<'PY'
import os, sys, tarfile, zstandard
root, out = sys.argv[1], sys.argv[2]
cctx = zstandard.ZstdCompressor(level=19)
with open(out, "wb") as raw, cctx.stream_writer(raw, closefd=False) as compress:
    with tarfile.open(fileobj=compress, mode="w|") as tar:
        for name in sorted(os.listdir(root)):
            tar.add(os.path.join(root, name), arcname=name)
PY
  fi
}

# ------------------------------------------------------------------ portable staging
mkdir -p "$STAGE"/{bin,lib,qml,share/applications,share/icons/hicolor/scalable/apps}
cp -r daemon/continuityd "$STAGE/lib/continuityd"
cp -r desktop/qml/. "$STAGE/qml/"
cp LICENSE "$STAGE/LICENSE"
[ -f NOTICE.md ] && cp NOTICE.md "$STAGE/NOTICE.md"
cp desktop/run-continuity.sh "$STAGE/run-continuity.sh"
chmod 0755 "$STAGE/run-continuity.sh"
cp desktop/qml_launcher.py "$STAGE/qml_launcher.py"

cat > "$STAGE/bin/continuityd" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PYTHONPATH="$HERE/lib${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -c 'import sys; from continuityd.cli import main; sys.exit(main())' "$@"
SH
chmod 0755 "$STAGE/bin/continuityd"
cp "$STAGE/bin/continuityd" "$STAGE/bin/continuityctl"

cat > "$STAGE/continuity.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=Continuity
Comment=Clipboard, files and notifications between this desktop and your phone
Exec=continuity-run
Icon=continuity
Categories=Network;FileTransfer;
Terminal=false
DESKTOP
cp "$STAGE/continuity.desktop" "$STAGE/share/applications/continuity.desktop"
require_desktop_file_validate
desktop-file-validate "$STAGE/continuity.desktop"
desktop-file-validate "$STAGE/share/applications/continuity.desktop"

"$PYTHON_BIN" - "$STAGE/share/icons/hicolor/scalable/apps/continuity.svg" <<'PY'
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

cat > "$STAGE/continuity-run" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$HERE/run-continuity.sh" "$@"
SH
chmod 0755 "$STAGE/continuity-run"

cat > "$STAGE/README.md" <<'TXT'
# Continuity — portable Linux build

Requires on the host: Python 3.11+, python-cryptography, python-zeroconf, python-qrcode,
and a Qt 6 QML runtime (`qml6`/`qml`, or `pip install PySide6-Essentials`). `python-dbus-fast`
is optional; without it the required session D-Bus surface reports itself unavailable while the
Unix socket keeps working. Nothing is installed system-wide by this archive.

    ./bin/continuityd run          # start the daemon (writes state under XDG dirs)
    ./continuity-run               # start the QML client

Uninstall: delete this directory, then remove `~/.config/continuity`, `~/.local/share/continuity`
and `~/.local/state/continuity` if you also want the paired-device data gone. No transfer or
clipboard data is deleted unless you remove those directories yourself.
TXT

tar_out="$DIST/continuity-linux-$ARCH-portable.tar.zst"
rm -f "$tar_out"
mkdir -p "$WORK/tarroot"
rm -rf "$WORK/tarroot/$PORTABLE_NAME"
cp -a "$STAGE" "$WORK/tarroot/$PORTABLE_NAME"
zstd_tar "$WORK/tarroot" "$tar_out"
echo "portable: $tar_out ($(stat -c%s "$tar_out") bytes)"

# ------------------------------------------------------------------ Arch package
PKG="$WORK/pkgroot"
rm -rf "$PKG"
mkdir -p "$PKG/usr/lib/continuity" "$PKG/usr/bin" "$PKG/usr/share/applications" \
         "$PKG/usr/share/icons/hicolor/scalable/apps" "$PKG/usr/share/licenses/continuity"
cp -r "$STAGE/lib" "$PKG/usr/lib/continuity/lib"
cp -r "$STAGE/qml" "$PKG/usr/lib/continuity/qml"
cp "$STAGE/run-continuity.sh" "$PKG/usr/lib/continuity/run-continuity.sh"
cp "$STAGE/qml_launcher.py" "$PKG/usr/lib/continuity/qml_launcher.py"
cp LICENSE "$PKG/usr/share/licenses/continuity/LICENSE"
cp "$STAGE/share/icons/hicolor/scalable/apps/continuity.svg" \
   "$PKG/usr/share/icons/hicolor/scalable/apps/continuity.svg"

cat > "$PKG/usr/bin/continuityd" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
export PYTHONPATH="/usr/lib/continuity/lib${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -c 'import sys; from continuityd.cli import main; sys.exit(main())' "$@"
SH
chmod 0755 "$PKG/usr/bin/continuityd"
cp "$PKG/usr/bin/continuityd" "$PKG/usr/bin/continuityctl"

cat > "$PKG/usr/bin/continuity" <<'SH'
#!/usr/bin/env bash
exec /usr/lib/continuity/run-continuity.sh "$@"
SH
chmod 0755 "$PKG/usr/bin/continuity"

sed 's|Exec=continuity-run|Exec=continuity|' "$STAGE/continuity.desktop" \
  > "$PKG/usr/share/applications/continuity.desktop"
desktop-file-validate "$PKG/usr/share/applications/continuity.desktop"

installed_size="$(du -sb "$PKG" | cut -f1)"
cat > "$PKG/.PKGINFO" <<PKGINFO
pkgname = continuity
pkgbase = continuity
pkgver = $VERSION-1
pkgdesc = Local-first Android/Linux continuity: pinned pairing, clipboard, files, notifications
url = https://github.com/Surz-Mulls/Connectivity-for-freebuff
builddate = $(date +%s)
packager = Continuity maintainers <maintainers@continuity.invalid>
size = $installed_size
arch = $ARCH
license = GPL-3.0-only
depend = python
depend = python-cryptography
depend = python-zeroconf
depend = python-qrcode
depend = qt6-declarative
depend = pyside6
PKGINFO

pkg_out="$DIST/continuity-linux-$ARCH.pkg.tar.zst"
rm -f "$pkg_out"
zstd_tar "$PKG" "$pkg_out"
echo "arch:     $pkg_out ($(stat -c%s "$pkg_out") bytes) — MANUAL layout archive, not a makepkg package"

# ------------------------------------------------------------------ AppImage: one canonical builder
appimage_out="$DIST/continuity-linux-$ARCH.AppImage"
if [ "${CONTINUITY_SKIP_APPIMAGE:-0}" = "1" ]; then
  echo "appimage: SKIPPED (CONTINUITY_SKIP_APPIMAGE=1) — the AppImage deliverable is NOT built"
else
  echo "== invoking the canonical AppImage builder (failure is fatal)"
  bash scripts/build-appimage.sh
  test -s "$appimage_out"
  echo "appimage: $appimage_out ($(stat -c%s "$appimage_out") bytes)"
fi

# ------------------------------------------------------------------ manifest + checksums
cd "$DIST"
rm -f SHA256SUMS
for asset in continuity-android-debug.apk continuity-linux-x86_64*; do
  [ -f "$asset" ] && sha256sum "$asset" >> SHA256SUMS
done
appimage_statements="{\"name\": \"continuity-linux-$ARCH.AppImage\", \"type\": \"appimage\", \"bundles_python_runtime\": true, \"bundles_qt\": true, \"builder\": \"scripts/build-appimage.sh\"}"
if [ "${CONTINUITY_SKIP_APPIMAGE:-0}" = "1" ]; then
  appimage_statements="{\"name\": \"continuity-linux-$ARCH.AppImage\", \"type\": \"appimage\", \"missing\": true, \"reason\": \"CONTINUITY_SKIP_APPIMAGE=1\"}"
fi
cat > BUILD-MANIFEST.json <<JSON
{
  "version": "$VERSION",
  "commit": "$(git rev-parse HEAD 2>/dev/null || echo unknown)",
  "architecture": "$ARCH",
  "built_utc": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "python": "$(python3 --version 2>&1)",
  "assets": [
    {"name": "continuity-android-debug.apk", "type": "apk", "signing": "debug"},
    {"name": "continuity-linux-x86_64-portable.tar.zst", "type": "portable", "bundles_qt": false},
    {"name": "continuity-linux-x86_64.pkg.tar.zst", "type": "manual-arch-layout", "bundles_qt": false, "built_by_makepkg": false, "note": "Assembled by scripts/package-linux.sh. Not a makepkg product: no .BUILDINFO or .MTREE. A real package is packaging/PKGBUILD via makepkg and lands in dist/makepkg/."},
    $appimage_statements
  ],
  "host_dependencies": ["python>=3.11", "python-cryptography", "python-zeroconf", "python-qrcode", "qt6-declarative", "PySide6"],
  "notes": "Portable and the manual Arch layout archive declare Qt/Python as host dependencies. The AppImage bundles CPython and PySide6 (build-appimage.sh). continuity-linux-x86_64.pkg.tar.zst is NOT produced by makepkg; do not install it as if it were. The makepkg package is a separate artifact (packaging/PKGBUILD, dist/makepkg/)."
}
JSON
cat SHA256SUMS
echo "OK: linux packaging finished"
