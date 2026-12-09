"""User-mediated call and SMS handoff.

The desktop never places a call and never sends an SMS. It validates a number and a short text,
then asks the phone to show the system dialer or the SMS composer. The phone must advertise the
exact capability, and a phone that lacks the handler returns an explicit refusal.

Data boundaries:
* only a phone number and (for SMS) up to 1000 characters leave the desktop;
* no contact book, call log, SMS database or message history is read on the phone;
* ``phone.contacts`` is a bounded, explicit lookup that requires READ_CONTACTS on the phone and
  returns at most ten name/number pairs.
"""

from __future__ import annotations

import re
from typing import Any

from .protocol import Msg
from .session import Session, SessionError

MAX_DIGITS = 15
MAX_TEXT = 1000
NUMBER_FILLER = re.compile(r"[\s()./-]")
_DIGITS = re.compile(r"^\+?[0-9]+$")


def normalize_number(value: Any) -> str:
    """Return a dial-safe number, or raise. Letters and URI metacharacters are refused."""
    if not isinstance(value, str):
        raise SessionError("protocol.json", "phone number must be a string")
    raw = value.strip()
    if len(raw) > 64:
        raise SessionError("protocol.json", "phone number is too long")
    if any(ord(char) < 32 for char in raw):
        raise SessionError("protocol.json", "control characters are not allowed in a number")
    cleaned = NUMBER_FILLER.sub("", raw)
    if not _DIGITS.match(cleaned):
        raise SessionError("protocol.json", "phone number may contain only digits, spaces, "
                                            "dashes, dots, parentheses, a slash and one leading +")
    digits = cleaned.lstrip("+")
    if not 3 <= len(digits) <= MAX_DIGITS:
        raise SessionError("protocol.json", "phone number has an invalid digit count")
    return cleaned


def normalize_text(value: Any) -> str:
    if not isinstance(value, str):
        raise SessionError("protocol.json", "message text must be a string")
    text = value.replace("\x00", "").strip()
    if not text:
        raise SessionError("protocol.json", "message text is empty")
    if len(text) > MAX_TEXT:
        raise SessionError("limit.exceeded", "message text is longer than 1000 characters")
    return text


def _require_phone_capability(session: Session, capability: str) -> None:
    caps = getattr(getattr(session, "peer", None), "caps", set()) or set()
    if capability not in caps:
        raise SessionError("capability.denied", f"the phone did not advertise {capability}")


class CommsService:
    """Desktop-side requests. Each one is a user-visible handoff, never a silent action."""

    async def dial(self, session: Session, number: Any) -> dict:
        normalized = normalize_number(number)
        _require_phone_capability(session, "phone.dial")
        reply = await session.request(Msg.PHONE_DIAL, {"number": normalized}, timeout=12)
        return dict(reply.get("body") or {})

    async def compose_sms(self, session: Session, number: Any, text: Any) -> dict:
        normalized = normalize_number(number)
        message = normalize_text(text)
        _require_phone_capability(session, "sms.send")
        reply = await session.request(Msg.PHONE_SMS,
                                      {"number": normalized, "text": message}, timeout=12)
        return dict(reply.get("body") or {})

    async def contacts(self, session: Session, query: Any) -> dict:
        if not isinstance(query, str) or len(query.strip()) > 64:
            raise SessionError("protocol.json", "contact query must be a short string")
        cleaned = query.strip()
        _require_phone_capability(session, "phone.contacts")
        reply = await session.request(Msg.PHONE_CONTACTS, {"query": cleaned}, timeout=12)
        return dict(reply.get("body") or {})
