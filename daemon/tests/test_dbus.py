"""The D-Bus surface must never make the daemon depend on a graphical session."""

from __future__ import annotations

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
