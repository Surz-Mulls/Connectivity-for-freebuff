#!/usr/bin/env python3
"""Drive the desktop GUI against a real daemon and a fake phone.

usage: harness.py <dir containing qml/>   (run with a Python that has continuityd and PySide6)
Fails on QML warnings, internal/unknown-command errors, or an approved phone not "connected".
It invokes each visible button's signals; it does not synthesise pointer events.
"""
import asyncio, json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path

app_dir = Path(sys.argv[1]).resolve()
tmp = Path(tempfile.mkdtemp(prefix="cg-"))
for var, name in [("HOME", "h"), ("XDG_RUNTIME_DIR", "r"), ("XDG_CONFIG_HOME", "c"),
                  ("XDG_STATE_HOME", "s"), ("XDG_DATA_HOME", "d")]:
    (tmp / name).mkdir(mode=0o700)
    os.environ[var] = str(tmp / name)
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QMetaObject, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QJSValue, QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow  # noqa: F401 - registers item wrappers
from continuityd.config import Settings, api_config_path
from continuityd.identity import Identity
from continuityd.session import Session, connect
from continuityd.trust import TrustStore

failures, warnings = [], []
daemon = subprocess.Popen([sys.executable, "-c", "from continuityd.cli import main; main()", "run"],
                          stdout=open(tmp / "daemon.log", "w"), stderr=subprocess.STDOUT)


def on_message(kind, context, message):
    if kind.name in ("QtWarningMsg", "QtCriticalMsg", "QtFatalMsg") or "Error:" in message:
        if "propagateSizeHints" not in message:
            warnings.append(message)


def plain(value):
    return value.toVariant() if isinstance(value, QJSValue) else value


async def phone(port):
    identity = Identity.load_or_create(tmp / "phone", "Fake Mi 12")

    async def approve(peer):
        return True

    async def handler(session, msg):
        return {**msg["body"], "ok": True, "accepted": True}  # replies echo request ids

    async def blob(session, header, data):
        pass

    reader, writer = await connect("127.0.0.1", port)
    session = Session(identity=identity, trust=TrustStore.load(tmp / "phone-trust.json"),
                      settings=Settings.load(tmp / "phone-settings.json"), handler=handler,
                      blob_handler=blob, capabilities=CAPS, initiator=True, pair_approver=approve)
    await session.run(reader, writer)


try:
    for _ in range(900):
        if api_config_path().exists():
            break
        time.sleep(0.1)
    print("daemon log at start:", (tmp / "daemon.log").read_text()[-4000:], flush=True)
    config = json.loads(api_config_path().read_text())
    qInstallMessageHandler(on_message)
    app = QGuiApplication([sys.argv[0]])
    engine = QQmlApplicationEngine()
    engine.warnings.connect(lambda errs: warnings.extend(e.toString() for e in errs))
    engine.rootContext().setContextProperty("continuityApiConfig", config)
    engine.load(str(app_dir / "qml" / "Main.qml"))
    root = engine.rootObjects()[0]

    def pump(seconds):
        end = time.time() + seconds
        while time.time() < end:
            app.processEvents()
            time.sleep(0.01)

    def status():
        return plain(root.property("status")) or {}

    def items():
        content = root.contentItem()
        stack = [content.parentItem() or content]
        while stack:
            item = stack.pop()
            stack.extend(item.childItems())
            yield item

    def inherits(item, name):
        meta = item.metaObject()
        while meta:
            if meta.className() == name:
                return True
            meta = meta.superClass()
        return False

    def buttons():
        return [i for i in items() if inherits(i, "QQuickAbstractButton")
                and i.isVisible() and i.isEnabled()]

    def click(button):
        label = str(button.property("text") or button.objectName() or button.metaObject().className())
        root.setProperty("toast", "")
        if button.property("checkable"):
            QMetaObject.invokeMethod(button, "toggle")
            QMetaObject.invokeMethod(button, "toggled")
        QMetaObject.invokeMethod(button, "clicked")
        pump(1.5)
        toast = str(root.property("toast"))
        print(f"click {label!r}: {toast or 'ok'}")
        if "internal" in toast or "unknown" in toast.lower():
            failures.append(f"{label}: {toast}")

    pump(3)
    CAPS = set(status().get("daemon", {}).get("capabilities", []))
    if not CAPS:
        from continuityd import protocol
        CAPS = set(getattr(protocol, "CAPABILITIES", []))
    status_port = int(status()["daemon"]["port"])
    threading.Thread(target=lambda: asyncio.run(phone(status_port)), daemon=True).start()
    for _ in range(20):
        pump(1)
        approve = [b for b in buttons() if str(b.property("text")) == "Approve"]
        if approve:
            click(approve[0])
            break
    else:
        failures.append("no Approve button appeared for the pairing phone")
    pump(4)
    states = [(d.get("name"), d.get("state")) for d in status().get("devices", [])]
    print("devices after approval:", states)
    if not any(state == "connected" for _, state in states):
        failures.append(f"approved phone is not connected: {states}")

    tabs = next(i for i in items() if inherits(i, "QQuickTabBar"))
    risky = ("revoke", "forget", "unpair", "disconnect", "remove", "delete", "stop", "pause")
    total = 0
    for late in (False, True):
        for index in range(int(tabs.property("count"))):
            tabs.setProperty("currentIndex", index)
            pump(1)
            for n in range(len(buttons())):
                current = buttons()
                if n >= len(current):
                    break
                button = current[n]
                label = str(button.property("text")).lower()
                if inherits(button, "QQuickTabButton") or any(w in label for w in risky) != late:
                    continue
                click(button)
                total += 1
    print("controls clicked:", total)
    if total == 0:
        failures.append("no controls were clicked")
    pump(3)
finally:
    daemon.terminate()
    daemon.wait(timeout=10)

failures += [f"QML: {w}" for w in dict.fromkeys(warnings)]
if failures:
    print("\nFAILED\n" + "\n".join(failures))
    print((tmp / "daemon.log").read_text()[-3000:])
    os._exit(1)
print("PASSED")
os._exit(0)
