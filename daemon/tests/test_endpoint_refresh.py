"""Trusted endpoint refresh: a trusted peer's new address is only a candidate.

These tests prove the trust model, not just the happy path: mDNS can move a target only for an
exact fingerprint already in the trust store, the pinned TLS handshake is the only thing that can
mark the peer connected or update the remembered endpoint, and a failed candidate falls back.
"""

from __future__ import annotations

import asyncio
import socket

import pytest

from continuityd.config import Settings
from continuityd.core import DeviceManager, ReconnectPolicy, ReconnectState
from continuityd.discovery import (
    DiscoveredPeer,
    advertisement,
    normalize_host,
    normalize_port,
    peer_from_info,
)
from continuityd.identity import Identity
from continuityd.session import Session, SessionError, advertised_capabilities, start_server
from continuityd.trust import TrustStore, TrustedPeer

FINGERPRINT = "f" * 64


# ---------------------------------------------------------------- fixtures and helpers
class _Manager:
    """A DeviceManager without sockets or services, for the reconnect logic."""

    def __init__(self, tmp_path):
        self.events: list[tuple[str, dict]] = []
        settings = Settings(receive_dir=str(tmp_path / "inbox"), device_name="test",
                            discovery_enabled=False)
        manager = DeviceManager.__new__(DeviceManager)
        manager.settings = settings
        manager.identity = Identity.load_or_create(tmp_path / "desktop", "desktop")
        manager.trust = TrustStore.load(tmp_path / "trust.json")
        manager.trust.peers.append(TrustedPeer(fingerprint=FINGERPRINT, device_id="phone-1",
                                               name="phone", paired_at="2020-01-01"))
        manager.capabilities = advertised_capabilities(settings)
        manager.reconnects = {}
        manager.devices = {}
        manager.sessions = {}
        manager.metrics = {"connections_total": 0, "messages_in": 0, "messages_out": 0,
                           "bytes_in": 0, "bytes_out": 0}
        manager.reconnect_policy = ReconnectPolicy(base=0.01, max_delay=0.02, max_attempts=2)
        manager._pairing_requests = {}
        manager._pending_transfers = {}
        manager.last_error = ""
        manager.recent_failures = []
        manager.emit = lambda event, data=None: self.events.append((event, data))
        self.manager = manager

    def fake_connect(self, attempts: list[tuple[str, int, str | None]]):
        manager = self.manager

        async def connect(host, port, expected_fingerprint=None, timeout=15.0):
            attempts.append((host, port, expected_fingerprint))
            manager._record_reconnect_target(expected_fingerprint, host, port)
            return {"fingerprint": expected_fingerprint, "trusted": True}

        return connect

    async def close_sessions(self):
        for session in list(self.manager.sessions.values()):
            await session.close()
        await asyncio.sleep(0.05)
        for fingerprint in list(self.manager.reconnects):
            self.manager.cancel_reconnect(fingerprint)


class _Server:
    """A real loopback TLS server session with its own identity."""

    def __init__(self, tmp_path):
        self.identity = Identity.load_or_create(tmp_path / "server", "phone")
        self.settings = Settings.load(tmp_path / "server-settings.json", device_name="phone")
        self.settings.receive_dir = str(tmp_path / "server-recv")
        self.trust = TrustStore.load(tmp_path / "server-trust.json")
        self.sessions: list[Session] = []

    async def __aenter__(self):
        self.server = await start_server(self._handle, self.identity, host="127.0.0.1", port=0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def _handle(self, reader, writer):
        session = Session(identity=self.identity, trust=self.trust, settings=self.settings)
        self.sessions.append(session)
        await session.run(reader, writer)

    async def __aexit__(self, *exc):
        for session in self.sessions:
            await session.close()
        self.server.close()
        await self.server.wait_closed()


def _unused_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _state(host: str = "192.168.1.10", port: int = 47820) -> ReconnectState:
    return ReconnectState(fingerprint=FINGERPRINT, host=host, port=port,
                          verified_host=host, verified_port=port)


# ---------------------------------------------------------------- endpoint parsing
def test_endpoint_parser_accepts_ipv4_and_ipv6_and_rejects_malformed_values():
    assert normalize_host("192.168.1.44") == "192.168.1.44"
    assert normalize_host("2001:db8::7") == "2001:db8::7"
    assert normalize_host("[2001:db8::7]") == "2001:db8::7"
    assert normalize_host("fe80::1%eth0") == "fe80::1%eth0"
    for bad in ("", "   ", "phone.local", "192.168.1.999", "1.2.3", "2001:db8 ::7",
                "192.168.1.44%eth0", "0.0.0.0", "::", "[2001:db8::7", "2001:db8::7%",
                "host:1234"):
        assert normalize_host(bad) is None, bad
    assert normalize_port(47820) == 47820
    assert normalize_port("47820") == 47820
    for bad in (0, -1, 65536, "abc", "47820x", "", None, True, 47820.5):
        assert normalize_port(bad) is None, bad


def test_advertisement_rejects_a_poisoned_endpoint_instead_of_falling_back():
    assert advertisement({"fingerprint": FINGERPRINT, "host": "192.168.1.44",
                          "port": 47820}) == (FINGERPRINT, ("192.168.1.44", 47820))
    # fingerprint only: no endpoint may be invented from another field
    assert advertisement({"fingerprint": FINGERPRINT}) == (FINGERPRINT, None)
    for bad in ({"fingerprint": FINGERPRINT, "host": "not-an-ip", "port": 47820},
                {"fingerprint": FINGERPRINT, "host": "192.168.1.44", "port": 0},
                {"fingerprint": FINGERPRINT, "host": "192.168.1.44", "port": 70000},
                {"fingerprint": FINGERPRINT, "host": "192.168.1.44", "port": "abc"},
                {"fingerprint": "", "host": "192.168.1.44", "port": 47820},
                {"fingerprint": "f" * 63, "host": "192.168.1.44", "port": 47820},
                {"fingerprint": "z" * 64, "host": "192.168.1.44", "port": 47820},
                {"host": "192.168.1.44", "port": 47820},
                "not-a-dict"):
        assert advertisement(bad) is None, bad


def test_service_info_keeps_every_valid_address_family():
    class Info:
        properties = {b"name": b"phone", b"id": b"d", b"fp": FINGERPRINT.encode()}
        addresses = [socket.inet_pton(socket.AF_INET, "192.168.1.44"),
                     socket.inet_pton(socket.AF_INET6, "2001:db8::7")]
        port = 47820

    peer = peer_from_info(Info(), "phone._continuity._tcp.local.")
    assert peer is not None
    assert peer.host == "192.168.1.44"
    assert peer.addresses == ["192.168.1.44", "2001:db8::7"]
    assert peer.fingerprint == FINGERPRINT
    assert peer.public()["addresses"] == ["192.168.1.44", "2001:db8::7"]


def test_discovered_peer_public_shape_is_unchanged_for_old_consumers():
    peer = DiscoveredPeer(name="phone", host="192.168.1.44", port=47820,
                          fingerprint=FINGERPRINT)
    assert peer.public() == {"name": "phone", "host": "192.168.1.44", "port": 47820,
                             "fingerprint": FINGERPRINT, "device_id": "", "platform": "",
                             "addresses": []}


# ---------------------------------------------------------------- refresh decisions
@pytest.mark.asyncio
async def test_trusted_peer_at_the_same_address_rearms_exactly_one_loop(tmp_path, monkeypatch):
    bench = _Manager(tmp_path)
    manager = bench.manager
    state = _state()
    manager.reconnects[FINGERPRINT] = state
    attempts: list[tuple[str, int, str | None]] = []
    monkeypatch.setattr(manager, "connect", bench.fake_connect(attempts))

    manager.on_discovered_peers([{"fingerprint": FINGERPRINT, "host": "192.168.1.10",
                                  "port": 47820}])
    assert (state.host, state.port) == ("192.168.1.10", 47820)
    assert state.endpoint_verified is True
    assert not [event for event, _ in bench.events if event == "reconnect.endpoint_updated"]
    assert state.task is not None
    await asyncio.wait_for(state.task, 2)
    assert attempts == [("192.168.1.10", 47820, FINGERPRINT)]


@pytest.mark.asyncio
async def test_trusted_peer_with_a_new_ipv4_address_moves_the_candidate(tmp_path, monkeypatch):
    bench = _Manager(tmp_path)
    manager = bench.manager
    state = _state()
    manager.reconnects[FINGERPRINT] = state
    attempts: list[tuple[str, int, str | None]] = []
    monkeypatch.setattr(manager, "connect", bench.fake_connect(attempts))

    manager.on_discovered_peers([{"fingerprint": FINGERPRINT, "host": "192.168.1.44",
                                  "port": 47820}])
    assert (state.host, state.port) == ("192.168.1.44", 47820)
    assert state.endpoint_verified is False        # candidate only, not authenticated yet
    assert state.candidate_source == "discovery"
    await asyncio.wait_for(state.task, 2)
    assert attempts == [("192.168.1.44", 47820, FINGERPRINT)]
    # the pinned connection succeeded, so the remembered endpoint is now authenticated
    assert state.endpoint_verified is True
    assert (state.verified_host, state.verified_port) == ("192.168.1.44", 47820)


@pytest.mark.asyncio
async def test_trusted_peer_with_a_new_ipv6_address_moves_the_candidate(tmp_path, monkeypatch):
    bench = _Manager(tmp_path)
    manager = bench.manager
    state = _state()
    manager.reconnects[FINGERPRINT] = state
    attempts: list[tuple[str, int, str | None]] = []
    monkeypatch.setattr(manager, "connect", bench.fake_connect(attempts))

    manager.on_discovered_peers([{"fingerprint": FINGERPRINT, "host": "2001:db8::7",
                                  "port": 47820, "addresses": ["2001:db8::7"]}])
    assert state.host == "2001:db8::7"
    assert state.endpoint_verified is False
    await asyncio.wait_for(state.task, 2)
    assert attempts == [("2001:db8::7", 47820, FINGERPRINT)]


@pytest.mark.asyncio
async def test_trusted_peer_with_a_new_port_moves_the_candidate(tmp_path, monkeypatch):
    bench = _Manager(tmp_path)
    manager = bench.manager
    state = _state()
    manager.reconnects[FINGERPRINT] = state
    attempts: list[tuple[str, int, str | None]] = []
    monkeypatch.setattr(manager, "connect", bench.fake_connect(attempts))

    manager.on_discovered_peers([{"fingerprint": FINGERPRINT, "host": "192.168.1.10",
                                  "port": 50123}])
    assert (state.host, state.port) == ("192.168.1.10", 50123)
    await asyncio.wait_for(state.task, 2)
    assert attempts == [("192.168.1.10", 50123, FINGERPRINT)]


@pytest.mark.asyncio
async def test_advertised_fingerprint_mismatch_never_moves_a_target(tmp_path, monkeypatch):
    bench = _Manager(tmp_path)
    manager = bench.manager
    state = _state()
    manager.reconnects[FINGERPRINT] = state
    attempts: list[tuple[str, int, str | None]] = []
    monkeypatch.setattr(manager, "connect", bench.fake_connect(attempts))
    # Same friendly name and device id, different certificate: still a different identity.
    impostor = "a" * 64

    manager.on_discovered_peers([{"fingerprint": impostor, "host": "192.168.1.99",
                                  "port": 47820, "name": "phone", "device_id": "phone-1"}])
    assert (state.host, state.port) == ("192.168.1.10", 47820)
    assert state.task is None
    assert attempts == []
    assert impostor not in manager.trust.peers[0].fingerprint


@pytest.mark.asyncio
async def test_revoked_peer_is_never_refreshed_or_connected(tmp_path, monkeypatch):
    bench = _Manager(tmp_path)
    manager = bench.manager
    manager.trust.peers[0].revoked = True
    state = _state()
    manager.reconnects[FINGERPRINT] = state
    attempts: list[tuple[str, int, str | None]] = []
    monkeypatch.setattr(manager, "connect", bench.fake_connect(attempts))

    manager.on_discovered_peers([{"fingerprint": FINGERPRINT, "host": "192.168.1.44",
                                  "port": 47820}])
    assert (state.host, state.port) == ("192.168.1.10", 47820)
    assert state.task is None
    assert attempts == []


@pytest.mark.asyncio
async def test_unknown_peer_is_never_connected_from_discovery(tmp_path, monkeypatch):
    bench = _Manager(tmp_path)
    manager = bench.manager
    manager.trust.peers.clear()
    attempts: list[tuple[str, int, str | None]] = []
    monkeypatch.setattr(manager, "connect", bench.fake_connect(attempts))

    manager.on_discovered_peers([{"fingerprint": FINGERPRINT, "host": "192.168.1.44",
                                  "port": 47820}])
    assert manager.reconnects == {}
    assert attempts == []


@pytest.mark.asyncio
@pytest.mark.parametrize("peer", [
    {"host": "192.168.1.999", "port": 47820},
    {"host": "phone.local", "port": 47820},
    {"host": "192.168.1.44", "port": 0},
    {"host": "192.168.1.44", "port": 70000},
    {"host": "192.168.1.44", "port": "not-a-port"},
    {"host": "192.168.1.44"},
])
async def test_advertisement_with_an_invalid_endpoint_changes_nothing(tmp_path, monkeypatch, peer):
    bench = _Manager(tmp_path)
    manager = bench.manager
    state = _state()
    manager.reconnects[FINGERPRINT] = state
    attempts: list[tuple[str, int, str | None]] = []
    monkeypatch.setattr(manager, "connect", bench.fake_connect(attempts))

    manager.on_discovered_peers([{"fingerprint": FINGERPRINT, **peer}])
    assert (state.host, state.port) == ("192.168.1.10", 47820)
    assert state.task is None
    assert attempts == []


@pytest.mark.asyncio
async def test_concurrent_advertisements_start_exactly_one_reconnect_loop(tmp_path, monkeypatch):
    bench = _Manager(tmp_path)
    manager = bench.manager
    state = _state()
    manager.reconnects[FINGERPRINT] = state
    started: list[str] = []

    async def fake_loop(state_, reason):
        started.append(reason)
        await asyncio.sleep(0.05)

    monkeypatch.setattr(manager, "_reconnect_loop", fake_loop)
    adverts = [
        [{"fingerprint": FINGERPRINT, "host": "192.168.1.44", "port": 47820}],
        [{"fingerprint": FINGERPRINT, "host": "192.168.1.45", "port": 47820}],
        [{"fingerprint": FINGERPRINT, "host": "192.168.1.46", "port": 47820}],
    ]
    async def deliver(batch):
        manager.on_discovered_peers(batch)

    # Three browse results delivered in the same loop turn, then a repeated advertisement.
    await asyncio.gather(*[deliver(batch) for batch in adverts])
    manager.on_discovered_peers(adverts[0])
    assert len(started) == 1
    assert sum(1 for s in manager.reconnects.values()
               if s.task is not None and not s.task.done()) == 1
    # the last advertisement wins as the candidate, and it is still unverified
    assert state.host in {"192.168.1.44", "192.168.1.45", "192.168.1.46"}
    assert state.endpoint_verified is False
    await asyncio.gather(*[s.task for s in manager.reconnects.values() if s.task])


@pytest.mark.asyncio
async def test_trusted_peer_without_a_remembered_target_can_use_a_discovered_candidate(
        tmp_path, monkeypatch):
    bench = _Manager(tmp_path)
    manager = bench.manager
    attempts: list[tuple[str, int, str | None]] = []
    monkeypatch.setattr(manager, "connect", bench.fake_connect(attempts))

    manager.on_discovered_peers([{"fingerprint": FINGERPRINT, "host": "192.168.1.44",
                                  "port": 47820}])
    state = manager.reconnects[FINGERPRINT]
    assert (state.host, state.port) == ("192.168.1.44", 47820)
    assert state.endpoint_verified is False
    await asyncio.wait_for(state.task, 2)
    assert attempts == [("192.168.1.44", 47820, FINGERPRINT)]


# ---------------------------------------------------------------- real pinned TLS
@pytest.mark.asyncio
async def test_pinned_handshake_rejects_a_server_with_the_wrong_fingerprint(tmp_path):
    bench = _Manager(tmp_path)
    manager = bench.manager
    wrong = "b" * 64
    manager.trust.add(wrong, "phone", "phone", "android")
    async with _Server(tmp_path) as server:
        with pytest.raises(SessionError) as excinfo:
            await manager.connect("127.0.0.1", server.port, expected_fingerprint=wrong)
        assert excinfo.value.code == "identity.mismatch"
    assert manager.devices == {}
    assert manager.sessions == {}
    assert manager.reconnects == {}


@pytest.mark.asyncio
async def test_failed_candidate_does_not_mark_the_peer_connected(tmp_path):
    bench = _Manager(tmp_path)
    manager = bench.manager
    dead_port = _unused_port()
    state = ReconnectState(fingerprint=FINGERPRINT, host="127.0.0.1", port=dead_port,
                           verified_host="127.0.0.1", verified_port=1,
                           endpoint_verified=False, candidate_source="discovery")
    manager.reconnects[FINGERPRINT] = state
    state.task = asyncio.create_task(manager._reconnect_loop(state, "test"))
    await asyncio.wait_for(state.task, 3)
    assert manager.devices == {}
    assert manager.sessions == {}
    assert state.state == "offline"
    # the dead candidate never proved the identity, so the pinned endpoint is used again
    assert state.endpoint_verified is True
    assert (state.host, state.port) == ("127.0.0.1", 1)
    assert any(event == "reconnect.endpoint_rejected" for event, _ in bench.events)


@pytest.mark.asyncio
async def test_successful_pinned_connection_updates_the_remembered_endpoint(tmp_path):
    bench = _Manager(tmp_path)
    manager = bench.manager
    async with _Server(tmp_path) as server:
        server.trust.add(manager.identity.fingerprint, "desktop-1", "desktop", "linux")
        fingerprint = server.identity.fingerprint
        manager.trust.add(fingerprint, "phone-2", "phone", "android")
        state = ReconnectState(fingerprint=fingerprint, host="127.0.0.1", port=1,
                               verified_host="127.0.0.1", verified_port=1)
        manager.reconnects[fingerprint] = state

        manager.on_discovered_peers([{"fingerprint": fingerprint, "host": "127.0.0.1",
                                      "port": server.port}])
        assert (state.host, state.port) == ("127.0.0.1", server.port)
        assert state.endpoint_verified is False
        await asyncio.wait_for(state.task, 10)

        assert state.state == "idle"
        assert state.endpoint_verified is True
        assert (state.verified_host, state.verified_port) == ("127.0.0.1", server.port)
        assert manager.devices[fingerprint].state == "connected"
        assert fingerprint in manager.sessions
        await bench.close_sessions()
