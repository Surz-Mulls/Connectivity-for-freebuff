"""Optional session D-Bus surface for the daemon.

The original contract requires ``io.continuity.Daemon`` at ``/io/continuity/Daemon``. The
Unix-socket IPC remains the primary implementation (and the one Quickshell/CLI use); this
service mirrors the same, already-redacted snapshot over the session bus for applications that
prefer D-Bus.

Every method returns a JSON string instead of ad-hoc D-Bus structs. That keeps the wire format
identical to IPC, avoids a second schema to drift, and means a client cannot mutate state: this
surface is read-only. If no session bus exists (headless server, container, missing dependency),
startup records the exact reason and everything else keeps working.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Callable

log = logging.getLogger(__name__)

BUS_NAME = "io.continuity.Daemon"
OBJECT_PATH = "/io/continuity/Daemon"
INTERFACE = "io.continuity.Daemon"


def _encode(value: object) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=False)


class DaemonDBus:
    """Owns the bus connection and the exported object; never required for daemon startup."""

    def __init__(self, snapshot: Callable[[], dict]):
        self._snapshot = snapshot
        self.bus = None
        self.interface = None
        self._error = ""
        self._address = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")

    @property
    def available(self) -> bool:
        return self.bus is not None and self.interface is not None

    def status(self) -> dict:
        return {
            "available": self.available,
            "name": BUS_NAME,
            "path": OBJECT_PATH,
            "error": self._error[:200],
        }

    async def _connect_bus(self):
        """Connect one session bus. Kept separate so a name-conflict test can inject a bus."""
        from dbus_fast.aio import MessageBus
        return await asyncio.wait_for(MessageBus().connect(), timeout=3.0)

    async def start(self) -> None:
        if self.available:
            return
        if not self._address:
            self._error = "no DBUS_SESSION_BUS_ADDRESS in this session"
            return
        try:
            from dbus_fast.constants import RequestNameReply
            from dbus_fast.service import ServiceInterface, method, signal

            class _Daemon(ServiceInterface):
                def __init__(self, snapshot: Callable[[], dict]):
                    super().__init__(INTERFACE)
                    self._snapshot = snapshot

                @method()
                def Snapshot(self) -> "s":
                    return _encode(self._snapshot())

                @method()
                def Devices(self) -> "s":
                    return _encode(self._snapshot().get("devices", []))

                @method()
                def Transfers(self) -> "s":
                    return _encode(self._snapshot().get("transfers", []))

                @method()
                def Clipboard(self) -> "s":
                    return _encode(self._snapshot().get("clipboard", {}))

                @method()
                def Dex(self) -> "s":
                    return _encode(self._snapshot().get("dex", {}))

                @method()
                def Privacy(self) -> "s":
                    return _encode(self._snapshot().get("privacy", {}))

                @method()
                def Diagnostics(self) -> "s":
                    return _encode(self._snapshot().get("diagnostics", {}))

                @signal()
                def Changed(self, payload: "s") -> "s":
                    return payload

            bus = await self._connect_bus()
            reply = await asyncio.wait_for(bus.request_name(BUS_NAME), timeout=3.0)
            # A well-known name is not ours merely because request_name() returned: another
            # process may already own it and this connection may have been queued. Exporting the
            # object in that state would make status claim a service that clients never reach.
            if reply not in (RequestNameReply.PRIMARY_OWNER, RequestNameReply.ALREADY_OWNER):
                raise RuntimeError(
                    f"session bus name {BUS_NAME} is already owned ({getattr(reply, 'name', reply)})"
                )
            service = _Daemon(self._snapshot)
            bus.export(OBJECT_PATH, service)
            self.bus, self.interface = bus, service
            self._error = ""
            log.info("D-Bus %s exported at %s", BUS_NAME, OBJECT_PATH)
        except Exception as exc:  # noqa: BLE001 - D-Bus is optional, never fatal
            self.bus = None
            self.interface = None
            self._error = f"{exc.__class__.__name__}: {exc}"
            try:
                if 'bus' in locals():
                    bus.disconnect()
            except Exception:  # noqa: BLE001 - preserve the original failure
                pass
            log.warning("D-Bus unavailable: %s", self._error)

    async def stop(self) -> None:
        bus, self.bus, self.interface = self.bus, None, None
        if bus is not None:
            try:
                bus.disconnect()
            except Exception:  # noqa: BLE001 - shutdown must not mask other errors
                pass

    def notify(self) -> None:
        """Emit a change signal after an event; a missing bus or serialization failure is ignored."""
        if not self.available:
            return
        try:
            self.interface.Changed(_encode(self._snapshot()))
        except Exception as exc:  # noqa: BLE001 - a listener must never break the daemon
            log.debug("D-Bus change signal failed: %s", exc)
