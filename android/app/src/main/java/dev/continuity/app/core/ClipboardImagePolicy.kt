package dev.continuity.app.core

import java.security.MessageDigest

/** Validated image metadata. No bitmap is decoded here; bounds are checked before allocation. */
data class ValidatedImage(
    val mime: String,
    val width: Int,
    val height: Int,
    val bytes: Int,
    val digest: String,
)

sealed class ImageDecision {
    data class Accept(val image: ValidatedImage) : ImageDecision()
    data class Reject(val code: String, val reason: String) : ImageDecision()
}

/**
 * Strict image policy for the Android clipboard. The wire MIME label is not trusted: PNG, JPEG
 * and WebP are sniffed from bytes, dimensions are read from the header and the 8 MiB / 40 MP
 * limits are enforced before a bitmap or clipboard URI is created.
 */
object ClipboardImagePolicy {
    const val MAX_IMAGE_BYTES = 8 * 1024 * 1024
    const val MAX_IMAGE_PIXELS = 40_000_000
    const val MAX_IMAGE_DIMENSION = 16_384
    val MIME_TYPES = setOf("image/png", "image/jpeg", "image/webp")

    fun extension(mime: String): String = when (mime) {
        "image/png" -> "png"
        "image/jpeg" -> "jpg"
        "image/webp" -> "webp"
        else -> "bin"
    }

    fun digest(data: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(data)
            .joinToString("") { "%02x".format(it) }

    fun sniff(data: ByteArray): String? {
        if (data.size >= 8 && data.copyOfRange(0, 8).contentEquals(
                byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a))) {
            return "image/png"
        }
        if (data.size >= 3 && data[0] == 0xff.toByte() && data[1] == 0xd8.toByte()
            && data[2] == 0xff.toByte()) return "image/jpeg"
        if (data.size >= 12 && data.copyOfRange(0, 4).contentEquals("RIFF".toByteArray())
            && data.copyOfRange(8, 12).contentEquals("WEBP".toByteArray())) return "image/webp"
        return null
    }

    private fun be16(data: ByteArray, offset: Int): Int =
        ((data[offset].toInt() and 0xff) shl 8) or (data[offset + 1].toInt() and 0xff)

    private fun le32(data: ByteArray, offset: Int): Long =
        (data[offset].toLong() and 0xff) or
            ((data[offset + 1].toLong() and 0xff) shl 8) or
            ((data[offset + 2].toLong() and 0xff) shl 16) or
            ((data[offset + 3].toLong() and 0xff) shl 24)

    private fun pngSize(data: ByteArray): Pair<Int, Int>? {
        if (data.size < 24 || !data.copyOfRange(12, 16).contentEquals("IHDR".toByteArray())) {
            return null
        }
        val width = ((data[16].toInt() and 0xff) shl 24) or
            ((data[17].toInt() and 0xff) shl 16) or
            ((data[18].toInt() and 0xff) shl 8) or (data[19].toInt() and 0xff)
        val height = ((data[20].toInt() and 0xff) shl 24) or
            ((data[21].toInt() and 0xff) shl 16) or
            ((data[22].toInt() and 0xff) shl 8) or (data[23].toInt() and 0xff)
        return width to height
    }

    private fun jpegSize(data: ByteArray): Pair<Int, Int>? {
        var index = 2
        while (index + 3 < data.size) {
            if (data[index] != 0xff.toByte()) {
                index++
                continue
            }
            val marker = data[index + 1].toInt() and 0xff
            index += 2
            if (marker == 0xd8 || marker == 0xd9 || marker in 0xd0..0xd7) continue
            if (index + 2 > data.size) return null
            val length = be16(data, index)
            if (length < 2 || index + length > data.size) return null
            if (marker in setOf(0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7,
                    0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf)) {
                if (length < 7) return null
                return be16(data, index + 5) to be16(data, index + 3)
            }
            index += length
        }
        return null
    }

    private fun webpSize(data: ByteArray): Pair<Int, Int>? {
        var index = 12
        while (index + 8 <= data.size) {
            val fourcc = String(data, index, 4, Charsets.US_ASCII)
            val size = le32(data, index + 4).toInt()
            val start = index + 8
            if (size < 0 || start + size > data.size) return null
            when (fourcc) {
                "VP8X" -> if (size >= 10) {
                    val width = 1 + ((data[start + 4].toInt() and 0xff) or
                        ((data[start + 5].toInt() and 0xff) shl 8) or
                        ((data[start + 6].toInt() and 0xff) shl 16))
                    val height = 1 + ((data[start + 7].toInt() and 0xff) or
                        ((data[start + 8].toInt() and 0xff) shl 8) or
                        ((data[start + 9].toInt() and 0xff) shl 16))
                    return width to height
                }
                "VP8L" -> if (size >= 5 && data[start] == 0x2f.toByte()) {
                    val bits = (data[start + 1].toInt() and 0xff) or
                        ((data[start + 2].toInt() and 0xff) shl 8) or
                        ((data[start + 3].toInt() and 0xff) shl 16) or
                        ((data[start + 4].toInt() and 0xff) shl 24)
                    return ((bits and 0x3fff) + 1) to (((bits ushr 14) and 0x3fff) + 1)
                }
                "VP8 " -> if (size >= 10) {
                    var code = -1
                    for (i in start until start + size - 3) {
                        if (data[i] == 0x9d.toByte() && data[i + 1] == 0x01.toByte()
                            && data[i + 2] == 0x2a.toByte()) {
                            code = i
                            break
                        }
                    }
                    if (code >= 0 && code + 7 <= data.size) {
                        val w = (data[code + 3].toInt() and 0xff) or
                            ((data[code + 4].toInt() and 0xff) shl 8)
                        val h = (data[code + 5].toInt() and 0xff) or
                            ((data[code + 6].toInt() and 0xff) shl 8)
                        return (w and 0x3fff) to (h and 0x3fff)
                    }
                }
            }
            index = start + size + (size and 1)
        }
        return null
    }

    fun inspect(data: ByteArray, offeredMime: String? = null): ImageDecision {
        if (data.isEmpty()) return ImageDecision.Reject("protocol.json", "image is empty")
        if (data.size > MAX_IMAGE_BYTES) {
            return ImageDecision.Reject("limit.exceeded", "image exceeds the 8 MiB limit")
        }
        val actual = sniff(data)
            ?: return ImageDecision.Reject("protocol.unsupported",
                "only PNG, JPEG and WebP images are accepted")
        if (offeredMime != null && offeredMime !in MIME_TYPES) {
            return ImageDecision.Reject("protocol.unsupported", "image MIME type is not allowlisted")
        }
        if (offeredMime != null && offeredMime != actual) {
            return ImageDecision.Reject("protocol.json", "image MIME does not match the bytes")
        }
        val size = when (actual) {
            "image/png" -> pngSize(data)
            "image/jpeg" -> jpegSize(data)
            else -> webpSize(data)
        } ?: return ImageDecision.Reject("protocol.json", "image dimensions are missing")
        if (size.first <= 0 || size.second <= 0 ||
            size.first > MAX_IMAGE_DIMENSION || size.second > MAX_IMAGE_DIMENSION) {
            return ImageDecision.Reject("limit.exceeded", "image dimensions are outside bounds")
        }
        if (size.first.toLong() * size.second > MAX_IMAGE_PIXELS) {
            return ImageDecision.Reject("limit.exceeded", "image has too many pixels")
        }
        return ImageDecision.Accept(
            ValidatedImage(actual, size.first, size.second, data.size, digest(data))
        )
    }
}
