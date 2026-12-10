package dev.continuity.app.core

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant
import java.util.UUID

class NotesPolicyTest {
    private fun note(title: String, body: String, rev: Int = 1, deleted: Boolean = false,
                     id: String = UUID.randomUUID().toString()): JSONObject =
        NotesPolicy.create(title, body, "android").apply {
            put("rev", rev)
            put("deleted", deleted)
            put("updated", Instant.now().toString())
            put("id", id)
        }

    @Test
    fun newerRevisionsAreAppliedAndTombstonesWin() {
        val shared = note("Plan", "left")
        val local = JSONArray().put(shared)
        val edited = JSONObject(shared.toString()).put("body", "right").put("rev", 2)
        val result = NotesPolicy.merge(local, JSONArray().put(edited), "android")
        assertEquals(1, result.applied)
        assertEquals("right", result.records.getJSONObject(0).optString("body"))

        val deleted = JSONObject(edited.toString()).put("deleted", true).put("rev", 3)
        val after = NotesPolicy.merge(result.records, JSONArray().put(deleted), "android")
        assertTrue(after.records.getJSONObject(0).optBoolean("deleted"))
    }

    @Test
    fun equalRevisionDifferentContentKeepsBoth() {
        val id = UUID.randomUUID().toString()
        val local = JSONArray().put(note("Plan", "left", rev = 2, id = id))
        val remote = JSONArray().put(note("Plan", "right", rev = 2, id = id))
        val result = NotesPolicy.merge(local, remote, "android")
        assertEquals(1, result.conflicts)
        assertEquals(2, result.records.length())
        assertTrue(result.records.getJSONObject(1).optString("title").contains("(conflict)"))
    }

    @Test
    fun invalidOrOversizedNotesAreRejected() {
        for (bad in listOf(
            JSONObject().put("id", "not-a-uuid"),
            JSONObject().put("id", UUID.randomUUID().toString()).put("title", "").put("body", ""),
            JSONObject().put("id", UUID.randomUUID().toString()).put("title", "x")
                .put("body", "y".repeat(NotesPolicy.MAX_BODY + 1))
        )) {
            runCatching { NotesPolicy.validate(bad) }.also { assertTrue(it.isFailure) }
        }
    }
}
