"""Settings + XDG paths. Every private directory is created 0700."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

APP = "continuity"
DEFAULT_PORT = 47820
SERVICE_TYPE = "_continuity._tcp.local."

#: bytes per ``file.chunk`` binary frame payload
CHUNK_SIZE = 256 * 1024

#: Feature keys a user may pause from the privacy surface. These are local policy keys, not
#: capabilities: pausing one never changes what is advertised, it only stops the local side from
#: acting on that kind of traffic.
PAUSABLE_FEATURES = ("clipboard", "notifications", "files", "media", "comms", "input",
                     "notes", "sync")


def _xdg(env: str, fallback: str) -> Path:
    value = os.environ.get(env)
    base = Path(value) if value else Path.home() / fallback
    base.mkdir(parents=True, exist_ok=True)
    return base


def config_dir() -> Path:
    path = _xdg("XDG_CONFIG_HOME", ".config") / APP
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def data_dir() -> Path:
    path = _xdg("XDG_DATA_HOME", ".local/share") / APP
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def state_dir() -> Path:
    path = _xdg("XDG_STATE_HOME", ".local/state") / APP
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def runtime_dir() -> Path:
    """Directory for the IPC socket. 0700 so only this user can connect."""
    base = os.environ.get("XDG_RUNTIME_DIR")
    # Never fall back to a world-writable /tmp: another local user could pre-create the directory
    # and read the HTTP bearer token. Use a 0700 directory under the user's own state dir instead.
    path = (Path(base) / APP) if base else (state_dir() / "run")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def ipc_socket_path() -> Path:
    return runtime_dir() / "ipc.sock"


def api_config_path() -> Path:
    """The one authoritative location of the HTTP bearer token/config file.

    Shell launchers must ask for this path (``continuityd paths``) instead of rebuilding it from
    ``XDG_RUNTIME_DIR`` themselves: a shell fallback to ``/tmp`` would point QML at a different,
    world-writable directory than the daemon writes to.
    """
    return runtime_dir() / "http.token"


@dataclass
class Settings:
    device_name: str = ""
    port: int = DEFAULT_PORT
    clipboard_enabled: bool = True
    clipboard_direction: str = "both"          # off | to_phone | to_desktop | both
    clipboard_allow_sensitive: bool = False
    clipboard_images: bool = False
    clipboard_auto_clear_s: int = 45
    notifications_enabled: bool = True
    notifications_include_sensitive: bool = False
    notifications_retention_days: int = 7
    verification_code_handoff: bool = False
    files_enabled: bool = True
    files_auto_accept: bool = False
    media_enabled: bool = True
    receive_dir: str = ""
    #: local-only activity shelf (§5.O): metadata only, never clipboard text or notification bodies
    history_retention_days: int = 7
    history_enabled: bool = True
    privacy_mode: bool = False
    paused_features: list[str] = field(default_factory=list)
    discovery_enabled: bool = True
    # Explicit default: OFF. The TXT record still names the device and its platform, but the full
    # certificate fingerprint is only advertised when the user opts in. mDNS is unauthenticated
    # link-local broadcast, so a stable fingerprint in it is a trackable identifier: every listener
    # on every joined network can tell that the same device is present, and can log when it moves
    # between addresses. Trusted endpoint refresh (a paired peer that changes IP) needs this flag;
    # without it, reconnect keeps using the last authenticated endpoint and never treats an mDNS
    # address as a target. Pairing never trusts mDNS in either case.
    discovery_broadcast_fingerprint: bool = False
    # privileged integrations stay off until the user explicitly enables them
    adb_enabled: bool = False
    shizuku_enabled: bool = False
    # Remote pointer/keyboard is opt-in and needs a local ydotool/wtype or a permissioned
    # /dev/uinput device. Notes are local-only and enabled by default.
    input_enabled: bool = False
    notes_enabled: bool = True
    sync_enabled: bool = False
    #: one explicitly selected desktop folder; empty means folder sync is not configured
    sync_root: str = ""
    #: stable logical id for that folder, so a phone binding cannot silently move to another tree
    sync_root_id: str = ""
    log_level: str = "info"

    def __post_init__(self) -> None:
        if not self.receive_dir:
            self.receive_dir = str(data_dir() / "received")
        Path(self.receive_dir).expanduser().mkdir(parents=True, exist_ok=True)
        if self.clipboard_direction not in ("off", "to_phone", "to_desktop", "both"):
            self.clipboard_direction = "both"
        if not 1024 <= self.port <= 65535:
            self.port = DEFAULT_PORT

    @property
    def path(self) -> Path:
        return Path(getattr(self, "_explicit_path", config_dir() / "settings.json"))

    @classmethod
    def load(cls, path: Path | None = None, device_name: str = "") -> "Settings":
        target = path or (config_dir() / "settings.json")
        data: dict = {}
        if target.exists():
            try:
                data = json.loads(target.read_text())
            except (OSError, json.JSONDecodeError):
                data = {}
        known = {f.name for f in fields(cls)}
        settings = cls(**{k: v for k, v in data.items() if k in known})
        if not settings.device_name:
            settings.device_name = device_name or os.environ.get("HOSTNAME") or "Continuity desktop"
        object.__setattr__(settings, "_explicit_path", target)
        return settings

    def save(self) -> None:
        target = self.path
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=".settings-")
        try:
            with os.fdopen(fd, "w") as fh:
                json.dump(asdict(self), fh, indent=2)
            os.chmod(tmp, 0o600)
            os.replace(tmp, target)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def feature_allowed(self, feature: str) -> bool:
        if self.privacy_mode:
            return False
        return feature not in self.paused_features

    def public(self) -> dict:
        return asdict(self)
