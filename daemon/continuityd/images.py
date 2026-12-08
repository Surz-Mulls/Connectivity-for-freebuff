"""Strict, dependency-free validation for clipboard images.

The wire label is never trusted. PNG, JPEG and WebP are the only accepted formats; the bytes must
sniff to the same type, fit the 8 MiB clipboard limit and decode to bounded dimensions. The header
parsers are deliberately small and reject truncated/implausible data instead of guessing.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

MAX_IMAGE_BYTES = 8 << 20
MAX_IMAGE_PIXELS = 40_000_000
MAX_IMAGE_DIMENSION = 16_384
ALLOWED_IMAGE_MIMES = ("image/png", "image/jpeg", "image/webp")
EXTENSION_BY_MIME = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}


class ImageError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ImageInfo:
    mime: str
    width: int
    height: int
    size: int
    sha256: str


def digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sniff_mime(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _png_size(data: bytes) -> tuple[int, int]:
    if len(data) < 24 or data[12:16] != b"IHDR":
        raise ImageError("protocol.json", "PNG header is incomplete")
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def _jpeg_size(data: bytes) -> tuple[int, int]:
    index = 2
    while index + 3 < len(data):
        if data[index] != 0xFF:
            index += 1
            continue
        marker = data[index + 1]
        index += 2
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            continue
        if index + 2 > len(data):
            break
        length = struct.unpack(">H", data[index:index + 2])[0]
        if length < 2 or index + length > len(data):
            break
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                      0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if length < 7:
                break
            height, width = struct.unpack(">HH", data[index + 3:index + 7])
            return width, height
        index += length
    raise ImageError("protocol.json", "JPEG dimensions are missing")


def _webp_size(data: bytes) -> tuple[int, int]:
    index = 12
    while index + 8 <= len(data):
        fourcc = data[index:index + 4]
        size = struct.unpack("<I", data[index + 4:index + 8])[0]
        start = index + 8
        if start + size > len(data):
            raise ImageError("protocol.json", "WebP chunk is truncated")
        chunk = data[start:start + size]
        if fourcc == b"VP8X" and len(chunk) >= 10:
            width = 1 + int.from_bytes(chunk[4:7], "little")
            height = 1 + int.from_bytes(chunk[7:10], "little")
            return width, height
        if fourcc == b"VP8L" and len(chunk) >= 5 and chunk[0] == 0x2F:
            bits = int.from_bytes(chunk[1:5], "little")
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if fourcc == b"VP8 " and len(chunk) >= 10:
            start_code = chunk.find(b"\x9d\x01\x2a")
            if start_code >= 0 and start_code + 7 <= len(chunk):
                width, height = struct.unpack("<HH", chunk[start_code + 3:start_code + 7])
                return width & 0x3FFF, height & 0x3FFF
        index = start + size + (size & 1)
    raise ImageError("protocol.json", "WebP dimensions are missing")


def inspect_image(data: bytes, offered_mime: str | None = None) -> ImageInfo:
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise ImageError("protocol.json", "image is empty")
    if len(data) > MAX_IMAGE_BYTES:
        raise ImageError("limit.exceeded", "image exceeds the 8 MiB clipboard limit")
    actual = sniff_mime(data)
    if actual is None:
        raise ImageError("protocol.unsupported", "only PNG, JPEG and WebP images are accepted")
    if offered_mime is not None and offered_mime not in ALLOWED_IMAGE_MIMES:
        raise ImageError("protocol.unsupported", "image MIME type is not allowlisted")
    if offered_mime is not None and offered_mime != actual:
        raise ImageError("protocol.json", "image MIME does not match the bytes")
    try:
        if actual == "image/png":
            width, height = _png_size(data)
        elif actual == "image/jpeg":
            width, height = _jpeg_size(data)
        else:
            width, height = _webp_size(data)
    except ImageError:
        raise
    except (struct.error, ValueError, IndexError) as exc:
        raise ImageError("protocol.json", "image header is malformed") from exc
    if width <= 0 or height <= 0 or width > MAX_IMAGE_DIMENSION or height > MAX_IMAGE_DIMENSION:
        raise ImageError("limit.exceeded", "image dimensions are outside the allowed bounds")
    if width * height > MAX_IMAGE_PIXELS:
        raise ImageError("limit.exceeded", "image has too many pixels")
    return ImageInfo(actual, width, height, len(data), digest_bytes(data))
