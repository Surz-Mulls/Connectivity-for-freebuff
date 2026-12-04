"""Media metadata and transport controls.

Media support was a permanent ``capability.denied`` before this module: the protocol constants
existed but the daemon neither advertised the capability nor validated a command. The phone is the
owner of the media session; the desktop only displays what the phone reports and sends an
allowlisted transport command back. Nothing here invents metadata.

Validation is separated from the asyncio plumbing so it is unit-testable without a device.
"""

from __future__ import annotations

from .protocol import ProtocolError

#: the only transport commands a peer may ask the phone to perform. No arbitrary key events.
ALLOWED_MEDIA_COMMANDS = ("play", "pause", "play_pause", "next", "previous", "stop")

MAX_APP = 64
MAX_TEXT = 256
MAX_POSITION_MS = 24 * 60 * 60 * 1000   # one day; longer values are implausible and rejected


def normalize_command(value: object) -> str:
    """Return an allowlisted command or raise ``protocol.unsupported``.

    The allowlist is the security boundary: a media command is not a general key-injection channel,
    and the phone must never receive e.g. ``shell`` or an arbitrary media key code from the LAN.
    """
    if not isinstance(value, str) or value not in ALLOWED_MEDIA_COMMANDS:
        raise ProtocolError("protocol.unsupported",
                            f"media command must be one of {', '.join(ALLOWED_MEDIA_COMMANDS)}")
    return value


def normalize_state(body: dict) -> dict:
    """Validate a ``media.state`` body and return the display-safe subset.

    Required fields follow the protocol (``app``, ``playing``). Optional metadata is bounded and
    type-checked; a session that reports an implausible duration or a non-boolean playing flag is a
    protocol error rather than something the UI has to guess about.
    """
    if not isinstance(body, dict):
        raise ProtocolError("protocol.json", "media state must be an object")
    app = body.get("app")
    if not isinstance(app, str) or not app.strip() or len(app) > MAX_APP:
        raise ProtocolError("protocol.json", "media.app must be a short package name")
    playing = body.get("playing")
    if not isinstance(playing, bool):
        raise ProtocolError("protocol.json", "media.playing must be a boolean")
    state = {
        "app": app.strip()[:MAX_APP],
        "playing": playing,
        "title": _text(body.get("title")),
        "artist": _text(body.get("artist")),
        "album": _text(body.get("album")),
        "duration_ms": _position(body.get("duration_ms")),
        "position_ms": _position(body.get("position_ms")),
        "actions": _actions(body.get("actions")),
    }
    if state["duration_ms"] and state["position_ms"] > state["duration_ms"]:
        state["position_ms"] = state["duration_ms"]
    return state


def _text(value: object) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ProtocolError("protocol.json", "media metadata must be a string")
    return value.strip()[:MAX_TEXT]


def _position(value: object) -> int:
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProtocolError("protocol.json", "media position must be an integer")
    if value < 0 or value > MAX_POSITION_MS:
        raise ProtocolError("protocol.json", "media position is out of range")
    return value


def _actions(value: object) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ProtocolError("protocol.json", "media.actions must be a list of strings")
    return [item for item in value if item in ALLOWED_MEDIA_COMMANDS][:len(ALLOWED_MEDIA_COMMANDS)]
