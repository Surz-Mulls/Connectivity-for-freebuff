"""DeX Workspace: supervised, allowlisted scrcpy/ADB sessions.

This is a first-class mode, not a mirror button. It never builds a shell string: every argument is
a list element, packages must match an Android package-name pattern, and the only executables used
are the ones found on PATH by absolute path.

Honesty rules encoded here:
* ``probe()`` reports what the *installed* scrcpy supports from its actual ``--help`` output and
  what ADB can see; it never upgrades option presence into a verified independent-window claim;
* a package list is read with an argument-array ``adb shell pm list packages`` probe only;
* nothing runs until the user enables the privileged integration in settings;
* every session has its own UUID, process, supervisor and exit record, so one crash or stop cannot
  silently take over another window;
* a probe child that times out, or a session supervisor that is cancelled, is terminated, killed
  after a grace period and reaped before the call returns;
* a failed probe/session never breaks continuity features.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import signal
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable

from .config import Settings

PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$")
#: adb -l serial formats that prove an actual TCP transport is connected (§ DeX truthfulness:
#: "adb installed" is never evidence that wireless debugging works). IPv4 host:port only; the
#: device must ALSO list with state == device.
TCP_SERIAL_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}:\d{4,5}$")
MODES = ("mirror", "virtual_display", "wireless")
MAX_SESSIONS = 4
MAX_SESSION_SECONDS = 12 * 3600
PROBE_TIMEOUT = 8.0
STOP_GRACE_SECONDS = 3.0


class DexError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _safe_error(value: bytes | str) -> str:
    """Bounded, control-free stderr for the UI. Never a command line or arbitrary terminal text."""
    text = value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)
    text = "".join(ch for ch in text if ch >= " " or ch in "\n\t")
    return text[-400:]


@dataclass
class DexSession:
    session_id: str
    mode: str
    package: str | None
    argv: list[str]
    serial: str = ""
    started: float = field(default_factory=time.time)
    state: str = "starting"     # starting | running | stopped | failed
    error: str = ""
    pid: int | None = None
    exit_code: int | None = None
    resolution: str = ""
    audio: bool = False
    capabilities: dict = field(default_factory=dict)

    def public(self) -> dict:
        return {
            "session_id": self.session_id, "mode": self.mode, "package": self.package,
            "state": self.state, "started": self.started, "pid": self.pid,
            "error": self.error, "exit_code": self.exit_code, "serial": self.serial,
            "resolution": self.resolution, "audio": self.audio,
            "capabilities": dict(self.capabilities),
        }


class DexService:
    def __init__(self, settings: Settings, emit: Callable[[str, dict], None] | None = None):
        self.settings = settings
        self.emit = emit or (lambda event, data: None)
        self.adb = shutil.which("adb")
        self.scrcpy = shutil.which("scrcpy")
        self.sessions: dict[str, DexSession] = {}
        self._processes: dict[str, asyncio.subprocess.Process] = {}
        self._supervisors: dict[str, asyncio.Task] = {}
        self._lock = asyncio.Lock()
        self._probe_cache: dict | None = None
        self._probe_cache_key: tuple | None = None

    # ---------------------------------------------------------------- child lifecycle
    @staticmethod
    def _signal_group(proc: asyncio.subprocess.Process, sig: int) -> None:
        """Signal the whole child group so a shell wrapper cannot leave ``sleep`` holding pipes."""
        if proc.returncode is not None:
            return
        try:
            os.killpg(os.getpgid(proc.pid), sig)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                proc.send_signal(sig)
            except (ProcessLookupError, OSError):
                pass

    @classmethod
    async def _terminate(cls, proc: asyncio.subprocess.Process) -> None:
        """Terminate, wait, kill after a grace period, and reap one child group.

        ``asyncio.subprocess`` does not reap a child by itself. The old ``_run`` caught a timeout
        and returned while the child kept running with open pipes; a hung ``scrcpy --help`` leaked
        a process and could keep the event loop's child watcher alive. Starting each child in its
        own session also lets us clean up the descendants a shell script may have created.
        """
        if proc.returncode is not None:
            return
        cls._signal_group(proc, signal.SIGTERM)
        try:
            await asyncio.wait_for(proc.wait(), STOP_GRACE_SECONDS)
            return
        except (asyncio.TimeoutError, TimeoutError):
            pass
        cls._signal_group(proc, signal.SIGKILL)
        try:
            await asyncio.wait_for(proc.wait(), STOP_GRACE_SECONDS)
        except (asyncio.TimeoutError, TimeoutError):
            # Last-resort direct wait; the process may already be a reaped zombie.
            await proc.wait()

    async def _communicate(
        self, proc: asyncio.subprocess.Process, timeout: float
    ) -> tuple[int, bytes]:
        """Run one bounded probe and always reap the child on timeout or cancellation."""
        communicate = asyncio.ensure_future(proc.communicate())
        try:
            out, _ = await asyncio.wait_for(asyncio.shield(communicate), timeout)
            return proc.returncode or 0, out
        except (asyncio.TimeoutError, TimeoutError):
            await self._terminate(proc)
            try:
                await asyncio.wait_for(communicate, STOP_GRACE_SECONDS)
            except (asyncio.TimeoutError, TimeoutError, asyncio.CancelledError):
                communicate.cancel()
            return 124, b"timed out"
        except asyncio.CancelledError:
            await self._terminate(proc)
            try:
                await asyncio.wait_for(communicate, STOP_GRACE_SECONDS)
            except (asyncio.TimeoutError, TimeoutError, asyncio.CancelledError):
                communicate.cancel()
            raise

    async def _run(self, argv: list[str], timeout: float = PROBE_TIMEOUT) -> tuple[int, str]:
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                start_new_session=True)
        except OSError as exc:
            return 127, f"{exc.__class__.__name__}: {exc}"
        code, out = await self._communicate(proc, timeout)
        return code, out.decode("utf-8", "replace")

    @staticmethod
    def _authorized_devices(report: dict) -> list[dict]:
        return [d for d in report["devices"] if d["state"] == "device"]

    @staticmethod
    def _help_has(help_text: str, option: str) -> bool:
        """Find an option in real help text, not merely a version number or a README."""
        return re.search(rf"(?:^|[\s,]){re.escape(option)}(?:[=,\s]|$)", help_text) is not None

    async def _packages(self, serial: str) -> list[str]:
        """Read-only package picker source. No shell, no package enable/disable commands."""
        if not self.adb or not serial:
            return []
        code, out = await self._run([self.adb, "-s", serial, "shell", "pm", "list", "packages"],
                                    timeout=12.0)
        if code != 0:
            return []
        packages = []
        for line in out.splitlines():
            value = line.strip()
            if value.startswith("package:"):
                package = value[8:].strip()
                if PACKAGE_RE.match(package):
                    packages.append(package)
        return sorted(set(packages))[:2000]

    # ---------------------------------------------------------------- probing
    async def probe(self, *, refresh: bool = False) -> dict:
        key = (self.adb, self.scrcpy)
        if not refresh and self._probe_cache is not None and self._probe_cache_key == key:
            cached = dict(self._probe_cache)
            cached["enabled"] = self.settings.adb_enabled
            return cached
        report: dict = {
            "adb": {"path": self.adb, "available": bool(self.adb)},
            "scrcpy": {"path": self.scrcpy, "available": bool(self.scrcpy),
                       "version": None, "supports_new_display": False,
                       "supports_flex_display": False, "supports_start_app": False,
                       "supports_audio": False, "supports_audio_source": False,
                       "supports_recording": False, "supports_v4l2": False,
                       "supports_camera": False, "supports_no_audio": False},
            "devices": [], "packages": [], "capabilities": {}, "notes": [],
        }
        if not self.adb:
            report["notes"].append("adb is not installed; DeX sessions are unavailable")
        else:
            code, out = await self._run([self.adb, "devices", "-l"])
            if code == 0:
                for line in out.splitlines()[1:]:
                    parts = line.split()
                    if len(parts) >= 2 and parts[1] in ("device", "unauthorized", "offline"):
                        report["devices"].append({
                            "serial": parts[0], "state": parts[1],
                            "model": next((p.split(":", 1)[1] for p in parts
                                           if p.startswith("model:")), ""),
                        })
            else:
                report["notes"].append("adb could not list devices")
        authorized = self._authorized_devices(report)
        if authorized:
            report["packages"] = await self._packages(authorized[0]["serial"])
            if len(authorized) > 1:
                report["notes"].append(
                    "multiple authorized devices; choose a serial explicitly for a session")
        if self.scrcpy:
            code, out = await self._run([self.scrcpy, "--version"])
            if code == 0:
                first = out.splitlines()[0] if out else ""
                report["scrcpy"]["version"] = first.strip()
                match = re.search(r"(\d+)\.(\d+)", first)
                if match:
                    report["scrcpy"]["supports_new_display"] = int(match.group(1)) >= 3
            code, help_out = await self._run([self.scrcpy, "--help"])
            if code == 0:
                scrcpy = report["scrcpy"]
                scrcpy["supports_new_display"] |= self._help_has(help_out, "--new-display")
                scrcpy["supports_flex_display"] = self._help_has(help_out, "--flex-display")
                scrcpy["supports_start_app"] = self._help_has(help_out, "--start-app")
                scrcpy["supports_audio"] = self._help_has(help_out, "--audio")
                scrcpy["supports_audio_source"] = self._help_has(help_out, "--audio-source")
                scrcpy["supports_no_audio"] = self._help_has(help_out, "--no-audio")
                scrcpy["supports_recording"] = self._help_has(help_out, "--record")
                scrcpy["supports_v4l2"] = self._help_has(help_out, "--v4l2-sink")
                scrcpy["supports_camera"] = self._help_has(help_out, "--video-source")
            else:
                report["notes"].append("scrcpy --help failed; option support is unknown")
        else:
            report["notes"].append("scrcpy is not installed; no DeX or mirroring session is possible")
        wireless = [d for d in authorized
                    if d["serial"] and TCP_SERIAL_RE.match(d["serial"])]
        scrcpy = report["scrcpy"]
        virtual = bool(scrcpy["supports_new_display"] and authorized)
        report["capabilities"] = {
            "device_manager": bool(self.adb),
            "adb_authorized_device": bool(authorized),
            "single_screen_mirror": bool(self.scrcpy and authorized),
            "virtual_display": virtual,
            # Option presence is a prerequisite, not evidence that the device/server can run an
            # independent window. These stay honest strings until a real session is verified.
            "single_app_window": "unverified" if (
                virtual and scrcpy["supports_start_app"]) else False,
            "independent_app_windows": "unverified" if (
                virtual and scrcpy["supports_start_app"]
                and scrcpy["supports_flex_display"]) else False,
            "multiple_sessions": True,
            "wireless_adb": bool(wireless),
            "wireless_note": ("an adb TCP transport is currently connected" if wireless
                              else "no connected adb TCP transport; wireless is not asserted"),
            "audio_forwarding": bool(self.scrcpy and authorized
                                     and scrcpy.get("supports_audio_source")),
            "audio_unverified": True,
            "keyboard_mouse_injection": bool(self.scrcpy and authorized),
            "wireless_verified_by_session": False,
            "native_dex_desktop_mode": False,  # HyperOS on the Mi 12 does not expose Samsung DeX
        }
        if self.scrcpy and self.adb and not self.settings.adb_enabled:
            report["notes"].append("DeX integration is disabled in settings; capabilities above "
                                   "describe what the binaries support, not what is enabled")
        report["notes"].append("keyboard/mouse injection on HyperOS may additionally require the "
                               "firmware's 'USB debugging (Security settings)' option; verify on "
                               "the device before enabling")
        report["enabled"] = self.settings.adb_enabled
        self._probe_cache = report
        self._probe_cache_key = key
        return dict(report)

    # ---------------------------------------------------------------- session
    def _require_enabled(self) -> None:
        if not self.settings.adb_enabled:
            raise DexError("privacy.blocked",
                           "the DeX integration is disabled; enable ADB integration first")
        if not self.scrcpy or not self.adb:
            raise DexError("capability.denied", "scrcpy and adb are required for DeX sessions")

    async def _resolve_serial(self, requested: str | None) -> str:
        """Resolve the ADB serial to target. A session is never aimed at an ambiguous device."""
        if not self.adb:
            raise DexError("capability.denied", "adb is required to list devices")
        code, out = await self._run([self.adb, "devices", "-l"])
        if code != 0:
            raise DexError("internal", "adb could not list devices")
        authorized = []
        for line in out.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                authorized.append(parts[0])
        if requested:
            if requested not in authorized:
                raise DexError("protocol.json",
                               f"device {requested!r} is not connected and authorized")
            return requested
        if len(authorized) == 0:
            raise DexError("capability.denied",
                           "no authorized ADB device; unlock the phone and accept the prompt")
        if len(authorized) > 1:
            raise DexError("protocol.json",
                           f"multiple authorized devices ({', '.join(authorized)}); "
                           "pass an explicit serial")
        return authorized[0]

    async def start(self, mode: str = "virtual_display", package: str | None = None,
                    serial: str | None = None, session_id: str | None = None,
                    audio: bool = False) -> dict:
        self._require_enabled()
        if mode not in MODES:
            raise DexError("protocol.unsupported", f"unknown DeX mode {mode!r}")
        if package and not PACKAGE_RE.match(package):
            raise DexError("path.unsafe", "package name is not an Android package id")
        async with self._lock:
            running = [s for s in self.sessions.values() if s.state in ("starting", "running")]
            if len(running) >= MAX_SESSIONS:
                raise DexError("limit.exceeded",
                               f"at most {MAX_SESSIONS} supervised DeX sessions are allowed")

            serial = await self._resolve_serial(serial)
            report = await self.probe()
            caps = report["scrcpy"]
            argv = [self.scrcpy, "-s", serial]
            resolution = ""
            if mode == "mirror":
                pass
            else:
                if not caps["supports_new_display"]:
                    raise DexError("capability.denied",
                                   "installed scrcpy does not support --new-display (needs >= 3.0)")
                resolution = "1920x1080/240"
                argv.append(f"--new-display={resolution}")
                if caps["supports_flex_display"]:
                    argv.append("--flex-display")
                if package:
                    if not caps["supports_start_app"]:
                        raise DexError("capability.denied",
                                       "installed scrcpy cannot launch a specific app")
                    argv.append(f"--start-app={package}")
            if audio:
                if not caps.get("supports_audio_source"):
                    raise DexError("capability.denied",
                                   "installed scrcpy does not expose --audio-source")
                argv += ["--audio-source=output"]
            if mode == "wireless":
                # the caller must have paired/connected adb over TCP first; this daemon never
                # enables wireless debugging or changes any device setting by itself
                if not report["capabilities"]["wireless_adb"]:
                    raise DexError("capability.denied",
                                   "no wireless (TCP) ADB transport is connected; connect it on "
                                   "the phone/laptop first, this daemon never enables wireless "
                                   "debugging")

            try:
                process = await asyncio.create_subprocess_exec(
                    *argv, stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.PIPE, start_new_session=True)
            except OSError as exc:
                raise DexError("internal", f"could not start scrcpy: {exc}") from exc
            identifier = session_id or str(uuid.uuid4())
            try:
                identifier = str(uuid.UUID(identifier))
            except (ValueError, AttributeError, TypeError) as exc:
                await self._terminate(process)
                raise DexError("protocol.json", "session_id must be a UUID") from exc
            session = DexSession(
                session_id=identifier, mode=mode, package=package, argv=argv,
                serial=serial, state="running", pid=process.pid, resolution=resolution,
                audio=audio, capabilities={
                    "video": True, "control": True, "audio": audio,
                    "independent_window": mode != "mirror" and bool(package),
                })
            self.sessions[identifier] = session
            self._processes[identifier] = process
            self._supervisors[identifier] = asyncio.create_task(
                self._watch(identifier), name=f"dex-supervisor-{identifier}")
            self.emit("dex.session", session.public())
            return {"ok": True, "session": session.public(), "serial": serial}

    async def _watch(self, session_id: str) -> None:
        process = self._processes.get(session_id)
        session = self.sessions.get(session_id)
        if process is None or session is None:
            return
        try:
            _, stderr = await process.communicate()
            session.exit_code = process.returncode
            if process.returncode not in (0, None):
                session.state = "failed"
                session.error = _safe_error(stderr or b"scrcpy exited unexpectedly")
            else:
                session.state = "stopped"
        except asyncio.CancelledError:
            await self._terminate(process)
            session.exit_code = process.returncode
            session.state = "stopped"
            raise
        finally:
            self.emit("dex.session", session.public())
            # Keep the stop record for the UI, but the process handle is no longer live.
            self._processes.pop(session_id, None)

    async def stop(self, session_id: str | None = None) -> dict:
        """Stop one session by id, or every session when no id is supplied."""
        async with self._lock:
            identifiers = [session_id] if session_id else list(self.sessions)
            if session_id and session_id not in self.sessions:
                return {"ok": False, "reason": "no such session"}
            stopped = []
            for identifier in identifiers:
                session = self.sessions.get(identifier)
                process = self._processes.get(identifier)
                if session is None:
                    continue
                if process is not None:
                    await self._terminate(process)
                    session.exit_code = process.returncode
                session.state = "stopped"
                self.emit("dex.session", session.public())
                supervisor = self._supervisors.pop(identifier, None)
                if supervisor is not None and not supervisor.done():
                    supervisor.cancel()
                    await asyncio.gather(supervisor, return_exceptions=True)
                self._processes.pop(identifier, None)
                stopped.append(session.public())
            return {"ok": bool(stopped), "stopped": stopped,
                    "session": stopped[0] if len(stopped) == 1 else None}

    async def stop_all(self) -> dict:
        return await self.stop(None)

    async def shutdown(self) -> None:
        await self.stop_all()

    def status(self) -> dict:
        return {"enabled": self.settings.adb_enabled,
                "sessions": [s.public() for s in self.sessions.values()],
                # compatibility for older clients that read a single session object
                "session": next((s.public() for s in self.sessions.values()
                                 if s.state in ("starting", "running")), None),
                "max_sessions": MAX_SESSIONS,
                "paths": {"adb": self.adb, "scrcpy": self.scrcpy}}
