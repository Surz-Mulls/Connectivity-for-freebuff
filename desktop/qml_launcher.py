#!/usr/bin/env python3
"""Minimal QML host for the Continuity desktop client.

The daemon writes its HTTP bearer token to a private 0600 runtime file. Read that file in Python
and pass the values to QML as an in-process context property: the token is never placed in argv
and QML does not need broad local-file XMLHttpRequest permission.
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

from PySide6.QtCore import QTimer

from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine


def _read_api_config(path: Path) -> dict[str, int | str]:
    info = path.stat()
    if not path.is_file():
        raise ValueError("daemon API config is not a regular file")
    if info.st_uid != os.getuid():
        raise PermissionError("daemon API config is not owned by the current user")
    if stat.S_IMODE(info.st_mode) & 0o077:
        raise PermissionError("daemon API config permissions are broader than 0600")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("daemon API config must be a JSON object")
    port = int(value.get("port", 0))
    token = value.get("token")
    if not 1 <= port <= 65535 or not isinstance(token, str) or not token:
        raise ValueError("daemon API config has an invalid port or missing token")
    return {"port": port, "token": token}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    smoke_test = "--smoke-test" in argv[1:]
    if smoke_test:
        argv.remove("--smoke-test")

    config_path: Path | None = None
    api_port_override: int | None = None
    for argument in list(argv[1:]):
        if argument.startswith("--api-config="):
            config_path = Path(argument.split("=", 1)[1]).expanduser()
            argv.remove(argument)
        elif argument.startswith("--api-port="):
            try:
                api_port_override = int(argument.split("=", 1)[1])
            except ValueError:
                print("invalid --api-port value", file=sys.stderr)
                return 2
            argv.remove(argument)

    api_config: dict[str, int | str] = {"port": 0, "token": ""}
    if config_path is None:
        try:
            from continuityd.config import api_config_path
            config_path = api_config_path()
        except Exception as exc:  # noqa: BLE001 - show a visible QML error instead of crashing
            print(f"cannot resolve the daemon API config path: {exc}", file=sys.stderr)

    if config_path is not None:
        try:
            api_config = _read_api_config(config_path)
        except (OSError, ValueError, PermissionError, json.JSONDecodeError) as exc:
            print(f"cannot read the private daemon API config: {exc}", file=sys.stderr)
    if api_port_override is not None:
        api_config["port"] = api_port_override

    here = Path(__file__).resolve().parent
    qml = here / "qml" / "Main.qml"
    if not qml.is_file():
        print(f"missing QML entry point: {qml}", file=sys.stderr)
        return 2

    app = QGuiApplication(argv)
    app.setApplicationName("Continuity")
    app.setDesktopFileName("continuity")
    engine = QQmlApplicationEngine()
    qml_warnings: list[str] = []

    def collect_qml_warnings(errors: object) -> None:
        for error in errors:  # type: ignore[union-attr]
            message = error.toString()
            qml_warnings.append(message)
            print(f"QML warning: {message}", file=sys.stderr)

    # Connect before loading Main.qml so component creation, binding and runtime warnings
    # are all visible. The AppImage smoke test treats any QML warning as a failure.
    engine.warnings.connect(collect_qml_warnings)
    engine.rootContext().setContextProperty("continuityApiConfig", api_config)
    engine.load(str(qml))
    roots = engine.rootObjects()
    if not roots:
        print("QML failed to load (see the messages above)", file=sys.stderr)
        return 1

    if smoke_test:
        root = roots[0]
        if not int(root.property("apiPort") or 0) or not root.property("apiToken"):
            print("QML loaded without the private daemon API config", file=sys.stderr)
            return 3
        # Drive a real Qt event loop so XMLHttpRequest completion callbacks are dispatched.
        deadline = QTimer()
        deadline.setSingleShot(True)
        deadline.timeout.connect(app.quit)
        deadline.start(5000)
        app.exec()
        if qml_warnings:
            print(
                f"QML smoke test failed: {len(qml_warnings)} warning(s) were emitted",
                file=sys.stderr,
            )
            return 5
        if not root.property("apiStatusReceived"):
            error = str(root.property("lastError") or "no status response")
            print(f"QML could not fetch daemon status: {error}", file=sys.stderr)
            return 4
        print("QML smoke test passed (private API config loaded; authenticated daemon status received)")
        return 0

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
