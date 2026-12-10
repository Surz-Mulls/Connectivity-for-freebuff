"""Safe remote input: touchpad, keyboard, stylus and presenter actions.

The phone sends small, validated events. Nothing here accepts a shell string, an arbitrary key
name or an absolute pointer position from the network. Two backends are supported:

* ``ydotool``/``wtype`` for pointer, wheel and text on Wayland (no root);
* a permissioned ``/dev/uinput`` virtual pen device for pressure/tilt. The daemon never changes
  device permissions, never loads a module and never uses ``chmod 666``.

Presenter actions are an allowlist. They never run arbitrary shortcuts or application commands.
"""

from __future__ import annotations

import asyncio
import fcntl
import math
import os
import shutil
import struct
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

MAX_DX = 2000
MAX_DY = 2000
MAX_TEXT = 2000
MAX_EVENT_RATE = 240
KEY_ALLOWLIST = frozenset({
    "Left", "Right", "Up", "Down", "space", "Return", "Escape", "BackSpace", "Tab",
    "Home", "End", "Page_Up", "Page_Down", "F5", "Shift_L", "Control_L",
})
PRESENTER_ACTIONS = frozenset({"next", "previous", "first", "last", "start", "exit",
                               "blank", "unblank"})
BUTTONS = {"left": "0xC0", "right": "0xC1"}


class InputError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _number(value: Any, low: float, high: float, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InputError("protocol.json", f"{label} must be a number")
    if not math.isfinite(float(value)) or not low <= float(value) <= high:
        raise InputError("protocol.json", f"{label} is out of range")
    return float(value)


@dataclass
class PointerEvent:
    action: str
    dx: int = 0
    dy: int = 0
    button: str = "left"


def parse_pointer(body: Any) -> PointerEvent:
    if not isinstance(body, dict):
        raise InputError("protocol.json", "pointer body must be an object")
    action = body.get("action")
    if action not in ("move", "click", "double_click", "right_click", "scroll",
                      "drag_start", "drag_move", "drag_end"):
        raise InputError("protocol.unsupported", "unknown pointer action")
    dx = int(_number(body.get("dx", 0), -MAX_DX, MAX_DX, "dx"))
    dy = int(_number(body.get("dy", 0), -MAX_DY, MAX_DY, "dy"))
    if action in ("move", "drag_move") and dx == 0 and dy == 0:
        raise InputError("protocol.json", "move needs a non-zero delta")
    if action == "scroll" and dy == 0:
        dy = dx or 1
    return PointerEvent(action=action, dx=dx, dy=dy)


def validate_key(value: Any) -> str:
    if not isinstance(value, str) or value not in KEY_ALLOWLIST:
        raise InputError("capability.denied", "key is not in the presenter allowlist")
    return value


@dataclass
class StylusSample:
    x: float
    y: float
    pressure: float
    tilt_x: float
    tilt_y: float
    eraser: bool
    contact: bool


def parse_stylus(body: Any) -> StylusSample:
    if not isinstance(body, dict):
        raise InputError("protocol.json", "stylus body must be an object")
    contact = body.get("contact", True)
    eraser = body.get("eraser", False)
    if not isinstance(contact, bool) or not isinstance(eraser, bool):
        raise InputError("protocol.json", "contact/eraser must be booleans")
    return StylusSample(
        x=_number(body.get("x"), 0.0, 1.0, "x"),
        y=_number(body.get("y"), 0.0, 1.0, "y"),
        pressure=_number(body.get("pressure", 0.0), 0.0, 1.0, "pressure"),
        tilt_x=_number(body.get("tilt_x", 0.0), -90.0, 90.0, "tilt_x"),
        tilt_y=_number(body.get("tilt_y", 0.0), -90.0, 90.0, "tilt_y"),
        eraser=eraser, contact=contact,
    )


def map_stylus(sample: StylusSample, *, width: int = 32767, height: int = 32767,
               rotation: int = 0) -> dict:
    if rotation not in (0, 90, 180, 270):
        raise InputError("protocol.json", "rotation must be 0, 90, 180 or 270")
    x, y = sample.x, sample.y
    if rotation == 90:
        x, y = 1.0 - sample.y, sample.x
    elif rotation == 180:
        x, y = 1.0 - x, 1.0 - y
    elif rotation == 270:
        x, y = sample.y, 1.0 - x
    return {
        "x": int(round(x * width)), "y": int(round(y * height)),
        "pressure": int(round(sample.pressure * 4095)),
        "tilt_x": int(round(sample.tilt_x)), "tilt_y": int(round(sample.tilt_y)),
        "eraser": sample.eraser, "contact": sample.contact,
    }


class ToolInput:
    """Argument-array adapter for ydotool and wtype. No shell is ever constructed."""

    def __init__(self, *, which: Callable[[str], str | None] = shutil.which, runner=None):
        self.which = which
        self._runner = runner
        self.last_argv: list[str] = []

    async def _run(self, argv: Sequence[str], timeout: float = 5.0) -> tuple[int, str]:
        argv = list(argv)
        self.last_argv = argv
        if self._runner is not None:
            return await self._runner(argv)
        try:
            process = await asyncio.create_subprocess_exec(
                *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        except (FileNotFoundError, PermissionError) as exc:
            raise InputError("protocol.unsupported", f"cannot start {argv[0]}: {exc}") from exc
        try:
            output, _ = await asyncio.wait_for(process.communicate(), timeout)
        except (asyncio.TimeoutError, TimeoutError) as exc:
            process.kill()
            await process.wait()
            raise InputError("timeout", f"{argv[0]} timed out") from exc
        return process.returncode, output.decode("utf-8", "replace")[-1024:]

    def _ydotool(self) -> str | None:
        return self.which("ydotool")

    def _wtype(self) -> str | None:
        return self.which("wtype")

    async def pointer(self, event: PointerEvent) -> dict:
        tool = self._ydotool()
        if not tool:
            raise InputError("protocol.unsupported", "ydotool is not installed")
        commands: list[list[str]] = []
        if event.action in ("move", "drag_move"):
            commands.append([tool, "mousemove", "--dx", str(event.dx), "--dy", str(event.dy)])
        elif event.action == "scroll":
            direction = "5" if event.dy > 0 else "4"
            for _ in range(min(10, max(1, abs(event.dy) // 40 or 1))):
                commands.append([tool, "click", direction])
        elif event.action in ("click", "double_click", "right_click"):
            mask = "0xC1" if event.action == "right_click" else "0xC0"
            count = 2 if event.action == "double_click" else 1
            for _ in range(count):
                commands.append([tool, "click", mask])
        elif event.action == "drag_start":
            commands.append([tool, "mousedown", "0xC0"])
        elif event.action == "drag_end":
            commands.append([tool, "mouseup", "0xC0"])
        if not commands:
            raise InputError("protocol.unsupported", "action has no local mapping")
        for argv in commands:
            code, output = await self._run(argv)
            if code != 0:
                raise InputError("protocol.unsupported",
                                 output.strip()[:200] or f"{argv[0]} refused the action")
        return {"ok": True, "action": event.action}

    async def text(self, value: Any) -> dict:
        if not isinstance(value, str) or not value or len(value) > MAX_TEXT:
            raise InputError("protocol.json", "text must be 1..2000 characters")
        if "\x00" in value:
            raise InputError("protocol.json", "text contains NUL")
        tool = self._wtype()
        if not tool:
            raise InputError("protocol.unsupported", "wtype is not installed")
        code, output = await self._run([tool, "--", value])
        if code != 0:
            raise InputError("protocol.unsupported", output.strip()[:200] or "wtype failed")
        return {"ok": True, "characters": len(value)}

    async def key(self, key: Any) -> dict:
        name = validate_key(key)
        tool = self._wtype()
        if not tool:
            raise InputError("protocol.unsupported", "wtype is not installed")
        code, output = await self._run([tool, "-k", name])
        if code != 0:
            raise InputError("protocol.unsupported", output.strip()[:200] or "wtype failed")
        return {"ok": True, "key": name}


class UinputTablet:
    """Real virtual pen device. Used only when /dev/uinput is already writable by this user."""

    UI_SET_EVBIT = 0x40045564
    UI_SET_KEYBIT = 0x40045565
    UI_SET_ABSBIT = 0x40045567
    UI_DEV_CREATE = 0x5501
    UI_DEV_DESTROY = 0x5502
    EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
    SYN_REPORT = 0
    BTN_TOOL_PEN, BTN_TOUCH, BTN_STYLUS = 0x140, 0x14A, 0x14B
    ABS_X, ABS_Y, ABS_PRESSURE, ABS_TILT_X, ABS_TILT_Y = 0, 1, 24, 26, 27

    def __init__(self, path: str = "/dev/uinput", enabled: bool = False):
        self.path = Path(path)
        self.enabled = enabled
        self.fd: int | None = None

    def status(self) -> dict:
        return {"path": str(self.path), "enabled": self.enabled, "open": self.fd is not None,
                "writable": os.access(self.path, os.W_OK) if self.path.exists() else False,
                "note": ("Advanced pressure/tilt needs an existing udev group grant for this "
                         "user; Continuity never changes permissions.")}

    def open(self) -> None:
        if not self.enabled:
            raise InputError("privacy.blocked", "virtual tablet is not enabled")
        if self.fd is not None:
            return
        if not self.path.exists() or not os.access(self.path, os.W_OK):
            raise InputError("protocol.unsupported",
                             "/dev/uinput is not writable by this user")
        fd = os.open(self.path, os.O_WRONLY | os.O_NONBLOCK)
        try:
            fcntl.ioctl(fd, self.UI_SET_EVBIT, self.EV_KEY)
            fcntl.ioctl(fd, self.UI_SET_EVBIT, self.EV_ABS)
            for key in (self.BTN_TOOL_PEN, self.BTN_TOUCH, self.BTN_STYLUS):
                fcntl.ioctl(fd, self.UI_SET_KEYBIT, key)
            for axis in (self.ABS_X, self.ABS_Y, self.ABS_PRESSURE, self.ABS_TILT_X,
                         self.ABS_TILT_Y):
                fcntl.ioctl(fd, self.UI_SET_ABSBIT, axis)
            name = b"Continuity Pen".ljust(80, b"\0")
            # uinput_user_dev: name[80], input_id, ff_effects_max, absmin[64], absmax[64]
            absmin = [0] * 64
            absmax = [0] * 64
            absmax[self.ABS_X] = absmax[self.ABS_Y] = 32767
            absmax[self.ABS_PRESSURE] = 4095
            absmax[self.ABS_TILT_X] = absmax[self.ABS_TILT_Y] = 90
            absmin[self.ABS_TILT_X] = absmin[self.ABS_TILT_Y] = -90
            payload = struct.pack("80sHHHHi64i64i", name, 3, 1, 1, 0, 0, *absmin, *absmax)
            os.write(fd, payload)
            fcntl.ioctl(fd, self.UI_DEV_CREATE)
        except Exception:
            os.close(fd)
            raise
        self.fd = fd

    def _emit(self, event_type: int, code: int, value: int) -> None:
        assert self.fd is not None
        now = time.time()
        os.write(self.fd, struct.pack("llHHi", int(now), int((now % 1) * 1_000_000),
                                      event_type, code, value))

    def sample(self, sample: StylusSample, *, rotation: int = 0) -> dict:
        mapped = map_stylus(sample, rotation=rotation)
        self.open()
        self._emit(self.EV_ABS, self.ABS_X, mapped["x"])
        self._emit(self.EV_ABS, self.ABS_Y, mapped["y"])
        self._emit(self.EV_ABS, self.ABS_PRESSURE, mapped["pressure"])
        self._emit(self.EV_ABS, self.ABS_TILT_X, mapped["tilt_x"])
        self._emit(self.EV_ABS, self.ABS_TILT_Y, mapped["tilt_y"])
        self._emit(self.EV_KEY, self.BTN_TOOL_PEN, 1 if sample.contact else 0)
        self._emit(self.EV_KEY, self.BTN_TOUCH, 1 if sample.contact else 0)
        self._emit(self.EV_KEY, self.BTN_STYLUS, 1 if sample.eraser else 0)
        self._emit(self.EV_SYN, self.SYN_REPORT, 0)
        return mapped

    def close(self) -> None:
        if self.fd is None:
            return
        try:
            fcntl.ioctl(self.fd, self.UI_DEV_DESTROY)
        finally:
            os.close(self.fd)
            self.fd = None


class InputController:
    """Rate-limited facade used by the protocol and CLI."""

    def __init__(self, *, tools: ToolInput | None = None, tablet: UinputTablet | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.tools = tools or ToolInput()
        self.tablet = tablet or UinputTablet()
        self.clock = clock
        self._window_start = 0.0
        self._window_count = 0
        self.last: dict | None = None

    def _limit(self) -> None:
        now = self.clock()
        if now - self._window_start >= 1.0:
            self._window_start, self._window_count = now, 0
        self._window_count += 1
        if self._window_count > MAX_EVENT_RATE:
            raise InputError("limit.exceeded", "input event rate exceeded")

    async def pointer(self, body: Any) -> dict:
        self._limit()
        event = parse_pointer(body)
        result = await self.tools.pointer(event)
        self.last = {"kind": "pointer", "action": event.action, "ts": time.time()}
        return result

    async def text(self, value: Any) -> dict:
        self._limit()
        result = await self.tools.text(value)
        self.last = {"kind": "text", "characters": len(value), "ts": time.time()}
        return result

    async def key(self, key: Any) -> dict:
        self._limit()
        result = await self.tools.key(key)
        self.last = {"kind": "key", "ts": time.time()}
        return result

    def stylus(self, body: Any, *, rotation: int = 0) -> dict:
        self._limit()
        sample = parse_stylus(body)
        result = self.tablet.sample(sample, rotation=rotation)
        self.last = {"kind": "stylus", "ts": time.time()}
        return {"ok": True, "mapped": result}

    async def presenter(self, action: Any, *, playerctl: bool = True) -> dict:
        if action not in PRESENTER_ACTIONS:
            raise InputError("capability.denied", "presenter action is not allowlisted")
        self._limit()
        keys = {"next": "Right", "previous": "Left", "first": "Home", "last": "End",
                "start": "F5", "exit": "Escape", "blank": "b", "unblank": "b"}
        if action in ("blank", "unblank"):
            raise InputError("protocol.unsupported",
                             "blanking needs a supported presentation API; not enabled")
        result = await self.tools.key(keys[action])
        self.last = {"kind": "presenter", "action": action, "ts": time.time()}
        return result
