package dev.continuity.app.core

/** Pure notification-mirroring rules; Android visibility constants are passed as booleans. */
object NotificationPolicy {
    data class Content(val title: String, val text: String, val sensitive: Boolean)

    /**
     * Android secret notifications are never recoverable, and a private notification's content
     * is forwarded only after the explicit "include sensitive notifications" opt-in.
     */
    fun content(
        secret: Boolean,
        private: Boolean,
        includeSensitive: Boolean,
        title: String,
        text: String,
    ): Content {
        val sensitive = secret || private
        if (secret) {
            return Content(
                "Private notification",
                "Notification content is not mirrored (Android secret visibility)",
                true,
            )
        }
        if (private && !includeSensitive) {
            return Content(
                "Private notification",
                "Notification content is hidden by your privacy settings",
                true,
            )
        }
        return Content(title, text, sensitive)
    }

    /**
     * Return the action index named by `a<index>` only when that exact action carries a
     * RemoteInput. Never fall back to another action: a stale id must not send a reply to the
     * wrong conversation.
     */
    fun replyIndex(actionId: String, actionCount: Int, replyActions: Set<Int>): Int? {
        if (!actionId.startsWith("a") || actionId.length < 2) return null
        val index = actionId.substring(1).toIntOrNull() ?: return null
        if (index !in 0 until actionCount) return null
        if (index !in replyActions) return null
        return index
    }
}
