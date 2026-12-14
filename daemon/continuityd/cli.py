"""Command line: ``continuityd run`` starts the daemon, ``continuityctl`` talks to it.

Everything the CLI does goes through the same allowlisted IPC command surface as the Qt UI and the
Quickshell module, so there is exactly one implementation of each action.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import signal
import sys
from pathlib import Path

from . import __version__
from .config import (Settings, api_config_path, config_dir, data_dir, ipc_socket_path,
                     runtime_dir)
from .core import DeviceManager
from .identity import Identity
from .ipc import IPCServer
from .trust import TrustStore

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


class TransportError(Exception):
    """No daemon / socket transport failure. Maps to documented exit code 2."""


def _setup_logging(level: str) -> None:
    logging.basicConfig(level=getattr(logging, level.upper(), logging.INFO), format=LOG_FORMAT)


async def _ipc_request(command: dict, timeout: float = 60.0) -> dict:
    path = ipc_socket_path()
    if not path.exists():
        raise TransportError(f"daemon is not running (no socket at {path}); start it with "
                             f"'continuityd run'")
    try:
        reader, writer = await asyncio.open_unix_connection(str(path))
    except OSError as exc:
        raise TransportError(f"cannot connect to the daemon socket: {exc}") from exc
    try:
        hello = await reader.readline()
        if not hello:
            raise TransportError("daemon closed the connection")
        writer.write((json.dumps(command) + "\n").encode())
        await writer.drain()
        while True:
            line = await asyncio.wait_for(reader.readline(), timeout)
            if not line:
                raise TransportError("daemon closed the connection")
            payload = json.loads(line)
            if payload.get("event") == "result":
                return payload.get("data", {})
    finally:
        writer.close()


async def _daemon_main(settings: Settings, identity: Identity, trust: TrustStore,
                       ipc: IPCServer, manager: DeviceManager) -> None:
    # Acquire before opening TCP so an AppImage can reuse the existing daemon's IPC endpoints.
    ipc.acquire_single_instance_lock()
    try:
        await manager.start()
        info = await ipc.start()
    except BaseException:
        await ipc.stop()
        await manager.stop()
        raise
    logging.getLogger("continuityd").info(
        "listening on 0.0.0.0:%s · fingerprint %s · ipc %s · http 127.0.0.1:%s",
        manager.port, identity.fingerprint, info["socket"], ipc.http_port)
    stop = asyncio.Event()
    ipc.stop_event = stop

    def _request_stop() -> None:
        stop.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _request_stop)
        except NotImplementedError:
            pass
    try:
        await stop.wait()
    finally:
        await ipc.stop()
        await manager.stop()


def cmd_run(args: argparse.Namespace) -> int:
    settings = Settings.load()
    _setup_logging(settings.log_level)
    identity_dir = config_dir() / "identity"
    identity = Identity.load_or_create(identity_dir, settings.device_name)
    if not settings.device_name:
        settings.device_name = identity.name
    trust = TrustStore.load(config_dir() / "trusted-peers.json")
    manager = DeviceManager(settings, identity, trust)
    ipc = IPCServer(manager)
    try:
        asyncio.run(_daemon_main(settings, identity, trust, ipc, manager))
    except KeyboardInterrupt:
        pass
    except RuntimeError as exc:
        if "another Continuity daemon is already running" not in str(exc):
            raise
        logging.getLogger("continuityd").info(
            "Continuity is already running; using the existing daemon."
        )
    return 0


# ---------------------------------------------------------------------- client commands
def _print(payload, as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, default=str))
        return
    result = payload.get("result") if isinstance(payload, dict) else payload
    if isinstance(payload, dict) and payload.get("ok") is False:
        print(f"error: {payload.get('code')}: {payload.get('message')}", file=sys.stderr)
        return
    print(json.dumps(result, indent=2, default=str))


def _dispatch(command: dict, as_json: bool, timeout: float = 60.0) -> int:
    """Run one IPC command and reflect its result in the process exit code.

    Exit codes (documented in docs/cli-schema.md):
      0 — the command succeeded (``ok: true``; ``--json`` prints the unwrapped result);
      1 — the daemon answered a structured ``{ok: false}`` error (also for ``--json``, which then
          prints the error envelope so scripts can read ``code``/``message``);
      2 — no daemon / transport problem or a usage error (argparse-style) so shell pipelines and
          the Dolphin/browser integrations never mistake a failed send for success.
    """
    try:
        payload = asyncio.run(_ipc_request(command, timeout))
    except TransportError as exc:
        # Documented in docs/cli-schema.md: no daemon/transport is exit 2, not 1.
        if as_json:
            print(json.dumps({"ok": False, "code": "internal", "message": str(exc)}))
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 2
    except (OSError, json.JSONDecodeError) as exc:
        if as_json:
            print(json.dumps({"ok": False, "code": "internal", "message": str(exc)}))
        else:
            print(f"error: daemon request failed: {exc}", file=sys.stderr)
        return 1
    if isinstance(payload, dict) and payload.get("ok") is False:
        if as_json:
            print(json.dumps(payload, indent=2, default=str))
        else:
            print(f"error: {payload.get('code')}: {payload.get('message')}", file=sys.stderr)
        return 1
    body = payload.get("result") if isinstance(payload, dict) else payload
    if as_json:
        print(json.dumps(body, indent=2, default=str))
    else:
        # human output: the useful payload itself (the {ok,result} envelope stays inside IPC)
        print(json.dumps(body, indent=2, default=str))
    return 0


def cmd_status(args) -> int:
    return _dispatch({"cmd": "status"}, args.json)


def cmd_devices(args) -> int:
    return _dispatch({"cmd": "devices"}, args.json)


def cmd_pair(args) -> int:
    if args.action == "begin":
        return _dispatch({"cmd": "pair.begin"}, args.json)
    if args.action == "connect":
        return _dispatch({"cmd": "pair.connect", "host": args.host, "port": args.port,
                          "fingerprint": args.fingerprint}, args.json)
    if args.action == "discover":
        return _dispatch({"cmd": "pair.discover", "timeout": args.timeout}, args.json)
    return _dispatch({"cmd": "pair.approve", "fingerprint": args.fingerprint,
                      "accept": args.action == "approve"}, args.json)


def cmd_trust(args) -> int:
    if args.action == "revoke":
        return _dispatch({"cmd": "trust.revoke", "fingerprint": args.fingerprint}, args.json)
    return _dispatch({"cmd": "trust.list"}, args.json)


def cmd_clipboard(args) -> int:
    return _dispatch({"cmd": "clipboard.push", "fingerprint": args.fingerprint}, args.json)


def cmd_send(args) -> int:
    return _dispatch({"cmd": "file.send", "fingerprint": args.fingerprint,
                      "path": str(Path(args.path).expanduser())}, args.json)


def cmd_handoff(args) -> int:
    return _dispatch({"cmd": "handoff.send", "fingerprint": args.fingerprint,
                      "url": args.url}, args.json)


def cmd_ring(args) -> int:
    return _dispatch({"cmd": "find.ring", "fingerprint": args.fingerprint,
                      "duration_s": args.duration}, args.json)


def cmd_ping(args) -> int:
    return _dispatch({"cmd": "find.ping", "fingerprint": args.fingerprint}, args.json)


def cmd_comms(args) -> int:
    if args.action == "dial":
        command = {"cmd": "comms.dial", "fingerprint": args.fingerprint,
                   "number": args.number}
    elif args.action == "sms":
        command = {"cmd": "comms.sms", "fingerprint": args.fingerprint,
                   "number": args.number, "text": args.text}
    else:
        command = {"cmd": "comms.contacts", "fingerprint": args.fingerprint,
                   "query": args.query}
    return _dispatch(command, args.json)


def cmd_media(args) -> int:
    return _dispatch({"cmd": "media.command", "fingerprint": args.fingerprint,
                      "command": args.action}, args.json)


def cmd_history(args) -> int:
    if args.clear:
        return _dispatch({"cmd": "history.clear"}, args.json)
    return _dispatch({"cmd": "history.list"}, args.json)


def cmd_privacy(args) -> int:
    command: dict = {"cmd": "privacy.set"}
    if args.on or args.off:
        command["privacy_mode"] = bool(args.on)
    if args.clipboard:
        command["clipboard_direction"] = args.clipboard
    return _dispatch(command, args.json)


def cmd_audio(args) -> int:
    if args.action == "route":
        command = {"cmd": "audio.route", "sink": args.sink}
    else:
        command = {"cmd": "audio.status"}
    return _dispatch(command, args.json)


def cmd_dnd(args) -> int:
    if args.action == "phone":
        command = {"cmd": "dnd.phone", "fingerprint": args.fingerprint,
                   "enabled": bool(args.on), "duration_s": args.duration}
    elif args.action == "local":
        command = {"cmd": "dnd.local", "enabled": bool(args.on)}
    else:
        command = {"cmd": "dnd.status"}
    return _dispatch(command, args.json)


def cmd_network(args) -> int:
    if args.action == "activate":
        command = {"cmd": "network.activate", "uuid": args.uuid}
    elif args.action == "ui":
        command = {"cmd": "network.ui"}
    else:
        command = {"cmd": "network.status"}
    return _dispatch(command, args.json)


def cmd_dex(args) -> int:
    if args.action == "probe":
        command = {"cmd": "dex.probe"}
    elif args.action == "start":
        command = {"cmd": "dex.start", "mode": args.mode, "package": args.app,
                   "serial": args.serial, "audio": bool(args.audio),
                   "session_id": args.session}
    elif args.action == "status":
        command = {"cmd": "dex.status"}
    elif args.action == "stop-all":
        command = {"cmd": "dex.stop_all"}
    else:
        command = {"cmd": "dex.stop", "session_id": args.session}
    return _dispatch(command, args.json)


def cmd_diagnostics(args) -> int:
    try:
        payload = asyncio.run(_ipc_request({"cmd": "diagnostics.run"}, timeout=120))
    except TransportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if isinstance(payload, dict) and payload.get("ok") is False:
        if args.json:
            print(json.dumps(payload, indent=2, default=str))
        else:
            print(f"error: {payload.get('code')}: {payload.get('message')}", file=sys.stderr)
        return 1
    result = payload.get("result") if isinstance(payload, dict) else payload
    if args.json:
        print(json.dumps(result, indent=2, default=str))
    else:
        print(json.dumps(result, indent=2, default=str))
        paths = (result or {}).get("paths", {})
        print("\nreports:")
        for kind, path in paths.items():
            print(f"  {kind}: {path}")
    return 0


def cmd_events(args) -> int:
    async def stream() -> None:
        reader, writer = await asyncio.open_unix_connection(str(ipc_socket_path()))
        await reader.readline()
        writer.write((json.dumps({"cmd": "events"}) + "\n").encode())
        await writer.drain()
        while True:
            line = await reader.readline()
            if not line:
                break
            print(line.decode().rstrip())

    socket_path = ipc_socket_path()
    if not socket_path.exists():
        print(f"error: daemon is not running (no socket at {socket_path})", file=sys.stderr)
        return 2
    try:
        asyncio.run(stream())
    except OSError as exc:
        print(f"error: cannot stream daemon events: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        pass
    return 0


def cmd_version(args) -> int:
    print(f"continuityd {__version__}")
    return 0


def cmd_paths(args) -> int:
    """Authoritative local paths. Shell launchers must use these instead of guessing.

    This is a separate documented schema (docs/cli-schema.md): top-level ``runtime_dir``/``ipc``/
    ``api_config`` fields, NOT the ``{ok, result}`` envelope used by IPC-backed commands.
    """
    payload = {
        "runtime_dir": str(runtime_dir()),
        "ipc": str(ipc_socket_path()),
        "api_config": str(api_config_path()),
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        for key, value in payload.items():
            print(f"{key}: {value}")
    return 0


# ---------------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="continuityctl",
                                     description="Continuity daemon and control CLI")
    parser.add_argument("--version", action="version", version=f"continuityd {__version__}")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("version").set_defaults(func=cmd_version)
    paths = sub.add_parser("paths", help="print the authoritative runtime/socket/token paths")
    paths.add_argument("--json", action="store_true")
    paths.set_defaults(func=cmd_paths)

    run = sub.add_parser("run", help="run the daemon in the foreground")
    run.set_defaults(func=cmd_run)

    for name, func, helptext in (
        ("status", cmd_status, "full daemon state"),
        ("devices", cmd_devices, "connected devices"),
        ("events", cmd_events, "stream events as JSON lines"),
    ):
        item = sub.add_parser(name, help=helptext)
        item.add_argument("--json", action="store_true")
        item.set_defaults(func=func)

    pair = sub.add_parser("pair", help="pairing flows")
    pair.add_argument("action", choices=["begin", "connect", "discover", "approve", "deny"])
    pair.add_argument("--host")
    pair.add_argument("--port", type=int)
    pair.add_argument("--fingerprint")
    pair.add_argument("--timeout", type=float, default=3.0)
    pair.add_argument("--json", action="store_true")
    pair.set_defaults(func=cmd_pair)

    trust = sub.add_parser("trust", help="trust store")
    trust.add_argument("action", choices=["list", "revoke"])
    trust.add_argument("--fingerprint")
    trust.add_argument("--json", action="store_true")
    trust.set_defaults(func=cmd_trust)

    for name, func, helptext in (
        ("push-clipboard", cmd_clipboard, "send this desktop's clipboard to the phone"),
        ("send-file", cmd_send, "send a file to the phone"),
        ("handoff", cmd_handoff, "open a URL on the phone"),
        ("ring", cmd_ring, "make the phone ring"),
        ("ping", cmd_ping, "round-trip latency to a device"),
    ):
        item = sub.add_parser(name, help=helptext)
        item.add_argument("fingerprint")
        if name == "send-file":
            item.add_argument("path")
        if name == "handoff":
            item.add_argument("url")
        if name == "ring":
            item.add_argument("--duration", type=int, default=10)
        item.add_argument("--json", action="store_true")
        item.set_defaults(func=func)

    comms = sub.add_parser("comms", help="user-mediated dial, SMS and contact lookup")
    comms.add_argument("action", choices=["dial", "sms", "contacts"])
    comms.add_argument("fingerprint")
    comms.add_argument("--number")
    comms.add_argument("--text")
    comms.add_argument("--query", default="")
    comms.add_argument("--json", action="store_true")
    comms.set_defaults(func=cmd_comms)

    media = sub.add_parser("media", help="send a media transport command to the phone")
    media.add_argument("fingerprint")
    media.add_argument("action", choices=["play", "pause", "play_pause", "next",
                                          "previous", "stop"])
    media.add_argument("--json", action="store_true")
    media.set_defaults(func=cmd_media)

    history = sub.add_parser("history", help="show or clear the local activity shelf")
    history.add_argument("--clear", action="store_true")
    history.add_argument("--json", action="store_true")
    history.set_defaults(func=cmd_history)

    privacy = sub.add_parser("privacy", help="pause features / change clipboard direction")
    privacy.add_argument("--on", action="store_true")
    privacy.add_argument("--off", action="store_true")
    privacy.add_argument("--clipboard", choices=["off", "to_phone", "to_desktop", "both"])
    privacy.add_argument("--json", action="store_true")
    privacy.set_defaults(func=cmd_privacy)

    audio = sub.add_parser("audio", help="Bluetooth output route (separate from phone mic)")
    audio.add_argument("action", choices=["status", "route"])
    audio.add_argument("--sink", help="sink name shown by `audio status`")
    audio.add_argument("--json", action="store_true")
    audio.set_defaults(func=cmd_audio)

    dnd = sub.add_parser("dnd", help="local and phone Do Not Disturb coordination")
    dnd.add_argument("action", choices=["status", "local", "phone"])
    dnd.add_argument("--on", action="store_true")
    dnd.add_argument("--off", action="store_true", help="explicitly turn DND off")
    dnd.add_argument("--fingerprint")
    dnd.add_argument("--duration", type=int, default=0,
                     help="phone auto-restore seconds; 0 leaves it until changed")
    dnd.add_argument("--json", action="store_true")
    dnd.set_defaults(func=cmd_dnd)

    network = sub.add_parser("network", help="NetworkManager profiles and USB-tether status")
    network.add_argument("action", choices=["status", "activate", "ui"])
    network.add_argument("--uuid", help="saved Wi-Fi profile UUID to activate explicitly")
    network.add_argument("--json", action="store_true")
    network.set_defaults(func=cmd_network)

    dex = sub.add_parser("dex", help="DeX workspace")
    dex.add_argument("action", choices=["probe", "start", "stop", "stop-all", "status"])
    dex.add_argument("--mode", default="virtual_display",
                     choices=["mirror", "virtual_display", "wireless"])
    dex.add_argument("--app")
    dex.add_argument("--serial", help="ADB device serial; required when several are connected")
    dex.add_argument("--session", help="session UUID to stop")
    dex.add_argument("--audio", action="store_true",
                     help="request output audio when scrcpy exposes --audio-source")
    dex.add_argument("--json", action="store_true")
    dex.set_defaults(func=cmd_dex)

    diag = sub.add_parser("diagnostics", help="run full diagnostics and export reports")
    diag.add_argument("--json", action="store_true")
    diag.set_defaults(func=cmd_diagnostics)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
