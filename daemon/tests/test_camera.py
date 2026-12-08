"""Desktop-side camera request correlation and privacy gates."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from continuityd.config import Settings
from continuityd.core import DeviceManager
from continuityd.session import SessionError


class _Session:
    trusted = True

    def __init__(self):
        self.requests: list[tuple[str, dict]] = []

    async def request(self, msg_type, body=None, timeout=30.0):
        self.requests.append((msg_type, dict(body or {})))
        return {"type": msg_type, "body": {"ok": True, "accepted": True}}


def _manager(tmp_path: Path, **overrides):
    settings = Settings.load(tmp_path / "settings.json")
    for key, value in overrides.items():
        setattr(settings, key, value)
    manager = DeviceManager.__new__(DeviceManager)
    manager.settings = settings
    manager.sessions = {}
    manager.devices = {}
    manager._camera_requests = {}
    manager.emit = lambda *args, **kwargs: None
    return manager


def test_camera_request_is_authenticated_and_correlated(tmp_path):
    manager = _manager(tmp_path)
    fingerprint = "a" * 64
    session = _Session()
    session.peer = SimpleNamespace(fingerprint=fingerprint, name="Mi 12", caps=set())
    manager.sessions[fingerprint] = session
    result = asyncio.run(manager.request_camera(fingerprint, "photo"))
    assert result["ok"] and result["request_id"]
    assert session.requests[0][0] == "camera.request"
    assert session.requests[0][1]["mode"] == "photo"
    assert result["request_id"] in manager._camera_requests


def test_camera_request_rejects_unknown_mode_and_pause(tmp_path):
    manager = _manager(tmp_path)
    fingerprint = "b" * 64
    session = _Session()
    session.peer = SimpleNamespace(fingerprint=fingerprint, name="phone", caps=set())
    manager.sessions[fingerprint] = session
    with pytest.raises(Exception):
        asyncio.run(manager.request_camera(fingerprint, "video"))
    manager.settings.paused_features = ["files"]
    with pytest.raises(SessionError) as exc:
        asyncio.run(manager.request_camera(fingerprint, "photo"))
    assert exc.value.code == "privacy.blocked"
