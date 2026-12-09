"""Do Not Disturb coordination with a supported local adapter.

Two separate controls, never merged into a fake toggle:

* **Local desktop DND** uses only a detected, documented daemon CLI. `dunstctl` is implemented
  (`is-paused` / `set-paused`). If no supported daemon is present the status says so and the UI
  offers manual assistance instead of pretending.
* **Phone DND** is a separate authenticated request. The phone applies it only after the user has
  granted notification-policy access and enabled the remote-DND setting. The phone owns the
  restore timer; this daemon only asks.

A request never changes a local setting that the user did not ask to change, and there is no
hidden override of either endpoint's state.
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Callable, Sequence

from .protocol import Msg
from .session import Session, SessionError

DND_TIMEOUT = 8.0
MAX_DURATION_S = 86_400


class DndError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class LocalDnd:
    """Supported local notification-daemon adapter. dunst is the only implemented backend."""

    def __init__(self, *, which: Callable[[str], str | None] = shutil.which, runner=None):
        self.which = which
        self._runner = runner
        self._last: dict | None = None

    def cached(self) -> dict:
        return self._last or {"backend": "", "available": False, "active": None,
                              "manual_hint": "DND status not refreshed yet"}

    async def refresh(self) -> dict:
        self._last = await self.status()
        return self._last

    async def _run(self, argv: Sequence[str]) -> tuple[int, str]:
        if self._runner is not None:
            return await self._runner(list(argv))
        try:
            process = await asyncio.create_subprocess_exec(
                *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        except (FileNotFoundError, PermissionError) as exc:
            raise DndError("protocol.unsupported", f"cannot start {argv[0]}: {exc}") from exc
        try:
            output, _ = await asyncio.wait_for(process.communicate(), DND_TIMEOUT)
        except (asyncio.TimeoutError, TimeoutError) as exc:
            process.kill()
            await process.wait()
            raise DndError("timeout", f"{argv[0]} timed out") from exc
        return process.returncode, output.decode("utf-8", "replace")[-2048:]

    def _backend(self) -> tuple[str, str] | None:
        dunst = self.which("dunstctl")
        if dunst:
            return "dunst", dunst
        return None

    async def status(self) -> dict:
        backend = self._backend()
        result = {
            "backend": backend[0] if backend else "",
            "available": False,
            "active": None,
            "manual_hint": ("Use your notification daemon's own settings for Do Not Disturb; "
                            "Continuity does not emulate a toggle it cannot verify."),
        }
        if not backend:
            return result
        code, output = await self._run([backend[1], "is-paused"])
        if code != 0:
            result["manual_hint"] = (output.strip()[:200] or "dunstctl could not report state")
            return result
        text = output.strip().lower()
        if text not in ("true", "false"):
            result["manual_hint"] = "dunstctl returned an unexpected state; manual control only"
            return result
        result.update({"available": True, "active": text == "true"})
        return result

    async def set_local(self, enabled: bool) -> dict:
        if not isinstance(enabled, bool):
            raise DndError("protocol.json", "DND state must be a boolean")
        backend = self._backend()
        if not backend:
            raise DndError("protocol.unsupported",
                           "no supported local notification daemon was detected")
        code, output = await self._run([backend[1], "set-paused", "true" if enabled else "false"])
        if code != 0:
            raise DndError("protocol.unsupported",
                           output.strip()[:200] or "dunstctl refused the change")
        self._last = {"backend": backend[0], "available": True, "active": enabled,
                      "manual_hint": ""}
        return {"ok": True, "backend": backend[0], "active": enabled}


class RemoteDnd:
    """Desktop-initiated phone DND request. The phone owns permission and the restore timer."""

    async def set_phone(self, session: Session, enabled: bool, duration_s: int = 0) -> dict:
        if not isinstance(enabled, bool):
            raise DndError("protocol.json", "DND state must be a boolean")
        if isinstance(duration_s, bool) or not isinstance(duration_s, int):
            raise DndError("protocol.json", "duration must be an integer")
        if not 0 <= duration_s <= MAX_DURATION_S:
            raise DndError("protocol.json", "duration must be between 0 and 86400 seconds")
        caps = getattr(getattr(session, "peer", None), "caps", set()) or set()
        if "dnd.control" not in caps:
            raise SessionError("capability.denied", "the phone did not advertise dnd.control")
        reply = await session.request(Msg.DND_SET,
                                      {"enabled": enabled, "duration_s": duration_s},
                                      timeout=12)
        return dict(reply.get("body") or {})


def local_hint_path() -> str:
    return str(Path.home() / ".config" / "dunst" / "dunstrc")
