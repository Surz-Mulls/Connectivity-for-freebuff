"""Hardware-adjacent capability probes and the managed webcam pipeline.

Nothing in this module silently enables a camera, loads a kernel module, changes permissions or
starts a network group. Every action is an explicit user request. Missing tools or device nodes
produce an honest unavailable state plus exact setup guidance.

The webcam path is a real managed ``scrcpy --video-source=camera --v4l2-sink=...`` process, not
a mock. Tests inject a fake scrcpy executable and a fake process so startup, failure and cleanup
are exercised without a phone.
"""

from __future__ import annotations

import asyncio
import re
import shutil
from pathlib import Path
from typing import Any, Callable, Sequence

SCREEN_DEVICE_RE = re.compile(r"^/dev/video[0-9]{1,3}$")
VERSION_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")
MAX_LOG = 8192


class PeripheralError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _bounded(text: str, limit: int = 512) -> str:
    return text.strip().replace("\x00", "")[:limit]


PHOTO_MIME = frozenset({"image/jpeg", "image/png", "image/webp", "image/heic",
                        "image/heif"})

def validate_photo_items(body: Any, limit: int = 40) -> list[dict]:
    """Validate phone-supplied photo metadata and bounded thumbnails.

    The shelf never receives a filesystem path. Thumbnails are optional and capped; a malformed
    or oversized item rejects the whole response rather than being silently truncated.
    """
    import base64
    if not isinstance(body, dict) or not isinstance(body.get("items"), list):
        raise PeripheralError("protocol.json", "photo list is invalid")
    if not 1 <= limit <= 50 or len(body["items"]) > limit:
        raise PeripheralError("limit.exceeded", "photo list exceeds the requested limit")
    clean: list[dict] = []
    seen: set[str] = set()
    for raw in body["items"]:
        if not isinstance(raw, dict):
            raise PeripheralError("protocol.json", "photo item must be an object")
        item_id = raw.get("id")
        name = raw.get("name")
        mime = raw.get("mime")
        size = raw.get("size")
        date = raw.get("date", "")
        thumb = raw.get("thumbnail", "")
        if not isinstance(item_id, str) or not re.match(r"^[A-Za-z0-9:_-]{1,256}$", item_id):
            raise PeripheralError("protocol.json", "photo id is invalid")
        if item_id in seen:
            raise PeripheralError("protocol.json", "duplicate photo id")
        seen.add(item_id)
        if not isinstance(name, str) or not name or len(name) > 120 or "/" in name \
                or "\\" in name or name.startswith("."):
            raise PeripheralError("path.unsafe", "photo name is invalid")
        if mime not in PHOTO_MIME:
            raise PeripheralError("protocol.unsupported", "photo mime type is not allowed")
        if isinstance(size, bool) or not isinstance(size, int) or not 0 <= size <= 50 * 1024 ** 2:
            raise PeripheralError("protocol.json", "photo size is invalid")
        if not isinstance(date, str) or len(date) > 40:
            raise PeripheralError("protocol.json", "photo date is invalid")
        if not isinstance(thumb, str) or len(thumb) > 64 * 1024:
            raise PeripheralError("limit.exceeded", "photo thumbnail exceeds 64 KiB base64")
        if thumb:
            try:
                decoded = base64.b64decode(thumb.encode(), validate=True)
            except Exception as exc:  # noqa: BLE001
                raise PeripheralError("protocol.json", "photo thumbnail is not base64") from exc
            if len(decoded) > 48 * 1024:
                raise PeripheralError("limit.exceeded", "photo thumbnail is too large")
        clean.append({"id": item_id, "name": name, "mime": mime, "size": size,
                      "date": date, "thumbnail": thumb})
    return clean


class WebcamService:
    """Explicit, visible phone-camera-to-V4L2 session with process cleanup."""

    def __init__(self, *, which: Callable[[str], str | None] = shutil.which, runner=None,
                 spawn=None, sysfs: str | Path = "/sys"):
        self.which = which
        self._runner = runner
        self._spawn = spawn
        self.sysfs = Path(sysfs)
        self.process = None
        self.device = ""
        self.last_error = ""
        self.log = ""
        self._last: dict | None = None

    async def _run(self, argv: Sequence[str], timeout: float = 15.0) -> tuple[int, str]:
        if self._runner is not None:
            return await self._runner(list(argv))
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        except (FileNotFoundError, PermissionError) as exc:
            raise PeripheralError("protocol.unsupported", f"cannot start {argv[0]}: {exc}") from exc
        try:
            output, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except (asyncio.TimeoutError, TimeoutError) as exc:
            proc.kill()
            await proc.wait()
            raise PeripheralError("timeout", f"{argv[0]} timed out") from exc
        return proc.returncode, output.decode("utf-8", "replace")[-MAX_LOG:]

    def _video_devices(self) -> list[dict]:
        devices = []
        root = self.sysfs / "class" / "video4linux"
        if not root.is_dir():
            return devices
        loopback = (self.sysfs / "module" / "v4l2loopback").exists()
        for entry in sorted(root.iterdir()):
            name_path = entry / "name"
            try:
                name = name_path.read_text(errors="replace").strip()[:80]
            except OSError:
                name = ""
            devices.append({"device": f"/dev/{entry.name}", "name": name,
                            "loopback": loopback})
        return devices

    def cached(self) -> dict:
        if self._last is not None:
            return dict(self._last)
        return {"scrcpy": {"path": "", "version": "", "camera_source": False},
                "adb": {"path": "", "authorized": False, "devices": []},
                "v4l2loopback": False, "video_devices": [], "pipewire": False,
                "running": False, "device": "", "last_error": "",
                "stale": True, "setup": "Refresh the webcam status to probe local tools."}

    async def status(self) -> dict:
        scrcpy = self.which("scrcpy")
        adb = self.which("adb")
        result: dict[str, Any] = {
            "scrcpy": {"path": scrcpy or "", "version": "", "camera_source": False},
            "adb": {"path": adb or "", "authorized": False, "devices": []},
            "v4l2loopback": (self.sysfs / "module" / "v4l2loopback").exists(),
            "video_devices": self._video_devices(),
            "pipewire": bool(self.which("pw-cli")),
            "running": self.process is not None,
            "device": self.device,
            "last_error": self.last_error,
            "setup": ("Install scrcpy and v4l2loopback, authorize USB debugging, then pick the "
                      "loopback /dev/video device. Continuity never loads modules or changes "
                      "device permissions."),
        }
        if scrcpy:
            code, output = await self._run([scrcpy, "--version"])
            match = VERSION_RE.search(output)
            if code == 0 and match:
                version = ".".join(part for part in match.groups() if part)
                result["scrcpy"]["version"] = version
                major, minor = int(match.group(1)), int(match.group(2))
                result["scrcpy"]["camera_source"] = (major, minor) >= (2, 0)
        if adb:
            code, output = await self._run([adb, "devices"])
            if code == 0:
                for line in output.splitlines()[1:]:
                    fields = line.split()
                    if len(fields) >= 2 and fields[1] == "device":
                        result["adb"]["devices"].append(fields[0][:80])
                result["adb"]["authorized"] = bool(result["adb"]["devices"])
        if self.process is not None and self.process.returncode is not None:
            # Reap a session that exited by itself; the next start is allowed again.
            self.process = None
            self.device = ""
            result["running"] = False
            result["device"] = ""
        self._last = dict(result)
        return result

    def _loopback_device(self, device: Any) -> tuple[str, str]:
        if not isinstance(device, str) or not SCREEN_DEVICE_RE.match(device):
            raise PeripheralError("protocol.json", "device must be /dev/videoN")
        entry = self.sysfs / "class" / "video4linux" / Path(device).name
        if not entry.is_dir():
            raise PeripheralError("protocol.unsupported", "the selected device does not exist")
        if not (self.sysfs / "module" / "v4l2loopback").exists():
            raise PeripheralError("protocol.unsupported",
                                  "v4l2loopback is not loaded; load it yourself and retry")
        name = ""
        try:
            name = (entry / "name").read_text(errors="replace").strip()[:80]
        except OSError:
            pass
        if "loopback" not in name.lower() and "dummy" not in name.lower():
            raise PeripheralError("protocol.unsupported",
                                  "the selected device is not a loopback camera")
        return device, name

    async def start(self, device: Any) -> dict:
        if self.process is not None:
            raise PeripheralError("protocol.unsupported", "a webcam session is already running")
        status = await self.status()
        scrcpy = status["scrcpy"]["path"]
        if not scrcpy:
            raise PeripheralError("protocol.unsupported", "scrcpy is not installed")
        if not status["scrcpy"]["camera_source"]:
            raise PeripheralError("protocol.unsupported",
                                  "scrcpy 2.0 or newer is required for camera forwarding")
        if not status["adb"]["authorized"]:
            raise PeripheralError("protocol.unsupported",
                                  "no authorized ADB device; authorize USB debugging first")
        target, name = self._loopback_device(device)
        argv = [scrcpy, "--video-source=camera", f"--v4l2-sink={target}",
                "--no-playback", "--no-audio", "--no-control"]
        if self._spawn is not None:
            self.process = await self._spawn(argv)
        else:
            try:
                self.process = await asyncio.create_subprocess_exec(
                    *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            except (FileNotFoundError, PermissionError) as exc:
                raise PeripheralError("protocol.unsupported",
                                      f"cannot start scrcpy: {exc}") from exc
        self.device = target
        self.last_error = ""
        return {"ok": True, "running": True, "device": target, "name": name,
                "message": "Camera forwarding started; stop it from this page or unplug USB."}

    async def stop(self) -> dict:
        proc = self.process
        self.process = None
        if proc is None:
            return {"ok": True, "running": False, "already_stopped": True}
        try:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except (asyncio.TimeoutError, TimeoutError):
                proc.kill()
                await proc.wait()
        finally:
            self.device = ""
        return {"ok": True, "running": False}


class ProbeService:
    """Read-only probes for features that need a real external service."""

    def __init__(self, *, which: Callable[[str], str | None] = shutil.which, runner=None):
        self.which = which
        self._runner = runner
        self._last: dict[str, dict] = {}

    def cached(self) -> dict:
        return dict(self._last)

    async def _run(self, argv: Sequence[str], timeout: float = 8.0) -> tuple[int, str]:
        if self._runner is not None:
            return await self._runner(list(argv))
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        except (FileNotFoundError, PermissionError) as exc:
            return 127, str(exc)
        try:
            output, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except (asyncio.TimeoutError, TimeoutError):
            proc.kill()
            await proc.wait()
            return 124, "timeout"
        return proc.returncode, output.decode("utf-8", "replace")[-MAX_LOG:]

    async def second_screen(self) -> dict:
        hyprctl = self.which("hyprctl")
        recorder = self.which("wf-recorder")
        encoder = self.which("ffmpeg")
        result = {"hyprland": bool(hyprctl), "headless_output": False,
                  "recorder": bool(recorder), "encoder": bool(encoder),
                  "android_decode": False,
                  "status": "blocked",
                  "reason": ("Hyprland output creation can be probed, but this build has no "
                             "authenticated Android video-decode/transport endpoint. Screen "
                             "mirroring through the DeX page is the working fallback.")}
        if hyprctl:
            code, output = await self._run([hyprctl, "output", "--help"])
            result["headless_output"] = code == 0 and "create" in output and "headless" in output
        self._last["second_screen"] = dict(result)
        return result

    async def quick_share(self) -> dict:
        tool = self.which("rquickshare")
        result = {"installed": bool(tool), "path": tool or "", "cli_send": False,
                  "status": "blocked",
                  "reason": ("No stable non-interactive send contract was found. Use the Android "
                             "share sheet into Continuity; Continuity will not wrap the GUI "
                             "blindly or redistribute the tool.")}
        if tool:
            code, output = await self._run([tool, "--help"])
            result["cli_send"] = code == 0 and ("--send" in output or "send" in output.lower())
        self._last["quick_share"] = dict(result)
        return result

    async def wifi_direct(self) -> dict:
        wpa = self.which("wpa_cli")
        result = {"wpa_cli": bool(wpa), "p2p": False, "status": "unavailable",
                  "reason": "wpa_cli was not detected"}
        if not wpa:
            return result
        code, output = await self._run([wpa, "p2p_find"])
        result["p2p"] = code == 0
        result["status"] = "probe-ok" if code == 0 else "unavailable"
        result["reason"] = ("" if code == 0 else
                            _bounded(output) or "wpa_cli refused p2p_find")
        result["note"] = ("This only starts a P2P probe on the existing interface. Group "
                          "formation, address negotiation and the Android peer are not claimed.")
        self._last["wifi_direct"] = dict(result)
        return result

    async def microphone(self) -> dict:
        pactl = self.which("pactl")
        pw = self.which("pw-cli")
        result = {"pipewire": bool(pw), "pulse": bool(pactl), "virtual_source": False,
                  "phone_capture": False, "status": "blocked",
                  "reason": ("Capture transport and a virtual source are not implemented in "
                             "this build. Bluetooth output routing is a separate feature.")}
        if pactl:
            code, output = await self._run([pactl, "info"])
            result["pulse_ready"] = code == 0
        self._last["microphone"] = dict(result)
        return result
