#!/usr/bin/env python3
"""Minimal QML host for the Continuity desktop client.

`pyside6-qml` is not shipped by every PySide6 build, so the AppImage and the portable archive use
this launcher instead. One authoritative path-resolution strategy: if ``--api-config=<path>`` was
not given, the launcher resolves the daemon's token-file path through
``continuityd.config.api_config_path`` — the same source of truth the daemon writes — and supplies
it (the PATH argument only ever contains the file path, never the bearer token).
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    smoke_test = "--smoke-test" in argv[1:]
    if smoke_test:
        argv.remove("--smoke-test")
    if not any(arg.startswith("--api-config=") or arg.startswith("--api-port=") for arg in argv[1:]):
        try:
            from continuityd.config import api_config_path
            argv.append(f"--api-config={api_config_path()}")
        except Exception as exc:  # noqa: BLE001 - the UI must show the error, not crash
            print(f"cannot resolve the daemon API config path: {exc}", file=sys.stderr)
    here = Path(__file__).resolve().parent
    qml = here / "qml" / "Main.qml"
    if not qml.is_file():
        print(f"missing QML entry point: {qml}", file=sys.stderr)
        return 2
    app = QGuiApplication(argv)
    app.setApplicationName("Continuity")
    app.setDesktopFileName("continuity")
    engine = QQmlApplicationEngine()
    engine.load(str(qml))
    if not engine.rootObjects():
        print("QML failed to load (see the messages above)", file=sys.stderr)
        return 1
    if smoke_test:
        app.processEvents()
        print("QML smoke test passed")
        return 0
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
