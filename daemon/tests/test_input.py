"""Remote input: validation, exact argv, stylus geometry and presenter allowlist."""

from __future__ import annotations

import asyncio
import math

import pytest

from continuityd.input import (InputController, InputError, ToolInput, UinputTablet,
                               map_stylus, parse_pointer, parse_stylus)


def run(coro):
    return asyncio.run(coro)


def test_pointer_validation_and_translation():
    event = parse_pointer({"action": "move", "dx": 12, "dy": -4})
    assert (event.dx, event.dy) == (12, -4)
    with pytest.raises(InputError):
        parse_pointer({"action": "move", "dx": 0, "dy": 0})
    with pytest.raises(InputError):
        parse_pointer({"action": "move", "dx": 9999, "dy": 1})
    with pytest.raises(InputError):
        parse_pointer({"action": "teleport"})
    with pytest.raises(InputError):
        parse_pointer({"action": "move", "dx": math.nan, "dy": 1})


def test_exact_tool_argv_for_move_click_scroll_and_drag():
    calls: list[list[str]] = []

    async def runner(argv):
        calls.append(argv)
        return 0, ""

    tools = ToolInput(which=lambda name: f"/usr/bin/{name}", runner=runner)
    controller = InputController(tools=tools)
    run(controller.pointer({"action": "move", "dx": 7, "dy": 8}))
    assert calls[-1] == ["/usr/bin/ydotool", "mousemove", "--dx", "7", "--dy", "8"]
    run(controller.pointer({"action": "click"}))
    assert calls[-1] == ["/usr/bin/ydotool", "click", "0xC0"]
    run(controller.pointer({"action": "right_click"}))
    assert calls[-1] == ["/usr/bin/ydotool", "click", "0xC1"]
    run(controller.pointer({"action": "double_click"}))
    assert calls[-2:] == [["/usr/bin/ydotool", "click", "0xC0"]] * 2
    run(controller.pointer({"action": "scroll", "dy": -80}))
    assert calls[-2:] == [["/usr/bin/ydotool", "click", "4"]] * 2
    run(controller.pointer({"action": "drag_start"}))
    assert calls[-1] == ["/usr/bin/ydotool", "mousedown", "0xC0"]
    run(controller.pointer({"action": "drag_end"}))
    assert calls[-1] == ["/usr/bin/ydotool", "mouseup", "0xC0"]


def test_missing_tools_and_failure_are_honest():
    controller = InputController(tools=ToolInput(which=lambda _: None))
    with pytest.raises(InputError) as exc:
        run(controller.pointer({"action": "click"}))
    assert "ydotool" in str(exc.value)

    async def failing(argv):
        return 4, "compositor refused"

    controller = InputController(
        tools=ToolInput(which=lambda name: f"/usr/bin/{name}", runner=failing))
    with pytest.raises(InputError) as exc:
        run(controller.pointer({"action": "click"}))
    assert "refused" in str(exc.value)


def test_text_and_key_are_bounded_and_allowlisted():
    calls: list[list[str]] = []

    async def runner(argv):
        calls.append(argv)
        return 0, ""

    tools = ToolInput(which=lambda name: f"/usr/bin/{name}", runner=runner)
    controller = InputController(tools=tools)
    run(controller.text("héllo\nworld"))
    assert calls[-1] == ["/usr/bin/wtype", "--", "héllo\nworld"]
    with pytest.raises(InputError):
        run(controller.text(""))
    with pytest.raises(InputError):
        run(controller.text("x" * 2001))
    run(controller.key("Right"))
    assert calls[-1] == ["/usr/bin/wtype", "-k", "Right"]
    with pytest.raises(InputError):
        run(controller.key("super+alt+t"))
    with pytest.raises(InputError):
        run(controller.key("a"))


def test_stylus_mapping_rotation_and_bounds():
    sample = parse_stylus({"x": 0.25, "y": 0.75, "pressure": 0.5,
                           "tilt_x": -45, "tilt_y": 30, "eraser": True, "contact": True})
    zero = map_stylus(sample, width=1000, height=2000, rotation=0)
    assert (zero["x"], zero["y"]) == (250, 1500)
    assert zero["pressure"] == 2048
    ninety = map_stylus(sample, width=1000, height=2000, rotation=90)
    assert (ninety["x"], ninety["y"]) == (250, 500)
    with pytest.raises(InputError):
        map_stylus(sample, rotation=45)
    with pytest.raises(InputError):
        parse_stylus({"x": 1.1, "y": 0.5})
    with pytest.raises(InputError):
        parse_stylus({"x": 0.5, "y": 0.5, "pressure": -0.1})
    with pytest.raises(InputError):
        parse_stylus({"x": 0.5, "y": 0.5, "tilt_x": 91})


def test_tablet_never_opens_without_explicit_enable_or_permission(tmp_path):
    tablet = UinputTablet(path=str(tmp_path / "uinput"), enabled=False)
    with pytest.raises(InputError) as exc:
        tablet.open()
    assert exc.value.code == "privacy.blocked"
    enabled = UinputTablet(path=str(tmp_path / "uinput"), enabled=True)
    with pytest.raises(InputError) as exc:
        enabled.open()
    assert exc.value.code == "protocol.unsupported"
    assert "udev" in enabled.status()["note"]


def test_presenter_actions_are_allowlisted_and_blank_is_not_faked():
    calls: list[list[str]] = []

    async def runner(argv):
        calls.append(argv)
        return 0, ""

    controller = InputController(
        tools=ToolInput(which=lambda name: f"/usr/bin/{name}", runner=runner))
    run(controller.presenter("next"))
    assert calls[-1] == ["/usr/bin/wtype", "-k", "Right"]
    run(controller.presenter("previous"))
    assert calls[-1] == ["/usr/bin/wtype", "-k", "Left"]
    with pytest.raises(InputError):
        run(controller.presenter("rm -rf /"))
    with pytest.raises(InputError):
        run(controller.presenter("blank"))


def test_event_rate_is_bounded():
    async def runner(argv):
        return 0, ""

    now = [0.0]
    controller = InputController(
        tools=ToolInput(which=lambda name: f"/usr/bin/{name}", runner=runner),
        clock=lambda: now[0])
    for _ in range(240):
        run(controller.pointer({"action": "click"}))
    with pytest.raises(InputError) as exc:
        run(controller.pointer({"action": "click"}))
    assert exc.value.code == "limit.exceeded"
    now[0] = 1.1
    run(controller.pointer({"action": "click"}))
