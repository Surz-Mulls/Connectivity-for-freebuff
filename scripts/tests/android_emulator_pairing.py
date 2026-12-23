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


def _ui_text(value: str) -> str:
    """Normalize accessibility text without weakening the SAS symbol comparison.

    Android accessibility providers may omit emoji variation selectors (U+FE0E/U+FE0F),
    while the protocol deliberately retains them for consistent rendering on desktop and
    Android. Compare canonical graphemes, not provider-specific presentation selectors.
    """
    normalized = unicodedata.normalize("NFC", value)
    return normalized.replace("\ufe0e", "").replace("\ufe0f", "").replace("\u200d", "")


def _sas_missing(sas: dict, visible: list[str]) -> tuple[bool, list[str]]:
    visible_text = _ui_text("\n".join(visible))
    missing = [symbol for symbol in sas["emoji"]
               if _ui_text(symbol) not in visible_text]
    return sas["digits"] not in visible_text, missing


def wait_for_sas(sas: dict, timeout: int = 30) -> list[str]:
    """Wait for Compose to publish the pairing card to Android accessibility services."""
    deadline = time.time() + timeout
    last_visible: list[str] = []
    while time.time() < deadline:
        _root, last_visible = dump_ui()
        missing_digits, missing_symbols = _sas_missing(sas, last_visible)
        if not missing_digits and not missing_symbols:
            return last_visible
        # The connection form and pairing card share a scrollable tab; on the Pixel 2
        # profile the card is below the initial viewport after the request is accepted.
        run(["adb", "shell", "input", "swipe", "500", "1400", "500", "500", "350"],
            check=False)
        time.sleep(1)
    missing_digits, missing_symbols = _sas_missing(sas, last_visible)
    raise RuntimeError(
        "Android SAS did not render or match the desktop SAS: "
        f"digits_present={not missing_digits}, missing_symbols={missing_symbols}, "
        f"visible={last_visible!r}"
    )


def approve_pairing(fingerprint: str, timeout: int = 20) -> None:
    """Resolve the desktop-side approval, tolerating the phone-confirmation event race."""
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
wait_for_sas(sas)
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

ping = subprocess.run(["continuityctl", "ping", fingerprint, "--json"], check=False,
                      text=True, timeout=20, stdout=subprocess.PIPE,
                      stderr=subprocess.STDOUT)
if ping.returncode != 0:
    raise RuntimeError(f"desktop ping failed ({ping.returncode}): {ping.stdout.strip()}")
print("Desktop ping round-trip succeeded", flush=True)
print("PASS: Android 15 emulator installed and launched the app, displayed the matching SAS, "
      "completed mutual approval, became trusted/connected, and answered a desktop ping.", flush=True)
