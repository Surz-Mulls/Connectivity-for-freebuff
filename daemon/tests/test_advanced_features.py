"""Daemon wiring for notes, remote input, photo metadata and webcam actions."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from types import SimpleNamespace

import pytest

from continuityd.config import Settings
from continuityd.core import DeviceManager
from continuityd.input import InputController, ToolInput
from continuityd.notes import NotesStore
from continuityd.protocol import Msg
from continuityd.session import SessionError


class FakeSession:
    trusted = True

    def __init__(self, caps: set[str] | None = None, reply: dict | None = None):
        self.peer = SimpleNamespace(fingerprint="a" * 64, name="Mi 12",
                                    caps=caps or {"notes.sync"})
        self.requests: list[tuple[str, dict]] = []
        self.reply = reply or {"ok": True}

    async def request(self, msg_type, body=None, timeout=30.0):
        self.requests.append((msg_type, dict(body or {})))
        return {"type": msg_type, "body": self.reply}


def manager(tmp_path: Path, **overrides) -> DeviceManager:
    settings = Settings.load(tmp_path / "settings.json")
    for key, value in overrides.items():
        setattr(settings, key, value)
    instance = DeviceManager.__new__(DeviceManager)
    instance.settings = settings
    instance.sessions = {}
    instance.devices = {}
    instance.notes = NotesStore(tmp_path / "notes.json")
    instance.input = InputController(tools=ToolInput(which=lambda name: f"/usr/bin/{name}",
                                                     runner=lambda argv: _ok()))
    instance.emit = lambda *args, **kwargs: None
    instance.metrics = {"messages_in": 0}
    return instance


async def _ok():
    return 0, ""


async def _runner(argv):
    return 0, ""


def test_notes_sync_merges_and_returns_local_payload(tmp_path):
    instance = manager(tmp_path)
    note = instance.notes.create("Shared", "from desktop")
    session = FakeSession()
    remote = [{"id": "11111111-1111-4111-8111-111111111111", "title": "Phone note",
               "body": "hello", "done": False, "deleted": False, "rev": 1,
               "updated": "2026-12-10T10:00:00+00:00", "origin": "phone"}]
    reply = asyncio.run(instance.dispatch(session, {
        "type": Msg.NOTES_SYNC, "body": {"records": remote}}))
    assert any(item["id"] == note["id"] for item in reply["records"])
    assert any(item["title"] == "Phone note" for item in instance.notes.list())


def test_notes_and_input_obey_disable_and_pause(tmp_path):
    instance = manager(tmp_path, notes_enabled=False)
    with pytest.raises(SessionError) as exc:
        asyncio.run(instance.dispatch(FakeSession(), {
            "type": Msg.NOTES_SYNC, "body": {"records": []}}))
    assert exc.value.code == "privacy.blocked"

    instance.settings.notes_enabled = True
    instance.settings.paused_features = ["input"]
    with pytest.raises(SessionError):
        asyncio.run(instance.dispatch(FakeSession(), {
            "type": Msg.INPUT_POINTER, "body": {"action": "click"}}))

    instance.settings.input_enabled = True
    instance.settings.paused_features = []
    result = asyncio.run(instance.dispatch(FakeSession(), {
        "type": Msg.INPUT_POINTER, "body": {"action": "click"}}))
    assert result["ok"] is True


def test_remote_input_is_disabled_by_default(tmp_path):
    instance = manager(tmp_path)
    with pytest.raises(SessionError) as exc:
        asyncio.run(instance.dispatch(FakeSession(), {
            "type": Msg.INPUT_TEXT, "body": {"text": "hello"}}))
    assert exc.value.code == "privacy.blocked"

    instance.settings.input_enabled = True
    instance.input.tools._runner = _runner
    assert asyncio.run(instance.dispatch(FakeSession(), {
        "type": Msg.INPUT_TEXT, "body": {"text": "héllo"}}))["ok"] is True
    with pytest.raises(SessionError):
        asyncio.run(instance.dispatch(FakeSession(), {
            "type": Msg.PRESENTER_COMMAND, "body": {"action": "rm -rf"}}))


def test_photo_list_requires_capability_and_validates_metadata(tmp_path):
    instance = manager(tmp_path)
    thumb = base64.b64encode(b"\xff\xd8\xff").decode()
    session = FakeSession(caps={"photos.shelf"}, reply={"items": [{
        "id": "content:42", "name": "IMG_0001.jpg", "mime": "image/jpeg",
        "size": 1234, "date": "2026-12-10", "thumbnail": thumb}]})
    instance.sessions["a" * 64] = session
    items = asyncio.run(instance.list_photos("a" * 64, 10))
    assert items[0]["name"] == "IMG_0001.jpg"
    assert session.requests[-1] == (Msg.PHOTO_LIST, {"limit": 10})

    no_cap = FakeSession(caps=set())
    instance.sessions["a" * 64] = no_cap
    with pytest.raises(SessionError):
        asyncio.run(instance.list_photos("a" * 64, 10))

    bad = FakeSession(caps={"photos.shelf"}, reply={"items": [{
        "id": "x", "name": "../secret", "mime": "image/jpeg", "size": 1}]})
    instance.sessions["a" * 64] = bad
    with pytest.raises(Exception):
        asyncio.run(instance.list_photos("a" * 64, 10))


def test_unknown_peripheral_probe_is_rejected(tmp_path):
    instance = manager(tmp_path)
    with pytest.raises(Exception):
        asyncio.run(instance.probe_peripheral("root_shell"))
