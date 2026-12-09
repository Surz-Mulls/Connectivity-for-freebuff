"""Bluetooth output-audio handoff through supported, unprivileged CLIs.

This module switches the desktop's *output* route to a paired Bluetooth device with an existing
PipeWire/PulseAudio sink. It does not pair, trust, connect or disconnect a headset, it never reads
or rewrites BlueZ trust records, and it does not touch the phone's audio. Phone-as-microphone is a
different feature and is not implemented here.

Only device names/MACs and sink names are reported. No audio is recorded or captured.
"""

from __future__ import annotations

import asyncio
import re
import shutil
from dataclasses import asdict, dataclass
from typing import Callable, Sequence

MAC_RE = re.compile(r"^[0-9A-F]{2}(?::[0-9A-F]{2}){5}$")
SINK_RE = re.compile(r"^[A-Za-z0-9_.:@-]{1,160}$")
AUDIO_TIMEOUT = 10.0


class AudioError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class AudioDevice:
    address: str
    name: str
    connected: bool
    sink: str

    def public(self) -> dict:
        return asdict(self)


class BluetoothAudio:
    def __init__(self, *, which: Callable[[str], str | None] = shutil.which, runner=None):
        self.which = which
        self._runner = runner
        self._last: dict | None = None

    async def _run(self, argv: Sequence[str]) -> tuple[int, str]:
        if self._runner is not None:
            return await self._runner(list(argv))
        try:
            process = await asyncio.create_subprocess_exec(
                *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        except (FileNotFoundError, PermissionError) as exc:
            raise AudioError("protocol.unsupported", f"cannot start {argv[0]}: {exc}") from exc
        try:
            output, _ = await asyncio.wait_for(process.communicate(), AUDIO_TIMEOUT)
        except (asyncio.TimeoutError, TimeoutError) as exc:
            process.kill()
            await process.wait()
            raise AudioError("timeout", f"{argv[0]} timed out") from exc
        return process.returncode, output.decode("utf-8", "replace")[-8192:]

    def cached(self) -> dict:
        return self._last or {"bluetooth": {"available": False, "reason": "not refreshed yet"},
                              "sinks": [], "devices": [], "default_sink": ""}

    def _parse_devices(self, output: str, connected: bool) -> list[AudioDevice]:
        devices: list[AudioDevice] = []
        for line in output.splitlines():
            parts = line.split(maxsplit=2)
            if len(parts) < 3 or parts[0] != "Device" or not MAC_RE.match(parts[1]):
                continue
            devices.append(AudioDevice(address=parts[1], name=parts[2].strip()[:80],
                                       connected=connected, sink=""))
        return devices

    def _sinks_from_pactl(self, output: str) -> list[dict]:
        sinks = []
        for line in output.splitlines():
            fields = line.split("\t")
            if len(fields) < 4:
                continue
            name = fields[1]
            if not SINK_RE.match(name):
                continue
            state = fields[4][:16] if len(fields) > 4 else ""
            sinks.append({"name": name, "driver": fields[2][:32], "state": state})
        return sinks

    async def status(self) -> dict:
        result = {"bluetooth": {"available": False, "reason": "", "tool": ""},
                  "devices": [], "sinks": [], "default_sink": "", "capture": False,
                  "note": ("Output route only. Continuity never pairs, trusts or records audio; "
                           "phone-as-microphone is a separate, unimplemented feature.")}
        bluetoothctl = self.which("bluetoothctl")
        pactl = self.which("pactl")
        if not bluetoothctl:
            result["bluetooth"]["reason"] = "bluetoothctl is not installed"
            return result
        result["bluetooth"].update({"tool": bluetoothctl})
        code, output = await self._run([bluetoothctl, "devices", "Connected"])
        if code != 0:
            result["bluetooth"]["reason"] = output.strip()[:200] or "bluetoothctl failed"
            return result
        connected = self._parse_devices(output, True)
        code, paired_output = await self._run([bluetoothctl, "devices", "Paired"])
        paired = self._parse_devices(paired_output, False) if code == 0 else []
        merged = {device.address: device for device in paired}
        for device in connected:
            merged[device.address] = device
        result["devices"] = [device.public() for device in merged.values()]
        if pactl:
            code, sinks = await self._run([pactl, "list", "short", "sinks"])
            if code == 0:
                result["sinks"] = self._sinks_from_pactl(sinks)
                code, default = await self._run([pactl, "get-default-sink"])
                if code == 0:
                    result["default_sink"] = default.strip().splitlines()[0][:160] \
                        if default.strip() else ""
            else:
                result["bluetooth"]["reason"] = "pactl cannot list sinks"
        # Attach a sink name to each device when PipeWire/PulseAudio exposed one.
        for device in result["devices"]:
            marker = device["address"].replace(":", "_")
            for sink in result["sinks"]:
                if marker in sink["name"]:
                    device["sink"] = sink["name"]
        result["bluetooth"]["available"] = True
        self._last = result
        return result

    async def refresh(self) -> dict:
        return await self.status()

    async def set_default_sink(self, sink: str) -> dict:
        if not isinstance(sink, str) or not SINK_RE.match(sink):
            raise AudioError("protocol.json", "invalid sink name")
        pactl = self.which("pactl")
        if not pactl:
            raise AudioError("protocol.unsupported", "pactl is not installed")
        status = await self.status()
        allowed = {entry["name"] for entry in status["sinks"]}
        if sink not in allowed:
            raise AudioError("protocol.unsupported", "the selected sink is not present")
        code, output = await self._run([pactl, "set-default-sink", sink])
        if code != 0:
            raise AudioError("protocol.unsupported",
                             output.strip()[:200] or "pactl refused the change")
        self._last = dict(status, default_sink=sink)
        return {"ok": True, "sink": sink}
