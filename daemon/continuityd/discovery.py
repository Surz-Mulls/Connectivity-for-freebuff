"""mDNS advertisement and browsing for the ``_continuity._tcp`` service.

Discovery is convenience, never trust. The TXT record advertises a friendly name and platform so the
UI can offer peers before connecting; the full certificate fingerprint is omitted unless
``discovery_broadcast_fingerprint`` is enabled. A peer is authenticated by the handshake pin
regardless of what mDNS claimed.

Endpoint refresh uses the opt-in fingerprint: an advertised address/port is only ever a *candidate*
for a peer whose fingerprint is already in the trust store, and the candidate is discarded the
moment the pinned TLS handshake fails to authenticate that exact fingerprint. An advertisement
without a fingerprint, with a different fingerprint, or with a malformed address/port can never
change a target or create trust.

A periodic browser drives the reconnect re-arm without a user-triggered ``discover`` command. It
runs slowly: an active connection or reconnect series browses every
:data:`DISCOVERY_ACTIVE_INTERVAL` seconds, an idle daemon every :data:`DISCOVERY_IDLE_INTERVAL`
seconds. Browsers are serialized and owned by one task handle, so a restart cannot leave a second
browser running.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .config import SERVICE_TYPE

log = logging.getLogger("continuityd.discovery")

#: Re-browse cadence while a session is connected or a bounded reconnect series is running.
DISCOVERY_ACTIVE_INTERVAL = 30.0
#: Re-browse cadence when nothing is connected and no reconnect series is running.
DISCOVERY_IDLE_INTERVAL = 120.0
#: How long one browse collects advertisements. Kept below the active interval.
DISCOVERY_BROWSE_TIMEOUT = 3.0


@dataclass
class DiscoveredPeer:
    name: str
    host: str
    port: int
    fingerprint: str = ""
    device_id: str = ""
    platform: str = ""
    addresses: list[str] = field(default_factory=list)

    def public(self) -> dict:
        return {"name": self.name, "host": self.host, "port": self.port,
                "fingerprint": self.fingerprint, "device_id": self.device_id,
                "platform": self.platform, "addresses": list(self.addresses)}


def _ipv4_addresses() -> list[str]:
    """Interface IPv4 addresses from the kernel, never from an internet route.

    Connecting a UDP socket to 8.8.8.8 was both an internet dependency and a single-interface
    answer: offline LANs returned loopback and multi-homed hosts advertised the wrong address.
    Linux exposes the interface list and address directly; other platforms use the resolver.
    """
    addresses: list[str] = []
    if sys.platform.startswith("linux"):
        import fcntl

        try:
            interfaces = socket.if_nameindex()
        except OSError:
            interfaces = []
        for _index, name in interfaces:
            request = struct.pack("256s", name.encode("utf-8")[:15])
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                try:
                    flags = struct.unpack("H", fcntl.ioctl(
                        sock.fileno(), 0x8913, request)[:2])[0]  # SIOCGIFFLAGS
                    if not flags & 0x1 or flags & 0x8:  # not UP, or LOOPBACK
                        continue
                    result = fcntl.ioctl(sock.fileno(), 0x8915, request)  # SIOCGIFADDR
                except OSError:
                    continue
            try:
                address = socket.inet_ntoa(result[20:24])
            except OSError:
                continue
            if address not in addresses:
                addresses.append(address)
    if not addresses:
        try:
            for entry in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                address = entry[4][0]
                if address not in addresses:
                    addresses.append(address)
        except OSError:
            pass
    return addresses


def _ipv6_addresses() -> list[str]:
    """IPv6 addresses from ``/proc/net/if_inet6`` with a zone for link-local addresses."""
    addresses: list[str] = []
    try:
        lines = Path("/proc/net/if_inet6").read_text().splitlines()
    except OSError:
        return addresses
    for line in lines:
        fields = line.split()
        if len(fields) < 6:
            continue
        raw, _index, _prefix, scope, _flags, name = fields[:6]
        if name == "lo":
            continue
        try:
            address = ipaddress.IPv6Address(int(raw, 16))
        except ValueError:
            continue
        if address.is_loopback or address.is_unspecified or address.is_multicast:
            continue
        text = address.compressed
        # A link-local address without its interface is not routable; keep the zone. mDNS
        # registration strips it below because the socket, not the address bytes, selects scope.
        if address.is_link_local:
            text = f"{text}%{name}"
        if text not in addresses:
            addresses.append(text)
    return addresses


def local_addresses() -> list[str]:
    """Every usable local interface address, IPv4 first, deduplicated.

    No address is invented: when the host has no non-loopback interface the list is empty and
    discovery refuses to advertise rather than publishing 127.0.0.1.
    """
    result: list[str] = []
    for value in [*_ipv4_addresses(), *_ipv6_addresses()]:
        host = value.partition("%")[0]
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            continue
        if address.is_loopback or address.is_unspecified or address.is_multicast:
            continue
        if value not in result:
            result.append(value)
    return result


def packed_addresses(addresses: list[str]) -> list[bytes]:
    """Convert interface literals to the packed form zeroconf registers.

    Link-local zones cannot be encoded in an mDNS AAAA record; the advertisement is bound to the
    chosen interface by zeroconf's socket. The zone remains available to the QR/deep-link path.
    """
    packed: list[bytes] = []
    for value in addresses:
        host = value.partition("%")[0]
        try:
            raw = socket.inet_pton(socket.AF_INET6 if ":" in host else socket.AF_INET, host)
        except OSError:
            continue
        if raw not in packed:
            packed.append(raw)
    return packed


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def decode_properties(properties) -> dict[str, str]:
    """Decode zeroconf TXT keys/values, which may be bytes, str or None."""
    return {_text(key): _text(value) for key, value in (properties or {}).items()}


def normalize_host(value) -> str | None:
    """Return a canonical IPv4/IPv6 literal, or None for anything that is not a bare address.

    mDNS never needs a host name here, so names, whitespace, empty strings, out-of-range octets and
    zone ids on IPv4 are all rejected instead of being handed to ``connect()``. IPv6 zone ids
    (``fe80::1%eth0``) are kept because link-local peers need them to route.
    """
    text = _text(value).strip()
    if not text or any(ch.isspace() for ch in text):
        return None
    if text.startswith("[") or text.endswith("]"):
        if not (text.startswith("[") and text.endswith("]")):
            return None
        text = text[1:-1]
    host, separator, zone = text.partition("%")
    if separator and (not zone or not zone.replace("_", "a").replace("-", "a").isalnum()):
        return None
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return None
    if address.version == 4:
        if separator:
            return None
        if address.is_unspecified:
            return None
        return address.compressed
    if address.is_unspecified:
        return None
    return f"{address.compressed}%{zone}" if separator else address.compressed


def normalize_port(value) -> int | None:
    """Return a usable TCP port, or None. Strings are accepted only when they are all digits."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        port = value
    elif isinstance(value, str) and value.strip().isdigit():
        port = int(value.strip())
    else:
        return None
    return port if 1 <= port <= 65535 else None


def normalize_fingerprint(value) -> str | None:
    """Return the lower-case 64-hex fingerprint, or None. Used as an exact identity match only."""
    text = _text(value).strip().lower()
    if len(text) != 64 or any(ch not in "0123456789abcdef" for ch in text):
        return None
    return text


def advertisement(peer) -> tuple[str, tuple[str, int] | None] | None:
    """Parse one discovery result into ``(fingerprint, candidate endpoint or None)``.

    ``None`` means the advertisement is unusable (no fingerprint, or a poisoned endpoint) and must
    be ignored entirely. An advertisement that names the fingerprint but carries no usable address
    returns ``(fingerprint, None)``; callers may then reuse a previously authenticated endpoint but
    never invent one from the advertisement.
    """
    if not isinstance(peer, dict):
        return None
    fingerprint = normalize_fingerprint(peer.get("fingerprint"))
    if fingerprint is None:
        return None
    host = None
    raw_host = peer.get("host")
    if isinstance(raw_host, str) and raw_host.strip():
        host = normalize_host(raw_host)
        if host is None:
            return None  # malformed address: fail closed, do not fall back to another field
    else:
        addresses = peer.get("addresses")
        if isinstance(addresses, (list, tuple)):
            for candidate in addresses:
                host = normalize_host(candidate)
                if host is not None:
                    break
    raw_port = peer.get("port")
    port = normalize_port(raw_port)
    if raw_port not in (None, "") and port is None:
        return None  # invalid port: fail closed
    if host is None:
        return fingerprint, None
    if port is None:
        return None
    return fingerprint, (host, port)


def peer_addresses(info) -> list[str]:
    """Return every usable address of a zeroconf ``ServiceInfo``, IPv4 and IPv6 alike.

    ``socket.inet_ntoa`` only understands 4-byte addresses and raises (or crashes the callback) on
    the 16-byte IPv6 form, which silently dropped IPv6-only peers. Prefer zeroconf's own parsers,
    then fall back to length-aware ``inet_ntop`` for fakes and older versions.
    """
    for method in ("parsed_scoped_addresses", "parsed_addresses"):
        parser = getattr(info, method, None)
        if callable(parser):
            try:
                addresses = [_text(value) for value in parser() if _text(value)]
            except Exception:  # noqa: BLE001 - malformed ServiceInfo must not break discovery
                continue
            if addresses:
                return addresses
    addresses = []
    for raw in getattr(info, "addresses", None) or []:
        try:
            if len(raw) == 4:
                addresses.append(socket.inet_ntop(socket.AF_INET, raw))
            elif len(raw) == 16:
                addresses.append(socket.inet_ntop(socket.AF_INET6, raw))
        except (OSError, TypeError, ValueError):
            continue
    return addresses


def peer_from_info(info, service_name: str) -> DiscoveredPeer | None:
    """Build a peer from a zeroconf ``ServiceInfo``; None when it has no usable port."""
    if info is None:
        return None
    try:
        port = int(getattr(info, "port", 0) or 0)
    except (TypeError, ValueError):
        return None
    if not 1 <= port <= 65535:
        return None
    properties = decode_properties(getattr(info, "properties", None))
    addresses: list[str] = []
    for raw in peer_addresses(info):
        address = normalize_host(raw)
        if address is not None and address not in addresses:
            addresses.append(address)
    return DiscoveredPeer(
        name=properties.get("name") or _text(service_name).split(".")[0],
        host=addresses[0] if addresses else "",
        port=port,
        fingerprint=properties.get("fp", ""),
        device_id=properties.get("id", ""),
        platform=properties.get("platform", ""),
        addresses=addresses,
    )


class PeerListener:
    """ServiceBrowser callback: record each resolved service once, without touching the event loop."""

    def __init__(self, found: dict[str, dict]):
        self.found = found

    def add_service(self, zc, service_type, name):  # noqa: N802 - zeroconf API
        try:
            info = zc.get_service_info(service_type, name, timeout=2000)
        except Exception:  # noqa: BLE001 - a bad advertisement must not break discovery
            log.debug("could not resolve %s", name, exc_info=True)
            return
        peer = peer_from_info(info, name)
        if peer is not None:
            self.found[name] = peer.public()

    def update_service(self, *args):  # noqa: D401 - zeroconf API
        return None

    def remove_service(self, *args):
        return None


class Discovery:
    """Wraps python-zeroconf; absent dependency degrades to manual pairing by address."""

    def __init__(self, identity, settings, emit: Callable[[str, dict], None] | None = None,
                 on_results: Callable[[list[dict]], None] | None = None,
                 interval_for: Callable[[], float] | None = None):
        self.identity = identity
        self.settings = settings
        self.emit = emit or (lambda event, data: None)
        self.on_results = on_results
        self.interval_for = interval_for or (lambda: DISCOVERY_IDLE_INTERVAL)
        self.zeroconf = None
        self.service_info = None
        self.browser = None
        self.available = False
        self._loop_task: asyncio.Task | None = None
        self._browse_lock = asyncio.Lock()

    def _local_ip(self) -> str:
        """Preferred QR address; scoped link-local endpoints require manual interface selection."""
        addresses = local_addresses()
        for address in addresses:
            if "%" not in address:
                return address
        return ""

    def txt_properties(self) -> dict[str, str]:
        """TXT record fields. The fingerprint is opt-in because mDNS is unauthenticated."""
        properties = {
            "id": self.identity.device_id,
            "name": self.identity.name,
            "platform": "linux",
            "proto": "1",
        }
        if self.settings.discovery_broadcast_fingerprint:
            properties["fp"] = self.identity.fingerprint
        return properties

    async def start(self, port: int) -> bool:
        # A restart (network change) must not leave the previous periodic browser running, and the
        # old Zeroconf instance must be closed: overwriting ``_azc`` leaked a live advertisement
        # socket and kept the stale address published.
        await self._stop_periodic()
        await self._close_zeroconf()
        if not self.settings.discovery_enabled:
            return False
        try:
            from zeroconf import ServiceInfo
            from zeroconf.asyncio import AsyncZeroconf
        except ImportError:
            log.warning("zeroconf not installed; discovery disabled")
            return False
        try:
            properties = self.txt_properties()
            addresses = packed_addresses(local_addresses())
            if not addresses:
                log.warning("no usable local interface; refusing to advertise loopback")
                return False
            info = ServiceInfo(
                SERVICE_TYPE,
                f"{self.identity.name}.{SERVICE_TYPE}",
                addresses=addresses,
                port=port,
                properties=properties,
            )
            self._azc = AsyncZeroconf()
            await self._azc.async_register_service(info)
            self.available = True
            self.port = port
            self.start_periodic()
            return True
        except Exception as exc:  # noqa: BLE001 - discovery must never break the daemon
            log.warning("mDNS advertisement failed: %s", exc)
            return False

    def _interval(self) -> float:
        try:
            return max(0.01, float(self.interval_for()))
        except Exception:  # noqa: BLE001 - a broken policy must not kill discovery
            log.debug("discovery interval provider failed", exc_info=True)
            return DISCOVERY_IDLE_INTERVAL

    def start_periodic(self) -> asyncio.Task | None:
        """Start the single periodic browse task, or return the one already running."""
        if not self.available:
            return None
        if self._loop_task is not None and not self._loop_task.done():
            return self._loop_task
        self._loop_task = asyncio.create_task(self._periodic_browse(),
                                              name="continuity-discovery")
        return self._loop_task

    async def _periodic_browse(self) -> None:
        while True:
            await asyncio.sleep(self._interval())
            if not self.available:
                continue
            try:
                await self.browse()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - a failed tick is retried on the next interval
                log.exception("periodic discovery failed")

    async def _stop_periodic(self) -> None:
        task, self._loop_task = self._loop_task, None
        if task is None:
            return
        if not task.done():
            task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:  # noqa: BLE001 - retrieve late errors so shutdown stays quiet
            log.debug("periodic discovery ended with an error", exc_info=True)

    async def _browse_once(self, timeout: float) -> list[dict]:
        """Collect advertisements for ``timeout`` seconds; no event or callback side effects."""
        if not self.available:
            return []
        from zeroconf import ServiceBrowser, Zeroconf

        found: dict[str, dict] = {}
        listener = PeerListener(found)
        # One browser at a time: a shutdown/restart or an IPC ``discover`` running while the
        # periodic tick fires must not create two unclosed Zeroconf instances.
        async with self._browse_lock:
            zc = Zeroconf()
            try:
                ServiceBrowser(zc, SERVICE_TYPE, listener)
                await asyncio.sleep(timeout)
            finally:
                zc.close()
        # zeroconf also reports our own advertisement; never offer this machine as a peer.
        own_id, own_fp = self.identity.device_id, self.identity.fingerprint
        return [p for p in found.values()
                if p.get("device_id") != own_id and p.get("fingerprint") != own_fp]

    async def browse(self, timeout: float = DISCOVERY_BROWSE_TIMEOUT) -> list[dict]:
        """One-shot browse; returns peers seen within ``timeout`` seconds."""
        if not self.available:
            return []
        peers = await self._browse_once(timeout)
        self.emit("discovery.results", {"peers": peers})
        if self.on_results is not None:
            try:
                self.on_results(peers)
            except Exception:  # noqa: BLE001 - discovery must never break the daemon
                log.exception("discovery result callback failed")
        return peers

    async def _close_zeroconf(self) -> None:
        azc, self._azc = getattr(self, "_azc", None), None
        if azc is None:
            return
        try:
            await azc.async_unregister_all_services()
            await azc.async_close()
        except Exception:  # noqa: BLE001 - shutdown must never raise
            log.debug("closing zeroconf failed", exc_info=True)

    async def stop(self) -> None:
        await self._stop_periodic()
        await self._close_zeroconf()
        self.available = False
