"""Privacy pauses, clipboard auto-clear, retention, typed settings and discovery restart.

These cover settings and policy gates that previously existed but were never read: pausing a
feature did nothing, ``notifications_retention_days`` and ``clipboard_auto_clear_s`` had no effect,
``settings.set`` accepted any JSON type, and a discovery restart leaked the old Zeroconf instance.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from continuityd.clipboard import ClipboardBackend, ClipboardService
from continuityd.config import Settings
from continuityd.core import DeviceManager
from continuityd.discovery import Discovery
from continuityd.ipc import IPCServer
from continuityd.notifications import NotificationService
from continuityd.protocol import ProtocolError
from continuityd.session import SessionError
from continuityd.transfers import TransferService


def make_settings(tmp_path: Path, **overrides) -> Settings:
    settings = Settings.load(tmp_path / "settings.json")
    settings.receive_dir = str(tmp_path / "received")
    for key, value in overrides.items():
        setattr(settings, key, value)
    Path(settings.receive_dir).mkdir(parents=True, exist_ok=True)
    return settings


class _Session:
    def __init__(self):
        self.requests: list[tuple[str, dict]] = []

    async def request(self, msg_type, body=None, timeout=30.0):
        self.requests.append((msg_type, dict(body or {})))
        return {"type": msg_type, "body": {"ok": True}}


# ---------------------------------------------------------------- paused features
def test_paused_clipboard_blocks_both_directions(tmp_path):
    settings = make_settings(tmp_path, paused_features=["clipboard"])
    service = ClipboardService(settings, backend=ClipboardBackend(None, None, "test"))
    assert not service.can_send_to_phone()
    assert not service.can_receive_from_phone()
    text = "hello"
    with pytest.raises(SessionError) as excinfo:
        # asyncio.run keeps the coroutine honest; the gate is synchronous inside on_set
        asyncio.run(service.on_set(_Session(), {
            "kind": "text", "data": text, "digest": hashlib.sha256(text.encode()).hexdigest(),
        }))
    assert excinfo.value.code == "privacy.blocked"


def test_paused_notifications_reject_posts(tmp_path):
    settings = make_settings(tmp_path, paused_features=["notifications"])
    service = NotificationService(settings)
    with pytest.raises(SessionError) as excinfo:
        asyncio.run(service.on_post(_Session(), {"key": "k", "app": "a", "title": "t"}))
    assert excinfo.value.code == "privacy.blocked"


def test_paused_files_reject_offers_and_sends(tmp_path):
    settings = make_settings(tmp_path, paused_features=["files"])
    service = TransferService(settings)
    with pytest.raises(SessionError) as excinfo:
        asyncio.run(service.on_offer(_Session(), {
            "transfer_id": "8f1a1f7e-6e37-4a64-9d1a-3f9e4d1a2b3c",
            "name": "a.txt", "size": 1, "sha256": "0" * 64,
        }))
    assert excinfo.value.code == "privacy.blocked"
    source = tmp_path / "send.txt"
    source.write_text("x")
    with pytest.raises(SessionError) as excinfo:
        asyncio.run(service.send_file(_Session(), source))
    assert excinfo.value.code == "privacy.blocked"


def test_privacy_pause_validation(tmp_path):
    settings = make_settings(tmp_path)
    manager = DeviceManager.__new__(DeviceManager)
    manager.settings = settings
    manager.emit = lambda *args, **kwargs: None
    manager.clipboard = SimpleNamespace(status={})
    manager.snapshot = lambda: {"privacy": {"paused_features": settings.paused_features}}

    result = manager.update_privacy(paused_features=["files", "files", "clipboard"])
    assert result["paused_features"] == ["files", "clipboard"]
    assert settings.paused_features == ["files", "clipboard"]
    with pytest.raises(ProtocolError) as excinfo:
        manager.update_privacy(paused_features=["camera"])
    assert excinfo.value.code == "protocol.unsupported"
    with pytest.raises(ProtocolError):
        manager.update_privacy(paused_features="clipboard")
    assert settings.paused_features == ["files", "clipboard"]


# ---------------------------------------------------------------- clipboard behaviour
async def test_push_records_digest_and_auto_clears_sensitive_text(tmp_path):
    settings = make_settings(tmp_path, clipboard_allow_sensitive=True, clipboard_auto_clear_s=0.05)
    written: list[str] = []
    service = ClipboardService(settings, backend=ClipboardBackend(["true"], ["true"], "test"))
    service.write_local = lambda text: (written.append(text), True)[1]  # type: ignore[assignment]
    text = "password: hunter2"
    service.read_local = lambda: text  # type: ignore[assignment]
    session = _Session()

    await service.push_local(session)
    digest = hashlib.sha256(text.encode()).hexdigest()
    # The digest we sent is remembered, so the phone echoing it back is a duplicate, not a loop.
    assert service.last_digest == digest
    assert session.requests[0][1]["digest"] == digest

    await asyncio.sleep(0.15)
    assert written and written[-1] == ""
    assert service.last_text == ""
    assert service.status["last_result"] == "cleared"


async def test_auto_clear_does_not_wipe_newer_content(tmp_path):
    settings = make_settings(tmp_path, clipboard_auto_clear_s=0.05)
    written: list[str] = []
    service = ClipboardService(settings, backend=ClipboardBackend(None, None, "test"))
    service.write_local = lambda text: (written.append(text), True)[1]  # type: ignore[assignment]
    service.last_digest = "a" * 64
    service._schedule_auto_clear("a" * 64)
    service.last_digest = "b" * 64  # a newer value arrived before the timer fired
    await asyncio.sleep(0.15)
    assert written == []


async def test_auto_clear_disabled_at_zero(tmp_path):
    settings = make_settings(tmp_path, clipboard_auto_clear_s=0)
    service = ClipboardService(settings, backend=ClipboardBackend(None, None, "test"))
    service._schedule_auto_clear("c" * 64)
    assert service._clear_handle is None


# ---------------------------------------------------------------- notification retention
def test_notification_retention_is_applied(tmp_path):
    settings = make_settings(tmp_path, notifications_retention_days=1)
    service = NotificationService(settings)
    stale = {"key": "old", "app": "a", "title": "old"}
    asyncio.run(service.on_post(_Session(), stale))
    service.items["old"].received = time.time() - 3 * 86400
    asyncio.run(service.on_post(_Session(), {"key": "new", "app": "a", "title": "new"}))
    assert "old" not in service.items and "new" in service.items
    # snapshot() also trims, so a long-idle daemon cannot resurrect expired items
    service.items["new"].received = time.time() - 5 * 86400
    assert service.snapshot() == []


# ---------------------------------------------------------------- typed settings
def _ipc(tmp_path) -> tuple[IPCServer, Settings]:
    settings = make_settings(tmp_path)
    manager = SimpleNamespace(settings=settings,
                              bus=SimpleNamespace(emit=lambda *args, **kwargs: None))
    return IPCServer(manager), settings


async def test_settings_set_rejects_wrong_types_and_unknown_keys(tmp_path):
    ipc, settings = _ipc(tmp_path)
    bad_string = await ipc.handle_command(
        {"cmd": "settings.set", "settings": {"notifications_enabled": "false"}})
    assert bad_string["ok"] is False and bad_string["code"] == "protocol.json"
    assert settings.notifications_enabled is True

    bad_int = await ipc.handle_command(
        {"cmd": "settings.set", "settings": {"clipboard_auto_clear_s": True}})
    assert bad_int["ok"] is False and bad_int["code"] == "protocol.json"
    bad_bound = await ipc.handle_command(
        {"cmd": "settings.set", "settings": {"clipboard_auto_clear_s": -1}})
    assert bad_bound["ok"] is False and bad_bound["code"] == "protocol.json"

    unknown = await ipc.handle_command(
        {"cmd": "settings.set", "settings": {"verification_code_handoff": True}})
    assert unknown["ok"] is False and unknown["code"] == "protocol.unsupported"
    not_object = await ipc.handle_command({"cmd": "settings.set", "settings": ["a"]})
    assert not_object["ok"] is False and not_object["code"] == "protocol.json"


async def test_settings_set_applies_valid_values(tmp_path):
    ipc, settings = _ipc(tmp_path)
    reply = await ipc.handle_command({"cmd": "settings.set", "settings": {
        "notifications_enabled": False, "clipboard_auto_clear_s": 30,
        "notifications_retention_days": 3, "log_level": "debug",
    }})
    assert reply["ok"] is True
    assert settings.notifications_enabled is False
    assert settings.clipboard_auto_clear_s == 30
    assert settings.notifications_retention_days == 3
    assert settings.log_level == "debug"


# ---------------------------------------------------------------- discovery restart
async def test_discovery_restart_closes_previous_zeroconf(tmp_path, monkeypatch):
    import zeroconf
    import zeroconf.asyncio

    created: list["_FakeZeroconf"] = []

    class _FakeInfo:
        def __init__(self, *args, **kwargs):
            self.args = args

    class _FakeZeroconf:
        def __init__(self):
            self.closed = False
            self.registered = False
            created.append(self)

        async def async_register_service(self, info):
            self.registered = True

        async def async_unregister_all_services(self):
            self.registered = False

        async def async_close(self):
            self.closed = True

    monkeypatch.setattr(zeroconf, "ServiceInfo", _FakeInfo)
    monkeypatch.setattr(zeroconf.asyncio, "AsyncZeroconf", _FakeZeroconf)

    identity = SimpleNamespace(device_id="d", name="desk", fingerprint="f" * 64)
    discovery = Discovery(identity, make_settings(tmp_path))
    assert await discovery.start(4242) is True
    assert await discovery.start(4243) is True
    assert len(created) == 2
    assert created[0].closed and created[0].registered is False
    assert created[1].registered is True
    assert discovery.available is True
    await discovery.stop()
    assert created[1].closed is True
    assert discovery.available is False
