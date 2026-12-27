"""Regression tests for desktop GUI blockers found by driving the packaged app."""
import asyncio
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from continuityd.discovery import Discovery
from continuityd.session import Session, SessionError

QML = Path(__file__).resolve().parents[2] / "desktop" / "qml"


def test_pages_call_command_as_a_function():
    for page in QML.glob("*Page.qml"):
        assert "signal command" not in page.read_text(), page.name
    assert "onCommand:" not in (QML / "Main.qml").read_text()


def test_every_qml_command_has_a_handler():
    ipc = next(v for v in vars(__import__("continuityd.ipc").ipc).values()
               if isinstance(v, type) and hasattr(v, "_cmd_dex_stop_all"))
    for page in QML.glob("*.qml"):
        for name in re.findall(r'command\("([\w.\-]+)"', page.read_text()):
            assert hasattr(ipc, "_cmd_" + name.replace(".", "_")), f"{page.name}: {name}"


def test_discovery_hides_this_machine(monkeypatch):
    import zeroconf

    identity = SimpleNamespace(device_id="me", fingerprint="a" * 64)

    class FakeZeroconf:
        def close(self):
            pass

    def browser(zc, service_type, listener):
        listener.found["self"] = {"device_id": "me", "fingerprint": ""}
        listener.found["peer"] = {"device_id": "phone", "fingerprint": ""}

    monkeypatch.setattr(zeroconf, "Zeroconf", FakeZeroconf)
    monkeypatch.setattr(zeroconf, "ServiceBrowser", browser)
    discovery = Discovery(identity, settings=None)
    discovery.available = True
    peers = asyncio.run(discovery._browse_once(0))
    assert [p["device_id"] for p in peers] == ["phone"]


def test_close_fails_pending_requests_with_a_structured_error():
    async def run():
        session = Session.__new__(Session)
        future = asyncio.get_running_loop().create_future()
        session.closed, session._pending, session._tasks, session.writer = False, {"1": future}, set(), None
        await session.close()
        with pytest.raises(SessionError) as err:
            await future
        assert err.value.code == "device.offline"

    asyncio.run(run())
