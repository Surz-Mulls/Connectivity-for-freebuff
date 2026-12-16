package dev.continuity.app.core

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import dev.continuity.app.ContinuityApp

/**
 * Restart the foreground service after a reboot only when a trusted target and its pin already
 * exist. The service then reconnects with the same bounded backoff as any other restart; a
 * missing or revoked pin is never re-paired from a boot event.
 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        val appContext = context.applicationContext
        val store = (appContext as ContinuityApp).store
        // Android clears AlarmManager alarms on reboot; rebuild locally stored note reminders.
        runCatching { NoteReminderScheduler.refresh(appContext, NotesStore(appContext).list()) }
        if (store.lastDesktopTarget == null) return
        if (store.expectedFingerprint() == null) return
        // Android 15 can refuse a boot-time foreground start; that must not crash the receiver.
        runCatching {
            context.startForegroundService(Intent(context, ContinuityService::class.java))
        }
    }
}
