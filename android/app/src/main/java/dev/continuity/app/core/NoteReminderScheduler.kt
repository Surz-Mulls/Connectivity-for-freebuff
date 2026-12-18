package dev.continuity.app.core

import android.Manifest
import android.app.AlarmManager
import android.content.BroadcastReceiver
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import dev.continuity.app.MainActivity
import org.json.JSONObject
import java.time.Instant

internal data class ScheduledNoteReminder(
    val triggerAtMillis: Long,
    val noteId: String,
    val dueAt: String,
)

/**
 * Pure scheduler selection: only future, valid, active notes are considered. Keeping this
 * separate from AlarmManager lets JVM tests cover sorting, stale tasks and the hard cap.
 */
internal fun selectUpcomingNoteReminders(
    records: List<JSONObject>,
    nowMillis: Long,
    limit: Int = 100,
): List<ScheduledNoteReminder> {
    require(limit >= 0) { "reminder limit must not be negative" }
    return records.mapNotNull { record ->
        val id = record.optString("id", "")
        if (id.isBlank() || record.optBoolean("deleted") || record.optBoolean("done")) {
            return@mapNotNull null
        }
        val dueAt = record.optString("due_at", "")
            .takeIf { it.isNotBlank() && it != "null" }
            ?: return@mapNotNull null
        val triggerAt = runCatching { Instant.parse(dueAt).toEpochMilli() }.getOrNull()
            ?: return@mapNotNull null
        // Do not generate a notification storm for old overdue tasks after a restore/reboot.
        if (triggerAt <= nowMillis) return@mapNotNull null
        ScheduledNoteReminder(triggerAt, id, dueAt)
    }.sortedBy { it.triggerAtMillis }.take(limit)
}

internal fun reminderNotificationEntry(noteId: String, dueAt: String): String =
    "$noteId\n$dueAt"

internal fun shouldPostNoteReminder(
    note: JSONObject?,
    noteId: String,
    dueAt: String,
): Boolean = note != null &&
    note.optString("id", "") == noteId &&
    !note.optBoolean("deleted") &&
    !note.optBoolean("done") &&
    note.optString("due_at", "") == dueAt

/**
 * A delivered reminder remains visible while its due date is unchanged and the task is active.
 * Drop notification bookkeeping only when the note is completed, deleted, removed or rescheduled.
 */
internal fun staleReminderNotificationEntries(
    notifiedEntries: Set<String>,
    records: List<JSONObject>,
): Set<String> {
    val byId = records.associateBy { it.optString("id", "") }
    return notifiedEntries.filterTo(mutableSetOf()) { entry ->
        val separator = entry.indexOf('\n')
        if (separator <= 0 || separator == entry.lastIndex) {
            true
        } else {
            val id = entry.substring(0, separator)
            val dueAt = entry.substring(separator + 1)
            val note = byId[id]
            note == null || note.optBoolean("deleted") || note.optBoolean("done") ||
                note.optString("due_at", "") != dueAt
        }
    }
}

/**
 * Local, inexact reminders for user-authored notes. No exact-alarm permission, cloud service or
 * wake lock is used. Alarms are rebuilt after boot from the persisted note due_at values.
 */
object NoteReminderScheduler {
    private const val PREFS = "continuity_note_reminders"
    private const val KEY_IDS = "scheduled_ids"
    private const val KEY_NOTIFIED = "notified_due_at"
    private const val CHANNEL_ID = "note_reminders"
    private const val ACTION_REMIND = "dev.continuity.app.NOTE_REMINDER"
    private const val MAX_SCHEDULED_REMINDERS = 100

    fun refresh(context: Context, records: List<JSONObject>) {
        val app = context.applicationContext
        val alarm = app.getSystemService(Context.ALARM_SERVICE) as? AlarmManager ?: return
        val prefs = app.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val oldIds = prefs.getStringSet(KEY_IDS, emptySet()).orEmpty().toSet()
        oldIds.forEach { id -> pendingIntent(app, id, null)?.let(alarm::cancel) }

        // A previously delivered notification should remain visible across unrelated note edits,
        // but must disappear when its task is completed, deleted or rescheduled.
        val notified = prefs.getStringSet(KEY_NOTIFIED, emptySet()).orEmpty().toSet()
        val staleNotifications = staleReminderNotificationEntries(notified, records)
        val notificationManager = app.getSystemService(
            Context.NOTIFICATION_SERVICE
        ) as? NotificationManager
        staleNotifications.forEach { entry ->
            val separator = entry.indexOf('\n')
            if (separator > 0) notificationManager?.cancel(entry.substring(0, separator).hashCode())
        }
        prefs.edit().putStringSet(KEY_NOTIFIED, notified - staleNotifications).apply()

        val upcoming = selectUpcomingNoteReminders(
            records, System.currentTimeMillis(), MAX_SCHEDULED_REMINDERS
        )

        val nextIds = mutableSetOf<String>()
        for (reminder in upcoming) {
            val operation = pendingIntent(app, reminder.noteId, reminder.dueAt) ?: continue
            alarm.setAndAllowWhileIdle(
                AlarmManager.RTC_WAKEUP, reminder.triggerAtMillis, operation
            )
            nextIds += reminder.noteId
        }
        prefs.edit().putStringSet(KEY_IDS, nextIds).apply()
    }

    private fun pendingIntent(context: Context, id: String, dueAt: String?): PendingIntent? {
        val intent = Intent(context, NoteReminderReceiver::class.java)
            .setAction(ACTION_REMIND)
            .setData(Uri.parse("continuity://note-reminder/$id"))
            .putExtra("note_id", id)
        if (dueAt != null) intent.putExtra("due_at", dueAt)
        return PendingIntent.getBroadcast(
            context, id.hashCode(), intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
    }

    internal fun notificationChannel(context: Context) {
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        manager.createNotificationChannel(
            NotificationChannel(
                CHANNEL_ID, "Continuity reminders", NotificationManager.IMPORTANCE_DEFAULT
            )
        )
    }

    internal fun postReminder(context: Context, id: String, dueAt: String) {
        if (Build.VERSION.SDK_INT >= 33 &&
            context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED
        ) return
        val note = NotesStore(context).list().firstOrNull { it.optString("id") == id } ?: return
        // A broadcast can race with a note edit/deletion after refresh() cancelled its PendingIntent.
        // Re-check the persisted record immediately before posting the notification.
        if (!shouldPostNoteReminder(note, id, dueAt)) return
        notificationChannel(context)
        val open = PendingIntent.getActivity(
            context, id.hashCode(), Intent(context, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val title = note.optString("title").ifBlank { "Task reminder" }
        val notification = Notification.Builder(context, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("Continuity reminder")
            .setContentText(title)
            .setVisibility(Notification.VISIBILITY_PRIVATE)
            .setPublicVersion(
                Notification.Builder(context, CHANNEL_ID)
                    .setSmallIcon(android.R.drawable.ic_dialog_info)
                    .setContentTitle("Continuity reminder")
                    .setContentText("A local task reminder is due.")
                    .build()
            )
            .setContentIntent(open)
            .setAutoCancel(true)
            .build()
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        manager.notify(id.hashCode(), notification)

        // Remember the exact due date so a later edit/completion/deletion can clear this notice
        // without dismissing unrelated active reminder notifications.
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val notified = prefs.getStringSet(KEY_NOTIFIED, emptySet()).orEmpty()
            .filterNot { it.startsWith("$id\n") }.toMutableSet()
        notified += reminderNotificationEntry(id, dueAt)
        prefs.edit().putStringSet(KEY_NOTIFIED, notified).apply()
    }
}

class NoteReminderReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent?) {
        if (intent?.action != "dev.continuity.app.NOTE_REMINDER") return
        val id = intent.getStringExtra("note_id") ?: return
        val dueAt = intent.getStringExtra("due_at") ?: return
        NoteReminderScheduler.postReminder(context.applicationContext, id, dueAt)
    }
}
