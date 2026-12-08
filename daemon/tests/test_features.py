"""Unit tests for clipboard policy and transfer bookkeeping."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from continuityd.clipboard import ClipboardBackend, ClipboardService, looks_sensitive
from continuityd.config import Settings
from continuityd.protocol import ProtocolError
from continuityd.transfers import TransferService


def make_settings(tmp_path: Path, **overrides) -> Settings:
    settings = Settings.load(tmp_path / "settings.json")
    settings.receive_dir = str(tmp_path / "received")
    for key, value in overrides.items():
        setattr(settings, key, value)
    Path(settings.receive_dir).mkdir(parents=True, exist_ok=True)
    return settings


def test_sensitive_detection():
    assert looks_sensitive("123456")
    assert looks_sensitive("Password: hunter2")
    assert looks_sensitive("-----BEGIN OPENSSH PRIVATE KEY-----")
    assert not looks_sensitive("see you at 8 for dinner")
    assert not looks_sensitive("https://example.com/docs")


def test_clipboard_write_reports_the_tool_exit_code(tmp_path):
    settings = make_settings(tmp_path)
    ok = ClipboardService(settings, backend=ClipboardBackend(None, ["true"], "test"))
    missing = ClipboardService(settings, backend=ClipboardBackend(None, ["false"], "test"))
    assert ok.write_local("hello") is True
    # The command ran but did not own a selection (the old code returned True regardless).
    assert missing.write_local("hello") is False


def test_clipboard_direction_and_privacy_gating(tmp_path):
    settings = make_settings(tmp_path)
    backend = ClipboardBackend(None, None, "test")
    service = ClipboardService(settings, backend=backend)
    assert service.can_send_to_phone()
    settings.clipboard_direction = "to_desktop"
    assert not service.can_send_to_phone()
    assert service.can_receive_from_phone()
    settings.privacy_mode = True
    assert not service.can_send_to_phone() and not service.can_receive_from_phone()


async def test_clipboard_receives_verified_text(tmp_path):
    settings = make_settings(tmp_path)
    written: list[str] = []
    backend = ClipboardBackend(["true"], ["true"], "test")
    service = ClipboardService(settings, backend=backend)
    service.write_local = lambda text: (written.append(text), True)[1]  # type: ignore[assignment]
    text = "hello from the phone"
    digest = hashlib.sha256(text.encode()).hexdigest()
    session = object()
    result = await service.on_set(session, {"kind": "text", "data": text, "digest": digest})
    assert result["applied"] is True and written == [text]
    duplicate = await service.on_set(session, {"kind": "text", "data": text, "digest": digest})
    assert duplicate["applied"] is False


async def test_clipboard_rejects_digest_mismatch_and_sensitive(tmp_path):
    settings = make_settings(tmp_path)
    service = ClipboardService(settings, backend=ClipboardBackend(None, None, "test"))
    with pytest.raises(ProtocolError):
        await service.on_set(object(), {"kind": "text", "data": "abc", "digest": "0" * 64})
    from continuityd.session import SessionError

    digest = hashlib.sha256(b"123456").hexdigest()
    with pytest.raises(SessionError) as exc:
        await service.on_set(object(), {"kind": "text", "data": "123456", "digest": digest})
    assert exc.value.code == "privacy.blocked"


async def test_otp_handoff_is_opt_in_and_only_accepts_the_explicit_source(tmp_path):
    settings = make_settings(tmp_path)
    service = ClipboardService(settings, backend=ClipboardBackend(["true"], ["true"], "test"))
    written: list[str] = []
    service.write_local = lambda text: (written.append(text), True)[1]  # type: ignore[assignment]
    digest = hashlib.sha256(b"482913").hexdigest()
    from continuityd.session import SessionError

    with pytest.raises(SessionError):
        await service.on_set(object(), {"kind": "text", "data": "482913", "digest": digest,
                                       "sensitive": True, "source": "otp"})
    settings.verification_code_handoff = True
    result = await service.on_set(object(), {"kind": "text", "data": "482913", "digest": digest,
                                            "sensitive": True, "source": "otp"})
    assert result["applied"] is True and written == ["482913"]
    assert service.status["last_result"] == "applied"


async def test_unknown_clipboard_source_is_rejected(tmp_path):
    settings = make_settings(tmp_path, clipboard_allow_sensitive=True)
    service = ClipboardService(settings, backend=ClipboardBackend(["true"], ["true"], "test"))
    digest = hashlib.sha256(b"hello").hexdigest()
    with pytest.raises(ProtocolError):
        await service.on_set(object(), {"kind": "text", "data": "hello", "digest": digest,
                                       "source": "shell"})


async def test_transfer_rejects_oversized_offer(tmp_path):
    settings = make_settings(tmp_path)
    service = TransferService(settings)
    fake_session = type("S", (), {"peer": type("P", (), {"name": "x",
                                                        "fingerprint": "a" * 64})()})()
    with pytest.raises(ProtocolError):
        await service.on_offer(fake_session, {
            "transfer_id": "11111111-1111-4111-8111-111111111111", "name": "big.bin", "size": 9 * 1024**3,
            "sha256": "a" * 64,
        })


async def test_chunk_integrity_failure_leaves_no_file(tmp_path):
    settings = make_settings(tmp_path, files_auto_accept=True)
    service = TransferService(settings)
    fake_session = type("S", (), {"peer": type("P", (), {"name": "x",
                                                        "fingerprint": "a" * 64})()})()
    payload = b"hello world"
    offer = await service.on_offer(fake_session, {
        "transfer_id": "22222222-2222-4222-8222-222222222222", "name": "note.txt", "size": len(payload),
        "sha256": hashlib.sha256(b"different").hexdigest(),
    })
    assert offer["accept"] is True
    await service.on_chunk(fake_session, {"transfer_id": "22222222-2222-4222-8222-222222222222", "offset": 0}, payload)
    result = await service.on_done(fake_session, {
        "transfer_id": "22222222-2222-4222-8222-222222222222",
        "sha256": hashlib.sha256(b"different").hexdigest(),
    })
    assert result["ok"] is False
    received = Path(settings.receive_dir)
    assert not (received / "note.txt").exists()
    assert not list(received.glob("*.part"))


async def test_successful_transfer_writes_file(tmp_path):
    settings = make_settings(tmp_path, files_auto_accept=True)
    service = TransferService(settings)
    fake_session = type("S", (), {"peer": type("P", (), {"name": "x",
                                                        "fingerprint": "a" * 64})()})()
    payload = b"payload!" * 1000
    digest = hashlib.sha256(payload).hexdigest()
    await service.on_offer(fake_session, {
        "transfer_id": "33333333-3333-4333-8333-333333333333", "name": "data.bin", "size": len(payload),
        "sha256": digest,
    })
    await service.on_chunk(fake_session, {"transfer_id": "33333333-3333-4333-8333-333333333333", "offset": 0}, payload)
    result = await service.on_done(fake_session, {
        "transfer_id": "33333333-3333-4333-8333-333333333333", "sha256": digest,
    })
    assert result["ok"] is True
    assert (Path(settings.receive_dir) / "data.bin").read_bytes() == payload


async def test_duplicate_names_do_not_overwrite(tmp_path):
    settings = make_settings(tmp_path, files_auto_accept=True)
    service = TransferService(settings)
    fake_session = type("S", (), {"peer": type("P", (), {"name": "x",
                                                        "fingerprint": "a" * 64})()})()
    (Path(settings.receive_dir) / "report.pdf").write_bytes(b"existing")
    payload = b"new"
    await service.on_offer(fake_session, {
        "transfer_id": "44444444-4444-4444-8444-444444444444", "name": "report.pdf", "size": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    })
    await service.on_chunk(fake_session, {"transfer_id": "44444444-4444-4444-8444-444444444444", "offset": 0}, payload)
    await service.on_done(fake_session, {
        "transfer_id": "44444444-4444-4444-8444-444444444444",
        "sha256": hashlib.sha256(payload).hexdigest(),
    })
    assert (Path(settings.receive_dir) / "report.pdf").read_bytes() == b"existing"
    assert (Path(settings.receive_dir) / "report-1.pdf").read_bytes() == b"new"
