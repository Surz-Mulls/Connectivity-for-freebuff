"""Device manager: state, event bus, pairing approval and feature dispatch.

This is the single source of truth for connection state. The Qt UI, Quickshell module, CLI and
HTTP bridge are all clients of ``snapshot()``; none keeps its own copy.
"""

from __future__ import annotations

import asyncio
import datetime as _dt
import logging
import os
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import __version__
from .audio import BluetoothAudio
from .clipboard import ClipboardService
from .comms import CommsService
from .dbus_service import DaemonDBus
from .config import PAUSABLE_FEATURES, Settings, data_dir, runtime_dir
from .dex import DexError, DexService
from .diagnostics import DiagnosticsRunner, export as export_report
from .dnd import LocalDnd, RemoteDnd
from .discovery import (
    DISCOVERY_ACTIVE_INTERVAL,
    DISCOVERY_IDLE_INTERVAL,
    Discovery,
    advertisement,
)
from .history import ActivityStore
from .identity import Identity
from .input import InputController, InputError
from .media import normalize_command as normalize_media_command
from .media import normalize_state as normalize_media_state
from .network import NetworkAssistant
from .notes import NotesError, NotesStore
from .notifications import NotificationService
from .peripherals import PeripheralError, ProbeService, WebcamService, validate_photo_items
from .protocol import Msg, ProtocolError, now_iso, sanitize_filename, validate_url
from .config import state_dir
from .session import Peer, Session, SessionError, advertised_capabilities, start_server
from .sync import SyncError
from .sync_transport import SyncService
from .transfers import TransferService
from .trust import TrustStore

log = logging.getLogger("continuityd.core")


class EventBus:
    """In-process fan-out with a short replay buffer for late subscribers."""

    def __init__(self, replay: int = 50):
        self._queues: set[asyncio.Queue] = set()
        self.recent: deque[dict] = deque(maxlen=replay)

    def subscribe(self, maxsize: int = 256) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self._queues.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._queues.discard(queue)

    def emit(self, event: str, data: dict | None = None) -> None:
        payload = {"event": event, "data": data or {}, "ts": now_iso()}
        self.recent.append(payload)
        for queue in list(self._queues):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            with _suppress():
                queue.put_nowait(payload)


class _suppress:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return True


# ---------------------------------------------------------------- reconnect policy values
RECONNECT_BASE_DELAY = 1.0        # seconds; doubles each failed attempt
RECONNECT_MAX_DELAY = 60.0        # bounded maximum backoff
RECONNECT_MAX_ATTEMPTS = 10       # bounded series; after that the state is "offline"


class ReconnectPolicy:
    """Pure policy for bounded exponential backoff with jitter. Separated so it is unit-testable.

    ``delay_for(attempt)`` is deterministic (tests) and ``jitter`` is applied by the caller;
    ``reset()`` models a successful connection. States are exposed honestly so the snapshot can
    report ``backoff`` / ``connecting`` / ``offline`` instead of pretending to be connected.
    """

    def __init__(self, base: float = RECONNECT_BASE_DELAY, max_delay: float = RECONNECT_MAX_DELAY,
                 max_attempts: int = RECONNECT_MAX_ATTEMPTS):
        self.base = base
        self.max_delay = max_delay
        self.max_attempts = max_attempts

    def delay_for(self, attempt: int) -> float:
        if attempt < 1:
            raise ValueError("attempt starts at 1")
        return min(self.base * (2 ** (attempt - 1)), self.max_delay)

    def exhausted(self, attempt: int) -> bool:
        return attempt >= self.max_attempts

    def reset(self) -> None:
        self.base = RECONNECT_BASE_DELAY


@dataclass
class ReconnectState:
    fingerprint: str
    name: str = ""
    host: str = ""
    port: int = 0
    state: str = "idle"          # idle | backoff | connecting | offline
    attempt: int = 0
    last_error: str = ""
    next_delay_s: float = 0.0
    #: The last endpoint at which the pinned TLS handshake authenticated this exact fingerprint.
    verified_host: str = ""
    verified_port: int = 0
    #: ``host``/``port`` are the next attempt target. ``endpoint_verified`` is False while that
    #: target is an unauthenticated mDNS candidate, and candidate_source names where it came from.
    endpoint_verified: bool = True
    candidate_source: str = ""
    task: asyncio.Task | None = None

    def public(self) -> dict:
        return {"fingerprint": self.fingerprint, "name": self.name, "state": self.state,
                "attempt": self.attempt, "last_error": self.last_error[:120],
                "next_delay_s": round(self.next_delay_s, 2),
                "target": {"host": self.host, "port": self.port} if self.host else None,
                "endpoint": ({"host": self.host, "port": self.port,
                              "verified": self.endpoint_verified,
                              "source": self.candidate_source or "pinned-session"}
                             if self.host else None)}


@dataclass
class Device:
    fingerprint: str
    device_id: str
    name: str
    platform: str = "unknown"
    caps: list[str] = field(default_factory=list)
    state: str = "disconnected"
    address: str = ""
    last_seen: str = field(default_factory=now_iso)
    battery: dict | None = None
    network: str = ""
    app_version: str = ""
    rtt_ms: float | None = None
    #: latest validated media.state from this peer (or None when nothing is playing/known)
    media: dict | None = None
    #: Current call state is live-only; unknown means disconnected or relay disabled.
    call_state: str = "unknown"

    def public(self) -> dict:
        return {
            "fingerprint": self.fingerprint, "id": self.device_id, "name": self.name,
            "platform": self.platform, "caps": sorted(self.caps), "state": self.state,
            "address": self.address, "last_seen": self.last_seen, "battery": self.battery,
            "network": self.network, "app_version": self.app_version, "rtt_ms": self.rtt_ms,
            "media": self.media, "call_state": self.call_state,
        }


class DeviceManager:
    def __init__(self, settings: Settings, identity: Identity, trust: TrustStore,
                 *, emit=None):
        self.settings = settings
        self.identity = identity
        self.trust = trust
        self.bus = EventBus()
        self.activity = ActivityStore(settings)
        self.emit = self._emit
        self.clipboard = ClipboardService(settings, self.emit)
        # Image capability is negotiated only when the local clipboard can actually enumerate,
        # read and write image MIME types. A setting alone is not a handler.
        self.capabilities = advertised_capabilities(
            settings, clipboard_images_supported=self.clipboard.backend.supports_images,
            sync_root_configured=bool(self.settings.sync_root))
        self.notifications = NotificationService(settings, self.emit)
        self.transfers = TransferService(settings, self.emit, approver=self._approve_transfer)
        self.transfers.image_sink = self.clipboard.accept_image_bytes
        self.dex = DexService(settings, self.emit)
        self.comms = CommsService()
        self.local_dnd = LocalDnd()
        self.remote_dnd = RemoteDnd()
        self.audio = BluetoothAudio()
        self.notes = NotesStore(data_dir() / "notes.json", origin="desktop")
        self.sync = SyncService(settings, data_dir() / "sync-state.json", self.emit,
                                approver=self._approve_sync)
        self.input = InputController()
        self.webcam = WebcamService()
        self.peripherals = ProbeService()
        # Local, metadata-only NetworkManager/USB-tether checks. No protocol capability is
        # advertised for this: the phone side only opens its own OEM settings screen.
        self.network = NetworkAssistant()
        self.discovery = Discovery(identity, settings, self.emit,
                                   on_results=self.on_discovered_peers,
                                   interval_for=self.discovery_interval)
        self.diagnostics = DiagnosticsRunner(settings=settings, identity=identity, manager=self)
        self.dbus = DaemonDBus(self.snapshot)
        self.sessions: dict[str, Session] = {}
        self.devices: dict[str, Device] = {}
        self.reconnects: dict[str, ReconnectState] = {}
        self.reconnect_policy = ReconnectPolicy()
        self.server: asyncio.Server | None = None
        self.port = settings.port
        self.host = "0.0.0.0"
        self.started_at = time.time()
        #: fingerprint -> (future, request payload); the payload is exposed in the snapshot so the
        #: UI can show the SAS instead of a bare fingerprint
        self._pairing_requests: dict[str, tuple[asyncio.Future, dict]] = {}
        #: transfer_id -> (future, request payload); exposed as ``pending_transfers`` in the
        #: snapshot so the desktop UI can render the approval prompt (§ pending-transfer UI)
        self._pending_transfers: dict[str, tuple[asyncio.Future, dict]] = {}
        #: run_id -> (future, preview); the desktop UI approves a sync plan before any byte moves
        self._pending_syncs: dict[str, tuple[asyncio.Future, dict]] = {}
        #: camera request ids issued by this desktop, with their issue time (bounded below)
        self._camera_requests: dict[str, float] = {}
        self.last_error = ""
        #: fire-and-forget tasks (session supervisors) are retained here so the event loop cannot
        #: garbage-collect them mid-flight; asyncio only keeps weak references to tasks
        self._background: set[asyncio.Task] = set()
        self.recent_failures: deque[dict] = deque(maxlen=20)
        self.metrics = {"connections_total": 0, "messages_in": 0, "messages_out": 0,
                        "bytes_in": 0, "bytes_out": 0}

    def _emit(self, event: str, data: dict | None = None) -> None:
        """Fan out an event, feed the local activity shelf, and mirror it over D-Bus.

        The shelf is metadata-only (see :mod:`continuityd.history`); a failure there must never
        interrupt a session or a transfer, so observation is isolated from the bus.
        """
        try:
            self.activity.observe(event, data)
        except Exception:  # noqa: BLE001 - the shelf is not on the critical path
            log.debug("activity shelf failed for %s", event, exc_info=True)
        self.bus.emit(event, data)
        dbus = getattr(self, "dbus", None)
        if dbus is not None:
            dbus.notify()

    def refresh_capabilities(self) -> list[str]:
        """Recompute what this desktop advertises after a local backend or root changes."""
        self.capabilities = advertised_capabilities(
            self.settings,
            clipboard_images_supported=self.clipboard.backend.supports_images,
            sync_root_configured=bool(self.settings.sync_root),
        )
        return self.capabilities

    # ---------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        self.server = await start_server(self._on_connection, self.identity,
                                         host=self.host, port=self.settings.port)
        sockets = self.server.sockets or []
        if sockets:
            self.port = sockets[0].getsockname()[1]
        self.settings.port = self.port
        try:
            self.settings.save()
        except OSError as exc:
            log.warning("could not persist settings: %s", exc)
        await self.discovery.start(self.port)
        await self.dbus.start()
        for refresh in (self.network.refresh, self.local_dnd.refresh, self.audio.refresh):
            try:
                await refresh()
            except Exception as exc:  # noqa: BLE001 - optional desktop tools are not fatal
                log.debug("startup probe failed: %s", exc)
        self.emit("daemon.started", {"port": self.port, "fingerprint": self.identity.fingerprint})

    async def stop(self) -> None:
        pending = [state.task for state in self.reconnects.values()
                   if state.task is not None and not state.task.done()]
        for task in pending:
            task.cancel()
        self.reconnects.clear()
        # Await the cancelled loops so shutdown leaves no pending task behind (a cancelled loop
        # still runs its ``finally``/state reset and would otherwise surface as an unretrieved
        # task error after the loop closes).
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        background = [task for task in self._background if not task.done()]
        for task in background:
            task.cancel()
        if background:
            await asyncio.gather(*background, return_exceptions=True)
        self._background.clear()
        for future, _ in list(self._pairing_requests.values()):
            if not future.done():
                future.set_result(False)
        self._pairing_requests.clear()
        for future, _ in list(self._pending_transfers.values()):
            if not future.done():
                future.set_result(False)  # never auto-accept on shutdown
        self._pending_transfers.clear()
        self.transfers.shutdown()
        for session in list(self.sessions.values()):
            await session.close()
        self.sessions.clear()
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        await self.discovery.stop()
        await self.dex.stop()
        await self.dbus.stop()
        self.emit("daemon.stopped", {})

    # ---------------------------------------------------------------- connections
    async def _on_connection(self, reader: asyncio.StreamReader,
                             writer: asyncio.StreamWriter) -> None:
        if len(self.sessions) >= 8:
            writer.close()
            return
        session = Session(identity=self.identity, trust=self.trust, settings=self.settings,
                          handler=self.dispatch, blob_handler=self._on_blob,
                          capabilities=self.capabilities, pair_approver=self._approve_pairing)
        await self._run_session(session, reader, writer)

    async def _run_session(self, session: Session, reader, writer) -> None:
        # StreamWriter.get_extra_info() is synchronous. Awaiting it raised TypeError on every
        # inbound connection, aborting the session before a single frame was read.
        peer = writer.get_extra_info("peername") if writer else None
        address = f"{peer[0]}:{peer[1]}" if peer else ""
        task = asyncio.create_task(session.run(reader, writer))
        self.metrics["connections_total"] += 1
        try:
            for _ in range(300):
                if session.peer is not None or session.closed:
                    break
                await asyncio.sleep(0.01)
            if session.peer:
                # The TLS hello exposes peer identity before SAS approval finishes. Register the
                # incoming connection as unpaired first, then promote it only after the peer's
                # trust state changes (both SAS confirmations have completed).
                self._register(session, address, connected=session.trusted)
                while not session.trusted and not session.closed and not task.done():
                    await asyncio.sleep(0.01)
                if session.trusted:
                    self._register(session, address, connected=True)
            await task
        finally:
            self._unregister(session)
            self.metrics["bytes_in"] += session.bytes_in
            self.metrics["bytes_out"] += session.bytes_out

    def _register(self, session: Session, address: str, *, connected: bool) -> None:
        assert session.peer
        peer = session.peer
        existing = self.devices.get(peer.fingerprint)
        device = Device(
            fingerprint=peer.fingerprint, device_id=peer.device.get("id", ""),
            name=peer.name, platform=peer.device.get("platform", "unknown"),
            caps=sorted(peer.caps), state="connected" if connected else "unpaired",
            address=address, app_version=peer.device.get("app_version", ""),
            battery=existing.battery if existing else None,
            # Never retain a previous session's track data: a new connection starts with no
            # media session until the phone explicitly reports one.
            media=None,
            call_state=existing.call_state if existing else "unknown",
        )
        self.devices[peer.fingerprint] = device
        self.sessions[peer.fingerprint] = session
        self.emit("device.connected" if connected else "device.pairing_required",
                  device.public())

    def _unregister(self, session: Session) -> None:
        if session.peer:
            device = self.devices.get(session.peer.fingerprint)
            if device:
                device.state = "disconnected"
                device.call_state = "unknown"
                device.last_seen = now_iso()
                # Media belongs to the phone's live session. Keeping the last title after a
                # disconnect showed a stale track forever; clear it and emit the fresh state.
                if device.media is not None:
                    device.media = None
                    self.emit("media.cleared", {"fingerprint": device.fingerprint,
                                                "reason": "peer disconnected"})
                self.sessions.pop(session.peer.fingerprint, None)
                self.emit("device.disconnected", device.public())
            if session.failure:
                self.last_error = f"{session.failure.code}: {session.failure.message}"
                self.recent_failures.append({"code": session.failure.code,
                                             "message": session.failure.message,
                                             "ts": now_iso()})

    async def connect(self, host: str, port: int, expected_fingerprint: str | None = None,
                      timeout: float = 15.0) -> dict:
        from .session import connect as tls_connect

        reader, writer = await tls_connect(host, port)
        session = Session(identity=self.identity, trust=self.trust, settings=self.settings,
                          handler=self.dispatch, blob_handler=self._on_blob,
                          capabilities=self.capabilities, initiator=True,
                          expected_fingerprint=expected_fingerprint,
                          pair_approver=self._approve_pairing)
        task = asyncio.create_task(session.run(reader, writer))
        for _ in range(int(timeout / 0.01)):
            if session.peer is not None or session.closed:
                break
            await asyncio.sleep(0.01)
        if session.peer is None:
            await asyncio.gather(task, return_exceptions=True)
            raise SessionError(session.failure.code if session.failure else "internal",
                               session.failure.message if session.failure else "handshake failed")
        self._register(session, f"{host}:{port}", connected=session.trusted)
        if session.trusted:
            self._record_reconnect_target(session.peer.fingerprint, host, port)
        # Keep the connection alive in the background. The task handle is retained: asyncio only
        # keeps weak references, so a fire-and-forget supervisor can otherwise disappear.
        supervisor = asyncio.create_task(self._supervise(session, task, host, port))
        # Some tests build a manager with ``__new__``; keep the attribute optional there.
        if not hasattr(self, "_background"):
            self._background = set()
        self._background.add(supervisor)
        supervisor.add_done_callback(self._background.discard)
        return {"fingerprint": session.peer.fingerprint, "trusted": session.trusted,
                "device": session.peer.describe()}

    async def _supervise(
        self, session: Session, task: asyncio.Task, host: str, port: int
    ) -> None:
        try:
            # An outbound TLS hello reveals the peer before the SAS approval round-trip has
            # finished. Keep the initial unpaired device visible to the UI, then promote the
            # live session only after the client-side Session has received the final confirmation.
            while not session.trusted and not session.closed and not task.done():
                await asyncio.sleep(0.01)
            fingerprint = session.peer.fingerprint if session.peer else None
            if session.trusted and fingerprint:
                device = self.devices.get(fingerprint)
                if not session.closed and not task.done() and device and device.state != "connected":
                    self._register(session, f"{host}:{port}", connected=True)
                # Remember only an endpoint authenticated by the pinned TLS handshake.
                self._record_reconnect_target(fingerprint, host, port)
            await task
        finally:
            was_trusted = session.trusted
            fingerprint = session.peer.fingerprint if session.peer else None
            self._unregister(session)
            # A trusted connection that ended on its own must attempt to come back: automatic
            # reconnect with bounded exponential backoff (§ reconnection). Revoked peers are
            # never reconnected, and there is always a pinned-fingerprint requirement.
            if was_trusted and fingerprint:
                self.schedule_reconnect(fingerprint, "session closed")

    # ---------------------------------------------------------------- reconnect
    def _record_reconnect_target(self, fingerprint: str, host: str, port: int) -> None:
        """Remember an endpoint that a pinned TLS handshake just authenticated."""
        state = self.reconnects.get(fingerprint)
        if state is None:
            device = self.devices.get(fingerprint)
            state = ReconnectState(fingerprint=fingerprint, name=device.name if device else "")
            self.reconnects[fingerprint] = state
        device = self.devices.get(fingerprint)
        state.host, state.port = host, port
        state.verified_host, state.verified_port = host, port
        state.endpoint_verified, state.candidate_source = True, ""
        state.name = device.name if device else ""
        state.state, state.attempt, state.last_error = "idle", 0, ""

    def discovery_interval(self) -> float:
        """Browse often only while fresh discovery evidence could matter.

        A live session or a running reconnect series browses every 30 s; an idle daemon browses
        every 120 s. Both are far slower than the backoff floor, so rediscovery cannot turn into a
        reconnect storm.
        """
        if self.sessions:
            return DISCOVERY_ACTIVE_INTERVAL
        for state in self.reconnects.values():
            if state.task is not None and not state.task.done():
                return DISCOVERY_ACTIVE_INTERVAL
        return DISCOVERY_IDLE_INTERVAL

    def schedule_reconnect(self, fingerprint: str, reason: str) -> None:
        """Start (or restart) the bounded reconnect loop for a peer we have a target address for.

        Inbound-only sessions have no known address and are therefore NOT auto-reconnected; the
        state honestly reports nothing instead of guessing a target.
        """
        state = self.reconnects.get(fingerprint)
        if not state or not state.host:
            return
        if state.task is not None and not state.task.done():
            return  # a loop is already running; do not stack reconnect attempts
        state.attempt, state.state = 0, "backoff"
        state.task = asyncio.create_task(self._reconnect_loop(state, reason))

    def on_discovered_peers(self, peers: list[dict]) -> None:
        """Refresh the reconnect candidate endpoint from an authenticated peer's advertisement.

        An advertisement is untrusted: it can only ever *move* a target that already belongs to a
        fingerprint in the trust store. Nothing here creates trust, and nothing connects to an
        unknown or revoked peer. An advertisement without the opt-in fingerprint, with a different
        fingerprint, or with a malformed address/port is ignored, so a name or device-id match can
        never redirect a connection. The candidate is not treated as connected: only
        :meth:`connect` with ``expected_fingerprint`` succeeding at the pinned TLS handshake updates
        the remembered endpoint and marks the peer connected. A failed candidate falls back to the
        last authenticated endpoint.
        """
        candidates: dict[str, list[tuple[str, int]]] = {}
        advertised: set[str] = set()
        for peer in peers or []:
            parsed = advertisement(peer)
            if parsed is None:
                continue
            fingerprint, endpoint = parsed
            if not self.trust.is_trusted(fingerprint):
                continue  # unknown or revoked: never a target, never trust from mDNS
            advertised.add(fingerprint)
            if endpoint is not None:
                candidates.setdefault(fingerprint, []).append(endpoint)
        for fingerprint in advertised:
            if fingerprint in self.sessions:
                continue
            endpoints = candidates.get(fingerprint) or []
            state = self.reconnects.get(fingerprint)
            if state is None:
                if not endpoints:
                    continue  # no authenticated endpoint and nothing usable advertised
                entry = self.trust.get(fingerprint)
                state = ReconnectState(fingerprint=fingerprint,
                                       name=entry.label() if entry else "")
                self.reconnects[fingerprint] = state
            if endpoints:
                self._offer_candidate(state, endpoints)
            if state.state not in ("offline", "idle"):
                continue
            if state.task is not None and not state.task.done():
                continue
            self.schedule_reconnect(fingerprint, "peer rediscovered")

    def _offer_candidate(self, state: ReconnectState,
                         endpoints: list[tuple[str, int]]) -> None:
        """Point the next attempt at one advertised endpoint, preferring the authenticated one.

        The caller has already matched ``state.fingerprint`` exactly against the trust store; the
        endpoint itself stays a candidate until the pinned handshake authenticates that peer.
        """
        verified = ((state.verified_host, state.verified_port)
                    if state.verified_host and state.verified_port else None)
        chosen = verified if verified in endpoints else endpoints[0]
        if (state.host, state.port) == chosen:
            return
        previous = (state.host, state.port)
        state.host, state.port = chosen
        state.endpoint_verified = chosen == verified
        state.candidate_source = "" if state.endpoint_verified else "discovery"
        self.emit("reconnect.endpoint_updated", {
            "fingerprint": state.fingerprint,
            "target": {"host": chosen[0], "port": chosen[1]},
            "previous": ({"host": previous[0], "port": previous[1]}
                         if previous[0] else None),
            "verified": state.endpoint_verified,
        })

    def _reject_candidate(self, state: ReconnectState) -> None:
        """Drop an unauthenticated candidate after a failed attempt, back to the pinned endpoint."""
        if state.endpoint_verified or not (state.verified_host and state.verified_port):
            return
        rejected = {"host": state.host, "port": state.port}
        state.host, state.port = state.verified_host, state.verified_port
        state.endpoint_verified, state.candidate_source = True, ""
        self.emit("reconnect.endpoint_rejected", {
            "fingerprint": state.fingerprint,
            "target": rejected,
            "fallback": {"host": state.host, "port": state.port},
        })

    async def _reconnect_loop(self, state: ReconnectState, reason: str) -> None:
        try:
            delay = self.reconnect_policy.delay_for(1)
            while not self.reconnect_policy.exhausted(state.attempt):
                state.last_error = reason
                state.next_delay_s = delay
                await asyncio.sleep(delay * (0.8 + 0.4 * (time.time() % 1)))
                if not self.trust.is_trusted(state.fingerprint):
                    # revoked (or un-paired) peers are never silently re-paired
                    state.state, state.attempt = "offline", 0
                    state.next_delay_s = 0.0
                    return
                state.attempt += 1
                state.state = "connecting"
                try:
                    await self.connect(state.host, state.port,
                                       expected_fingerprint=state.fingerprint)
                    # connect() resets attempt/state on success; nothing more to do
                    return
                except (SessionError, ProtocolError, ConnectionError, OSError,
                        asyncio.TimeoutError, TimeoutError) as exc:
                    state.state, state.last_error = "backoff", f"{exc.__class__.__name__}: {exc}"[:120]
                    # The candidate never completed a pinned handshake, so it proved nothing:
                    # drop it and use the last authenticated endpoint for the remaining attempts.
                    self._reject_candidate(state)
                    delay = min(self.reconnect_policy.delay_for(state.attempt + 1),
                                self.reconnect_policy.max_delay)
            state.state, state.next_delay_s = "offline", 0.0
            self.emit("reconnect.gave_up", {"fingerprint": state.fingerprint,
                                            "attempts": state.attempt,
                                            "last_error": state.last_error})
        except asyncio.CancelledError:  # daemon stopped or peer revoked
            state.state = "offline"
            raise

    def cancel_reconnect(self, fingerprint: str) -> None:
        state = self.reconnects.pop(fingerprint, None)
        if state and state.task is not None and not state.task.done():
            state.task.cancel()

    # ---------------------------------------------------------------- approvals
    async def _approve_pairing(self, peer: Peer) -> bool:
        """Ask the user through the UI; deny by default if nobody answers in 60 s."""
        assert peer.sas
        fingerprint = peer.fingerprint
        request = {
            "fingerprint": fingerprint,
            "device": peer.describe(),
            "sas": peer.sas,
        }
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pairing_requests[fingerprint] = (future, dict(request))
        self.emit("pairing.request", request)
        try:
            return bool(await asyncio.wait_for(future, 60))
        except (asyncio.TimeoutError, TimeoutError):
            self.emit("pairing.timeout", request)
            return False
        finally:
            self._pairing_requests.pop(fingerprint, None)

    def resolve_pairing(self, fingerprint: str, accept: bool) -> bool:
        entry = self._pairing_requests.get(fingerprint)
        future = entry[0] if isinstance(entry, tuple) else entry
        if not future or future.done():
            return False
        future.set_result(accept)
        return True

    async def _approve_transfer(self, info: dict) -> bool:
        if self.settings.files_auto_accept:
            return True
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending_transfers[str(info["transfer_id"])] = (future, dict(info))
        self.emit("transfer.request", info)
        try:
            return bool(await asyncio.wait_for(future, 60))
        except (asyncio.TimeoutError, TimeoutError):
            return False
        finally:
            self._pending_transfers.pop(str(info["transfer_id"]), None)

    async def _approve_sync(self, preview: dict) -> dict:
        """Ask the desktop UI to approve one plan, including whether deletions are allowed."""
        run_id = str(preview.get("run_id", ""))
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending_syncs[run_id] = (future, dict(preview))
        self.emit("sync.preview", preview)
        try:
            return await asyncio.wait_for(future, 60)
        except (asyncio.TimeoutError, TimeoutError):
            return {"approved": False, "reason": "approval timed out"}
        finally:
            self._pending_syncs.pop(run_id, None)

    def resolve_sync(self, run_id: str, approved: bool,
                     allow_deletions: bool = False) -> bool:
        entry = self._pending_syncs.get(str(run_id))
        future = entry[0] if isinstance(entry, tuple) else None
        if future is None or future.done():
            return False
        future.set_result({"approved": bool(approved),
                           "allow_deletions": bool(approved and allow_deletions)})
        return True

    def resolve_transfer(self, transfer_id: str, accept: bool) -> bool:
        entry = self._pending_transfers.get(transfer_id)
        future = entry[0] if isinstance(entry, tuple) else entry
        if not future or future.done():
            return False
        future.set_result(accept)
        return True

    # ---------------------------------------------------------------- dispatch
    async def dispatch(self, session: Session, msg: dict) -> dict | None:
        self.metrics["messages_in"] += 1
        msg_type, body = msg["type"], msg["body"]
        if msg_type == Msg.CLIPBOARD_SET:
            return await self.clipboard.on_set(session, body)
        if msg_type == Msg.FILE_OFFER:
            return await self.transfers.on_offer(session, body)
        if msg_type == Msg.FILE_DONE:
            return await self.transfers.on_done(session, body)
        if msg_type == Msg.NOTIFY_POST:
            return await self.notifications.on_post(session, body)
        if msg_type == Msg.NOTIFY_DISMISS:
            return await self.notifications.on_dismiss(session, body)
        if msg_type == Msg.HANDOFF_URL:
            url = validate_url(str(body.get("url", "")))
            self.emit("handoff.received", {"url": url, "title": str(body.get("title", ""))[:200],
                                           "from": session.peer.name if session.peer else ""})
            return {"accepted": True, "url": url}
        if msg_type == Msg.FIND_RING:
            self.emit("find.ring", {"from": session.peer.name if session.peer else ""})
            return {"ok": True}
        if msg_type == Msg.FIND_PING:
            self.emit("find.ping", {"from": session.peer.name if session.peer else ""})
            return {"ok": True}
        if msg_type == Msg.CAMERA_RESULT:
            request_id = str(body.get("request_id", ""))
            if request_id not in self._camera_requests:
                raise SessionError("protocol.unsupported", "unknown or expired camera request")
            self._camera_requests.pop(request_id, None)
            self.emit("camera.result", {
                "request_id": request_id, "ok": bool(body.get("ok")),
                "reason": str(body.get("reason", ""))[:200],
                "sha256": str(body.get("sha256", ""))[:64],
                "transfer_id": str(body.get("transfer_id", ""))[:64],
                "from": session.peer.name if session.peer else "",
            })
            return {"accepted": True}
        if msg_type == Msg.STATUS:
            self._update_status(session, body)
            return None
        if msg_type == Msg.PHONE_CALL_STATE:
            self._update_call_state(session, body)
            return None
        if msg_type == Msg.STATUS_REQUEST:
            return {"battery": {"level": None, "charging": None}, "network": "unknown",
                    "app_version": __version__, "foreground": True}
        if msg_type == Msg.MEDIA_STATE:
            if not self.settings.media_enabled or not self.settings.feature_allowed("media"):
                raise SessionError("privacy.blocked", "media status is disabled")
            self._update_media(session, body)
            return None
        if msg_type == Msg.MEDIA_CLEAR:
            if not self.settings.media_enabled or not self.settings.feature_allowed("media"):
                raise SessionError("privacy.blocked", "media status is disabled")
            self._clear_media(session, reason=str(body.get("reason", "no active session")))
            return None
        if msg_type == Msg.MEDIA_COMMAND:
            # Transport commands flow desktop -> phone. The desktop exposes what the phone
            # reports; it does not host a media session of its own to control.
            raise SessionError("capability.denied",
                               "the desktop does not host a controllable media session")
        if msg_type == Msg.PRIVACY_SET:
            raise SessionError("privacy.blocked",
                               "privacy is local-only; a peer cannot change this device's policy")
        if msg_type == Msg.DEX_PROBE:
            return await self.dex.probe()
        if msg_type == Msg.NOTES_SYNC:
            self._require_feature("notes", self.settings.notes_enabled)
            try:
                result = self.notes.merge({"records": body.get("records", [])})
            except NotesError as exc:
                raise SessionError(exc.code, exc.message) from exc
            self.emit("notes.changed", result)
            return self.notes.sync_payload()
        if msg_type in (Msg.INPUT_POINTER, Msg.INPUT_TEXT, Msg.INPUT_KEY,
                        Msg.INPUT_STYLUS, Msg.PRESENTER_COMMAND):
            self._require_feature("input", self.settings.input_enabled)
            try:
                if msg_type == Msg.INPUT_POINTER:
                    result = await self.input.pointer(body)
                elif msg_type == Msg.INPUT_TEXT:
                    result = await self.input.text(body.get("text"))
                elif msg_type == Msg.INPUT_KEY:
                    result = await self.input.key(body.get("key"))
                elif msg_type == Msg.INPUT_STYLUS:
                    result = self.input.stylus(body)
                else:
                    result = await self.input.presenter(body.get("action"))
            except InputError as exc:
                raise SessionError(exc.code, exc.message) from exc
            self.emit("input.applied", {"kind": msg_type, "from": session.peer.name
                                        if session.peer else ""})
            return result
        if msg_type in (Msg.SYNC_MANIFEST, Msg.SYNC_READ, Msg.SYNC_PUT_DONE, Msg.SYNC_APPLY):
            try:
                if msg_type == Msg.SYNC_MANIFEST:
                    return await self.sync.on_manifest(session, body)
                if msg_type == Msg.SYNC_READ:
                    return await self.sync.on_read(session, body)
                if msg_type == Msg.SYNC_PUT_DONE:
                    return await self.sync.on_put_done(session, body)
                return self.sync.on_result(session, body)
            except SyncError as exc:
                raise SessionError(exc.code, exc.message) from exc
        if msg_type == Msg.SYNC_PLAN:
            raise SessionError("capability.denied",
                               "the desktop plans folder sync; a phone cannot send a plan")
        if msg_type == Msg.PHOTO_LIST:
            raise SessionError("capability.denied",
                               "the desktop hosts no photo shelf of its own")
        raise SessionError("protocol.unsupported", f"no handler for {msg_type}")

    def _require_feature(self, pause_name: str, enabled: bool) -> None:
        if not enabled or not self.settings.feature_allowed(pause_name):
            raise SessionError("privacy.blocked", f"{pause_name} is disabled or paused")

    async def _on_blob(self, session: Session, header: dict, data: bytes) -> None:
        frame_type = header.get("type")
        if frame_type == Msg.FILE_CHUNK:
            await self.transfers.on_chunk(session, header, data)
            return
        if frame_type == Msg.SYNC_CHUNK:
            try:
                await self.sync.on_chunk(session, header, data)
            except SyncError as exc:
                raise SessionError(exc.code, exc.message) from exc
            return
        raise ProtocolError("protocol.unsupported", "unexpected binary frame")

    def _update_call_state(self, session: Session, body: dict) -> None:
        """Accept privacy-scoped state-only events from a trusted phone."""
        if not self.settings.feature_allowed("comms"):
            raise SessionError("privacy.blocked", "phone call-state events are paused")
        state = body.get("state")
        if state not in ("idle", "ringing", "offhook"):
            raise SessionError("protocol.json", "phone call state is invalid")
        peer = session.peer
        if not peer or not peer.trusted:
            raise SessionError("auth.required", "call events require a trusted phone")
        if "phone.call.state" not in peer.caps:
            raise SessionError("capability.denied", "phone did not advertise call-state relay")
        device = self.devices.get(peer.fingerprint)
        if device is None:
            raise SessionError("auth.required", "phone is not registered")
        if device.call_state == state:
            return
        device.call_state = state
        label = {"idle": "Idle", "ringing": "Ringing", "offhook": "Call active"}[state]
        observed_at = now_iso()
        self.activity.record("call", "Mobile call state", direction="in",
                             detail=label, status=state, peer=peer.name)
        self.emit("phone.call.state", {
            "fingerprint": peer.fingerprint, "name": peer.name,
            "state": state, "observed_at": observed_at,
        })

    def _update_status(self, session: Session, body: dict) -> None:
        if not session.peer:
            return
        device = self.devices.get(session.peer.fingerprint)
        if not device:
            return
        battery = body.get("battery")
        if isinstance(battery, dict):
            level = battery.get("level")
            device.battery = {"level": level if isinstance(level, int) else None,
                              "charging": bool(battery.get("charging"))}
        device.network = str(body.get("network", ""))[:32]
        device.last_seen = now_iso()
        self.emit("device.status", device.public())

    def _update_media(self, session: Session, body: dict) -> None:
        if not session.peer:
            return
        device = self.devices.get(session.peer.fingerprint)
        if not device:
            return
        device.media = normalize_media_state(body)
        self.emit("media.state", {"fingerprint": device.fingerprint, **device.media})

    def _clear_media(self, session: Session, *, reason: str = "no active session") -> None:
        """Explicitly clear metadata when Android has no session, access is lost, or media is off."""
        if not session.peer:
            return
        device = self.devices.get(session.peer.fingerprint)
        if not device:
            return
        device.media = None
        self.emit("media.cleared", {"fingerprint": device.fingerprint,
                                    "reason": reason[:120]})

    # ---------------------------------------------------------------- actions
    def session_for(self, fingerprint: str) -> Session:
        session = self.sessions.get(fingerprint)
        if not session or not session.trusted:
            raise SessionError("auth.required", "device is not connected")
        return session

    async def push_clipboard(self, fingerprint: str) -> dict:
        return await self.clipboard.push_local(self.session_for(fingerprint))

    async def push_clipboard_image(self, fingerprint: str) -> dict:
        return await self.clipboard.push_local_image(self.session_for(fingerprint),
                                                     self.transfers)

    async def send_file(self, fingerprint: str, path: str) -> dict:
        transfer = await self.transfers.send_file(self.session_for(fingerprint), Path(path))
        return transfer.public()

    async def request_camera(self, fingerprint: str, mode: str = "photo") -> dict:
        """Ask the phone to show its camera consent screen; never opens the lens here."""
        if mode not in ("photo", "scan"):
            raise ProtocolError("protocol.unsupported", "camera mode must be photo or scan")
        if not self.settings.files_enabled or not self.settings.feature_allowed("files"):
            raise SessionError("privacy.blocked", "camera handoff is disabled")
        session = self.session_for(fingerprint)
        request_id = str(uuid.uuid4())
        # Expire old ids before adding a new one; a result must correlate with a request this
        # authenticated desktop actually issued, not just a well-formed UUID from the phone.
        cutoff = time.time() - 300
        self._camera_requests = {k: v for k, v in self._camera_requests.items() if v >= cutoff}
        self._camera_requests[request_id] = time.time()
        try:
            reply = await session.request(Msg.CAMERA_REQUEST,
                                          {"request_id": request_id, "mode": mode}, timeout=15)
        except (asyncio.TimeoutError, TimeoutError) as exc:
            raise SessionError("device.offline",
                               "the phone did not answer the camera request") from exc
        body = reply.get("body") or {}
        if not body.get("ok"):
            raise SessionError("capability.denied", "the phone declined the camera request")
        self.emit("camera.requested", {"request_id": request_id, "mode": mode,
                                       "to": self.devices[fingerprint].name
                                       if fingerprint in self.devices else ""})
        return {"ok": True, "request_id": request_id, "mode": mode}

    async def send_handoff(self, fingerprint: str, url: str) -> dict:
        url = validate_url(url)
        reply = await self.session_for(fingerprint).request(Msg.HANDOFF_URL, {"url": url})
        device = self.devices.get(fingerprint)
        self.emit("handoff.sent", {"url": url, "to": device.name if device else ""})
        return reply["body"]

    async def ring(self, fingerprint: str, duration_s: int = 10) -> dict:
        duration = max(1, min(int(duration_s), 30))
        reply = await self.session_for(fingerprint).request(Msg.FIND_RING,
                                                            {"duration_s": duration})
        return reply["body"]

    async def dial_phone(self, fingerprint: str, number: object) -> dict:
        """Open the phone dialer with a validated number; this desktop never places a call."""
        if not self.settings.feature_allowed("comms"):
            raise SessionError("privacy.blocked", "call/SMS handoff is paused")
        return await self.comms.dial(self.session_for(fingerprint), number)

    async def compose_sms(self, fingerprint: str, number: object, text: object) -> dict:
        """Open the phone SMS composer; the system app sends only after the user confirms."""
        if not self.settings.feature_allowed("comms"):
            raise SessionError("privacy.blocked", "call/SMS handoff is paused")
        return await self.comms.compose_sms(self.session_for(fingerprint), number, text)

    async def lookup_contacts(self, fingerprint: str, query: object) -> dict:
        """Bounded, explicit contact lookup; the phone decides from its permission state."""
        if not self.settings.feature_allowed("comms"):
            raise SessionError("privacy.blocked", "contact lookup is paused")
        return await self.comms.contacts(self.session_for(fingerprint), query)

    async def list_photos(self, fingerprint: str, limit: object = 40) -> list[dict]:
        """Ask the phone for a bounded, scoped photo-shelf page. No path is trusted."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise ProtocolError("protocol.json", "photo limit must be 1..50")
        if not self.settings.files_enabled or not self.settings.feature_allowed("files"):
            raise SessionError("privacy.blocked", "photo sharing is disabled")
        session = self.session_for(fingerprint)
        if "photos.shelf" not in (session.peer.caps if session.peer else set()):
            raise SessionError("capability.denied", "the phone does not advertise photos.shelf")
        reply = await session.request(Msg.PHOTO_LIST, {"limit": limit}, timeout=15)
        items = validate_photo_items(reply.get("body") or {}, limit)
        self.emit("photos.listed", {"count": len(items), "fingerprint": fingerprint})
        return items

    async def webcam_status(self) -> dict:
        return await self.webcam.status()

    async def webcam_start(self, device: object) -> dict:
        try:
            return await self.webcam.start(device)
        except PeripheralError as exc:
            raise ProtocolError(exc.code, exc.message) from exc

    async def webcam_stop(self) -> dict:
        return await self.webcam.stop()

    async def probe_peripheral(self, kind: object) -> dict:
        if kind not in ("second_screen", "quick_share", "wifi_direct", "microphone"):
            raise ProtocolError("protocol.unsupported", "unknown peripheral probe")
        method = getattr(self.peripherals, str(kind))
        return await method()

    async def set_phone_dnd(self, fingerprint: str, enabled: object,
                            duration_s: object = 0) -> dict:
        """Ask the phone to change its own DND state; the phone keeps the restore timer."""
        if not isinstance(enabled, bool):
            raise ProtocolError("protocol.json", "enabled must be a boolean")
        duration = 0 if duration_s is None else duration_s
        if isinstance(duration, bool) or not isinstance(duration, int):
            raise ProtocolError("protocol.json", "duration_s must be an integer")
        return await self.remote_dnd.set_phone(self.session_for(fingerprint), enabled, duration)

    async def media_command(self, fingerprint: str, command: object) -> dict:
        """Send one allowlisted transport command to a paired phone."""
        if not self.settings.media_enabled or not self.settings.feature_allowed("media"):
            raise SessionError("privacy.blocked", "media control is disabled")
        action = normalize_media_command(command)
        session = self.session_for(fingerprint)
        if "media.control" not in (session.peer.caps if session.peer else set()):
            raise SessionError("capability.denied",
                               "the peer did not advertise media.control")
        reply = await session.request(Msg.MEDIA_COMMAND, {"command": action}, timeout=8)
        body = reply.get("body") or {}
        if not body.get("ok"):
            raise SessionError("capability.denied",
                               str(body.get("error") or "the phone rejected the media command"))
        return {"ok": True, "command": action}

    async def ping_device(self, fingerprint: str) -> dict:
        session = self.session_for(fingerprint)
        started = time.monotonic()
        await session.request(Msg.PING, {"ts": now_iso()}, timeout=5)
        rtt = (time.monotonic() - started) * 1000
        device = self.devices.get(fingerprint)
        if device:
            device.rtt_ms = round(rtt, 1)
        return {"ok": True, "rtt_ms": round(rtt, 1)}

    def revoke(self, fingerprint: str) -> dict:
        session = self.sessions.pop(fingerprint, None)
        self.cancel_reconnect(fingerprint)   # a revoked peer is never auto-reconnected
        revoked = self.trust.revoke(fingerprint)
        device = self.devices.get(fingerprint)
        if device:
            device.state = "revoked"
        if session:
            asyncio.create_task(session.close())
        self.emit("trust.revoked", {"fingerprint": fingerprint, "revoked": revoked})
        return {"revoked": revoked}

    def update_privacy(self, *, privacy_mode: bool | None = None,
                       clipboard_direction: str | None = None,
                       paused_features: list[str] | None = None) -> dict:
        if privacy_mode is not None:
            self.settings.privacy_mode = bool(privacy_mode)
        if clipboard_direction:
            if clipboard_direction not in ("off", "to_phone", "to_desktop", "both"):
                raise ProtocolError("protocol.json", "invalid clipboard direction")
            self.settings.clipboard_direction = clipboard_direction
        if paused_features is not None:
            if not isinstance(paused_features, list):
                raise ProtocolError("protocol.json", "paused_features must be a list")
            cleaned: list[str] = []
            for feature in paused_features:
                name = str(feature)[:32]
                if name not in PAUSABLE_FEATURES:
                    raise ProtocolError("protocol.unsupported",
                                        f"feature {name!r} cannot be paused")
                if name not in cleaned:
                    cleaned.append(name)
            self.settings.paused_features = cleaned
        self.settings.save()
        self.clipboard.status["direction"] = self.settings.clipboard_direction
        snapshot = self.snapshot()["privacy"]
        self.emit("privacy.changed", snapshot)
        return snapshot

    # ---------------------------------------------------------------- pairing helpers
    def pairing_payload(self) -> dict:
        # Pairing must not advertise loopback: a QR read on the phone would never reach this
        # desktop. Prefer the first real interface address and URL-encode IPv6/zone/name values.
        host = self.discovery._local_ip() if hasattr(self.discovery, "_local_ip") else ""
        from urllib.parse import quote

        query = f"fpr={quote(self.identity.fingerprint, safe='')}"
        if host:
            query += f"&host={quote(host, safe='')}"
        uri = (f"continuity://pair?{query}&port={self.port}"
               f"&name={quote(self.identity.name, safe='')}")
        result = {"uri": uri, "fingerprint": self.identity.fingerprint, "host": host,
                  "port": self.port, "name": self.identity.name, "qr_svg": None}
        try:
            import qrcode
            import qrcode.image.svg

            image = qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage)
            path = runtime_dir() / "pair-qr.svg"
            image.save(str(path))
            os.chmod(path, 0o600)
            result["qr_svg"] = str(path)
        except Exception as exc:  # noqa: BLE001 - QR is a convenience
            log.debug("QR generation failed: %s", exc)
        return result

    # ---------------------------------------------------------------- reporting
    def snapshot(self) -> dict:
        now = now_iso()
        privacy = {
            "privacy_mode": self.settings.privacy_mode,
            "clipboard_direction": self.settings.clipboard_direction,
            "clipboard_allow_sensitive": self.settings.clipboard_allow_sensitive,
            "paused_features": list(self.settings.paused_features),
            "notifications_enabled": self.settings.notifications_enabled,
            "notifications_include_sensitive": self.settings.notifications_include_sensitive,
            "files_enabled": self.settings.files_enabled,
            "files_auto_accept": self.settings.files_auto_accept,
            "media_enabled": self.settings.media_enabled,
            "history_enabled": self.settings.history_enabled,
            "history_retention_days": self.settings.history_retention_days,
            "adb_enabled": self.settings.adb_enabled,
            "shizuku_enabled": self.settings.shizuku_enabled,
            "input_enabled": self.settings.input_enabled,
            "notes_enabled": self.settings.notes_enabled,
            "sync_enabled": self.settings.sync_enabled,
        }
        return {
            "schema": "continuity.state/1",
            "updated": now,
            "dbus": self.dbus.status(),
            "daemon": {
                "version": __version__, "state": "running", "port": self.port,
                "uptime_s": round(time.time() - self.started_at, 1),
                "device": {"id": self.identity.device_id, "name": self.identity.name,
                           "fingerprint": self.identity.fingerprint},
                "capabilities": self.capabilities, "last_error": self.last_error,
            },
            "privacy": privacy,
            "devices": [d.public() for d in self.devices.values()],
            "trusted": [p.__dict__ for p in self.trust.active()],
            "transfers": [t.public() for t in self.transfers.transfers.values()],
            # Pending approval offers live here (not in ``transfers``): the desktop UI polls the
            # snapshot between events, so a request that arrives just before a subscribe must
            # still be visible (§ desktop pending-transfer UI).
            "pending_transfers": [
                {"transfer_id": transfer_id,
                 "id": transfer_id,
                 "name": entry[1].get("name", ""),
                 "size": entry[1].get("size", 0),
                 "peer": entry[1].get("peer", ""),
                 "peer_fingerprint": entry[1].get("peer_fingerprint", ""),
                 "expires_in_s": 60}
                for transfer_id, entry in list(self._pending_transfers.items())
                if isinstance(entry, tuple) and not entry[0].done()
            ],
            "reconnects": [state.public() for state in self.reconnects.values()],
            "clipboard": dict(self.clipboard.status),
            # Metadata-only local shelf (§5.O); newest first, already trimmed to retention.
            "activity": self.activity.snapshot(),
            "notifications": self.notifications.snapshot(),
            "dex": self.dex.status(),
            "network": self.network.cached(),
            "dnd": self.local_dnd.cached(),
            "audio": self.audio.cached(),
            "notes": {"enabled": self.settings.notes_enabled,
                      "items": self.notes.list()[:100]},
            "sync": self.sync.status(),
            "pending_sync": [
                {"run_id": run_id, "expires_in_s": 60,
                 "peer": entry[1].get("peer", ""),
                 "changes": entry[1].get("changes", 0),
                 "deletions": entry[1].get("deletions", []),
                 "requires_deletion_authorization":
                     entry[1].get("requires_deletion_authorization", False)}
                for run_id, entry in list(self._pending_syncs.items())
                if isinstance(entry, tuple) and not entry[0].done()
            ],
            "input": {"enabled": self.settings.input_enabled,
                      "ydotool": bool(self.input.tools.which("ydotool")),
                      "wtype": bool(self.input.tools.which("wtype")),
                      "tablet": self.input.tablet.status(),
                      "last": self.input.last},
            "webcam": self.webcam.cached(),
            "peripherals": self.peripherals.cached(),
            "metrics": dict(self.metrics),
            "pairing": {"pending": [
                {"fingerprint": fingerprint,
                 "sas": (entry[1].get("sas") if isinstance(entry, tuple) else None),
                 "device": (entry[1].get("device", {}) if isinstance(entry, tuple) else {})}
                for fingerprint, entry in self._pairing_requests.items()
            ]},
        }

    # ---------------------------------------------------------------- diagnostics
    def run_diagnostics(self, out_dir: Path | None = None) -> dict:
        report = self.diagnostics.run()
        paths = export_report(report, out_dir or state_dir() / "reports")
        self.emit("diagnostics.ready", {"report": report.to_dict(), "paths": paths})
        return {"report": report.to_dict(), "paths": paths}


def iso_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat()
