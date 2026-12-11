package dev.continuity.app.core

import org.json.JSONArray
import org.json.JSONObject
import java.security.MessageDigest
import java.util.UUID

/**
 * Pure policy for folder sync on a SAF tree.
 *
 * The desktop validates every path again. This side still rejects an unsafe relative path before
 * it is turned into a document name, because a hostile or buggy peer must not reach the SAF
 * provider at all. Limits mirror `continuityd.sync` and `continuityd.sync_transport`.
 */
object SyncPolicy {
    const val MAX_ENTRIES = 3_000
    const val MAX_REL_BYTES = 1_024
    const val MAX_FILE_BYTES = 2L * 1024 * 1024 * 1024
    const val CHUNK = 64 * 1024
    const val MAX_DEPTH = 32

    data class SyncOp(
        val op: String,
        val rel: String,
        val from: String,
        val size: Long,
        val sha256: String,
        val replace: Boolean,
    )

    /** Logical folder id: stable per selected tree, never the URI and never a local path. */
    fun rootId(treeUri: String): String {
        val digest = MessageDigest.getInstance("SHA-256")
        digest.update("continuity.sync.root\u0000".toByteArray())
        digest.update(treeUri.toByteArray())
        return digest.digest().joinToString("") { "%02x".format(it) }.take(32)
    }

    fun runId(): String = UUID.randomUUID().toString()

    /** Returns the normalised relative path, or null when it must be refused. */
    fun safeRel(value: String?): String? {
        if (value.isNullOrEmpty()) return null
        if (value.toByteArray().size > MAX_REL_BYTES) return null
        if (value.startsWith("/") || value.contains('\\')) return null
        if (value.any { it.code < 32 || it == '\u0000' }) return null
        val parts = value.split('/')
        if (parts.any { it.isEmpty() || it == "." || it == ".." }) return null
        for (part in parts) {
            if (part.toByteArray().size > 255) return null
            if (part.startsWith(".continuity")) return null
        }
        return parts.joinToString("/")
    }

    fun safeName(name: String?): String? {
        if (name.isNullOrEmpty() || name.contains('/') || name.contains('\\')) return null
        if (name == "." || name == ".." || name.startsWith(".continuity")) return null
        if (name.toByteArray().size > 255) return null
        if (name.any { it.code < 32 }) return null
        return name
    }

    fun chunkFor(remaining: Long): Int = when {
        remaining <= 0L -> 0
        remaining > CHUNK -> CHUNK
        else -> remaining.toInt()
    }

    /**
     * Parse a plan strictly: one malformed op rejects the whole plan, because a partially
     * understood plan would make the applied set and the reported result disagree.
     */
    fun parseOps(items: JSONArray?): List<SyncOp>? {
        if (items == null || items.length() > MAX_ENTRIES) return null
        val out = ArrayList<SyncOp>(items.length())
        for (index in 0 until items.length()) {
            val raw = items.optJSONObject(index) ?: return null
            val op = raw.optString("op")
            val size = raw.optLong("size", 0L)
            val sha = raw.optString("sha256").lowercase()
            when (op) {
                "phone_write" -> {
                    val rel = safeRel(raw.optString("rel")) ?: return null
                    if (size < 0L || size > MAX_FILE_BYTES || !isSha(sha)) return null
                    out += SyncOp(op, rel, "", size, sha, raw.optBoolean("replace", false))
                }
                "desktop_write" -> {
                    val rel = safeRel(raw.optString("rel")) ?: return null
                    if (size < 0L || size > MAX_FILE_BYTES || !isSha(sha)) return null
                    out += SyncOp(op, rel, "", size, sha, true)
                }
                "phone_delete" -> {
                    val rel = safeRel(raw.optString("rel")) ?: return null
                    if (!isSha(sha)) return null
                    out += SyncOp(op, rel, "", 0L, sha, false)
                }
                "phone_rename" -> {
                    val from = safeRel(raw.optString("from")) ?: return null
                    val to = safeRel(raw.optString("to")) ?: return null
                    out += SyncOp(op, to, from, 0L, "", false)
                }
                else -> return null
            }
        }
        return out
    }

    fun isSha(value: String): Boolean =
        value.length == 64 && value.all { it in "0123456789abcdef" }

    /** Bounded, ordered manifest for one phone folder. Returns null when a limit would break it. */
    fun manifest(rootId: String, folder: String, entries: List<Entry>): JSONObject? {
        if (entries.size > MAX_ENTRIES || !isRootId(rootId)) return null
        val array = JSONArray()
        entries.sortedBy { it.rel }.forEach { entry ->
            val rel = safeRel(entry.rel) ?: return null
            if (entry.size < 0L || entry.size > MAX_FILE_BYTES) return null
            if (!isSha(entry.sha256)) return null
            array.put(
                JSONObject()
                    .put("rel", rel)
                    .put("size", entry.size)
                    .put("sha256", entry.sha256)
                    .put("mtime_ns", entry.mtimeNs)
            )
        }
        return JSONObject()
            .put("folder", folder.take(200))
            .put("root_id", rootId)
            .put("entries", array)
    }

    fun isRootId(value: String): Boolean =
        value.length in 8..128 && value.all { it.isLetterOrDigit() || it == '-' || it == '_' }

    /** Keep the in-memory manifest equal to the folder after the successful ops only. */
    fun applyApplied(entries: MutableMap<String, Entry>, applied: List<SyncOp>) {
        for (op in applied) {
            when (op.op) {
                "phone_write" -> entries[op.rel] = Entry(op.rel, op.size, op.sha256, 0L)
                "phone_delete" -> entries.remove(op.rel)
                "phone_rename" -> {
                    val existing = entries.remove(op.from)
                    if (existing != null) entries[op.rel] =
                        Entry(op.rel, existing.size, existing.sha256, existing.mtimeNs)
                }
            }
        }
    }

    data class Entry(val rel: String, val size: Long, val sha256: String, val mtimeNs: Long)
}
