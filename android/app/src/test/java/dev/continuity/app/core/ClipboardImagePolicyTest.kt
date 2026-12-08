package dev.continuity.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.util.zip.CRC32

class ClipboardImagePolicyTest {
    private fun png(width: Int = 2, height: Int = 2): ByteArray {
        val out = ByteArrayOutputStream()
        out.write(byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a))
        fun chunk(kind: String, data: ByteArray) {
            val body = kind.toByteArray() + data
            val crc = CRC32().apply { update(body) }.value
            out.write(ByteArray(4) { i -> (data.size ushr (24 - i * 8)).toByte() })
            out.write(body)
            out.write(ByteArray(4) { i -> (crc ushr (24 - i * 8)).toByte() })
        }
        val header = ByteArrayOutputStream().apply {
            write(ByteArray(4) { i -> (width ushr (24 - i * 8)).toByte() })
            write(ByteArray(4) { i -> (height ushr (24 - i * 8)).toByte() })
            write(byteArrayOf(8, 6, 0, 0, 0))
        }.toByteArray()
        chunk("IHDR", header)
        chunk("IDAT", byteArrayOf(0x78, 0x9c.toByte(), 0x03, 0x00, 0x00, 0x00, 0x00, 0x01))
        chunk("IEND", ByteArray(0))
        return out.toByteArray()
    }

    private fun jpeg(width: Int = 3, height: Int = 2): ByteArray {
        val segment = byteArrayOf(8, 0, height.toByte(), 0, width.toByte(), 3, 1, 0x11, 0, 2, 0x11, 1, 3, 0x11, 1)
        val length = segment.size + 2
        return byteArrayOf(0xff.toByte(), 0xd8.toByte(), 0xff.toByte(), 0xc0.toByte(),
            (length ushr 8).toByte(), length.toByte()) + segment +
            byteArrayOf(0xff.toByte(), 0xd9.toByte())
    }

    private fun webp(width: Int = 4, height: Int = 3): ByteArray {
        val chunk = byteArrayOf(0, 0, 0, 0,
            (width - 1).toByte(), 0, 0, (height - 1).toByte(), 0, 0)
        val payload = "WEBP".toByteArray() + "VP8X".toByteArray() +
            byteArrayOf(chunk.size.toByte(), 0, 0, 0) + chunk
        return "RIFF".toByteArray() +
            byteArrayOf((payload.size).toByte(), 0, 0, 0) + payload
    }

    @Test
    fun `accepts allowlisted formats with bounded dimensions`() {
        val decisions = listOf(
            png(2, 3) to Triple("image/png", 2, 3),
            jpeg(5, 4) to Triple("image/jpeg", 5, 4),
            webp(6, 7) to Triple("image/webp", 6, 7),
        )
        for ((data, expected) in decisions) {
            val decision = ClipboardImagePolicy.inspect(data)
            assertTrue(decision is ImageDecision.Accept)
            val image = (decision as ImageDecision.Accept).image
            assertEquals(expected.first, image.mime)
            assertEquals(expected.second, image.width)
            assertEquals(expected.third, image.height)
        }
    }

    @Test
    fun `rejects malformed, mismatched and non-allowlisted content`() {
        fun rejected(data: ByteArray, mime: String? = null) =
            ClipboardImagePolicy.inspect(data, mime) is ImageDecision.Reject
        assertTrue(rejected(ByteArray(0)))
        assertTrue(rejected("not an image".toByteArray()))
        assertTrue(rejected(png(), "image/jpeg"))
        assertTrue(rejected(png(), "image/svg+xml"))
        assertTrue(rejected(png().copyOf(20), "image/png"))
    }

    @Test
    fun `rejects oversize and pixel bombs before decoding`() {
        val bomb = png(10_000, 10_000)
        assertTrue(ClipboardImagePolicy.inspect(bomb) is ImageDecision.Reject)
        val oversized = png() + ByteArray(ClipboardImagePolicy.MAX_IMAGE_BYTES)
        assertTrue(ClipboardImagePolicy.inspect(oversized) is ImageDecision.Reject)
    }
}
