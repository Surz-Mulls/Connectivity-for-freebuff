package dev.continuity.app.core

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ShizukuClipboardPolicyTest {
    @Test
    fun emptyAndNullClipboardItemsAreReportedAsEmpty() {
        assertTrue(ShizukuClipboardPolicy.validate(null, false) is ShizukuClipboardReadDecision.Empty)
        assertTrue(ShizukuClipboardPolicy.validate("", false) is ShizukuClipboardReadDecision.Empty)
    }

    @Test
    fun preservesTextAndPlatformSensitiveFlag() {
        val result = ShizukuClipboardPolicy.validate("hello", true)
        assertTrue(result is ShizukuClipboardReadDecision.Text)
        result as ShizukuClipboardReadDecision.Text
        assertEquals("hello", result.text)
        assertTrue(result.sensitive)
    }

    @Test
    fun rejectsOversizedUtf8Text() {
        val tooLarge = "x".repeat(ClipboardPolicy.MAX_TEXT_BYTES + 1)
        val result = ShizukuClipboardPolicy.validate(tooLarge, false)
        assertTrue(result is ShizukuClipboardReadDecision.Unavailable)
        assertEquals("clipboard_too_large",
            (result as ShizukuClipboardReadDecision.Unavailable).reason)
    }

    @Test
    fun reportsReadErrorsWithoutExposingClipboardContents() {
        val result = ShizukuClipboardPolicy.validate(null, false, "permission_denied")
        assertTrue(result is ShizukuClipboardReadDecision.Unavailable)
        assertEquals("permission_denied",
            (result as ShizukuClipboardReadDecision.Unavailable).reason)
    }

    @Test
    fun acceptsMaximumUtf8Size() {
        val maxText = "x".repeat(ClipboardPolicy.MAX_TEXT_BYTES)
        val result = ShizukuClipboardPolicy.validate(maxText, false)
        assertTrue(result is ShizukuClipboardReadDecision.Text)
        assertFalse((result as ShizukuClipboardReadDecision.Text).sensitive)
    }

    @Test
    fun buildsCurrentAndroidClipboardArguments() {
        val args = ShizukuClipboardPolicy.clipboardArguments(
            arrayOf(String::class.java, String::class.java, Integer.TYPE, Integer.TYPE), 10)
        assertArrayEquals(arrayOf("com.android.shell", null, 10, 0), args)
    }

    @Test
    fun supportsOlderClipboardMethodWithoutDeviceId() {
        val args = ShizukuClipboardPolicy.clipboardArguments(
            arrayOf(String::class.java, String::class.java, Integer.TYPE), 0)
        assertArrayEquals(arrayOf("com.android.shell", null, 0), args)
    }

    @Test
    fun rejectsUnknownClipboardSignatures() {
        assertNull(ShizukuClipboardPolicy.clipboardArguments(
            arrayOf(String::class.java, java.lang.Long.TYPE), 0))
        assertNull(ShizukuClipboardPolicy.clipboardArguments(
            arrayOf(Integer.TYPE, Integer.TYPE), 0))
    }
}
