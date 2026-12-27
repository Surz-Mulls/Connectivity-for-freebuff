#!/usr/bin/env python3
"""End-to-end Android emulator pairing smoke test against the local desktop daemon."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
import unicodedata
import xml.etree.ElementTree as ET


def run(command: list[str], *, check: bool = True, timeout: int = 20) -> str:
    result = subprocess.run(command, check=check, text=True, timeout=timeout,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return result.stdout


def dump_ui() -> tuple[ET.Element, list[str]]:
    result = subprocess.run(
        ["adb", "shell", "uiautomator", "dump", "/sdcard/continuity-window.xml"],
        check=False, text=True, timeout=45,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    if result.returncode != 0:
        diagnostics = []
        for label, command in (
            ("device", ["adb", "devices", "-l"]),
            ("memory", ["adb", "shell", "dumpsys", "meminfo"]),
            ("activity", ["adb", "shell", "dumpsys", "activity", "activities"]),
            ("recent logcat", ["adb", "logcat", "-d", "-t", "600"]),
        ):
            try:
                captured = run(command, check=False, timeout=12)
            except (subprocess.TimeoutExpired, OSError) as exc:
                captured = f"<diagnostic command failed: {exc}>"
            diagnostics.append(f"--- {label} ---\n{captured[-12000:]}")
        raise RuntimeError(
            f"uiautomator dump exited {result.returncode}: {result.stdout}\n"
            + "\n".join(diagnostics)
        )
    root = ET.fromstring(run(["adb", "shell", "cat", "/sdcard/continuity-window.xml"], timeout=10))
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
                 str((x1 + x2) // 2), str((y1 + y2) // 2)], timeout=10)
            print(f"Tapped Android UI control: {label}", flush=True)
            return
        run(["adb", "shell", "input", "swipe", "500", "1400", "500", "500", "350"],
            check=False)
        time.sleep(1)
    raise RuntimeError(f"Android UI did not expose button: {label}")


def approve_pairing(fingerprint: str, timeout: int = 20) -> None:
    """Resolve the desktop-side approval, tolerating the phone-confirmation event race.

    Tapping "They match" can drop the in-flight session before continuityctl
    observes it. The pending request then reappears under the same fingerprint;
    retry until that window opens instead of failing the first attempt.
    """
    command = ["continuityctl", "pair", "approve", "--fingerprint", fingerprint, "--json"]
    deadline = time.time() + timeout
    last_output = ""
    while time.time() < deadline:
        result = subprocess.run(command, check=False, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=20)
        if result.returncode == 0:
            return
        last_output = result.stdout.strip()
        time.sleep(0.5)
    raise RuntimeError(f"desktop pairing approval failed: {last_output}")


env = os.environ.copy()
url = "continuity://pair?host=10.0.2.2&port=47820"
print("Launching Continuity pairing deep link on Android emulator", flush=True)
run(["adb", "shell",
     f"am start -W -a android.intent.action.VIEW -d '{url}' dev.continuity.app"], timeout=30)
tap_label("Connect and verify code")

deadline = time.time() + 60
pending: list[dict] = []
state: dict = {}
while time.time() < deadline:
    try:
        state = json.loads(run(["continuityctl", "status", "--json"], timeout=5))
        pending = state.get("pairing", {}).get("pending", [])
        if pending:
            break
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, json.JSONDecodeError):
        pass
    time.sleep(1)
if not pending:
    raise RuntimeError("desktop did not receive an Android pairing request")

request = pending[0]
print("Desktop received an Android pairing request", flush=True)
sas = request["sas"]
digits = sas["digits"]
emoji = " ".join(sas["emoji"])


def normalized_accessibility_text(values: list[str]) -> str:
    """Join Compose accessibility nodes and ignore optional emoji variation selectors."""
    normalized = []
    for value in values:
        # Android's font/accessibility stack may include or omit VS16 for the same emoji.
        value = unicodedata.normalize("NFC", value).replace(chr(0xFE0F), "")
        value = " ".join(value.split())
        if value:
            normalized.append(value)
    return " ".join(normalized)


# The pairing card is below the connection form in a vertical scroll container. Scroll the
# actual viewport while polling; otherwise UIAutomator can only see the form and never the SAS.
sas_deadline = time.time() + 45
visible: list[str] = []
digits_visible = False
emoji_visible = False
while time.time() < sas_deadline:
    _, visible = dump_ui()
    rendered = normalized_accessibility_text(visible)
    expected_digits = normalized_accessibility_text([digits])
    expected_emoji = normalized_accessibility_text([emoji])
    digits_visible = expected_digits in rendered
    emoji_visible = expected_emoji in rendered
    if digits_visible and emoji_visible:
        break
    run(["adb", "shell", "input", "swipe", "500", "1400", "500", "500", "350"],
        check=False, timeout=10)
    time.sleep(0.5)
else:
    raise RuntimeError(
        "Android pairing UI did not expose the exact desktop SAS while scrolling the "
        "connection page within 45 seconds "
        f"(digits_visible={digits_visible}, emoji_visible={emoji_visible}, "
        f"accessible_text={visible!r})"
    )
print("Android and desktop SAS digits/emojis match", flush=True)
tap_label("They match")

fingerprint = request["fingerprint"]
approve_pairing(fingerprint)
print("Desktop pairing approval accepted", flush=True)
deadline = time.time() + 45
while time.time() < deadline:
    state = json.loads(run(["continuityctl", "status", "--json"], timeout=5))
    device = next((item for item in state.get("devices", [])
                   if item.get("fingerprint") == fingerprint), None)
    trusted = any(item.get("fingerprint") == fingerprint
                  for item in state.get("trusted", []))
    if device and device.get("state") == "connected" and trusted:
        break
    time.sleep(1)
else:
    raise RuntimeError("pairing did not produce a trusted connected device")

ping_result = subprocess.run(
    ["continuityctl", "ping", fingerprint, "--json"],
    check=False, text=True, timeout=20,
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
)
if ping_result.returncode != 0:
    try:
        after_ping_status = run(["continuityctl", "status", "--json"], timeout=5)
    except Exception as exc:  # noqa: BLE001 - preserve ping failure diagnostics
        after_ping_status = f"<status query failed: {exc}>"
    try:
        phone_logcat = run(["adb", "logcat", "-d", "-t", "500"], check=False, timeout=20)
    except Exception as exc:  # noqa: BLE001 - preserve ping failure diagnostics
        phone_logcat = f"<logcat query failed: {exc}>"
    raise RuntimeError(
        "desktop ping round-trip failed "
        f"(exit={ping_result.returncode})\\n"
        f"ping output:\\n{ping_result.stdout}\\n"
        f"desktop status after ping:\\n{after_ping_status}\\n"
        f"Android logcat tail:\\n{phone_logcat[-16000:]}"
    )
print("Desktop ping round-trip succeeded", flush=True)
print("PASS: Android 15 emulator installed and launched the app, displayed the matching SAS, "
      "completed mutual approval, became trusted/connected, and answered a desktop ping.", flush=True)
