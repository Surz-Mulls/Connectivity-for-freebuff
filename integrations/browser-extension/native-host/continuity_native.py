#!/usr/bin/env python3
"""Native messaging host: forwards a browser tab URL to the local Continuity daemon.

Chrome speaks native messaging as: 4-byte little-endian length + UTF-8 JSON, both directions.
The URL is validated here (http/https only) and passed as argv to continuityctl — never through a
shell — so a hostile page cannot inject commands.
"""

from __future__ import annotations

import json
import os
import re
import struct
import subprocess
import sys
from urllib.parse import urlparse

MAX_MESSAGE = 1 << 20
MAX_URL = 8192
CONTINUITYCTL = os.environ.get("CONTINUITYCTL", "continuityctl")
FINGERPRINT_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _read_exactly(stream, count: int) -> bytes:
    """Native messaging framing must read the full announced payload; read(n) may return less."""
    chunks = bytearray()
    while len(chunks) < count:
        block = stream.read(count - len(chunks))
        if not block:
            raise EOFError("native-messaging payload truncated")
        chunks.extend(block)
    return bytes(chunks)


def read_message() -> dict | None:
    try:
        raw = _read_exactly(sys.stdin.buffer, 4)
        (length,) = struct.unpack("<I", raw)
        if length == 0 or length > MAX_MESSAGE:
            return None
        payload = _read_exactly(sys.stdin.buffer, length)
        decoded = json.loads(payload.decode("utf-8"))
        return decoded if isinstance(decoded, dict) else None
    except (EOFError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def write_message(payload: dict) -> None:
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    sys.stdout.buffer.write(struct.pack("<I", len(body)) + body)
    sys.stdout.buffer.flush()


def validate_url(raw: object) -> tuple[str | None, str | None]:
    if not isinstance(raw, str) or not raw or len(raw) > MAX_URL:
        return None, "URL is empty or too long"
    # Reject control characters rather than relying on URL parsers to silently strip them.
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in raw):
        return None, "URL contains control characters"
    try:
        parsed = urlparse(raw)
        hostname = parsed.hostname
        # Accessing .port raises ValueError for malformed or out-of-range ports.
        port = parsed.port
    except ValueError:
        return None, "URL authority or port is malformed"
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc or not hostname:
        return None, "only http(s) URLs with a host may be sent"
    if parsed.username is not None or parsed.password is not None:
        return None, "URLs with embedded credentials are rejected"
    if port is not None and not 1 <= port <= 65535:
        return None, "invalid URL port"
    return raw, None


def _connected_fingerprint(snapshot: object) -> tuple[str | None, str | None]:
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("devices"), list):
        return None, "daemon returned an invalid device list"
    for device in snapshot["devices"]:
        if not isinstance(device, dict) or device.get("state") != "connected":
            continue
        fingerprint = device.get("fingerprint")
        if isinstance(fingerprint, str) and FINGERPRINT_RE.fullmatch(fingerprint):
            return fingerprint, None
    return None, "no connected phone"


def handoff(url: str, title: str = "") -> dict:
    try:
        state = subprocess.run(
            [CONTINUITYCTL, "status", "--json"],
            capture_output=True, timeout=10, check=False,
        )
        if state.returncode != 0:
            return {"ok": False, "accepted": False, "error": "could not read daemon status"}
        snapshot = json.loads(state.stdout or b"{}")
        fingerprint, error = _connected_fingerprint(snapshot)
        if fingerprint is None:
            return {"ok": False, "accepted": False, "error": error or "no connected phone"}

        result = subprocess.run(
            [CONTINUITYCTL, "handoff", fingerprint, url, "--json"],
            capture_output=True, timeout=30, check=False,
        )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).decode("utf-8", "replace")[:200]
            return {"ok": False, "accepted": False,
                    "error": f"handoff failed: {detail or 'continuityctl returned non-zero'}"}

        reply = json.loads(result.stdout or b"{}")
        if not isinstance(reply, dict):
            return {"ok": False, "accepted": False, "error": "daemon returned an invalid handoff response"}

        # The CLI prints the IPC result body. Require its explicit accepted:true flag;
        # never treat a generic ok:true or a missing flag as proof of acceptance.
        accepted = reply.get("accepted") is True
        if not accepted:
            return {"ok": False, "accepted": False,
                    "error": str(reply.get("error") or "phone did not accept the handoff")[:200]}
        return {"ok": True, "accepted": True}
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return {"ok": False, "accepted": False, "error": "daemon unavailable or returned invalid data"}


def main() -> int:
    message = read_message()
    if message is None:
        write_message({"ok": False, "accepted": False, "error": "invalid message"})
        return 1
    url, error = validate_url(message.get("url"))
    if url is None:
        write_message({"ok": False, "accepted": False, "error": error})
        return 1
    result = handoff(url, str(message.get("title", ""))[:200])
    write_message(result)
    return 0 if result["accepted"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
