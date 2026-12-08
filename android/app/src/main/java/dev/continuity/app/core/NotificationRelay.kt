package dev.continuity.app.core

import android.app.Notification
import android.app.RemoteInput
import android.content.Intent
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import org.json.JSONArray
import org.json.JSONObject

/**
 * Mirrors notifications to the paired desktop and executes reply actions the notification itself
 * exposes. Nothing is scraped: if an app does not publish a RemoteInput reply action, this service
 * reports that replies are unavailable instead of inventing one.
 *
 * Wiring rules (§ notification relay must actually be connected):
 * - only a currently connected, trusted desktop session receives events
 *   ([ContinuityService.trustedSession]); without one, nothing is sent and the listener survives;
 * - our own package's notifications (pairing prompts, session notices) are never mirrored;
 * - Android 15 secret-visibility notifications are reported as sensitive with their content
   dropped — text Android already redacted is never recovered;
 * - action ids are stable (`a<index>`), independent of titles that may repeat or change; replies
   verify the targeted action really carries a RemoteInput.
 */
class NotificationRelay : NotificationListenerService() {
    override fun onListenerConnected() {
        active = this
        AppState.note("notification relay connected")
    }

    override fun onListenerDisconnected() {
        if (active === this) active = null
    }

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        val service = ContinuityService.current ?: return
        val store = service.application.let { (it as dev.continuity.app.ContinuityApp).store }
        if (!store.notificationsEnabled || store.privacyMode) return
        if (sbn.packageName == service.packageName) return  // never mirror our own prompts
        val session = serviceSession() ?: return
        val notification = sbn.notification
        val extras = notification.extras
        val secret = notification.visibility == Notification.VISIBILITY_SECRET
        val private = notification.visibility == Notification.VISIBILITY_PRIVATE
        // Android hides secret content from listeners entirely. A private notification is
        // redacted on this phone unless the user explicitly opted into sensitive sharing; the
        // setting must gate the content before it is serialized, not after.
        val content = NotificationPolicy.content(
            secret = secret,
            private = private,
            includeSensitive = store.notificationsIncludeSensitive,
            title = extras.getCharSequence(Notification.EXTRA_TITLE)?.toString() ?: "",
            text = extras.getCharSequence(Notification.EXTRA_TEXT)?.toString() ?: "",
        )
        val sensitive = content.sensitive
        val title = content.title
        val text = content.text
        val actions = JSONArray()
        for ((index, action) in (notification.actions ?: emptyArray()).withIndex()) {
            val reply = action.remoteInputs?.any { it.resultKey != null } == true
            actions.put(
                JSONObject()
                    .put("id", "a$index")
                    .put("title", action.title?.toString() ?: "")
                    .put("reply", reply)
            )
        }
        val body = JSONObject()
            .put("key", sbn.key)
            .put("app", sbn.packageName)
            .put("title", title)
            .put("text", text)
            .put("sensitive", sensitive)
            .put("actions", actions)
        runCatching { session.send(Protocol.Msg.NOTIFY_POST, body) }

        // Handoff is a second, independent opt-in. Only the extracted digits leave the phone and
        // only on the sensitive clipboard path; the title, sender and body never do.
        if (store.verificationCodeHandoff) {
            val code = OtpPolicy.extract(title, text)
            if (code != null && OtpPolicy.sourceAllowed(sbn.packageName, emptySet())) {
                val digest = ClipboardPolicy.digest(code)
                if (digest != lastOtpDigest) {
                    lastOtpDigest = digest
                    val payload = JSONObject()
                        .put("kind", "text")
                        .put("data", code)
                        .put("digest", digest)
                        .put("sensitive", true)
                        .put("source", "otp")
                    runCatching { session.request(Protocol.Msg.CLIPBOARD_SET, payload) }
                        .onSuccess { AppState.note("verification code handed off (content not stored)") }
                }
            }
        }
    }

    override fun onNotificationRemoved(sbn: StatusBarNotification) {
        // Dismissals carry the notification key too, so they must obey the same gates as posts:
        // a user who disabled mirroring or turned privacy mode on must not see removal events
        // (and our own package's keys) leaving the device.
        val service = ContinuityService.current ?: return
        val store = service.application.let { (it as dev.continuity.app.ContinuityApp).store }
        if (!store.notificationsEnabled || store.privacyMode) return
        if (sbn.packageName == service.packageName) return
        val session = serviceSession() ?: return
        runCatching { session.send(Protocol.Msg.NOTIFY_DISMISS, JSONObject().put("key", sbn.key)) }
    }

    private fun serviceSession(): ContinuitySession? = ContinuityService.current?.trustedSession()

    companion object {
        @Volatile
        var active: NotificationRelay? = null
            private set

        /** Cancel a mirrored notification on this device (desktop-initiated dismiss). */
        fun dismiss(key: String): Boolean {
            val relay = active ?: return false
            return runCatching {
                relay.cancelNotification(key)
                true
            }.getOrDefault(false)
        }

        @Volatile private var lastOtpDigest = ""

        /** Send a reply through the notification's own RemoteInput action. */
        fun reply(key: String, actionId: String, text: String): Boolean {
            val relay = active ?: return false
            if (text.isEmpty() || text.length > 4096) return false
            val sbn = relay.activeNotifications.firstOrNull { it.key == key } ?: return false
            val actions = sbn.notification.actions ?: return false
            fun hasRemoteInput(action: Notification.Action): Boolean =
                action.remoteInputs?.any { it.resultKey != null } == true
            // Only the action the desktop named may run. Falling back to the first reply action
            // could send text to a different conversation when an id was stale or invalid.
            val replyActions = actions.indices.filter { hasRemoteInput(actions[it]) }.toSet()
            val index = NotificationPolicy.replyIndex(actionId, actions.size, replyActions)
                ?: return false
            val action = actions[index]
            val remoteInput = action.remoteInputs?.firstOrNull { it.resultKey != null } ?: return false
            val intent = Intent()
            val bundle = android.os.Bundle()
            bundle.putCharSequence(remoteInput.resultKey, text)
            RemoteInput.addResultsToIntent(arrayOf(remoteInput), intent, bundle)
            return runCatching {
                action.actionIntent.send(relay, 0, intent)
                true
            }.getOrDefault(false)
        }
    }
}
