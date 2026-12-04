package dev.continuity.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class MediaBridgeTest {
    @Test
    fun `allowlist accepts only transport commands`() {
        for (command in MediaBridge.COMMANDS) {
            assertEquals(command, MediaBridge.normalize(command))
        }
        for (command in listOf("shell", "open-app", "play;reboot", "", null)) {
            assertNull(MediaBridge.normalize(command))
        }
    }

    @Test
    fun `media text is trimmed, bounded and NUL free`() {
        assertEquals("Track", MediaBridge.text("  Track  "))
        assertEquals("", MediaBridge.text(null))
        assertEquals(8, MediaBridge.text("abcdefghij", 8).length)
        assertEquals("ab", MediaBridge.text("a\u0000b"))
    }

    @Test
    fun `positions never go negative or beyond a day`() {
        assertEquals(0L, MediaBridge.position(-1L))
        assertEquals(0L, MediaBridge.position(PlaybackStateLike.UNKNOWN))
        assertEquals(MediaBridge.MAX_POSITION_MS, MediaBridge.position(Long.MAX_VALUE))
        assertEquals(1234L, MediaBridge.position(1234L))
    }

    private object PlaybackStateLike {
        const val UNKNOWN = -1L
    }
}
