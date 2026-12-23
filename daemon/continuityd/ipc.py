"""Local control surfaces.

1. Canonical: a JSON-lines Unix socket at ``$XDG_RUNTIME_DIR/continuity/ipc.sock`` (0600), and the
   peer credentials are checked with ``SO_PEERCRED`` so only the same UID can talk to it.
2. Convenience: a loopback-only HTTP/1.1 bridge guarded by a random bearer token stored 0600 in the
   runtime dir. It exists because a pure-QML application cannot open Unix sockets; every command
   goes through the same ``handle_command`` function, so the two surfaces cannot drift.

No command accepts a shell string. Paths are expanded and must exist; everything else is a
validated JSON field.
"""

from __future__ import annotations

import asyncio
import fcntl
import hmac
import json
import os
import secrets
import socket
import stat
import struct
import sys
from pathlib import Path
from typing import Any

from .config import api_config_path, ipc_socket_path, runtime_dir
from .notes import NotesError
from .protocol import Msg, ProtocolError
from .session import SessionError

MAX_REQUEST = 64 * 1024
HTTP_PORT_FILE = "http.token"


class IPCServer:
    def __init__(self, manager, stop_event: asyncio.Event | None = None):
        self.manager = manager
        #: set by the ``shutdown`` command; the daemon main loop performs the actual teardown so
        #: IPC servers are closed too (a shutdown that stops only the manager would leave the
        #: daemon process waiting on its event forever)
        self.stop_event = stop_event
        self.server: asyncio.Server | None = None
        self.http_server: asyncio.Server | None = None
        self.token = secrets.token_urlsafe(32)
        self.http_port = 0
        self.token_file = api_config_path()
        self._lock_fd: int | None = None

    def acquire_single_instance_lock(self) -> None:
        """Own the IPC runtime namespace until shutdown; a stale lock file is harmless."""
        if self._lock_fd is not None:
            return
        root = runtime_dir()
        if root.is_symlink() or (os.getuid() >= 0 and root.stat().st_uid != os.getuid()):
            raise RuntimeError(f"runtime directory {root} is not owned by this user")
        os.chmod(root, 0o700)
        lock_path = root / "daemon.lock"
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(lock_path, flags, 0o600)
        try:
            details = os.fstat(fd)
            if not stat.S_ISREG(details.st_mode):
                raise RuntimeError(f"daemon lock is not a regular file: {lock_path}")
            if os.getuid() >= 0 and details.st_uid != os.getuid():
                raise RuntimeError(f"daemon lock is not owned by this user: {lock_path}")
            os.fchmod(fd, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("another Continuity daemon is already running") from None
            self._lock_fd = fd
        except BaseException:
            os.close(fd)
            raise

    def _release_single_instance_lock(self) -> None:
        fd, self._lock_fd = self._lock_fd, None
        if fd is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    # ---------------------------------------------------------------- unix socket
    async def start(self) -> dict:
        root = runtime_dir()
        root.mkdir(parents=True, exist_ok=True)
        if self.server is not None or self.http_server is not None:
            raise RuntimeError("IPC server has already been started")
        self.acquire_single_instance_lock()
        try:
            root = runtime_dir()
            if root.is_symlink() or (os.getuid() >= 0 and root.stat().st_uid != os.getuid()):
                raise RuntimeError(f"runtime directory {root} is not owned by this user")
            os.chmod(root, 0o700)
            for candidate in (ipc_socket_path(), self.token_file):
                if candidate.is_symlink():
                    raise RuntimeError(f"refusing to write through a symlink: {candidate}")
            path = ipc_socket_path()
            path.unlink(missing_ok=True)
            self.server = await asyncio.start_unix_server(self._handle_client, path=str(path),
                                                          limit=MAX_REQUEST)
            os.chmod(path, 0o600)
            await self._start_http()
            return {"socket": str(path), "http_port": self.http_port,
                    "token_file": str(self.token_file)}
        except BaseException:
            await self.stop()
            raise

    async def _start_http(self) -> None:
        self.http_server = await asyncio.start_server(self._handle_http, host="127.0.0.1",
                                                      port=0, limit=MAX_REQUEST)
        sockets = self.http_server.sockets or []
        if sockets:
            self.http_port = sockets[0].getsockname()[1]
        # 0600 file readable only by this user; the QML launcher passes it in-memory
        self.token_file.write_text(json.dumps({"port": self.http_port, "token": self.token}))
        os.chmod(self.token_file, 0o600)

    async def stop(self) -> None:
        # A process that failed to acquire the lock must not touch another daemon's endpoints.
        if self._lock_fd is None:
            return
        try:
            for server in (self.server, self.http_server):
                if not server:
                    continue
                server.close()
                try:
                    # Python 3.12 waits for live handlers; a daemon must not hang on shutdown.
                    await asyncio.wait_for(server.wait_closed(), 2.0)
                except (asyncio.TimeoutError, TimeoutError):
                    pass
            ipc_socket_path().unlink(missing_ok=True)
            self.token_file.unlink(missing_ok=True)
        finally:
            self._release_single_instance_lock()

    async def _handle_client(self, reader: asyncio.StreamReader,
                             writer: asyncio.StreamWriter) -> None:
        if not _same_uid(writer):
            writer.close()
            return
        stream_task = None
        try:
            await self._write(writer, {"event": "hello", "data": self.manager.snapshot()})
            while True:
                line = await reader.readline()
                if not line:
                    break
                if len(line) > MAX_REQUEST:
                    await self._write(writer, {"error": "limit.exceeded"})
                    break
                try:
                    command = json.loads(line)
                except json.JSONDecodeError:
                    await self._write(writer, {"error": "protocol.json"})
                    continue
                if not isinstance(command, dict):
                    await self._write(writer, {"error": "protocol.json"})
                    continue
                if command.get("cmd") == "events":
                    queue = self.manager.bus.subscribe()
                    await self._write(writer, {"event": "subscribed", "data": {}})
                    try:
                        while True:
                            event = await queue.get()
                            await self._write(writer, event)
                    except (ConnectionError, asyncio.CancelledError):
                        pass
                    finally:
                        self.manager.bus.unsubscribe(queue)
                    break
                reply = await self.handle_command(command)
                await self._write(writer, {"event": "result", "command": command.get("cmd"),
                                           "data": reply})
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            if stream_task:
                stream_task.cancel()
            writer.close()

    @staticmethod
    async def _write(writer: asyncio.StreamWriter, payload: dict) -> None:
        writer.write((json.dumps(payload, separators=(",", ":")) + "\n").encode())
        await writer.drain()

    # ---------------------------------------------------------------- http bridge
    async def _handle_http(self, reader: asyncio.StreamReader,
                           writer: asyncio.StreamWriter) -> None:
        try:
            request_line = await asyncio.wait_for(reader.readline(), 5)
            if not request_line:
                return
            method, target, _ = request_line.decode("latin-1").strip().split(" ", 2)
            headers: dict[str, str] = {}
            for _ in range(50):
                line = await asyncio.wait_for(reader.readline(), 5)
                if line in (b"\r\n", b"\n", b""):
                    break
                key, _, value = line.decode("latin-1").partition(":")
                headers[key.strip().lower()] = value.strip()
            expected = f"Bearer {self.token}".encode()
            provided = headers.get("authorization", "").encode()
            if not hmac.compare_digest(expected, provided):
                await _http_reply(writer, 401, {"error": "auth.required"})
                return
            if method == "GET" and target.startswith("/api/status"):
                await _http_reply(writer, 200, self.manager.snapshot())
                return
            if method == "GET" and target.startswith("/api/qr"):
                await _http_reply(writer, 200, self.manager.pairing_payload())
                return
            if method == "POST" and target.startswith("/api/command"):
                length = int(headers.get("content-length", "0") or 0)
                if length <= 0 or length > MAX_REQUEST:
                    await _http_reply(writer, 400, {"error": "protocol.json"})
                    return
                body = await reader.readexactly(length)
                try:
                    command = json.loads(body)
                except json.JSONDecodeError:
                    await _http_reply(writer, 400, {"error": "protocol.json"})
                    return
                reply = await self.handle_command(command)
                await _http_reply(writer, 200, reply)
                return
            await _http_reply(writer, 404, {"error": "protocol.unsupported"})
        except (asyncio.TimeoutError, TimeoutError, ValueError, ConnectionError):
            pass
        finally:
            writer.close()

    # ---------------------------------------------------------------- commands
    async def handle_command(self, command: dict[str, Any]) -> dict:
        """Allowlisted command surface shared by the socket, HTTP bridge and CLI."""
        try:
            name = command.get("cmd")
            if not isinstance(name, str):
                raise ProtocolError("protocol.json", "cmd must be a string")
            handler = getattr(self, f"_cmd_{name.replace('.', '_')}", None)
            if handler is None:
                raise ProtocolError("protocol.unsupported", f"unknown command {name!r}")
            return {"ok": True, "result": await handler(command)}
        except (ProtocolError, SessionError) as exc:
            return {"ok": False, "code": exc.code, "message": exc.message}
        except FileNotFoundError as exc:
            return {"ok": False, "code": "protocol.json", "message": str(exc)}
        except Exception as exc:  # noqa: BLE001 - one bad command must not kill the daemon
            return {"ok": False, "code": "internal",
                    "message": f"{exc.__class__.__name__}: {exc}"}

    async def _cmd_status(self, command: dict) -> dict:
        return self.manager.snapshot()

    async def _cmd_devices(self, command: dict) -> list[dict]:
        return self.manager.snapshot()["devices"]

    async def _cmd_pair_begin(self, command: dict) -> dict:
        return self.manager.pairing_payload()

    async def _cmd_pair_connect(self, command: dict) -> dict:
        host = str(command.get("host", ""))
        port = int(command.get("port", 0))
        if not host or not 1 <= port <= 65535:
            raise ProtocolError("protocol.json", "host and port are required")
        return await self.manager.connect(host, port, command.get("fingerprint"))

    async def _cmd_pair_approve(self, command: dict) -> dict:
        fingerprint = str(command.get("fingerprint", ""))
        if not self.manager.resolve_pairing(fingerprint, bool(command.get("accept", False))):
            raise ProtocolError("protocol.unsupported", "no pending pairing for that device")
        return {"resolved": True}

    async def _cmd_pair_discover(self, command: dict) -> dict:
        peers = await self.manager.discovery.browse(float(command.get("timeout", 3)))
        return {"peers": peers}

    async def _cmd_trust_list(self, command: dict) -> list[dict]:
        return [p.__dict__ for p in self.manager.trust.peers]

    async def _cmd_trust_revoke(self, command: dict) -> dict:
        fingerprint = str(command.get("fingerprint", ""))
        return self.manager.revoke(fingerprint)

    async def _cmd_clipboard_push(self, command: dict) -> dict:
        return await self.manager.push_clipboard(str(command.get("fingerprint", "")))

    async def _cmd_clipboard_pull(self, command: dict) -> dict:
        text = self.manager.clipboard.read_local()
        return {"text_length": len(text)}

    async def _cmd_clipboard_push_image(self, command: dict) -> dict:
        return await self.manager.push_clipboard_image(
            str(command.get("fingerprint", "")))

    async def _cmd_file_send(self, command: dict) -> dict:
        path = Path(str(command.get("path", ""))).expanduser()
        if not path.is_file():
            raise ProtocolError("protocol.json", "path is not a readable file")
        return await self.manager.send_file(str(command.get("fingerprint", "")), str(path))

    async def _cmd_file_accept(self, command: dict) -> dict:
        resolved = self.manager.resolve_transfer(str(command.get("transfer_id", "")),
                                                 bool(command.get("accept", False)))
        if not resolved:
            raise ProtocolError("protocol.unsupported", "no pending transfer offer")
        return {"resolved": True}

    async def _cmd_camera_request(self, command: dict) -> dict:
        return await self.manager.request_camera(
            str(command.get("fingerprint", "")), str(command.get("mode", "photo")))

    async def _cmd_handoff_send(self, command: dict) -> dict:
        return await self.manager.send_handoff(str(command.get("fingerprint", "")),
                                               str(command.get("url", "")))

    async def _cmd_find_ring(self, command: dict) -> dict:
        return await self.manager.ring(str(command.get("fingerprint", "")),
                                       int(command.get("duration_s", 10)))

    async def _cmd_find_ping(self, command: dict) -> dict:
        return await self.manager.ping_device(str(command.get("fingerprint", "")))

    async def _cmd_comms_dial(self, command: dict) -> dict:
        return await self.manager.dial_phone(str(command.get("fingerprint", "")),
                                             command.get("number"))

    async def _cmd_comms_sms(self, command: dict) -> dict:
        return await self.manager.compose_sms(str(command.get("fingerprint", "")),
                                              command.get("number"), command.get("text"))

    async def _cmd_comms_contacts(self, command: dict) -> dict:
        return await self.manager.lookup_contacts(str(command.get("fingerprint", "")),
                                                  command.get("query", ""))

    async def _cmd_media_command(self, command: dict) -> dict:
        return await self.manager.media_command(str(command.get("fingerprint", "")),
                                                command.get("command"))

    async def _cmd_history_list(self, command: dict) -> list[dict]:
        return self.manager.activity.snapshot()

    async def _cmd_history_clear(self, command: dict) -> dict:
        return {"cleared": self.manager.activity.clear()}

    async def _cmd_privacy_set(self, command: dict) -> dict:
        return self.manager.update_privacy(
            privacy_mode=command.get("privacy_mode"),
            clipboard_direction=command.get("clipboard_direction"),
            paused_features=command.get("paused_features"),
        )

    async def _cmd_settings_get(self, command: dict) -> dict:
        return self.manager.settings.public()

    async def _cmd_settings_set(self, command: dict) -> dict:
        allowed = {"clipboard_allow_sensitive", "clipboard_images", "clipboard_auto_clear_s",
                   "notifications_enabled", "notifications_include_sensitive",
                   "notifications_retention_days", "verification_code_handoff",
                   "files_auto_accept", "media_enabled",
                   "history_enabled", "history_retention_days", "adb_enabled",
                   "input_enabled", "notes_enabled", "sync_enabled",
                   "discovery_enabled", "log_level"}
        settings = command.get("settings")
        if not isinstance(settings, dict):
            raise ProtocolError("protocol.json", "settings must be an object")
        for key, value in settings.items():
            if key not in allowed:
                raise ProtocolError("protocol.unsupported", f"setting {key!r} is not settable")
            setattr(self.manager.settings, key, _validated_setting(self.manager.settings, key, value))
        self.manager.settings.save()
        if "sync_enabled" in settings:
            self.manager.refresh_capabilities()
        self.manager.bus.emit("settings.changed", self.manager.settings.public())
        return self.manager.settings.public()

    async def _cmd_dnd_status(self, command: dict) -> dict:
        return await self.manager.local_dnd.refresh()

    async def _cmd_dnd_local(self, command: dict) -> dict:
        enabled = command.get("enabled")
        if not isinstance(enabled, bool):
            raise ProtocolError("protocol.json", "enabled must be a boolean")
        return await self.manager.local_dnd.set_local(enabled)

    async def _cmd_dnd_phone(self, command: dict) -> dict:
        return await self.manager.set_phone_dnd(
            str(command.get("fingerprint", "")),
            command.get("enabled"), command.get("duration_s", 0))

    async def _cmd_audio_status(self, command: dict) -> dict:
        return await self.manager.audio.refresh()

    async def _cmd_audio_route(self, command: dict) -> dict:
        return await self.manager.audio.set_default_sink(str(command.get("sink", "")))

    async def _cmd_network_status(self, command: dict) -> dict:
        return await self.manager.network.refresh()

    async def _cmd_network_activate(self, command: dict) -> dict:
        return await self.manager.network.activate(str(command.get("uuid", "")))

    async def _cmd_network_ui(self, command: dict) -> dict:
        return self.manager.network.open_ui_hint()

    async def _cmd_notes_list(self, command: dict) -> list[dict]:
        return self.manager.notes.list(include_deleted=bool(command.get("include_deleted")))

    async def _cmd_notes_create(self, command: dict) -> dict:
        try:
            return self.manager.notes.create(command.get("title", ""), command.get("body", ""),
                                              command.get("due_at"))
        except NotesError as exc:
            raise ProtocolError(exc.code, exc.message) from exc

    async def _cmd_notes_update(self, command: dict) -> dict:
        try:
            options = {"title": command.get("title"), "body": command.get("body"),
                       "done": command.get("done")}
            if "due_at" in command:
                options["due_at"] = command.get("due_at")
            return self.manager.notes.update(command.get("id"), **options)
        except NotesError as exc:
            raise ProtocolError(exc.code, exc.message) from exc

    async def _cmd_notes_delete(self, command: dict) -> dict:
        try:
            return self.manager.notes.delete(command.get("id"))
        except NotesError as exc:
            raise ProtocolError(exc.code, exc.message) from exc

    async def _cmd_notes_clear(self, command: dict) -> dict:
        return {"cleared": self.manager.notes.clear()}

    async def _cmd_notes_sync(self, command: dict) -> dict:
        fingerprint = str(command.get("fingerprint", ""))
        session = self.manager.session_for(fingerprint)
        reply = await session.request(Msg.NOTES_SYNC, self.manager.notes.sync_payload(),
                                      timeout=20)
        try:
            merged = self.manager.notes.merge(reply.get("body") or {})
        except NotesError as exc:
            raise ProtocolError(exc.code, exc.message) from exc
        self.manager.emit("notes.synced", merged)
        return merged

    async def _cmd_photos_list(self, command: dict) -> list[dict]:
        return await self.manager.list_photos(str(command.get("fingerprint", "")),
                                               command.get("limit", 40))

    async def _cmd_webcam_status(self, command: dict) -> dict:
        return await self.manager.webcam_status()

    async def _cmd_webcam_start(self, command: dict) -> dict:
        return await self.manager.webcam_start(command.get("device"))

    async def _cmd_webcam_stop(self, command: dict) -> dict:
        return await self.manager.webcam_stop()

    async def _cmd_peripherals_probe(self, command: dict) -> dict:
        return await self.manager.probe_peripheral(command.get("kind"))

    async def _cmd_sync_status(self, command: dict) -> dict:
        return self.manager.sync.status()

    async def _cmd_sync_set_root(self, command: dict) -> dict:
        path = Path(str(command.get("path", ""))).expanduser()
        if not path.is_dir():
            raise ProtocolError("protocol.json", "sync root must be an existing directory")
        status = self.manager.sync.configure(path)
        self.manager.refresh_capabilities()
        return status

    async def _cmd_sync_clear_root(self, command: dict) -> dict:
        status = self.manager.sync.clear()
        self.manager.refresh_capabilities()
        return status

    async def _cmd_sync_forget_peer(self, command: dict) -> dict:
        return self.manager.sync.forget_peer(str(command.get("fingerprint", "")))

    async def _cmd_sync_approve(self, command: dict) -> dict:
        approved = command.get("approved")
        if not isinstance(approved, bool):
            raise ProtocolError("protocol.json", "approved must be a boolean")
        resolved = self.manager.resolve_sync(
            str(command.get("run_id", "")), approved,
            bool(command.get("allow_deletions", False)))
        if not resolved:
            raise ProtocolError("protocol.unsupported", "no pending sync plan")
        return {"resolved": True}

    async def _cmd_diagnostics_run(self, command: dict) -> dict:
        return self.manager.run_diagnostics()

    async def _cmd_dex_probe(self, command: dict) -> dict:
        return await self.manager.dex.probe()

    async def _cmd_dex_start(self, command: dict) -> dict:
        serial = command.get("serial")
        return await self.manager.dex.start(
            mode=str(command.get("mode", "virtual_display")),
            package=command.get("package"),
            serial=str(serial) if serial else None,
            session_id=(str(command["session_id"]) if command.get("session_id") else None),
            audio=bool(command.get("audio", False)),
        )

    async def _cmd_dex_stop(self, command: dict) -> dict:
        session_id = command.get("session_id")
        return await self.manager.dex.stop(str(session_id) if session_id else None)

    async def _cmd_dex_stop_all(self, command: dict) -> dict:
        return await self.manager.dex.stop()

    async def _cmd_dex_status(self, command: dict) -> dict:
        return self.manager.dex.status()

    async def _cmd_notifications_list(self, command: dict) -> list[dict]:
        return self.manager.notifications.snapshot()

    async def _cmd_notifications_reply(self, command: dict) -> dict:
        session = self.manager.session_for(str(command.get("fingerprint", "")))
        return await self.manager.notifications.reply(session, str(command.get("key", "")),
                                                      str(command.get("text", "")))

    async def _cmd_shutdown(self, command: dict) -> dict:
        if self.stop_event is not None:
            # The daemon main loop owns the full teardown (manager + IPC servers). Triggering only
            # manager.stop() from here would leave the process waiting on its stop event forever.
            self.stop_event.set()
            return {"stopping": True}
        asyncio.create_task(self._shutdown())
        return {"stopping": True}

    async def _shutdown(self) -> None:
        await asyncio.sleep(0.1)
        await self.manager.stop()


async def _http_reply(writer: asyncio.StreamWriter, status: int, payload: dict) -> None:
    body = json.dumps(payload).encode()
    reason = {200: "OK", 400: "Bad Request", 401: "Unauthorized", 404: "Not Found"}.get(
        status, "OK")
    head = (f"HTTP/1.1 {status} {reason}\r\n"
            "Content-Type: application/json\r\n"
            "Cache-Control: no-store\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n")
    writer.write(head.encode() + body)
    await writer.drain()



SETTING_BOUNDS = {
    "clipboard_auto_clear_s": (0, 86400),
    "notifications_retention_days": (1, 365),
    "history_retention_days": (1, 365),
}


def _validated_setting(settings, key: str, value):
    """Type-check a setting against its current field instead of trusting JSON.

    ``setattr`` used to accept anything: ``notifications_enabled: "false"`` is a truthy string and
    silently *enabled* mirroring, and an object in a list field could reach code that indexes it.
    """
    current = getattr(settings, key)
    if isinstance(current, bool):
        if not isinstance(value, bool):
            raise ProtocolError("protocol.json", f"setting {key!r} must be a boolean")
        return value
    if isinstance(current, int):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ProtocolError("protocol.json", f"setting {key!r} must be an integer")
        low, high = SETTING_BOUNDS.get(key, (0, 2**31 - 1))
        if not low <= value <= high:
            raise ProtocolError("protocol.json",
                                f"setting {key!r} must be between {low} and {high}")
        return value
    if isinstance(current, str):
        if not isinstance(value, str) or len(value) > 64:
            raise ProtocolError("protocol.json", f"setting {key!r} must be a short string")
        return value
    if isinstance(current, list):
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise ProtocolError("protocol.json", f"setting {key!r} must be a list of strings")
        return [item[:256] for item in value][:32]
    raise ProtocolError("protocol.unsupported", f"setting {key!r} cannot be set")


def _same_uid(writer: asyncio.StreamWriter) -> bool:
    """SO_PEERCRED check: the socket is 0600, but verify anyway. Linux fails CLOSED."""
    sock = writer.get_extra_info("socket")
    if sock is None:
        return False
    if not hasattr(socket, "SO_PEERCRED"):
        # Non-Linux fallback (explicit and documented): there is no peer-credential API, so we
        # rely on the 0600 socket inside a 0700 runtime directory owned by this user. Any new
        # port must re-verify this platform pass with its own platform API.
        return sys.platform != "linux"
    try:
        raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        if len(raw) != struct.calcsize("3i"):
            return False
        _pid, uid, _gid = struct.unpack("3i", raw)
        return uid == os.getuid()
    except (AttributeError, OSError):
        return False  # on Linux, failure to verify credentials must fail closed
