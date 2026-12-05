package dev.continuity.app.core

import org.json.JSONObject
import java.security.MessageDigest

/** Result of validating one clipboard message before it is allowed to touch the clipboard. */
sealed class ClipboardDecision {
    data class Accept(
        val text: String,
        val digest: String,
        val sensitive: Boolean,
    ) : ClipboardDecision()

    data class Reject(val code: String, val reason: String) : ClipboardDecision()
}

/**
 * Clipboard policy shared by both directions.
 *
 * This mirrors `daemon/continuityd/clipboard.py`: a message is validated (kind, type, UTF-8
 * size, SHA-256 digest and sensitive-content policy) before the clipboard changes, and a
 * sensitive item is never sent or applied unless the user explicitly enabled sensitive sharing.
 * Kept free of Android classes so every branch is exercised by JVM tests.
 */
object ClipboardPolicy {
    const val MAX_TEXT_BYTES = 1 shl 20

    private val OTP = Regex("\\b(?:[A-Z0-9]{4}[- ]?){1,2}[A-Z0-9]{2,6}\\b")
    private val DIGITS = Regex("\\s*\\d{6,8}\\s*")
    private val SENSITIVE_HINTS = listOf(
        "password", "passwd", "secret", "private key", "api key", "recovery code",
        "-----begin", "2fa", "one-time code", "verification code",
    )

    fun digest(text: String): String =
        MessageDigest.getInstance("SHA-256")
            .digest(text.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }

    /** Conservative heuristic: used to block by default, never to justify forwarding. */
    fun looksSensitive(text: String): Boolean {
        val lowered = text.lowercase()
        if (SENSITIVE_HINTS.any { it in lowered }) return true
        if (DIGITS.matches(text)) return true
        val trimmed = text.trim()
        return trimmed.length <= 12 && OTP.matches(trimmed)
    }

    /**
     * Validate a desktop -> phone `clipboard.set` body.
     *
     * Direction names are desktop-oriented, matching the daemon: `to_phone` means only the
     * desktop may send, so receiving is allowed and sending is not; `to_desktop` is the reverse.
     */
    fun receive(
        enabled: Boolean,
        direction: String,
        privacyMode: Boolean,
        allowSensitive: Boolean,
        body: JSONObject,
    ): ClipboardDecision {
        if (!enabled || privacyMode || direction == "to_desktop" || direction == "off") {
            return ClipboardDecision.Reject("privacy.blocked", "clipboard receiving is disabled")
        }
        if (body.optString("kind") != "text") {
            return ClipboardDecision.Reject(
                "protocol.unsupported", "only text clipboard sync is implemented"
            )
        }
        val data = body.opt("data")
        if (data !is String) {
            return ClipboardDecision.Reject("protocol.json", "clipboard data must be a string")
        }
        if (data.toByteArray(Charsets.UTF_8).size > MAX_TEXT_BYTES) {
            return ClipboardDecision.Reject("limit.exceeded", "clipboard text too large")
        }
        val offered = body.opt("digest")
        if (offered !is String) {
            return ClipboardDecision.Reject("protocol.json", "clipboard digest missing")
        }
        val expected = digest(data)
        if (offered != expected) {
            return ClipboardDecision.Reject("protocol.json", "clipboard digest mismatch")
        }
        val sensitive = body.optBoolean("sensitive", false) || looksSensitive(data)
        if (sensitive && !allowSensitive) {
            return ClipboardDecision.Reject(
                "privacy.blocked", "sensitive clipboard content is blocked"
            )
        }
        return ClipboardDecision.Accept(data, expected, sensitive)
    }

    /** Validate phone -> desktop text, including the platform's own sensitive flag. */
    fun outgoing(
        text: String,
        flaggedSensitive: Boolean,
        enabled: Boolean,
        direction: String,
        privacyMode: Boolean,
        allowSensitive: Boolean,
    ): ClipboardDecision {
        if (!enabled || privacyMode || direction == "to_phone" || direction == "off") {
            return ClipboardDecision.Reject("privacy.blocked", "clipboard sending is disabled")
        }
        if (text.isBlank()) {
            return ClipboardDecision.Reject("capability.denied", "clipboard is empty or unavailable")
        }
        if (text.toByteArray(Charsets.UTF_8).size > MAX_TEXT_BYTES) {
            return ClipboardDecision.Reject("limit.exceeded", "clipboard text too large")
        }
        val sensitive = flaggedSensitive || looksSensitive(text)
        if (sensitive && !allowSensitive) {
            return ClipboardDecision.Reject(
                "privacy.blocked",
                "clipboard content looks sensitive; enable sensitive sharing first",
            )
        }
        return ClipboardDecision.Accept(text, digest(text), sensitive)
    }
}
