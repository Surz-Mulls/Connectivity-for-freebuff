package dev.continuity.app.core

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant

class NoteReminderSchedulerTest {
    private val now = Instant.parse("2026-12-18T00:00:00Z").toEpochMilli()

    private fun record(
        id: String,
        dueAt: String,
        done: Boolean = false,
        deleted: Boolean = false,
    ) = JSONObject()
        .put("id", id)
        .put("due_at", dueAt)
        .put("done", done)
        .put("deleted", deleted)

    @Test
    fun selectsOnlyValidFutureActiveRemindersInDueOrder() {
        val records = listOf(
            record("late", "2026-12-20T00:00:00Z"),
            record("already-due", "2026-12-17T23:59:59Z"),
            record("done", "2026-12-18T02:00:00Z", done = true),
            record("deleted", "2026-12-18T03:00:00Z", deleted = true),
            record("invalid", "tomorrow"),
            record("", "2026-12-18T01:00:00Z"),
            JSONObject().put("id", "missing-date"),
            record("early", "2026-12-18T01:00:00Z"),
        )

        val result = selectUpcomingNoteReminders(records, now)

        assertEquals(listOf("early", "late"), result.map { it.noteId })
        assertEquals(
            listOf(
                Instant.parse("2026-12-18T01:00:00Z").toEpochMilli(),
                Instant.parse("2026-12-20T00:00:00Z").toEpochMilli(),
            ),
            result.map { it.triggerAtMillis },
        )
    }

    @Test
    fun excludesReminderDueExactlyNow() {
        val result = selectUpcomingNoteReminders(
            listOf(record("now", "2026-12-18T00:00:00Z")),
            now,
        )
        assertTrue(result.isEmpty())
    }

    @Test
    fun enforcesReminderCapAfterSorting() {
        val records = (0..105).map { index ->
            record("note-$index", Instant.ofEpochMilli(now + (106 - index) * 1_000L).toString())
        }

        val result = selectUpcomingNoteReminders(records, now)

        assertEquals(100, result.size)
        assertEquals("note-105", result.first().noteId)
        assertEquals("note-6", result.last().noteId)
    }

    @Test
    fun rejectsNegativeReminderLimit() {
        val failure = runCatching { selectUpcomingNoteReminders(emptyList(), now, -1) }
        assertTrue(failure.isFailure)
    }

    @Test
    fun preservesDeliveredReminderForUnchangedActiveNote() {
        val dueAt = "2026-12-19T12:00:00Z"
        val notified = setOf(reminderNotificationEntry("keep", dueAt))
        val current = record("keep", dueAt)

        assertTrue(staleReminderNotificationEntries(notified, listOf(current)).isEmpty())
    }

    @Test
    fun clearsDeliveredReminderWhenTaskIsCompletedDeletedRemovedOrRescheduled() {
        val dueAt = "2026-12-19T12:00:00Z"
        val notified = setOf(
            reminderNotificationEntry("done", dueAt),
            reminderNotificationEntry("deleted", dueAt),
            reminderNotificationEntry("changed", dueAt),
            reminderNotificationEntry("removed", dueAt),
        )
        val current = listOf(
            record("done", dueAt, done = true),
            record("deleted", dueAt, deleted = true),
            record("changed", "2026-12-20T12:00:00Z"),
        )

        assertEquals(notified, staleReminderNotificationEntries(notified, current))
    }

    @Test
    fun ignoresMalformedNotificationMarkersSafely() {
        val malformed = setOf("", "no-separator", "\nno-id", "id\n")
        assertEquals(malformed, staleReminderNotificationEntries(malformed, emptyList()))
    }

    @Test
    fun postsOnlyForCurrentActiveNonDeletedNote() {
        val dueAt = "2026-12-19T12:00:00Z"
        assertTrue(shouldPostNoteReminder(record("active", dueAt), "active", dueAt))
        assertTrue(!shouldPostNoteReminder(record("done", dueAt, done = true), "done", dueAt))
        assertTrue(!shouldPostNoteReminder(record("deleted", dueAt, deleted = true), "deleted", dueAt))
        assertTrue(!shouldPostNoteReminder(record("changed", "2026-12-20T12:00:00Z"), "changed", dueAt))
        assertTrue(!shouldPostNoteReminder(null, "removed", dueAt))
        assertTrue(!shouldPostNoteReminder(record("other", dueAt), "expected", dueAt))
    }
}
