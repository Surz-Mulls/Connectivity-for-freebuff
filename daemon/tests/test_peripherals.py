"""Webcam and peripheral probes: explicit start, no fake success, clean teardown."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from continuityd.peripherals import PeripheralError, ProbeService, WebcamService


def sysfs_with_loopback(tmp_path: Path, name: str = "Dummy video device (0x0000)") -> Path:
    (tmp_path / "module" / "v4l2loopback").mkdir(parents=True)
    device = tmp_path / "class" / "video4linux" / "video10"
    device.mkdir(parents=True)
    (device / "name").write_text(name)
    return tmp_path


def test_status_reads_scrcpy_adb_and_loopback_metadata(tmp_path):
    sysfs = sysfs_with_loopback(tmp_path)

    async def runner(argv):
        if argv[1:] == ["--version"]:
            return 0, "scrcpy 3.1.1 <https://github.com/Genymobile/scrcpy>"
        if argv[1:] == ["devices"]:
            return 0, "List of devices attached\nABC123\tdevice\n"
        return 1, "unexpected"

    service = WebcamService(which=lambda name: f"/usr/bin/{name}", runner=runner, sysfs=sysfs)
    status = asyncio.run(service.status())
    assert status["scrcpy"]["version"] == "3.1.1"
    assert status["scrcpy"]["camera_source"] is True
    assert status["adb"]["authorized"] is True
    assert status["v4l2loopback"] is True
    assert status["video_devices"] == [{"device": "/dev/video10",
                                        "name": "Dummy video device (0x0000)", "loopback": True}]
    assert status["running"] is False


def test_start_refuses_missing_module_device_or_authorization(tmp_path):
    device = tmp_path / "class" / "video4linux" / "video10"
    device.mkdir(parents=True)
    (device / "name").write_text("Dummy video device")
    service = WebcamService(which=lambda name: f"/usr/bin/{name}",
                            runner=lambda argv: _ok(argv), sysfs=tmp_path)
    with pytest.raises(PeripheralError) as exc:
        asyncio.run(service.start("/dev/video10"))
    assert "loopback" in str(exc.value)

    sysfs = sysfs_with_loopback(tmp_path / "sys", name="Normal camera")
    async def runner(argv):
        if argv[1:] == ["--version"]:
            return 0, "scrcpy 3.0"
        return 0, "List of devices attached\nABC\tdevice\n"
    service = WebcamService(which=lambda name: f"/usr/bin/{name}", runner=runner, sysfs=sysfs)
    with pytest.raises(PeripheralError):
        asyncio.run(service.start("/dev/video10"))
    with pytest.raises(PeripheralError):
        asyncio.run(service.start("/dev/video99"))


def test_old_scrcpy_or_unauthorized_adb_never_starts(tmp_path):
    sysfs = sysfs_with_loopback(tmp_path)
    async def old(argv):
        return (0, "scrcpy 1.25") if argv[1:] == ["--version"] else (0, "unauthorized")
    service = WebcamService(which=lambda name: f"/usr/bin/{name}", runner=old, sysfs=sysfs)
    with pytest.raises(PeripheralError):
        asyncio.run(service.start("/dev/video10"))

    async def new_but_unauthorized(argv):
        if argv[1:] == ["--version"]:
            return 0, "scrcpy 3.0"
        return 0, "List of devices attached\nABC\toffline\n"
    service = WebcamService(which=lambda name: f"/usr/bin/{name}",
                            runner=new_but_unauthorized, sysfs=sysfs)
    with pytest.raises(PeripheralError) as exc:
        asyncio.run(service.start("/dev/video10"))
    assert "ADB" in str(exc.value)


def test_explicit_start_and_stop_manage_the_real_child(tmp_path):
    sysfs = sysfs_with_loopback(tmp_path)
    calls: list[list[str]] = []

    async def runner(argv):
        if argv[1:] == ["--version"]:
            return 0, "scrcpy 3.1"
        return 0, "List of devices attached\nABC\tdevice\n"

    class Process:
        returncode = None
        terminated = False
        waited = False
        def terminate(self): self.terminated = True; self.returncode = -15
        def kill(self): self.returncode = -9
        async def wait(self): self.waited = True; return self.returncode

    process = Process()
    async def spawn(argv):
        calls.append(argv)
        return process

    service = WebcamService(which=lambda name: f"/usr/bin/{name}", runner=runner,
                            spawn=spawn, sysfs=sysfs)
    started = asyncio.run(service.start("/dev/video10"))
    assert started["running"] is True
    assert calls[0] == ["/usr/bin/scrcpy", "--video-source=camera",
                        "--v4l2-sink=/dev/video10", "--no-playback", "--no-audio",
                        "--no-control"]
    stopped = asyncio.run(service.stop())
    assert stopped["running"] is False
    assert process.terminated and process.waited
    assert asyncio.run(service.stop())["already_stopped"] is True


def test_probes_report_blocked_instead_of_fake_success():
    async def runner(argv):
        if argv[1:3] == ["output", "--help"]:
            return 0, "Usage: hyprctl output create headless NAME"
        if argv[1:] == ["--help"]:
            return 0, "rquickshare: GUI only"
        if argv[1:] == ["p2p_find"]:
            return 0, "OK"
        if argv[1:] == ["info"]:
            return 0, "Server Name: PulseAudio"
        return 0, ""

    service = ProbeService(which=lambda name: f"/usr/bin/{name}", runner=runner)
    second = asyncio.run(service.second_screen())
    assert second["headless_output"] is True and second["android_decode"] is False
    assert second["status"] == "blocked"
    quick = asyncio.run(service.quick_share())
    assert quick["installed"] is True and quick["status"] == "blocked"
    assert quick["cli_send"] is False
    direct = asyncio.run(service.wifi_direct())
    assert direct["p2p"] is True and direct["status"] == "probe-ok"
    assert "Group formation" in direct["note"]
    mic = asyncio.run(service.microphone())
    assert mic["virtual_source"] is False and mic["status"] == "blocked"


async def _ok(argv):
    if argv[1:] == ["--version"]:
        return 0, "scrcpy 3.1"
    return 0, "List of devices attached\nABC\tdevice\n"
