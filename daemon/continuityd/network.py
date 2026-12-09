"""NetworkManager-assisted transport checks for the hotspot/USB-tether assistant.

Scope and hard limits:

* Only saved profile names, UUIDs, types and active state are read. ``nmcli`` is never asked for
  secrets (no ``--show-secrets``), and no key, PSK or password can enter a snapshot or a log.
* Activation happens only for a UUID that is in the freshly listed saved Wi-Fi profiles, and only
  through an argument-array ``nmcli connection up uuid <uuid>`` call. There is no shell string and
  no hidden or privileged API.
* USB tether detection reads read-only sysfs/udev metadata. The interface name is never guessed.
* Nothing here enables tethering on the phone, changes a firewall, or claims a local-only hotspot
  is an internet connection. The Android side opens the OEM settings screen for the user.
"""

from __future__ import annotations

import asyncio
import re
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Sequence

UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
#: drivers used by Android USB tethering (RNDIS/CDC ECM/NCM); matched, never assumed
USB_DRIVER_MARKERS = ("rndis", "cdc_ether", "cdc_ncm", "cdc_eem", "usbnet")
WIFI_TYPE = "802-11-wireless"
NM_TIMEOUT = 20.0


class NetworkError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Profile:
    name: str
    uuid: str
    type: str
    active: bool

    def public(self) -> dict:
        return asdict(self)


@dataclass
class TetherInterface:
    interface: str
    driver: str
    state: str
    connection: str
    detail: str

    def public(self) -> dict:
        return asdict(self)


def split_nmcli_line(line: str) -> list[str]:
    """Split one ``nmcli -t`` line on unescaped colons; ``\\:`` and ``\\\\`` are literal."""
    fields: list[str] = []
    current: list[str] = []
    escaped = False
    for char in line:
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append("".join(current))
            current = []
        else:
            current.append(char)
    if escaped:
        current.append("\\")
    fields.append("".join(current))
    return fields


def _bounded(text: str, limit: int = 512) -> str:
    return text.strip().replace("\x00", "")[:limit]


class NetworkAssistant:
    def __init__(self, *, which: Callable[[str], str | None] = shutil.which,
                 sysfs_root: Path = Path("/sys"), runner=None):
        self.which = which
        self.sysfs_root = Path(sysfs_root)
        self._runner = runner
        self._last: dict | None = None

    # ---------------------------------------------------------------- helpers
    async def _run(self, argv: Sequence[str], timeout: float = NM_TIMEOUT) -> tuple[int, str]:
        if self._runner is not None:
            return await self._runner(list(argv))
        try:
            process = await asyncio.create_subprocess_exec(
                *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        except (FileNotFoundError, PermissionError) as exc:
            raise NetworkError("protocol.unsupported", f"cannot start {argv[0]}: {exc}") from exc
        try:
            output, _ = await asyncio.wait_for(process.communicate(), timeout)
        except (asyncio.TimeoutError, TimeoutError) as exc:
            process.kill()
            await process.wait()
            raise NetworkError("timeout", f"{argv[0]} timed out") from exc
        return process.returncode, output.decode("utf-8", "replace")[-8192:]

    def _nmcli(self) -> str | None:
        return self.which("nmcli")

    # ---------------------------------------------------------------- status
    def cached(self) -> dict:
        """Last refreshed status for the synchronous snapshot; never runs a command."""
        if self._last is None:
            return {"manager": {"available": False, "tool": "nmcli", "path": "",
                                "reason": "status not refreshed yet"},
                    "profiles": [], "usb_tether": [], "default_route": False,
                    "stale": True, "hint": "Run network.status to refresh."}
        return dict(self._last)

    async def refresh(self) -> dict:
        self._last = await self.status()
        self._last["stale"] = False
        return self._last

    async def status(self) -> dict:
        nmcli = self._nmcli()
        result = {
            "manager": {"available": False, "tool": "nmcli", "path": "", "reason": ""},
            "profiles": [],
            "usb_tether": [t.public() for t in self._tether_interfaces()],
            "default_route": _has_default_route(Path("/proc/net/route"),
                                                Path("/proc/net/ipv6_route")),
            "hint": ("Saved profiles are names/UUIDs only. This adapter never reads or logs "
                     "stored Wi-Fi secrets."),
            "phone_guidance": ("On the phone, open Continuity > Network and tap the hotspot "
                               "button. Continuity never enables tethering itself."),
        }
        if not nmcli:
            result["manager"]["reason"] = "nmcli is not installed; use the desktop network UI"
            return result
        result["manager"]["path"] = nmcli
        active: dict[str, str] = {}
        devices = await self._run([nmcli, "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION",
                                   "device", "status"])
        if devices[0] == 0:
            for line in devices[1].splitlines():
                fields = split_nmcli_line(line)
                if len(fields) >= 4 and fields[3] and fields[3] != "--":
                    active[fields[3]] = fields[2]
        code, output = await self._run([nmcli, "-t", "-f", "NAME,UUID,TYPE",
                                        "connection", "show"])
        if code != 0:
            result["manager"]["reason"] = _bounded(output) or "nmcli connection show failed"
            return result
        profiles: list[Profile] = []
        seen: set[str] = set()
        for line in output.splitlines():
            fields = split_nmcli_line(line)
            if len(fields) < 3:
                continue
            name, uuid, kind = fields[0][:128], fields[1], fields[2]
            if not UUID_RE.match(uuid) or uuid.lower() in seen:
                continue
            # Only profile metadata for Wi-Fi and wired links is useful to this assistant. Other
            # connection types stay out of the UI instead of presenting an unusable selection.
            if kind not in (WIFI_TYPE, "802-3-ethernet", "vpn"):
                continue
            seen.add(uuid.lower())
            profiles.append(Profile(name=name, uuid=uuid, type=kind,
                                    active=name in active or uuid in active))
        result["profiles"] = [p.public() for p in profiles]
        result["manager"]["available"] = True
        return result

    def _tether_interfaces(self) -> list[TetherInterface]:
        """Read read-only sysfs metadata for USB network functions. No interface is assumed."""
        found: list[TetherInterface] = []
        net = self.sysfs_root / "class" / "net"
        if not net.is_dir():
            return found
        for entry in sorted(net.iterdir()):
            try:
                uevent_path = entry / "device" / "uevent"
                if not uevent_path.is_file():
                    continue
                uevent = uevent_path.read_text(errors="replace")[:4096]
            except OSError:
                continue
            driver = ""
            for line in uevent.splitlines():
                if line.startswith("DRIVER="):
                    driver = line.split("=", 1)[1].strip()[:64]
                    break
            if not any(marker in driver.lower() for marker in USB_DRIVER_MARKERS):
                continue
            try:
                state = (entry / "operstate").read_text(errors="replace").strip()[:32]
            except OSError:
                state = "unknown"
            found.append(TetherInterface(
                interface=entry.name[:32], driver=driver, state=state, connection="",
                detail="USB network function detected in sysfs; not proof of an internet route",
            ))
        return found

    # ---------------------------------------------------------------- activation
    async def activate(self, uuid: str) -> dict:
        """Explicitly activate one saved profile after re-validating its UUID and type."""
        if not isinstance(uuid, str) or not UUID_RE.match(uuid):
            raise NetworkError("protocol.json", "profile UUID is not valid")
        nmcli = self._nmcli()
        if not nmcli:
            raise NetworkError("protocol.unsupported", "nmcli is not installed")
        profiles = (await self.status())["profiles"]
        match = next((p for p in profiles if p["uuid"].lower() == uuid.lower()), None)
        if match is None:
            raise NetworkError("protocol.unsupported", "unknown saved network profile")
        if match["type"] != WIFI_TYPE:
            raise NetworkError("protocol.unsupported", "only saved Wi-Fi profiles can be activated")
        code, output = await self._run([nmcli, "--wait", "30", "connection", "up", "uuid",
                                        match["uuid"]], timeout=45.0)
        if code != 0:
            raise NetworkError("protocol.unsupported",
                               _bounded(output) or "NetworkManager refused the profile")
        return {"ok": True, "uuid": match["uuid"], "name": match["name"],
                "message": "NetworkManager activated the selected saved profile."}

    def open_ui_hint(self) -> dict:
        editor = self.which("nm-connection-editor")
        return {"command": "nm-connection-editor" if editor else "",
                "available": bool(editor),
                "message": ("Open the native NetworkManager editor to change or review a "
                            "profile; Continuity never reads its secrets.")}


def _has_default_route(v4: Path, v6: Path) -> bool:
    try:
        for line in v4.read_text(errors="replace").splitlines()[1:]:
            fields = line.split()
            if len(fields) > 1 and fields[1] == "00000000":
                return True
    except OSError:
        pass
    try:
        for line in v6.read_text(errors="replace").splitlines():
            fields = line.split()
            if len(fields) > 1 and fields[1] == "00" * 16:
                return True
    except OSError:
        pass
    return False
