import re
from pathlib import Path
def sub(f,old,new):
    p=Path(f);s=p.read_text();assert old in s,(f,old);p.write_text(s.replace(old,new,1))
f='desktop/run-continuity.sh';p=Path(f);s=p.read_text();i=s.index('for candidate in qml6 qml')
p.write_text(s[:i]+'''# Main.qml takes the API config as a context property, which only qml_launcher.py supplies.
# A plain `qml` runtime cannot provide it.
if python3 -c 'import PySide6.QtQml' 2>/dev/null; then
  exec python3 "$HERE/qml_launcher.py" --api-config="$TOKEN_FILE" "$@"
fi

cat >&2 <<'MSG'
PySide6 (Qt 6 for Python) is required for the desktop window. Install it:
  Arch:      sudo pacman -S pyside6
  anywhere:  pip install PySide6-Essentials
The daemon, CLI and Quickshell module work without it.
MSG
exit 1
''')
sub('packaging/PKGBUILD',"'qt6-declarative' 'qt6-wayland'","'qt6-declarative' 'pyside6' 'qt6-wayland'")
p=Path('packaging/PKGBUILD');p.write_text(re.sub(r"'python-pyside6: [^']*'\n\s*","",p.read_text()))
f='scripts/package-linux.sh'
sub(f,'chmod 0755 "$STAGE/run-continuity.sh"\n','chmod 0755 "$STAGE/run-continuity.sh"\ncp desktop/qml_launcher.py "$STAGE/qml_launcher.py"\n')
sub(f,'cp LICENSE "$PKG/usr/share/licenses','cp "$STAGE/qml_launcher.py" "$PKG/usr/lib/continuity/qml_launcher.py"\ncp LICENSE "$PKG/usr/share/licenses')
sub(f,'optdepend = python-pyside6: QML runtime alternative to qt6-declarative\n','depend = pyside6\n')
sub(f,'"qt6-declarative or PySide6-Essentials"','"qt6-declarative", "PySide6"')
# CI's Arch container installs a fixed package list before makepkg; add what that list predates.
sub('scripts/prepare-candidate-pkgbuild.sh','set -euo pipefail\n','''set -euo pipefail

if [ -f /.dockerenv ] && [ -f /etc/arch-release ] && [ "$(id -u)" = 0 ]; then
  pacman -S --noconfirm --needed pyside6
fi
''')
p=Path('scripts/verify-arch-install.sh');p.write_text(p.read_text().rstrip('\n')+'''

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
''')
