"""mDNS TXT privacy: no certificate fingerprint unless the user opts in."""

from __future__ import annotations

from types import SimpleNamespace

from continuityd import discovery as discovery_module
from continuityd.discovery import Discovery, local_addresses, packed_addresses


class _Identity:
    device_id = "device-1234"
    fingerprint = "a" * 64
    name = "laptop"


def _discovery(*, broadcast: bool) -> Discovery:
    settings = SimpleNamespace(
        discovery_enabled=True,
        discovery_broadcast_fingerprint=broadcast,
    )
    return Discovery(_Identity(), settings)


def test_txt_record_hides_fingerprint_by_default():
    properties = _discovery(broadcast=False).txt_properties()
    assert "fp" not in properties
    assert properties["id"] == "device-1234"
    assert properties["name"] == "laptop"
    assert properties["platform"] == "linux"


def test_txt_record_includes_fingerprint_only_when_enabled():
    properties = _discovery(broadcast=True).txt_properties()
    assert properties["fp"] == "a" * 64


def test_local_addresses_never_fall_back_to_loopback_or_a_public_route(monkeypatch):
    monkeypatch.setattr(discovery_module, "_ipv4_addresses", lambda: ["127.0.0.1", "192.0.2.7"])
    monkeypatch.setattr(discovery_module, "_ipv6_addresses",
                        lambda: ["::1", "2001:db8::7", "fe80::7%eth0"])
    addresses = local_addresses()
    assert addresses == ["192.0.2.7", "2001:db8::7", "fe80::7%eth0"]
    assert not any(value.startswith("127.") or value == "::1" for value in addresses)
    # The preferred pairing address is a real interface address, not 127.0.0.1.
    assert _discovery(broadcast=False)._local_ip() == "192.0.2.7"


def test_packed_addresses_supports_dual_stack_and_zones():
    packed = packed_addresses(["192.0.2.7", "2001:db8::7", "fe80::7%eth0", "bad"])
    assert len(packed) == 3
    assert all(isinstance(value, bytes) for value in packed)


async def test_advertisement_uses_all_interface_addresses(monkeypatch, tmp_path):
    captured = {}

    class FakeInfo:
        def __init__(self, *args, **kwargs):
            captured.update(kwargs)

    class FakeZeroconf:
        async def async_register_service(self, info):
            return None

        async def async_unregister_all_services(self):
            return None

        async def async_close(self):
            return None

    import zeroconf
    import zeroconf.asyncio
    monkeypatch.setattr(zeroconf, "ServiceInfo", FakeInfo)
    monkeypatch.setattr(zeroconf.asyncio, "AsyncZeroconf", FakeZeroconf)
    monkeypatch.setattr(discovery_module, "local_addresses",
                        lambda: ["192.0.2.9", "2001:db8::9"])
    discovery = _discovery(broadcast=False)
    assert await discovery.start(4321) is True
    assert captured["port"] == 4321
    assert len(captured["addresses"]) == 2
    assert b"\xc0\x00\x02\x09" in captured["addresses"]
    await discovery.stop()


async def test_no_interface_refuses_to_register(monkeypatch):
    class FakeZeroconf:
        async def async_close(self):
            return None

    import zeroconf.asyncio
    monkeypatch.setattr(zeroconf.asyncio, "AsyncZeroconf", FakeZeroconf)
    monkeypatch.setattr(discovery_module, "local_addresses", lambda: [])
    discovery = _discovery(broadcast=False)
    assert await discovery.start(4321) is False
    assert discovery.available is False


def test_qr_address_skips_scoped_link_local(monkeypatch):
    monkeypatch.setattr(discovery_module, "local_addresses",
                        lambda: ["fe80::7%wlan0", "2001:db8::7"])
    assert _discovery(broadcast=False)._local_ip() == "2001:db8::7"


def test_qr_address_is_empty_when_only_scoped_link_local(monkeypatch):
    monkeypatch.setattr(discovery_module, "local_addresses",
                        lambda: ["fe80::7%wlan0"])
    assert _discovery(broadcast=False)._local_ip() == ""
