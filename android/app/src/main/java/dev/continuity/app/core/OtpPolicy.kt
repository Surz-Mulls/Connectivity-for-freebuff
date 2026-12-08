package dev.continuity.app.core

/**
 * Deliberately narrow verification-code classification.
 *
 * It runs only inside [NotificationRelay] after the user has enabled handoff and Android has
 * already delivered notification content to this listener. The result is the code alone; callers
 * must never log it, put it in [AppState] or retain it after the clipboard operation.
 */
object OtpPolicy {
    private val KEYWORDS = listOf(
        "verification code", "security code", "one-time", "one time", "otp",
        "2fa", "two-factor", "passcode", "sign-in code", "login code",
    )
    private val CANDIDATE = Regex("(?<!\\d)(\\d{4,8})(?!\\d)")

    /** Return the likely one-time code, or null when the notification is not clearly an OTP. */
    fun extract(title: String, text: String): String? {
        val haystack = "$title\n$text".lowercase()
        if (KEYWORDS.none { haystack.contains(it) }) return null
        val candidates = CANDIDATE.findAll(haystack).map { it.groupValues[1] }.toList()
        // Prefer the last candidate: templates put the code after the explanation. Years, phone
        // numbers and long account numbers are excluded by the 4..8 digit bound.
        return candidates.lastOrNull()?.takeIf { code ->
            code.length in 4..8 && code.any { it.isDigit() }
        }
    }

    /** Empty means "all apps", the documented opt-in default; entries are exact package names. */
    fun sourceAllowed(packageName: String, allowlist: Set<String>): Boolean =
        packageName.isNotBlank() && (allowlist.isEmpty() || packageName in allowlist)
}
