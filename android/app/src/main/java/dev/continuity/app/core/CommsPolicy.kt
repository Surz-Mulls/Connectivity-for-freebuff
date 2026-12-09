package dev.continuity.app.core

/**
 * Validation for desktop-triggered call and SMS handoff.
 *
 * The desktop may only ask this app to open the system dialer or the SMS composer. It can never
 * place a call, send a message silently, or read the call log/SMS database through this policy.
 * Numbers accept a narrow human format and are normalised to a `tel:`-safe string; text is bounded.
 * Contacts are a separate, explicitly permissioned lookup handled by the service.
 */
object CommsPolicy {
    const val MAX_DIGITS = 15
    const val MAX_TEXT = 1000
    private val filler = Regex("[\\s()./-]")
    private val digitsOnly = Regex("^\\+?[0-9]+$")

    fun normalizeNumber(raw: String?): String? {
        val trimmed = raw?.trim() ?: return null
        if (trimmed.isEmpty() || trimmed.length > 64) return null
        if (trimmed.any { it.code < 32 }) return null
        val cleaned = trimmed.replace(filler, "")
        if (!digitsOnly.matches(cleaned)) return null
        val digits = cleaned.removePrefix("+")
        if (digits.length !in 3..MAX_DIGITS) return null
        return cleaned
    }

    fun normalizeText(raw: String?): String? {
        val text = raw?.trim() ?: return null
        if (text.isEmpty() || text.length > MAX_TEXT) return null
        if (text.any { it.code < 32 && it != '\n' && it != '\t' }) return null
        return text
    }

    fun telUri(number: String): String = "tel:$number"

    fun smsUri(number: String): String = "smsto:$number"
}
