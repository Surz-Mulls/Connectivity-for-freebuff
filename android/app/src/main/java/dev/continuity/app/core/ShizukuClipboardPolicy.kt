package dev.continuity.app.core

/** Result of the optional one-shot Shizuku text clipboard read. */
sealed interface ShizukuClipboardReadDecision {
    data class Text(val text: String, val sensitive: Boolean) : ShizukuClipboardReadDecision
    data object Empty : ShizukuClipboardReadDecision
    data class Unavailable(val reason: String) : ShizukuClipboardReadDecision
}

/** Pure validation; outgoing privacy checks are still repeated by ClipboardPolicy. */
object ShizukuClipboardPolicy {
    fun validate(text: String?, sensitive: Boolean, error: String? = null):
        ShizukuClipboardReadDecision {
        if (error != null) return ShizukuClipboardReadDecision.Unavailable(error)
        if (text == null || text.isEmpty()) return ShizukuClipboardReadDecision.Empty
        if (text.toByteArray(Charsets.UTF_8).size > ClipboardPolicy.MAX_TEXT_BYTES) {
            return ShizukuClipboardReadDecision.Unavailable("clipboard_too_large")
        }
        return ShizukuClipboardReadDecision.Text(text, sensitive)
    }
}
