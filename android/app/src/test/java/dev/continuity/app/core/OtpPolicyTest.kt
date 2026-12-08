package dev.continuity.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class OtpPolicyTest {
    @Test
    fun `extracts a bounded code only from otp-shaped notifications`() {
        assertEquals("482913", OtpPolicy.extract("Sign-in", "Your verification code is 482913."))
        assertEquals("1234", OtpPolicy.extract("2FA", "Use one-time code 1234"))
        assertNull(OtpPolicy.extract("Dinner", "Table for 4 at 8"))
        assertNull(OtpPolicy.extract("Order", "Order 12345678 has shipped"))
        assertNull(OtpPolicy.extract("Verification", "Call 12345678901 now"))
    }

    @Test
    fun `source filter is exact and empty means all apps`() {
        assertTrue(OtpPolicy.sourceAllowed("com.example.mail", emptySet()))
        assertTrue(OtpPolicy.sourceAllowed("com.example.mail", setOf("com.example.mail")))
        assertFalse(OtpPolicy.sourceAllowed("com.example.mail", setOf("com.example.bank")))
        assertFalse(OtpPolicy.sourceAllowed("", emptySet()))
    }
}
