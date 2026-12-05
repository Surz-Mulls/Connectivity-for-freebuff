package dev.continuity.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.security.MessageDigest

class ClipboardPolicyTest {
    private fun sha256(text: String): String =
        MessageDigest.getInstance("SHA-256").digest(text.toByteArray())
            .joinToString("") { "%02x".format(it) }

    private fun setBody(text: String, digest: String = sha256(text), sensitive: Boolean = false) =
        JSONObject()
            .put("kind", "text")
            .put("data", text)
            .put("digest", digest)
            .put("sensitive", sensitive)

    private fun receive(body: JSONObject, allowSensitive: Boolean = false,
                        direction: String = "both", enabled: Boolean = true,
                        privacy: Boolean = false) =
        ClipboardPolicy.receive(enabled, direction, privacy, allowSensitive, body)

    @Test
    fun acceptsValidTextAndComputesDigest() {
        val decision = receive(setBody("hello from the desktop"))
        assertTrue(decision is ClipboardDecision.Accept)
        decision as ClipboardDecision.Accept
        assertEquals("hello from the desktop", decision.text)
        assertEquals(sha256("hello from the desktop"), decision.digest)
        assertFalse(decision.sensitive)
    }

    @Test
    fun rejectsWrongKindMissingFieldsAndBadDigest() {
        assertEquals("protocol.unsupported",
            (receive(JSONObject().put("kind", "image").put("data", "x")) as ClipboardDecision.Reject).code)
        assertEquals("protocol.json",
            (receive(JSONObject().put("kind", "text").put("digest", sha256("x"))) as ClipboardDecision.Reject).code)
        assertEquals("protocol.json",
            (receive(setBody("abc", "0".repeat(64))) as ClipboardDecision.Reject).code)
    }

    @Test
    fun rejectsOversizedTextBeforeWriting() {
        val text = "x".repeat(ClipboardPolicy.MAX_TEXT_BYTES + 1)
        assertEquals("limit.exceeded",
            (receive(setBody(text)) as ClipboardDecision.Reject).code)
    }

    @Test
    fun enforcesDirectionPrivacyAndEnabled() {
        assertEquals("privacy.blocked",
            (receive(setBody("hello"), direction = "to_desktop") as ClipboardDecision.Reject).code)
        assertEquals("privacy.blocked",
            (receive(setBody("hello"), privacy = true) as ClipboardDecision.Reject).code)
        assertEquals("privacy.blocked",
            (receive(setBody("hello"), enabled = false) as ClipboardDecision.Reject).code)
        assertTrue(receive(setBody("hello"), direction = "to_phone") is ClipboardDecision.Accept)
    }

    @Test
    fun blocksSensitiveContentUnlessExplicitlyAllowed() {
        assertEquals("privacy.blocked",
            (receive(setBody("Password: hunter2")) as ClipboardDecision.Reject).code)
        assertEquals("privacy.blocked",
            (receive(setBody("123456")) as ClipboardDecision.Reject).code)
        val flagged = receive(setBody("ordinary words", sensitive = true))
        assertEquals("privacy.blocked", (flagged as ClipboardDecision.Reject).code)
        val allowed = receive(setBody("Password: hunter2"), allowSensitive = true)
        assertTrue(allowed is ClipboardDecision.Accept)
        assertTrue((allowed as ClipboardDecision.Accept).sensitive)
    }

    @Test
    fun outgoingHonoursPlatformFlagAndSensitiveSetting() {
        val flagged = ClipboardPolicy.outgoing(
            "ordinary words", flaggedSensitive = true, enabled = true, direction = "both",
            privacyMode = false, allowSensitive = false,
        )
        assertEquals("privacy.blocked", (flagged as ClipboardDecision.Reject).code)
        val allowed = ClipboardPolicy.outgoing(
            "ordinary words", flaggedSensitive = true, enabled = true, direction = "both",
            privacyMode = false, allowSensitive = true,
        )
        assertTrue((allowed as ClipboardDecision.Accept).sensitive)
        assertEquals("privacy.blocked", (ClipboardPolicy.outgoing(
            "hello", false, true, "to_phone", false, false,
        ) as ClipboardDecision.Reject).code)
    }

    @Test
    fun sensitiveHeuristicMatchesTheDesktopPolicy() {
        assertTrue(ClipboardPolicy.looksSensitive("Password: hunter2"))
        assertTrue(ClipboardPolicy.looksSensitive("-----BEGIN OPENSSH PRIVATE KEY-----"))
        assertTrue(ClipboardPolicy.looksSensitive("654321"))
        assertFalse(ClipboardPolicy.looksSensitive("see you at 8 for dinner"))
        assertFalse(ClipboardPolicy.looksSensitive("https://example.com/docs"))
    }
}
