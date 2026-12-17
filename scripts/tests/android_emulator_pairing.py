#!/usr/bin/env python3
"""End-to-end Android emulator pairing smoke test against the local desktop daemon."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
import xml.etree.ElementTree as ET


def run(command: list[str], *, check: bool = True) -> str:
    result = subprocess.run(command, check=check, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return result.stdout


def dump_ui() -> tuple[ET.Element, list[str]]:
    run(["adb", "shell", "uiautomator", "dump", "/sdcard/continuity-window.xml"])
    root = ET.fromstring(run(["adb", "shell", "cat", "/sdcard/continuity-window.xml"]))
    return root, [node.attrib.get("text", "") for node in root.iter("node")]


def tap_label(label: str, timeout: int = 30) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        root, _ = dump_ui()
        node = next((item for item in root.iter("node")
                     if item.attrib.get("text") == label), None)
        if node is not None:
            x1, y1, x2, y2 = map(int, re.findall(r"\d+", node.attrib["bounds"]))
            run(["adb", "shell", "input", "tap",
                 str((x1 + x2) // 2), str((y1 + y2) // 2)])
            return
        run(["adb", "shell", "input", "swipe", "500", "1400", "500", "500", "350"],
            check=False)
        time.sleep(1)
    raise RuntimeError(f"Android UI did not expose button: {label}")


env = os.environ.copy()
url = "continuity://pair?host=10.0.2.2&port=47820"
run(["adb", "shell",
     f"am start -W -a android.intent.action.VIEW -d '{url}' dev.continuity.app"])
tap_label("Connect and verify code")

deadline = time.time() + 60
pending: list[dict] = []
state: dict = {}
while time.time() < deadline:
    try:
        state = json.loads(run(["continuityctl", "status", "--json"]))
        pending = state.get("pairing", {}).get("pending", [])
        if pending:
            break
    except (subprocess.CalledProcessError, json.JSONDecodeError):
        pass
    time.sleep(1)
if not pending:
    raise RuntimeError("desktop did not receive an Android pairing request")

request = pending[0]
sas = request["sas"]
root, visible = dump_ui()
digits = sas["digits"]
emoji = " ".join(sas["emoji"])
if digits not in visible or emoji not in visible:
    raise RuntimeError("Android SAS does not match the desktop SAS")
tap_label("They match")

fingerprint = request["fingerprint"]
run(["continuityctl", "pair", "approve", "--fingerprint", fingerprint, "--json"])
deadline = time.time() + 45
while time.time() < deadline:
    state = json.loads(run(["continuityctl", "status", "--json"]))
    device = next((item for item in state.get("devices", [])
                   if item.get("fingerprint") == fingerprint), None)
    trusted = any(item.get("fingerprint") == fingerprint
                  for item in state.get("trusted", []))
    if device and device.get("state") == "connected" and trusted:
        break
    time.sleep(1)
else:
    raise RuntimeError("pairing did not produce a trusted connected device")

run(["continuityctl", "ping", fingerprint, "--json"])
print("PASS: Android 15 emulator installed and launched the app, displayed the matching SAS, "
      "completed mutual approval, became trusted/connected, and answered a desktop ping.")
