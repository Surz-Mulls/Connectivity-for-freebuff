"""Call/SMS/contact handoff: strict validation, capability truth and privacy gating."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from continuityd.comms import CommsService, normalize_number, normalize_text
from continuityd.config import Settings
from continuityd.core import DeviceManager
from continuityd.protocol import Msg
from continuityd.session import SessionError


class FakeSession:
    trusted = True

    def __init__(self, caps: set[str]):
        self.peer = SimpleNamespace(fingerprint="c" * 64, name="Mi 12", caps=caps)
        self.requests: list[tuple[str, dict]] = []

    async def request(self, msg_type, body=None, timeout=30.0):
        self.requests.append((msg_type, dict(body or {})))
        return {"type": msg_type, "body": {"ok": True, "delivered": "dialer"}}


def test_number_validation_is_narrow():
    assert normalize_number("+49 170 1234567") == "+491701234567"
    assert normalize_number("(555) 010-9999") == "5550109999"
    for bad in ("", "12", "abc123", "+", "1234567890123456", "555;DROP", "tel:+1555",
                "555\n0100", None, 5550100):
        with pytest.raises(SessionError):
            normalize_number(bad)


def test_sms_text_is_bounded():
    assert normalize_text("  hello\nworld  ") == "hello\nworld"
    for bad in ("", "   ", "\x00", None, "x" * 1001):
        with pytest.raises(SessionError):
            normalize_text(bad)


def test_dial_requires_the_phone_capability():
    service = CommsService()
    session = FakeSession(caps=set())
    with pytest.raises(SessionError) as exc:
        asyncio.run(service.dial(session, "+15550100"))
    assert "phone.dial" in str(exc.value)
    assert session.requests == []


def test_dial_and_sms_route_validated_payloads_only():
    service = CommsService()
    session = FakeSession(caps={"phone.dial", "sms.send", "phone.contacts"})
    result = asyncio.run(service.dial(session, " +1 (555) 010-0100 "))
    assert result["ok"] is True
    assert session.requests[-1] == (Msg.PHONE_DIAL, {"number": "+15550100100"})

    asyncio.run(service.compose_sms(session, "+15550100100", "See you at 8"))
    assert session.requests[-1][0] == Msg.PHONE_SMS
    assert session.requests[-1][1] == {"number": "+15550100100", "text": "See you at 8"}

    asyncio.run(service.contacts(session, " Ada "))
    assert session.requests[-1] == (Msg.PHONE_CONTACTS, {"query": "Ada"})
    with pytest.raises(SessionError):
        asyncio.run(service.contacts(session, "x" * 65))


def test_unsupported_capability_is_refused_without_a_request():
    session = FakeSession(caps={"phone.dial"})
    with pytest.raises(SessionError):
        asyncio.run(CommsService().contacts(session, "Ada"))
    assert session.requests == []


def _manager(tmp_path: Path, **overrides) -> DeviceManager:
    settings = Settings.load(tmp_path / "settings.json")
    for key, value in overrides.items():
        setattr(settings, key, value)
    manager = DeviceManager.__new__(DeviceManager)
    manager.settings = settings
    manager.sessions = {}
    manager.comms = CommsService()
    manager.emit = lambda *args, **kwargs: None
    return manager


def test_paused_comms_blocks_every_handoff(tmp_path):
    manager = _manager(tmp_path, paused_features=["comms"])
    session = FakeSession(caps={"phone.dial", "sms.send", "phone.contacts"})
    manager.sessions["c" * 64] = session
    for call in (lambda: manager.dial_phone("c" * 64, "+15550100"),
                 lambda: manager.compose_sms("c" * 64, "+15550100", "hi"),
                 lambda: manager.lookup_contacts("c" * 64, "Ada")):
        with pytest.raises(SessionError) as exc:
            asyncio.run(call())
        assert exc.value.code == "privacy.blocked"
    assert session.requests == []


def test_privacy_mode_blocks_comms_and_unknown_device_is_refused(tmp_path):
    manager = _manager(tmp_path, privacy_mode=True)
    manager.sessions["c" * 64] = FakeSession(caps={"phone.dial"})
    with pytest.raises(SessionError):
        asyncio.run(manager.dial_phone("c" * 64, "+15550100"))
    manager.settings.privacy_mode = False
    with pytest.raises(SessionError) as exc:
        asyncio.run(manager.dial_phone("d" * 64, "+15550100"))
    assert exc.value.code == "auth.required"


def test_call_state_events_are_state_only_and_persisted(tmp_path):
    from continuityd.core import Device

    manager = _manager(tmp_path)
    manager.devices = {}
    manager.settings.feature_allowed = lambda feature: True
    fingerprint = "c" * 64
    peer = SimpleNamespace(fingerprint=fingerprint, name="Mi 12", trusted=True,
                           caps={"phone.call.state"})
    session = SimpleNamespace(peer=peer)
    manager.devices[fingerprint] = Device(
        fingerprint=fingerprint, device_id="mi12", name="Mi 12",
        platform="android", caps=["phone.call.state"], state="connected",
    )
    records = []
    manager.activity = SimpleNamespace(
        record=lambda *args, **kwargs: records.append((args, kwargs))
    )
    events = []
    manager.emit = lambda event, data: events.append((event, data))

    manager._update_call_state(session, {"state": "ringing"})
    assert manager.devices[fingerprint].call_state == "ringing"
    assert records[-1][0][0] == "call"
    assert records[-1][1]["status"] == "ringing"
    assert events[-1][0] == "phone.call.state"
    assert events[-1][1]["state"] == "ringing"
    assert "number" not in events[-1][1]
    assert "caller" not in events[-1][1]

    manager._update_call_state(session, {"state": "ringing"})
    assert len(records) == 1
    with pytest.raises(SessionError):
        manager._update_call_state(session, {"state": "connected"})


def test_call_state_rejects_missing_capability_and_paused_comms(tmp_path):
    from continuityd.core import Device

    manager = _manager(tmp_path)
    manager.devices = {}
    fingerprint = "d" * 64
    peer = SimpleNamespace(fingerprint=fingerprint, name="Mi 12", trusted=True, caps=set())
    session = SimpleNamespace(peer=peer)
    manager.devices[fingerprint] = Device(fingerprint, "mi12", "Mi 12")
    manager.settings.feature_allowed = lambda feature: feature != "comms"
    with pytest.raises(SessionError) as exc:
        manager._update_call_state(session, {"state": "ringing"})
    assert exc.value.code == "privacy.blocked"

    manager.settings.feature_allowed = lambda feature: True
    with pytest.raises(SessionError) as exc:
        manager._update_call_state(session, {"state": "ringing"})
    assert exc.value.code == "capability.denied"
