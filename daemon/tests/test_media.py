"""Media metadata/control: strict validation, capability truth and command routing.

Before this pass the daemon advertised neither media capability and every command was a permanent
``capability.denied``; the Android side had a matching stub. These tests cover the daemon half that
can be exercised without a phone: state validation, per-device attribution, the command allowlist,
privacy pausing and the capability set.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from continuityd.config import Settings
from continuityd.core import DeviceManager
from continuityd.media import ALLOWED_MEDIA_COMMANDS, normalize_command, normalize_state
from continuityd.protocol import ProtocolError
from continuityd.session import SessionError, advertised_capabilities


def make_settings(tmp_path: Path, **overrides) -> Settings:
    settings = Settings.load(tmp_path / "settings.json")
    settings.receive_dir = str(tmp_path / "received")
    for key, value in overrides.items():
        setattr(settings, key, value)
    Path(settings.receive_dir).mkdir(parents=True, exist_ok=True)
    return settings


def manager(tmp_path: Path, **overrides) -> DeviceManager:
    instance = DeviceManager.__new__(DeviceManager)
    instance.settings = make_settings(tmp_path, **overrides)
    instance.devices = {}
    instance.sessions = {}
    instance.metrics = {"messages_in": 0}
    instance.emit = lambda *args, **kwargs: None
    return instance


def phone(manager: DeviceManager, fingerprint: str = "f" * 64):
    peer = SimpleNamespace(fingerprint=fingerprint, caps={"media.control"}, name="phone",
                           device={"id": "phone-id", "platform": "android",
                                   "app_version": "0.1.0"})
    manager.devices[fingerprint] = SimpleNamespace(
        fingerprint=fingerprint, media=None, battery=None, public=lambda: {})
    session = SimpleNamespace(peer=peer, trusted=True, failure=None)
    return session, peer


# ---------------------------------------------------------------- validation
def test_state_validation_accepts_and_bounds_metadata():
    state = normalize_state({
        "app": "com.spotify.music", "playing": True, "title": "  Song  ",
        "artist": "Artist", "album": "Album", "duration_ms": 200_000,
        "position_ms": 90_000, "actions": ["play", "pause", "shell"],
    })
    assert state["title"] == "Song"
    assert state["duration_ms"] == 200_000 and state["position_ms"] == 90_000
    assert state["actions"] == ["play", "pause"]  # unknown commands are filtered, not executed
    assert normalize_state({"app": "x", "playing": False, "position_ms": 999,
                            "duration_ms": 500})["position_ms"] == 500


@pytest.mark.parametrize("body", [
    {}, {"app": "", "playing": True}, {"app": "x"}, {"app": "x", "playing": "yes"},
    {"app": "x", "playing": True, "title": 4},
    {"app": "x", "playing": True, "position_ms": -1},
    {"app": "x", "playing": True, "position_ms": 24 * 3600 * 1000 + 1},
    {"app": "x", "playing": True, "actions": "play"},
    {"app": "a" * 65, "playing": True},
])
def test_state_validation_rejects_malformed_bodies(body):
    with pytest.raises(ProtocolError):
        normalize_state(body)


def test_command_allowlist_is_exact():
    for command in ALLOWED_MEDIA_COMMANDS:
        assert normalize_command(command) == command
    for command in ("shell", "play; rm -rf /", "", None, 1):
        with pytest.raises(ProtocolError) as excinfo:
            normalize_command(command)
        assert excinfo.value.code == "protocol.unsupported"


# ---------------------------------------------------------------- device state
def test_media_state_is_attributed_to_the_peer(tmp_path):
    manager_instance = manager(tmp_path)
    session, _device = phone(manager_instance)
    manager_instance._update_media(session, {"app": "com.app", "playing": True,
                                             "title": "Track", "artist": "Band"})
    assert manager_instance.devices["f" * 64].media["title"] == "Track"
    assert manager_instance.devices["f" * 64].media["playing"] is True


async def test_explicit_media_clear_removes_metadata(tmp_path):
    manager_instance = manager(tmp_path)
    session, _device = phone(manager_instance)
    manager_instance._update_media(session, {"app": "com.app", "playing": True,
                                             "title": "Track"})
    events = []
    manager_instance.emit = lambda event, data=None: events.append((event, data))
    await manager_instance.dispatch(session, {"type": "media.clear", "body": {}})
    assert manager_instance.devices["f" * 64].media is None
    assert events[-1][0] == "media.cleared"
    assert events[-1][1]["fingerprint"] == "f" * 64


async def test_disconnect_clears_media_and_reconnect_does_not_restore_it(tmp_path):
    manager_instance = manager(tmp_path)
    session, _device = phone(manager_instance)
    manager_instance._update_media(session, {"app": "com.app", "playing": True,
                                             "title": "Old track"})
    manager_instance._unregister(session)
    assert manager_instance.devices["f" * 64].media is None
    # A re-registration must not copy the old metadata back from the previous Device row.
    manager_instance._register(session, "192.0.2.1:1", connected=True)
    assert manager_instance.devices["f" * 64].media is None


async def test_paused_media_blocks_state_updates(tmp_path):
    manager_instance = manager(tmp_path, paused_features=["media"])
    session, _device = phone(manager_instance)
    with pytest.raises(SessionError) as excinfo:
        await manager_instance.dispatch(session, {
            "type": "media.state", "body": {"app": "com.app", "playing": True}})
    assert excinfo.value.code == "privacy.blocked"
    assert manager_instance.devices["f" * 64].media is None


# ---------------------------------------------------------------- commands
async def test_media_command_is_routed_and_bounded(tmp_path):
    manager_instance = manager(tmp_path)
    session, _device = phone(manager_instance)
    requests: list[tuple[str, dict]] = []

    async def request(msg_type, body=None, timeout=30.0):
        requests.append((msg_type, dict(body or {})))
        return {"type": "media.result", "body": {"ok": True}}

    session.request = request
    manager_instance.sessions["f" * 64] = session

    assert await manager_instance.media_command("f" * 64, "play_pause") == {
        "ok": True, "command": "play_pause"}
    assert requests == [("media.command", {"command": "play_pause"})]

    with pytest.raises(ProtocolError):
        await manager_instance.media_command("f" * 64, "open-app")
    assert len(requests) == 1  # rejected before anything reached the phone


async def test_media_command_is_refused_when_disabled_or_not_connected(tmp_path):
    manager_instance = manager(tmp_path, media_enabled=False)
    session, _device = phone(manager_instance)
    manager_instance.sessions["f" * 64] = session
    with pytest.raises(SessionError) as excinfo:
        await manager_instance.media_command("f" * 64, "play")
    assert excinfo.value.code == "privacy.blocked"

    enabled = manager(tmp_path / "enabled")
    with pytest.raises(SessionError) as excinfo:
        await enabled.media_command("e" * 64, "play")
    assert excinfo.value.code == "auth.required"


# ---------------------------------------------------------------- capabilities
def test_media_capabilities_match_the_implementation(tmp_path):
    caps = advertised_capabilities(make_settings(tmp_path))
    assert "media.state" in caps and "media.control" in caps


def test_media_capabilities_are_not_advertised_when_disabled(tmp_path):
    caps = advertised_capabilities(make_settings(tmp_path, media_enabled=False))
    assert "media.state" not in caps and "media.control" not in caps


def test_sync_is_never_advertised_without_a_handler(tmp_path):
    caps = advertised_capabilities(make_settings(tmp_path))
    assert "sync.folders" not in caps
    # The daemon does not implement the camera request/server side itself; the phone advertises it.
    assert "camera.capture" not in caps
