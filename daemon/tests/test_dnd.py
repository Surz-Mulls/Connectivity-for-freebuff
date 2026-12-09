"""DND coordination: a real supported local adapter, honest absence and phone capability gates."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from continuityd.dnd import DndError, LocalDnd, RemoteDnd
from continuityd.session import SessionError


class FakeSession:
    trusted = True

    def __init__(self, caps: set[str]):
        from types import SimpleNamespace

        self.peer = SimpleNamespace(fingerprint="e" * 64, name="Mi 12", caps=caps)
        self.requests: list[tuple[str, dict]] = []

    async def request(self, msg_type, body=None, timeout=30.0):
        self.requests.append((msg_type, dict(body or {})))
        return {"type": msg_type, "body": {"ok": True, "active": body.get("enabled")}}


def test_no_supported_daemon_is_reported_honestly():
    adapter = LocalDnd(which=lambda _: None)
    status = asyncio.run(adapter.status())
    assert status["available"] is False
    assert status["backend"] == ""
    assert "does not emulate" in status["manual_hint"]
    with pytest.raises(DndError):
        asyncio.run(adapter.set_local(True))


def test_dunst_state_and_exact_argv():
    calls: list[list[str]] = []

    async def runner(argv):
        calls.append(argv)
        if argv[-1] == "is-paused":
            return 0, "true\n"
        return 0, ""

    adapter = LocalDnd(which=lambda name: "/usr/bin/dunstctl" if name == "dunstctl" else None,
                       runner=runner)
    assert asyncio.run(adapter.status())["active"] is True
    assert asyncio.run(adapter.set_local(False)) == {"ok": True, "backend": "dunst",
                                                     "active": False}
    assert calls[-1] == ["/usr/bin/dunstctl", "set-paused", "false"]
    with pytest.raises(DndError):
        asyncio.run(adapter.set_local("false"))  # type: ignore[arg-type]


def test_unexpected_dunst_output_falls_back_to_manual():
    async def runner(argv):
        return 0, "maybe\n"

    adapter = LocalDnd(which=lambda _: "/usr/bin/dunstctl", runner=runner)
    status = asyncio.run(adapter.status())
    assert status["available"] is False
    assert "unexpected" in status["manual_hint"]


def test_phone_dnd_requires_its_capability_and_validates_bounds():
    remote = RemoteDnd()
    session = FakeSession(caps=set())
    with pytest.raises(SessionError):
        asyncio.run(remote.set_phone(session, True, 60))
    assert session.requests == []

    session = FakeSession(caps={"dnd.control"})
    result = asyncio.run(remote.set_phone(session, True, 60))
    assert result["ok"] is True
    assert session.requests[-1][1] == {"enabled": True, "duration_s": 60}
    for enabled, duration in (("true", 60), (True, -1), (True, 86401), (True, True)):
        with pytest.raises(DndError):
            asyncio.run(remote.set_phone(session, enabled, duration))  # type: ignore[arg-type]
    assert len(session.requests) == 1


def test_local_dnd_command_surface_rejects_non_booleans(tmp_path: Path):
    from types import SimpleNamespace

    from continuityd.ipc import IPCServer

    class Manager:
        local_dnd = LocalDnd(which=lambda _: None)

    server = IPCServer.__new__(IPCServer)
    server.manager = Manager()
    reply = asyncio.run(server.handle_command({"cmd": "dnd.local", "enabled": "true"}))
    assert reply["ok"] is False and reply["code"] == "protocol.json"
