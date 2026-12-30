from pathlib import Path
def sub(f, old, new):
    p = Path(f); s = p.read_text(); assert old in s, (f, old); p.write_text(s.replace(old, new, 1))
sub('desktop/qml/DevicesPage.qml',
    '"Scan this with the Continuity Android app, then confirm the matching code "\n                      + "on both devices."',
    '"Scan this with your phone camera and open the link in Continuity, or type the host and "\n                      + "port below into the app. Then confirm the matching code on both devices."')
t = 'docs/RELEASE_NOTES_TEMPLATE.md'
sub(t, 'on branch `ChatGPT`.', 'on branch `release/@TAG@`.')
sub(t, '`python-qrcode`, and a Qt 6 QML runtime |', '`python-qrcode` and PySide6 |')
s = Path(t).read_text(); a = s.index('## Changes in this build'); b = s.index('The module-by-module change record', a)
Path(t).write_text(s[:a] + '''## Changes in this build

- Desktop window: page buttons now reach the daemon, "Stop all" uses the right command, and the controls follow the app theme.
- Packaged installs (Arch and portable) open the window through `qml_launcher.py` and need PySide6.
- This computer no longer appears in its own device discovery.
- Diagnostics reports are written to the state directory, so they work from the AppImage.
- Disconnects, unanswered camera requests and a missing daemon now return clear errors.
- The pairing dialog no longer says the Android app can scan the QR code itself.

''' + s[b:])
for f in ['.github/workflows/release-candidate.yml', 'scripts/tests/test_release_workflow.py']:
    p = Path(f); p.write_text(p.read_text().replace('v0.1.0-test.11', 'v0.1.0-test.13'))
p = Path('PROGRESS.md')
p.write_text('## 2026-12-30 — v0.1.0-test.13 preparation\n\n- Corrected the pairing dialog wording and the release notes template.\n- Physical Mi 12 and Hyprland testing is still outstanding.\n\n' + p.read_text())
