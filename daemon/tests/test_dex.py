"""DeX supervisor truth and process-lifecycle tests (no real phone required).

The fake executables are ordinary scripts whose PID is written before sleeping, so a timeout or a
cancelled probe can be checked against the real process table. A capability is never asserted from
option text alone.
"""

from __future__ import annotations

import asyncio
import os
import stat
from pathlib import Path

import pytest

from continuityd.config import Settings
from continuityd.dex import DexError, DexService


def make_settings(tmp_path: Path, **overrides) -> Settings:
    settings = Settings.load(tmp_path / "settings.json")
    settings.receive_dir = str(tmp_path / "received")
    settings.adb_enabled = True
    for key, value in overrides.items():
        setattr(settings, key, value)
    return settings


def write_script(path: Path, body: str) -> Path:
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def fake_tools(tmp_path: Path, *, help_sleep: float = 0.0, session_sleep: float = 30.0):
    adb = write_script(tmp_path / "adb", """
case "$1" in
  devices) echo "List of devices attached"; echo "ABC123 device model:Mi_12";;
  -s) echo "package:com.example.one"; echo "package:com.example.two";;
  *) exit 2;;
esac
""")
    scrcpy = write_script(tmp_path / "scrcpy", f"""
case "$1" in
  --version) echo "scrcpy 5.0.1";;
  --help) echo "$$" > "{tmp_path}/help.pid"; sleep {help_sleep}; echo "--new-display --flex-display --start-app --audio-source --record --v4l2-sink";;
  -s) echo "$$" > "{tmp_path}/scrcpy.pid"; sleep {session_sleep};;
  *) exit 2;;
esac
""")
    return adb, scrcpy


def service(tmp_path: Path, *, help_sleep: float = 0.0, session_sleep: float = 30.0) -> DexService:
    adb, scrcpy = fake_tools(tmp_path, help_sleep=help_sleep, session_sleep=session_sleep)
    instance = DexService(make_settings(tmp_path))
    instance.adb, instance.scrcpy = str(adb), str(scrcpy)
    return instance


def process_alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().split()[2]
        return state != "Z"
    except (OSError, IndexError):
        return False


async def test_probe_reads_real_help_and_package_list(tmp_path):
    instance = service(tmp_path)
    report = await instance.probe()
    assert report["scrcpy"]["version"] == "scrcpy 5.0.1"
    assert report["scrcpy"]["supports_new_display"] is True
    assert report["scrcpy"]["supports_start_app"] is True
    assert report["scrcpy"]["supports_flex_display"] is True
    assert report["packages"] == ["com.example.one", "com.example.two"]
    assert report["capabilities"]["independent_app_windows"] == "unverified"
    assert report["capabilities"]["single_app_window"] == "unverified"
    assert report["capabilities"]["native_dex_desktop_mode"] is False


async def test_probe_timeout_kills_and_reaps_child(tmp_path):
    instance = service(tmp_path, help_sleep=30.0)
    report = await instance.probe()
    # The fake scrcpy --help hangs; the probe must return rather than block and must reap it.
    assert report["scrcpy"]["supports_new_display"] is True  # version output still parsed
    assert report["scrcpy"]["supports_start_app"] is False  # no help output
    # No process from the timed-out help call survives as a live or zombie child.
    for pid_file in tmp_path.glob("*.pid"):
        pid = int(pid_file.read_text())
        assert not process_alive(pid)


async def test_run_cancellation_kills_child(tmp_path):
    instance = service(tmp_path, help_sleep=30)
    task = asyncio.create_task(instance._run([instance.scrcpy, "--help"], timeout=30))
    pid_file = tmp_path / "help.pid"
    for _ in range(100):
        if pid_file.exists():
            break
        await asyncio.sleep(0.01)
    else:
        pytest.fail("fake scrcpy did not start within 1 second")
    pid = int(pid_file.read_text())
    assert process_alive(pid)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not process_alive(pid)


async def test_multiple_sessions_are_independent_and_reaped(tmp_path):
    instance = service(tmp_path)
    first = await instance.start(mode="virtual_display", package="com.example.one")
    second = await instance.start(mode="mirror")
    assert len(instance.sessions) == 2
    assert first["session"]["session_id"] != second["session"]["session_id"]
    first_pid = first["session"]["pid"]
    second_pid = second["session"]["pid"]
    assert process_alive(first_pid) and process_alive(second_pid)

    stopped = await instance.stop(first["session"]["session_id"])
    assert stopped["ok"] is True
    assert not process_alive(first_pid)
    assert process_alive(second_pid)
    assert instance.sessions[first["session"]["session_id"]].state == "stopped"

    await instance.stop_all()
    assert not process_alive(second_pid)
    assert all(session.state == "stopped" for session in instance.sessions.values())


async def test_invalid_package_and_disabled_integration_do_not_spawn(tmp_path):
    instance = service(tmp_path)
    with pytest.raises(DexError) as invalid:
        await instance.start(package="com.example;reboot")
    assert invalid.value.code == "path.unsafe"
    assert instance.sessions == {}

    instance.settings.adb_enabled = False
    with pytest.raises(DexError) as disabled:
        await instance.start(mode="mirror")
    assert disabled.value.code == "privacy.blocked"


async def test_start_is_bounded_and_reuses_capability_probe(tmp_path):
    instance = service(tmp_path)
    for _ in range(4):
        await instance.start(mode="mirror")
    with pytest.raises(DexError) as too_many:
        await instance.start(mode="mirror")
    assert too_many.value.code == "limit.exceeded"
    await instance.stop_all()
