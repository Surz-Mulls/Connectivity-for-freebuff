"""Image clipboard: MIME/header bounds, capability truth and a real chunked receive path."""

from __future__ import annotations

import hashlib
import struct
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from continuityd.clipboard import ClipboardBackend, ClipboardService
from continuityd.config import Settings
from continuityd.images import ImageError, inspect_image
from continuityd.protocol import ProtocolError
from continuityd.session import SessionError, advertised_capabilities
from continuityd.transfers import TransferService


def png(width: int = 2, height: int = 2) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", __import__("zlib").crc32(kind + data) & 0xFFFFFFFF))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", __import__("zlib").compress(b"\x00" * (width * 4 + 1) * height))
            + chunk(b"IEND", b""))


def jpeg(width: int = 3, height: int = 2) -> bytes:
    segment = bytes([8]) + struct.pack(">HH", height, width) + b"\x03\x01\x11\x00\x02\x11\x01\x03\x11\x01"
    return b"\xff\xd8\xff\xc0" + struct.pack(">H", len(segment) + 2) + segment + b"\xff\xd9"


def webp(width: int = 4, height: int = 3) -> bytes:
    chunk = bytes([0x00, 0x00, 0x00, 0x00]) + (width - 1).to_bytes(3, "little") \
        + (height - 1).to_bytes(3, "little")
    payload = b"WEBP" + b"VP8X" + struct.pack("<I", len(chunk)) + chunk
    return b"RIFF" + struct.pack("<I", len(payload)) + payload


def settings(tmp_path: Path, **overrides) -> Settings:
    result = Settings.load(tmp_path / "settings.json")
    result.receive_dir = str(tmp_path / "received")
    for key, value in overrides.items():
        setattr(result, key, value)
    Path(result.receive_dir).mkdir(parents=True, exist_ok=True)
    return result


def test_sniffs_and_bounds_all_supported_formats():
    for data, mime, width, height in ((png(2, 3), "image/png", 2, 3),
                                      (jpeg(5, 4), "image/jpeg", 5, 4),
                                      (webp(6, 7), "image/webp", 6, 7)):
        info = inspect_image(data)
        assert (info.mime, info.width, info.height) == (mime, width, height)
        assert inspect_image(data, mime).sha256 == hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize("data,label", [
    (b"not an image", None),
    (png()[:20], "image/png"),
    (b"GIF89a" + b"\x00" * 20, "image/gif"),
    (png(), "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR"
     + struct.pack(">II", 20_000, 3) + b"\x08\x06\x00\x00\x00", "image/png"),
])
def test_rejects_malformed_mismatched_and_oversized_dimensions(data, label):
    with pytest.raises(ImageError):
        inspect_image(data, label)


def test_rejects_too_many_pixels_and_oversize():
    with pytest.raises(ImageError):
        inspect_image(png(10_000, 10_000))
    with pytest.raises(ImageError):
        inspect_image(png() + b"x" * (8 << 20))


def test_capability_is_not_advertised_without_a_real_image_backend(tmp_path):
    enabled = settings(tmp_path, clipboard_images=True)
    assert "clipboard.images" not in advertised_capabilities(enabled)
    assert "clipboard.images" in advertised_capabilities(
        enabled, clipboard_images_supported=True)
    disabled = settings(tmp_path, clipboard_images=False)
    assert "clipboard.images" not in advertised_capabilities(
        disabled, clipboard_images_supported=True)


def test_image_is_applied_only_after_validation(tmp_path):
    service = ClipboardService(
        settings(tmp_path, clipboard_images=True),
        backend=ClipboardBackend(None, None, "test", ["true"], ["true", "{mime}"],
                                 ["true", "{mime}"]),
    )
    result = service.accept_image_bytes(png(), "image/png")
    assert result["applied"] is True and result["mime"] == "image/png"
    assert service.last_digest == hashlib.sha256(png()).hexdigest()
    with pytest.raises(SessionError):
        service.accept_image_bytes(b"not an image", "image/png")


async def test_image_transfer_is_chunked_verified_and_not_saved_as_a_file(tmp_path):
    service = TransferService(settings(tmp_path, clipboard_images=True, files_enabled=False,
                                       files_auto_accept=False))
    received: list[tuple[bytes, str]] = []
    service.image_sink = lambda data, mime: received.append((data, mime)) or {"applied": True}
    peer = SimpleNamespace(fingerprint="a" * 64, name="phone",
                           caps={"clipboard.images", "files.send"})
    session = SimpleNamespace(peer=peer)
    payload = png(8, 8)
    transfer_id = str(uuid.uuid4())
    digest = hashlib.sha256(payload).hexdigest()
    accepted = await service.on_offer(session, {
        "transfer_id": transfer_id, "name": "clipboard.png", "size": len(payload),
        "sha256": digest, "purpose": "clipboard-image", "mime": "image/png",
    })
    assert accepted["accept"] is True
    assert (await service.on_offer(session, {
        "transfer_id": transfer_id, "name": "clipboard.png", "size": len(payload),
        "sha256": digest, "purpose": "clipboard-image", "mime": "image/png",
    }))["offset"] == 0
    # The first 32 bytes are enough to prove chunk reassembly before the final digest check.
    await service.on_chunk(session, {"transfer_id": transfer_id, "offset": 0}, payload[:32])
    await service.on_chunk(session, {"transfer_id": transfer_id, "offset": 32}, payload[32:])
    result = await service.on_done(session, {"transfer_id": transfer_id, "sha256": digest})
    assert result == {"transfer_id": transfer_id, "ok": True, "sha256": digest,
                      "path": "", "clipboard": True}
    assert received and received[0][0] == payload and received[0][1] == "image/png"
    assert not (Path(settings(tmp_path).receive_dir) / "clipboard.png").exists()


async def test_image_offer_rejects_wrong_mime_and_paused_clipboard(tmp_path):
    service = TransferService(settings(tmp_path, clipboard_images=True))
    peer = SimpleNamespace(fingerprint="a" * 64, name="phone",
                           caps={"clipboard.images"})
    session = SimpleNamespace(peer=peer)
    payload = png()
    base = {
        "transfer_id": str(uuid.uuid4()), "name": "clipboard.png", "size": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(), "purpose": "clipboard-image",
        "mime": "image/png",
    }
    with pytest.raises(ProtocolError):
        await service.on_offer(session, {**base, "mime": "image/svg+xml"})

    paused = TransferService(settings(tmp_path, clipboard_images=True,
                                      paused_features=["clipboard"]))
    with pytest.raises(SessionError):
        await paused.on_offer(session, base)


async def test_image_transfer_fails_closed_if_the_clipboard_write_fails(tmp_path):
    service = TransferService(settings(tmp_path, clipboard_images=True))
    service.image_sink = lambda data, mime: {"applied": False}
    peer = SimpleNamespace(fingerprint="a" * 64, name="phone", caps={"clipboard.images"})
    session = SimpleNamespace(peer=peer)
    payload = png()
    transfer_id = str(uuid.uuid4())
    digest = hashlib.sha256(payload).hexdigest()
    await service.on_offer(session, {
        "transfer_id": transfer_id, "name": "clipboard.png", "size": len(payload),
        "sha256": digest, "purpose": "clipboard-image", "mime": "image/png",
    })
    await service.on_chunk(session, {"transfer_id": transfer_id, "offset": 0}, payload)
    result = await service.on_done(session, {"transfer_id": transfer_id, "sha256": digest})
    assert result["ok"] is False
    assert not list(Path(settings(tmp_path).receive_dir).iterdir())
