"""The D-Bus surface must never make the daemon depend on a graphical session."""

from __future__ import annotations

from dbus_fast.constants import RequestNameReply

from continuityd.dbus_service import BUS_NAME, OBJECT_PATH, DaemonDBus


async def test_no_session_bus_is_reported_and_startup_continues(monkeypatch):
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    dbus = DaemonDBus(lambda: {"devices": [], "schema": "continuity.state/1"})
    await dbus.start()
    assert dbus.available is False
    status = dbus.status()
    assert status["available"] is False
    assert status["name"] == BUS_NAME
    assert status["path"] == OBJECT_PATH
    assert "DBUS_SESSION_BUS_ADDRESS" in status["error"]
    # Signals are a no-op, not an exception, when the bus is absent.
    dbus.notify()
    await dbus.stop()
    assert dbus.available is False


async def test_stop_is_idempotent(monkeypatch):
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    dbus = DaemonDBus(lambda: {})
    await dbus.start()
    await dbus.stop()
    await dbus.stop()
    assert dbus.available is False


async def test_name_conflict_is_not_reported_as_available(monkeypatch):
    """request_name() returning EXISTS must never leave available=true or an exported object."""
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/fake-bus")

    class FakeBus:
        def __init__(self):
            self.exported = []
            self.disconnected = False

        async def request_name(self, name):
            assert name == BUS_NAME
            return RequestNameReply.EXISTS

        def export(self, path, service):
            self.exported.append((path, service))

        def disconnect(self):
            self.disconnected = True

    bus = FakeBus()

    async def connect(_self):
        return bus

    monkeypatch.setattr(DaemonDBus, "_connect_bus", connect)
    dbus = DaemonDBus(lambda: {})
    await dbus.start()
    assert dbus.available is False
    assert dbus.status()["error"].startswith("RuntimeError: session bus name")
    assert "already owned" in dbus.status()["error"]
    assert bus.exported == []
    assert bus.disconnected is True
    await dbus.stop()
