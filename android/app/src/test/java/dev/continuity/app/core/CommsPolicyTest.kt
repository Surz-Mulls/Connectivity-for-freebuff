package dev.continuity.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class CommsPolicyTest {
    @Test
    fun `accepts a narrow human phone format and normalises filler`() {
        assertEquals("+491701234567", CommsPolicy.normalizeNumber("+49 170 1234567"))
        assertEquals("5550109999", CommsPolicy.normalizeNumber("(555) 010-9999"))
        assertEquals("tel:+491701234567", CommsPolicy.telUri("+491701234567"))
        assertEquals("smsto:5550109999", CommsPolicy.smsUri("5550109999"))
    }

    @Test
    fun `rejects letters separators and out-of-range numbers`() {
        assertNull(CommsPolicy.normalizeNumber(null))
        assertNull(CommsPolicy.normalizeNumber(""))
        assertNull(CommsPolicy.normalizeNumber("12"))
        assertNull(CommsPolicy.normalizeNumber("abc123"))
        assertNull(CommsPolicy.normalizeNumber("555;DROP"))
        assertNull(CommsPolicy.normalizeNumber("tel:+1555"))
        assertNull(CommsPolicy.normalizeNumber("+1234567890123456"))
        assertNull(CommsPolicy.normalizeNumber("555\n0100"))
    }

    @Test
    fun `bounds message text and rejects control characters`() {
        assertEquals("See you at 8", CommsPolicy.normalizeText("  See you at 8 "))
        assertEquals("line one\nline two", CommsPolicy.normalizeText("line one\nline two"))
        assertNull(CommsPolicy.normalizeText(""))
        assertNull(CommsPolicy.normalizeText("   "))
        assertNull(CommsPolicy.normalizeText("x".repeat(1001)))
        assertNull(CommsPolicy.normalizeText("bad\u0000text"))
        assertNull(CommsPolicy.normalizeText("bell\u0007"))
    }
}
