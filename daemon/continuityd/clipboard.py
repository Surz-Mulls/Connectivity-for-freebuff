"""Clipboard sync with direction gating, loop suppression and sensitive-content policy.

Honest about Android: Android 15 blocks background clipboard *reads*, so phone→desktop automatic
sync is only advertised when the phone client can actually read (foreground/Quick Settings/share).
The desktop never invents content: if no real clipboard tool is present it reports the capability
as unavailable instead of pretending.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .config import Settings, data_dir
from .images import (ALLOWED_IMAGE_MIMES, EXTENSION_BY_MIME, MAX_IMAGE_BYTES,
                     ImageError, ImageInfo, inspect_image)
from .protocol import Msg, ProtocolError
from .session import Session, SessionError

MAX_TEXT_BYTES = 1 << 20

OTP_RE = re.compile(r"\b(?:[A-Z0-9]{4}[- ]?){1,2}[A-Z0-9]{2,6}\b")
SENSITIVE_HINTS = ("password", "passwd", "secret", "private key", "api key", "recovery code",
                   "-----begin", "2fa", "one-time code", "verification code")


def digest_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def looks_sensitive(text: str) -> bool:
    """Conservative heuristic used to *block by default*, never to justify forwarding."""
    lowered = text.lower()
    if any(hint in lowered for hint in SENSITIVE_HINTS):
        return True
    # 6-8 digit standalone codes are the classic OTP shape
    if re.fullmatch(r"\s*\d{6,8}\s*", text):
        return True
    return bool(OTP_RE.fullmatch(text.strip()) and len(text.strip()) <= 12)


@dataclass
class ClipboardBackend:
    read_cmd: list[str] | None
    write_cmd: list[str] | None
    name: str
    #: MIME enumeration; a backend without this cannot claim image support.
    list_types_cmd: list[str] | None = None
    #: command template containing ``{mime}``; arguments are never shell-interpolated
    read_image_cmd: list[str] | None = None
    write_image_cmd: list[str] | None = None

    @property
    def available(self) -> bool:
        return bool(self.read_cmd or self.write_cmd)

    @property
    def supports_images(self) -> bool:
        return bool(self.list_types_cmd and self.read_image_cmd and self.write_image_cmd)


def detect_backend() -> ClipboardBackend:
    """Pick the first real clipboard tool on this session; never shell out through a string."""
    if shutil.which("wl-paste") and shutil.which("wl-copy"):
        return ClipboardBackend(
            ["wl-paste", "--no-newline"], ["wl-copy"], "wayland",
            list_types_cmd=["wl-paste", "--list-types"],
            read_image_cmd=["wl-paste", "--type", "{mime}"],
            write_image_cmd=["wl-copy", "--type", "{mime}"],
        )
    if shutil.which("xclip"):
        return ClipboardBackend(
            ["xclip", "-selection", "clipboard", "-o"],
            ["xclip", "-selection", "clipboard", "-i"], "x11",
            list_types_cmd=["xclip", "-selection", "clipboard", "-t", "TARGETS", "-o"],
            read_image_cmd=["xclip", "-selection", "clipboard", "-t", "{mime}", "-o"],
            write_image_cmd=["xclip", "-selection", "clipboard", "-t", "{mime}", "-i"],
        )
    return ClipboardBackend(None, None, "unavailable")


class ClipboardService:
    def __init__(self, settings: Settings, emit: Callable[[str, dict], None] | None = None,
                 backend: ClipboardBackend | None = None):
        self.settings = settings
        self.emit = emit or (lambda event, data: None)
        self.backend = backend or detect_backend()
        self.last_digest = ""
        self.last_text = ""
        #: pending auto-clear timer for forwarded sensitive text (see ``clipboard_auto_clear_s``)
        self._clear_handle: asyncio.TimerHandle | None = None
        self.status = {
            "backend": self.backend.name,
            "available": self.backend.available,
            "image_backend": self.backend.supports_images,
            "images_enabled": bool(settings.clipboard_images),
            "direction": settings.clipboard_direction,
            "last_result": "idle",
        }

    # ---------------------------------------------------------------- policy
    def can_send_to_phone(self) -> bool:
        return (self.settings.feature_allowed("clipboard")
                and self.settings.clipboard_enabled
                and self.settings.clipboard_direction in ("both", "to_phone"))

    def can_receive_from_phone(self) -> bool:
        return (self.settings.feature_allowed("clipboard")
                and self.settings.clipboard_enabled
                and self.settings.clipboard_direction in ("both", "to_desktop"))

    # ---------------------------------------------------------------- local clipboard
    def read_local(self) -> str:
        if not self.backend.read_cmd:
            raise SessionError("capability.denied", "no clipboard tool available on this desktop")
        try:
            result = subprocess.run(self.backend.read_cmd, capture_output=True, timeout=5,
                                    check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise SessionError("internal", f"clipboard read failed: {exc}") from exc
        if result.returncode != 0:
            return ""
        return result.stdout.decode("utf-8", "replace")[:MAX_TEXT_BYTES]

    def write_local(self, text: str) -> bool:
        if not self.backend.write_cmd:
            return False
        try:
            result = subprocess.run(self.backend.write_cmd, input=text.encode(), timeout=5,
                                    check=False, capture_output=True)
            # A successful exec is not a successful copy: a missing display, a closed seat or
            # a rejected selection still exits non-zero, and reporting true would make the phone
            # believe text reached a clipboard it never reached.
            return result.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    # ---------------------------------------------------------------- image clipboard
    @staticmethod
    def _expand(template: list[str], mime: str) -> list[str]:
        return [part.replace("{mime}", mime) for part in template]

    def read_local_image(self) -> tuple[bytes, ImageInfo] | None:
        """Return the first allowlisted image on the local clipboard, or None.

        MIME enumeration and the read are separate argument-array invocations. The bytes are
        sniffed and bounded before they can reach a transfer; a label such as ``image/svg+xml``
        is never read even if the clipboard advertises it.
        """
        if not self.backend.supports_images:
            raise SessionError("capability.denied",
                               "this desktop clipboard cannot enumerate image MIME types")
        try:
            listed = subprocess.run(self.backend.list_types_cmd, capture_output=True, timeout=5,
                                    check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise SessionError("internal", f"clipboard MIME listing failed: {exc}") from exc
        if listed.returncode != 0:
            return None
        offered = [line.strip() for line in listed.stdout.decode("utf-8", "replace").splitlines()]
        mime = next((value for value in offered if value in ALLOWED_IMAGE_MIMES), None)
        if mime is None:
            return None
        try:
            result = subprocess.run(self._expand(self.backend.read_image_cmd or [], mime),
                                    capture_output=True, timeout=10, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise SessionError("internal", f"clipboard image read failed: {exc}") from exc
        if result.returncode != 0:
            raise SessionError("internal", "clipboard image read was rejected by the backend")
        try:
            info = inspect_image(result.stdout, mime)
        except ImageError as exc:
            raise SessionError(exc.code, exc.message) from exc
        return result.stdout, info

    def write_local_image(self, data: bytes, mime: str) -> bool:
        if not self.backend.supports_images or not self.backend.write_image_cmd:
            return False
        try:
            inspect_image(data, mime)
        except ImageError:
            return False
        try:
            result = subprocess.run(self._expand(self.backend.write_image_cmd, mime), input=data,
                                    capture_output=True, timeout=10, check=False)
            return result.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def accept_image_bytes(self, data: bytes, mime: str) -> dict:
        """Apply a fully staged, digest-checked image received from the authenticated peer."""
        if (not self.can_receive_from_phone() or not self.settings.clipboard_images):
            raise SessionError("privacy.blocked", "image clipboard receiving is disabled")
        try:
            info = inspect_image(data, mime)
        except ImageError as exc:
            raise SessionError(exc.code, exc.message) from exc
        applied = self.write_local_image(data, info.mime)
        self.last_digest = info.sha256
        self.last_text = ""     # never retain image bytes in the service state
        self.status["last_result"] = "applied" if applied else "received-no-backend"
        # Metadata only: no bytes, no content preview, no temporary path in an event.
        self.emit("clipboard.updated", {"digest": info.sha256, "source": "phone",
                                        "sensitive": False, "applied": applied,
                                        "kind": "image", "mime": info.mime,
                                        "width": info.width, "height": info.height})
        return {"digest": info.sha256, "applied": applied,
                "reason": "" if applied else "no image clipboard backend on this desktop",
                "mime": info.mime, "width": info.width, "height": info.height}

    async def push_local_image(self, session: Session, transfers) -> dict:
        if not self.can_send_to_phone() or not self.settings.clipboard_images:
            raise SessionError("privacy.blocked", "image clipboard sending is disabled")
        if "clipboard.images" not in (session.peer.caps if session.peer else set()):
            raise SessionError("capability.denied", "the phone did not advertise clipboard.images")
        local = self.read_local_image()
        if local is None:
            raise SessionError("capability.denied", "the local clipboard has no allowed image")
        data, info = local
        fd, temp_name = tempfile.mkstemp(prefix="clipboard-image-", suffix="." +
                                         EXTENSION_BY_MIME[info.mime], dir=str(data_dir()))
        temp = Path(temp_name)
        try:
            with __import__("os").fdopen(fd, "wb") as handle:
                handle.write(data)
            __import__("os").chmod(temp, 0o600)
            transfer = await transfers.send_file(
                session, temp, dest_name=f"clipboard.{EXTENSION_BY_MIME[info.mime]}",
                purpose="clipboard-image", mime=info.mime)
        finally:
            temp.unlink(missing_ok=True)
        if transfer.state != "done":
            raise SessionError("internal", transfer.error or "image transfer failed")
        self.last_digest = info.sha256
        self.status["last_result"] = "sent-image"
        self.emit("clipboard.sent", {"digest": info.sha256, "kind": "image",
                                     "mime": info.mime, "width": info.width,
                                     "height": info.height})
        return {"digest": info.sha256, "mime": info.mime, "width": info.width,
                "height": info.height, "transfer": transfer.public()}

    # ---------------------------------------------------------------- remote
    async def push_local(self, session: Session) -> dict:
        if not self.can_send_to_phone():
            raise SessionError("privacy.blocked", "clipboard sending is disabled")
        text = self.read_local()
        if not text:
            raise SessionError("capability.denied", "local clipboard is empty or unavailable")
        sensitive = looks_sensitive(text)
        if sensitive and not self.settings.clipboard_allow_sensitive:
            raise SessionError("privacy.blocked",
                               "clipboard content looks sensitive; enable sensitive sharing first")
        digest = digest_text(text)
        result = await session.request(Msg.CLIPBOARD_SET, {
            "kind": "text", "data": text, "digest": digest, "sensitive": sensitive,
        })
        # Record what we just sent so the phone echoing it back is suppressed as a duplicate
        # (previously only inbound text updated the digest, so a push could bounce straight back).
        self.last_digest, self.last_text = digest, text
        if sensitive:
            self._schedule_auto_clear(digest)
        # Metadata only: the activity shelf records that text moved and how long it was, never
        # the text itself.
        self.emit("clipboard.sent", {"digest": digest, "length": len(text),
                                     "sensitive": sensitive})
        return result

    async def on_set(self, session: Session, body: dict) -> dict:
        if not self.can_receive_from_phone():
            raise SessionError("privacy.blocked", "clipboard receiving is disabled")
        kind = body.get("kind")
        if kind != "text":
            raise SessionError("capability.denied", "only text clipboard sync is implemented")
        source = body.get("source", "")
        if source not in ("", "otp"):
            raise ProtocolError("protocol.json", "unknown clipboard source")
        if source == "otp" and not self.settings.verification_code_handoff:
            raise SessionError("privacy.blocked", "verification-code handoff is disabled")
        text = body.get("data")
        if not isinstance(text, str):
            raise ProtocolError("protocol.json", "clipboard data must be a string")
        if len(text.encode()) > MAX_TEXT_BYTES:
            raise ProtocolError("limit.exceeded", "clipboard text too large")
        digest = str(body.get("digest", ""))
        if digest != digest_text(text):
            raise ProtocolError("protocol.json", "clipboard digest mismatch")
        if digest == self.last_digest:
            return {"digest": digest, "applied": False, "reason": "duplicate"}
        sensitive = bool(body.get("sensitive")) or looks_sensitive(text)
        otp_handoff = source == "otp" and self.settings.verification_code_handoff
        if sensitive and not self.settings.clipboard_allow_sensitive and not otp_handoff:
            self.status["last_result"] = "blocked-sensitive"
            self.emit("clipboard.blocked", {"reason": "sensitive content", "digest": digest})
            raise SessionError("privacy.blocked", "sensitive clipboard content is blocked")
        applied = self.write_local(text)
        self.last_digest = digest
        self.last_text = text
        if sensitive:
            self._schedule_auto_clear(digest)
        self.status["last_result"] = "applied" if applied else "received-no-backend"
        # No preview: clipboard content must not leave this service over IPC/event streams, and
        # the UI only ever needs the direction/result. The shelf records the length, not the text.
        self.emit("clipboard.updated", {"digest": digest, "source": "phone",
                                        "sensitive": sensitive, "applied": applied,
                                        "length": len(text)})
        return {"digest": digest, "applied": applied,
                "reason": "" if applied else "no clipboard tool on this desktop"}

    def clear_local(self) -> bool:
        """Auto-clear after a sensitive handoff; never leaves the text in our own state."""
        self._cancel_auto_clear()
        cleared = self.write_local("")
        self.last_digest = ""
        self.last_text = ""
        self.status["last_result"] = "cleared"
        self.emit("clipboard.cleared", {})
        return cleared

    # ---------------------------------------------------------------- auto-clear
    def _schedule_auto_clear(self, digest: str) -> None:
        """Clear the local clipboard after ``clipboard_auto_clear_s`` for sensitive text.

        The setting existed but nothing read it, so forwarded passwords and codes stayed on the
        desktop clipboard forever. Zero (or negative) disables the timer.
        """
        try:
            delay = float(self.settings.clipboard_auto_clear_s or 0)
        except (TypeError, ValueError):
            delay = 0.0
        if delay <= 0:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # no loop (sync unit call): nothing to schedule on
            return
        self._cancel_auto_clear()
        self._clear_handle = loop.call_later(delay, self._auto_clear, digest)

    def _cancel_auto_clear(self) -> None:
        handle, self._clear_handle = self._clear_handle, None
        if handle is not None:
            handle.cancel()

    def _auto_clear(self, digest: str) -> None:
        self._clear_handle = None
        # Only clear the text we scheduled: a newer clipboard value must not be wiped.
        if digest and self.last_digest != digest:
            return
        self.clear_local()
