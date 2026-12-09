"""Bluetooth output-audio adapter: detection, honest absence and exact route switching."""

from __future__ import annotations

import asyncio

import pytest

from continuityd.audio import AudioError, BluetoothAudio

PAIRED = "Device AA:BB:CC:DD:EE:FF WH-1000XM5\nDevice 11:22:33:44:55:66 Keyboard\n"
CONNECTED = "Device AA:BB:CC:DD:EE:FF WH-1000XM5\n"
SINKS = ("0\talsa_output.pci-0000_00_1f.3.analog-stereo\tPipeWire\ts32le 2ch 48000Hz\tIDLE\n"
         "1\tbluez_output.AA_BB_CC_DD_EE_FF.1\tPipeWire\ts16le 2ch 48000Hz\tRUNNING\n")


def test_status_lists_connected_and_paired_devices_without_secrets():
    async def runner(argv):
        if argv[1:] == ["devices", "Connected"]:
            return 0, CONNECTED
        if argv[1:] == ["devices", "Paired"]:
            return 0, PAIRED
        if argv[1:] == ["list", "short", "sinks"]:
            return 0, SINKS
        if argv[1:] == ["get-default-sink"]:
            return 0, "alsa_output.pci-0000_00_1f.3.analog-stereo\n"
        return 1, "unexpected"

    adapter = BluetoothAudio(which=lambda name: f"/usr/bin/{name}", runner=runner)
    status = asyncio.run(adapter.status())
    assert status["bluetooth"]["available"] is True
    assert status["capture"] is False
    devices = {device["address"]: device for device in status["devices"]}
    assert devices["AA:BB:CC:DD:EE:FF"]["connected"] is True
    assert devices["AA:BB:CC:DD:EE:FF"]["sink"] == "bluez_output.AA_BB_CC_DD_EE_FF.1"
    assert devices["11:22:33:44:55:66"]["connected"] is False
    assert status["default_sink"].startswith("alsa_output")
    assert "psk" not in str(status).lower()
    assert "password" not in str(status).lower()


def test_missing_bluetooth_tool_is_honest():
    adapter = BluetoothAudio(which=lambda _: None)
    status = asyncio.run(adapter.status())
    assert status["bluetooth"]["available"] is False
    assert "bluetoothctl" in status["bluetooth"]["reason"]


def test_route_switch_uses_only_a_listed_sink():
    calls: list[list[str]] = []

    async def runner(argv):
        calls.append(argv)
        if argv[1:] == ["devices", "Connected"]:
            return 0, CONNECTED
        if argv[1:] == ["devices", "Paired"]:
            return 0, PAIRED
        if argv[1:] == ["list", "short", "sinks"]:
            return 0, SINKS
        if argv[1:] == ["get-default-sink"]:
            return 0, "alsa_output.pci-0000_00_1f.3.analog-stereo\n"
        if argv[1:] == ["set-default-sink", "bluez_output.AA_BB_CC_DD_EE_FF.1"]:
            return 0, ""
        return 3, "refused"

    adapter = BluetoothAudio(which=lambda name: f"/usr/bin/{name}", runner=runner)
    result = asyncio.run(adapter.set_default_sink("bluez_output.AA_BB_CC_DD_EE_FF.1"))
    assert result["ok"] is True
    assert calls[-1][1:] == ["set-default-sink", "bluez_output.AA_BB_CC_DD_EE_FF.1"]

    switches = sum(1 for call in calls if call[1:2] == ["set-default-sink"])
    for bad in ("", "not a sink", "bluez_output.OTHER", "../../etc/passwd"):
        with pytest.raises(AudioError):
            asyncio.run(adapter.set_default_sink(bad))
    assert sum(1 for call in calls if call[1:2] == ["set-default-sink"]) == switches


def test_pactl_failure_never_claims_a_route_change():
    async def runner(argv):
        if argv[1:] == ["devices", "Connected"]:
            return 0, CONNECTED
        if argv[1:] == ["devices", "Paired"]:
            return 0, PAIRED
        if argv[1:] == ["list", "short", "sinks"]:
            return 0, SINKS
        if argv[1:] == ["get-default-sink"]:
            return 0, "alsa_output.pci\n"
        return 5, "Connection failure"

    adapter = BluetoothAudio(which=lambda name: f"/usr/bin/{name}", runner=runner)
    with pytest.raises(AudioError) as exc:
        asyncio.run(adapter.set_default_sink("bluez_output.AA_BB_CC_DD_EE_FF.1"))
    assert "Connection failure" in str(exc.value)
