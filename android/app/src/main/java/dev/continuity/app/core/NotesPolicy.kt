package dev.continuity.app.core

import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.util.UUID

/**
 * Pure notes merge policy shared by the phone store and tests. Equal revisions with different
 * content produce a conflict copy; a tombstone always wins a same-revision collision. No cloud
 * store and no clipboard/activity coupling.
 */
object NotesPolicy {
    const val MAX_TITLE = 200
    const val MAX_BODY = 20_000
    const val MAX_RECORDS = 2000
    private val ID = Regex("^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

    data class MergeResult(val records: JSONArray, val applied: Int, val conflicts: Int)

    fun validate(raw: JSONObject): JSONObject {
        val id = raw.optString("id", "")
        require(ID.matches(id)) { "note id is invalid" }
        val title = raw.optString("title", "").take(MAX_TITLE)
        val body = raw.optString("body", "")
        require(body.length <= MAX_BODY) { "note body is too long" }
        require(title.isNotBlank() || body.isNotBlank() || raw.optBoolean("deleted", false)) {
            "note is empty"
        }
        val done = raw.optBoolean("done", false)
        val deleted = raw.optBoolean("deleted", false)
        val rev = raw.optInt("rev", 1)
        require(rev in 1..Int.MAX_VALUE) { "note revision is invalid" }
        return JSONObject()
            .put("id", id)
            .put("title", title)
            .put("body", body)
            .put("done", done)
            .put("deleted", deleted)
            .put("rev", rev)
            .put("updated", raw.optString("updated", Instant.now().toString()).take(40))
            .put("origin", raw.optString("origin", "").take(64))
            .put("due_at", normalizeDueAt(
                if (raw.isNull("due_at")) null else raw.optString("due_at")))
    }

    fun create(title: String, body: String, origin: String, dueAt: String? = null): JSONObject {
        require(title.length <= MAX_TITLE && body.length <= MAX_BODY)
        require(title.isNotBlank() || body.isNotBlank()) { "note is empty" }
        return JSONObject()
            .put("id", UUID.randomUUID().toString())
            .put("title", title)
            .put("body", body)
            .put("done", false)
            .put("deleted", false)
            .put("rev", 1)
            .put("updated", Instant.now().toString())
            .put("origin", origin)
            .put("due_at", normalizeDueAt(dueAt) ?: JSONObject.NULL)
    }

    fun normalizeDueAt(value: String?): String? {
        if (value.isNullOrBlank()) return null
        require(value.length <= 40) { "note due date is too long" }
        return Instant.parse(value).toString()
    }

    private fun content(record: JSONObject): List<Any> = listOf(
        record.optString("title"), record.optString("body"),
        record.optBoolean("done"), record.optBoolean("deleted"),
        record.optString("due_at", ""))

    fun merge(local: JSONArray, remote: JSONArray, origin: String): MergeResult {
        require(remote.length() <= 1000) { "too many remote notes" }
        val byId = linkedMapOf<String, JSONObject>()
        for (i in 0 until local.length()) {
            val item = validate(local.getJSONObject(i))
            byId[item.getString("id")] = item
        }
        var applied = 0
        var conflicts = 0
        for (i in 0 until remote.length()) {
            val incoming = validate(remote.getJSONObject(i))
            val id = incoming.getString("id")
            val current = byId[id]
            when {
                current == null -> {
                    require(byId.size < MAX_RECORDS) { "note store is full" }
                    byId[id] = incoming
                    applied++
                }
                incoming.getInt("rev") > current.getInt("rev") -> {
                    byId[id] = incoming
                    applied++
                }
                incoming.getInt("rev") == current.getInt("rev") &&
                    content(incoming) != content(current) -> {
                    if (incoming.optBoolean("deleted") || current.optBoolean("deleted")) {
                        continue
                    }
                    val copy = JSONObject(incoming.toString())
                    copy.put("id", UUID.randomUUID().toString())
                    copy.put("title", (copy.optString("title") + " (conflict)").take(MAX_TITLE))
                    copy.put("rev", 1)
                    copy.put("updated", Instant.now().toString())
                    copy.put("origin", copy.optString("origin", origin))
                    byId[copy.getString("id")] = copy
                    conflicts++
                }
            }
        }
        return MergeResult(JSONArray(byId.values.toList()), applied, conflicts)
    }
}
