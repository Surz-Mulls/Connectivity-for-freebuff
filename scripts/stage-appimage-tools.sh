#!/usr/bin/env bash
# Stage the host integration clients used by implemented Continuity features.
# Packages are extracted from Ubuntu 22.04 in a disposable container; no host packages are installed.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$ROOT/build/appimage-tools"
REVISION="1"

if [ -f "$OUT/.complete" ] && grep -qx "$REVISION" "$OUT/.complete"; then
  echo "== reusing staged AppImage helper clients"
  exit 0
fi

ENGINE="${CONTAINER_ENGINE:-}"
if [ -z "$ENGINE" ]; then
  if command -v podman >/dev/null 2>&1; then
    ENGINE=podman
  elif command -v docker >/dev/null 2>&1; then
    ENGINE=docker
  else
    echo "AppImage helper staging requires Docker or Podman at build time." >&2
    echo "The resulting AppImage does not need either container engine." >&2
    exit 1
  fi
fi
command -v "$ENGINE" >/dev/null 2>&1 || {
  echo "Container engine '$ENGINE' was not found." >&2
  exit 1
}

rm -rf "$OUT"
mkdir -p "$OUT"
"$ENGINE" run --rm -i --platform linux/amd64 -v "$OUT:/out" ubuntu:22.04 bash -s <<'CONTAINER'
set -Eeuo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends \
  bluez dunst ffmpeg libnotify-bin network-manager pipewire-bin \
  pulseaudio-utils wl-clipboard wpasupplicant xclip ca-certificates binutils
optional_packages=()
for package in wtype ydotool wf-recorder network-manager-gnome; do
  if apt-cache show "$package" >/dev/null 2>&1; then
    optional_packages+=("$package")
  fi
done
if [ "${#optional_packages[@]}" -gt 0 ]; then
  apt-get install -y --no-install-recommends "${optional_packages[@]}"
fi

BIN_DIR=/out/usr/lib/continuity-tools/bin
LIB_DIR=/out/usr/lib/continuity-tools/lib
LICENSE_DIR=/out/usr/share/licenses/continuity-system-tools
mkdir -p "$BIN_DIR" "$LIB_DIR" "$LICENSE_DIR"

tools=(
  bluetoothctl dunstctl ffmpeg nmcli notify-send pactl
  pw-cli wpa_cli wl-copy wl-paste xclip
  wtype ydotool ydotoold wf-recorder nm-connection-editor
)
for tool in "${tools[@]}"; do
  source="$(command -v "$tool" || true)"
  if [ -z "$source" ]; then
    echo "Optional host client not included by this Ubuntu package set: $tool"
    continue
  fi
  real="$(readlink -f "$source")"
  magic="$(head -c4 "$real" | od -An -tx1 | tr -d ' \\n')"
  if [ "$magic" != "7f454c46" ]; then
    echo "Optional helper is not an ELF executable; leaving it to host capability detection: $tool"
    continue
  fi
  install -m0755 "$real" "$BIN_DIR/$tool"
  echo "$tool -> $real" >> /out/tools.txt

  deps="$(ldd "$real" 2>&1 || true)"
  if grep -q "not found" <<<"$deps"; then
    echo "unresolved shared library for $tool:" >&2
    echo "$deps" >&2
    exit 1
  fi
  while IFS= read -r dependency_line; do
    library=""
    for item in $dependency_line; do
      case "$item" in /*) library="$item"; break ;; esac
    done
    [ -n "$library" ] || continue
    [ -f "$library" ] || continue
    base="${library##*/}"
    case "$base" in
      libc.so.6|ld-linux*.so.*|libm.so.6|libpthread.so.0|libdl.so.2|librt.so.1|libresolv.so.2|libutil.so.1|libnss_*.so.*)
        continue
        ;;
    esac
    [ -e "$LIB_DIR/$base" ] || install -m0644 "$library" "$LIB_DIR/$base"
  done <<<"$deps"
done

packages="$(dpkg-query -W -f='${binary:Package}\n' | sort -u)"
while IFS= read -r package; do
  [ -n "$package" ] || continue
  doc_package="${package%%:*}"
  copyright="/usr/share/doc/$doc_package/copyright"
  if [ -f "$copyright" ]; then
    install -Dm0644 "$copyright" "$LICENSE_DIR/$package.copyright"
  fi
done <<<"$packages"

{
  echo "Base: ubuntu:22.04 (x86_64)"
  echo "Packages:"
  dpkg-query -W -f='${binary:Package}=${Version}\n' | sort
  echo
  echo "Bundled commands:"
  sort /out/tools.txt
} > /out/manifest.txt
rm -f /out/tools.txt
echo "1" > /out/.complete
CONTAINER

for required in bluetoothctl ffmpeg nmcli notify-send pactl pw-cli wpa_cli wl-copy wl-paste xclip; do
  test -x "$OUT/usr/lib/continuity-tools/bin/$required" || {
    echo "required AppImage helper was not staged: $required" >&2
    exit 1
  }
done
echo "== staged system helper clients and their non-glibc libraries"
cat "$OUT/manifest.txt"
