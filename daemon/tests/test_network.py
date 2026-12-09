"""Network-assistant tests: metadata only, explicit activation, USB-tether detection.

No NetworkManager, `nmcli` or USB device is needed. The tests use a fake runner for the parser and
one real, temporary executable for the subprocess path so argument handling and exit codes are
exercised rather than mocked away.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from continuityd.network import NetworkAssistant, NetworkError, split_nmcli_line


PROFILES = "\n".join([
    "Home Wi-Fi:11111111-1111-4111-8111-111111111111:802-11-wireless",
    "Phone hotspot\\: Mi 12:22222222-2222-4222-8222-222222222222:802-11-wireless",
    "Wired:33333333-3333-4333-8333-333333333333:802-3-ethernet",
    "Other:44444444-4444-4444-8444-444444444444:wireguard",
]) + "\n"

DEVICES = "\n".join([
    "wlan0:wifi:connected:Home Wi-Fi",
    "eth0:ethernet:connected:Wired",
]) + "\n"


def fake_runner(outputs, calls):
    async def runner(argv):
        calls.append(argv)
        if "device" in argv and "status" in argv:
            return 0, DEVICES
        if "connection" in argv and "show" in argv:
            return 0, PROFILES
        return 1, "unexpected argv"

    return runner


def test_split_nmcli_escapes():
    assert split_nmcli_line("a\\:b:c") == ["a:b", "c"]
    assert split_nmcli_line("plain:two") == ["plain", "two"]


def test_status_lists_metadata_only_and_never_secrets():
    calls: list[list[str]] = []
    assistant = NetworkAssistant(which=lambda _: "/usr/bin/nmcli",
                                 runner=fake_runner(None, calls))
    status = asyncio.run(assistant.status())
    assert status["manager"]["available"] is True
    # Unsupported types are hidden; escaped names survive.
    assert [p["name"] for p in status["profiles"]] == ["Home Wi-Fi", "Phone hotspot: Mi 12",
                                                       "Wired"]
    assert status["profiles"][0]["active"] is True
    # No command may request secrets.
    joined = " ".join(" ".join(call) for call in calls)
    assert "--show-secrets" not in joined
    assert "password" not in joined.lower()
    assert "psk" not in joined.lower()
    # The returned status itself is metadata-only: no keys, PSKs or passwords.
    assert "psk" not in str(status).lower()
    assert "password" not in str(status).lower()
    assert "key=" not in str(status).lower()


def test_missing_nmcli_is_reported_not_faked():
    assistant = NetworkAssistant(which=lambda _: None)
    status = asyncio.run(assistant.status())
    assert status["manager"]["available"] is False
    assert "nmcli" in status["manager"]["reason"]


def test_activate_validates_uuid_and_type_before_running():
    calls: list[list[str]] = []
    assistant = NetworkAssistant(which=lambda _: "/usr/bin/nmcli",
                                 runner=fake_runner(None, calls))

    async def runner(argv):
        calls.append(argv)
        if "device" in argv:
            return 0, DEVICES
        if "connection" in argv and "show" in argv:
            return 0, PROFILES
        return 0, "Connection successfully activated"

    assistant._runner = runner
    result = asyncio.run(assistant.activate("22222222-2222-4222-8222-222222222222"))
    assert result["ok"] is True
    assert result["name"] == "Phone hotspot: Mi 12"
    assert calls[-1][-4:] == ["connection", "up", "uuid",
                              "22222222-2222-4222-8222-222222222222"]

    # Unknown UUID, malformed UUID and a non-Wi-Fi profile never reach nmcli.
    before = len(calls)
    for bad in ("99999999-9999-4999-8999-999999999999", "not-a-uuid",
                "33333333-3333-4333-8333-333333333333"):
        with pytest.raises(NetworkError):
            asyncio.run(assistant.activate(bad))
    # The malformed UUID is refused before any command; the unknown and non-Wi-Fi UUIDs each
    # refresh the two metadata queries and never reach activation.
    assert len(calls) == before + 4


def test_activate_surfaces_nmcli_failure_without_secrets():
    async def runner(argv):
        if "device" in argv:
            return 0, DEVICES
        if "connection" in argv and "show" in argv:
            return 0, PROFILES
        return 4, "Error: failed to activate connection"

    assistant = NetworkAssistant(which=lambda _: "/usr/bin/nmcli", runner=runner)
    with pytest.raises(NetworkError) as exc:
        asyncio.run(assistant.activate("11111111-1111-4111-8111-111111111111"))
    assert "failed to activate" in str(exc.value)
    assert "psk" not in str(exc.value).lower()


def test_tether_detection_uses_sysfs_driver_not_a_fixed_name(tmp_path: Path):
    net = tmp_path / "class" / "net"
    for name, driver, state in (("usb0", "rndis_host", "up"),
                                ("enp0s20u1", "cdc_ncm", "down"),
                                ("wlan0", "iwlwifi", "up")):
        device = net / name / "device"
        device.mkdir(parents=True)
        (device / "uevent").write_text(f"DRIVER={driver}\nINTERFACE=1\n")
        (net / name / "operstate").write_text(state + "\n")
    assistant = NetworkAssistant(which=lambda _: None, sysfs_root=tmp_path)
    status = asyncio.run(assistant.status())
    interfaces = {item["interface"]: item for item in status["usb_tether"]}
    assert set(interfaces) == {"usb0", "enp0s20u1"}
    assert interfaces["usb0"]["driver"] == "rndis_host"
    assert interfaces["usb0"]["state"] == "up"
    assert "not proof of an internet route" in interfaces["usb0"]["detail"]
    assert "wlan0" not in interfaces


def test_real_subprocess_uses_argument_array(tmp_path: Path):
    record = tmp_path / "argv.txt"
    tool = tmp_path / "nmcli"
    tool.write_text(
        "#!/usr/bin/env bash\n"
        f"printf '%s\\n' \"$@\" >> '{record}'\n"
        "case \"$*\" in\n"
        "  *'device status'*) printf 'wlan0:wifi:connected:Home \\\\: guest\\n' ;;\n"
        "  *'connection show'*) printf 'Home \\\\: guest:11111111-1111-4111-8111-111111111111:"
        "802-11-wireless\\n' ;;\n"
        "  *'connection up'*) printf 'Connection successfully activated\\n' ;;\n"
        "  *) exit 9 ;;\n"
        "esac\n"
    )
    tool.chmod(0o755)
    assistant = NetworkAssistant(which=lambda _: str(tool))
    status = asyncio.run(assistant.status())
    assert status["profiles"][0]["name"] == "Home : guest"
    result = asyncio.run(assistant.activate("11111111-1111-4111-8111-111111111111"))
    assert result["ok"] is True
    recorded = record.read_text().splitlines()
    assert "uuid" in recorded
    assert "11111111-1111-4111-8111-111111111111" in recorded
