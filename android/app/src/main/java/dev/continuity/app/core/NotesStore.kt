package dev.continuity.app.core

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant

/** Local notes/to-dos. The only transport is the authenticated notes.sync message. */
class NotesStore(context: Context) {
    private val appContext = context.applicationContext
    private val prefs = appContext.getSharedPreferences("continuity_notes", Context.MODE_PRIVATE)

    init {
        // Rebuild locally scheduled alarms when the app is first opened after an update/restart.
        NoteReminderScheduler.refresh(appContext, list())
    }

    @Synchronized
    fun list(): List<JSONObject> {
        val array = load()
        return (0 until array.length()).map { array.getJSONObject(it) }
            .filter { !it.optBoolean("deleted", false) }
            .sortedByDescending { it.optString("updated") }
    }

    @Synchronized
    fun create(title: String, body: String, dueAt: String? = null): JSONObject {
        val array = load()
        require(array.length() < NotesPolicy.MAX_RECORDS) { "note store is full" }
        val note = NotesPolicy.create(title, body, "android", dueAt)
        array.put(note)
        save(array)
        return note
    }

    @Synchronized
    fun update(id: String, title: String? = null, body: String? = null,
               done: Boolean? = null, dueAt: String? = null,
               updateDueAt: Boolean = false): JSONObject {
        val array = load()
        for (i in 0 until array.length()) {
            val note = array.getJSONObject(i)
            if (note.optString("id") != id) continue
            require(!note.optBoolean("deleted")) { "note is deleted" }
            if (title != null) note.put("title", title.take(NotesPolicy.MAX_TITLE))
            if (body != null) {
                require(body.length <= NotesPolicy.MAX_BODY) { "note body is too long" }
                note.put("body", body)
            }
            if (done != null) note.put("done", done)
            if (updateDueAt) {
                note.put("due_at", NotesPolicy.normalizeDueAt(dueAt) ?: JSONObject.NULL)
            }
            require(note.optString("title").isNotBlank() || note.optString("body").isNotBlank())
            note.put("rev", note.optInt("rev", 1) + 1)
            note.put("updated", Instant.now().toString())
            save(array)
            return note
        }
        throw IllegalArgumentException("unknown note")
    }

    @Synchronized
    fun delete(id: String) {
        val array = load()
        for (i in 0 until array.length()) {
            val note = array.getJSONObject(i)
            if (note.optString("id") != id) continue
            note.put("deleted", true)
            note.put("rev", note.optInt("rev", 1) + 1)
            note.put("updated", Instant.now().toString())
            save(array)
            return
        }
        throw IllegalArgumentException("unknown note")
    }

    @Synchronized
    fun clear() {
        prefs.edit().remove("records").apply()
        NoteReminderScheduler.refresh(appContext, emptyList())
    }

    @Synchronized
    fun syncPayload(): JSONObject = JSONObject()
        .put("schema", "continuity.notes/1")
        .put("records", load())

    @Synchronized
    fun merge(remote: JSONObject): NotesPolicy.MergeResult {
        val incoming = remote.optJSONArray("records") ?: JSONArray()
        val result = NotesPolicy.merge(load(), incoming, "android")
        save(result.records)
        return result
    }

    private fun load(): JSONArray = runCatching {
        JSONArray(prefs.getString("records", "[]"))
    }.getOrElse { JSONArray() }

    private fun save(records: JSONArray) {
        prefs.edit().putString("records", records.toString()).apply()
        val items = (0 until records.length()).mapNotNull { index ->
            runCatching { records.getJSONObject(index) }.getOrNull()
        }
        NoteReminderScheduler.refresh(appContext, items)
    }
}
