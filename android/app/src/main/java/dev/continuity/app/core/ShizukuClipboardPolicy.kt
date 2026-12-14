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

    /** Builds compatible IClipboard#getPrimaryClip arguments for Android 13-15 signatures. */
    internal fun clipboardArguments(types: Array<Class<*>>, userId: Int): Array<Any?>? {
        if (types.isEmpty() || types.size > 4) return null
        var stringIndex = 0
        var intIndex = 0
        val args = arrayOfNulls<Any>(types.size)
        for (index in types.indices) {
            when (types[index]) {
                String::class.java -> args[index] = if (stringIndex++ == 0) "com.android.shell" else null
                Integer.TYPE, Integer::class.java -> args[index] = if (intIndex++ == 0) userId else 0
                else -> return null
            }
        }
        if (stringIndex == 0 || intIndex == 0) return null
        return args
    }
}
