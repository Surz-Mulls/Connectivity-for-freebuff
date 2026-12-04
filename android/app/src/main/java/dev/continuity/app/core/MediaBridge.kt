package dev.continuity.app.core

/**
 * Pure media policy shared by the Android session and its JVM tests.
 *
 * The allowlist is the security boundary: a `media.command` from the paired desktop may only ask
 * for one of these transport actions. It is never a general key-injection or app-launch channel.
 * Keeping this object free of Android types is deliberate — the allowlist is the part that must be
 * provable in a JVM test even though a real MediaController needs a device.
 */
object MediaBridge {
    val COMMANDS = setOf("play", "pause", "play_pause", "next", "previous", "stop")

    /** One day; a longer media position is implausible and is clamped rather than trusted. */
    const val MAX_POSITION_MS = 24L * 60L * 60L * 1000L

    fun normalize(command: String?): String? =
        command?.takeIf { it in COMMANDS }

    /** Bounded, NUL-free metadata text for the wire (the daemon applies its own limit too). */
    fun text(value: String?, limit: Int = 256): String {
        if (value == null) return ""
        val cleaned = value.replace("\u0000", "").trim()
        return if (cleaned.length <= limit) cleaned else cleaned.substring(0, limit)
    }

    /** Negative/unknown positions become 0; nothing beyond a day is accepted. */
    fun position(value: Long): Long = value.coerceIn(0L, MAX_POSITION_MS)
}
