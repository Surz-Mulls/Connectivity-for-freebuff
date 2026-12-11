package dev.continuity.app.core

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SyncPolicyTest {
    private val sha = "a".repeat(64)

    @Test
    fun `safeRel rejects traversal absolute backslash and reserved names`() {
        assertEquals("docs/a.txt", SyncPolicy.safeRel("docs/a.txt"))
        for (bad in listOf(null, "", "/etc/passwd", "a/../../b", "a//b", "a\\b",
            "./a", "a/./b", "../a", "a/.continuity-trash/x", "a\u0000b")) {
            assertNull("accepted $bad", SyncPolicy.safeRel(bad))
        }
        assertNull(SyncPolicy.safeRel("a/" + "b".repeat(300)))
    }

    @Test
    fun `root id is stable per tree and hides the uri`() {
        val uri = "content://com.android.providers.downloads.documents/tree/primary%3ADocs"
        val first = SyncPolicy.rootId(uri)
        assertEquals(first, SyncPolicy.rootId(uri))
        assertEquals(32, first.length)
        assertFalse(first.contains("content"))
        assertTrue(SyncPolicy.isRootId(first))
    }

    @Test
    fun `plan parsing accepts only well formed ops`() {
        val plan = JSONArray()
            .put(JSONObject().put("op", "phone_write").put("rel", "a.txt")
                .put("size", 5).put("sha256", sha).put("replace", true))
            .put(JSONObject().put("op", "desktop_write").put("rel", "b/c.bin")
                .put("size", 9).put("sha256", sha))
            .put(JSONObject().put("op", "phone_delete").put("rel", "old.txt")
                .put("sha256", sha))
            .put(JSONObject().put("op", "phone_rename").put("from", "x.txt")
                .put("to", "y.txt"))
        val ops = SyncPolicy.parseOps(plan)
        assertNotNull(ops)
        assertEquals(listOf("phone_write", "desktop_write", "phone_delete", "phone_rename"),
            ops!!.map { it.op })
        assertTrue(ops[0].replace)
        assertEquals("y.txt", ops[3].rel)
        assertEquals("x.txt", ops[3].from)
    }

    @Test
    fun `one bad op rejects the whole plan`() {
        val bad = JSONArray()
            .put(JSONObject().put("op", "phone_write").put("rel", "../a")
                .put("size", 1).put("sha256", sha))
        assertNull(SyncPolicy.parseOps(bad))
        val unknown = JSONArray()
            .put(JSONObject().put("op", "shell").put("rel", "a").put("sha256", sha))
        assertNull(SyncPolicy.parseOps(unknown))
        val oversize = JSONArray()
            .put(JSONObject().put("op", "phone_write").put("rel", "a")
                .put("size", SyncPolicy.MAX_FILE_BYTES + 1).put("sha256", sha))
        assertNull(SyncPolicy.parseOps(oversize))
    }

    @Test
    fun `chunk sizing never exceeds the protocol chunk`() {
        assertEquals(0, SyncPolicy.chunkFor(0))
        assertEquals(10, SyncPolicy.chunkFor(10))
        assertEquals(SyncPolicy.CHUNK, SyncPolicy.chunkFor(SyncPolicy.CHUNK.toLong()))
        assertEquals(SyncPolicy.CHUNK, SyncPolicy.chunkFor(10L * 1024 * 1024))
    }

    @Test
    fun `manifest is ordered and bounded`() {
        val entries = listOf(
            SyncPolicy.Entry("b.txt", 2, sha, 0),
            SyncPolicy.Entry("a.txt", 1, sha, 0),
        )
        val rootId = SyncPolicy.rootId("content://tree/1")
        val manifest = SyncPolicy.manifest(rootId, "Docs", entries)
        assertNotNull(manifest)
        val array = manifest!!.getJSONArray("entries")
        assertEquals("a.txt", array.getJSONObject(0).getString("rel"))
        assertEquals(rootId, manifest.getString("root_id"))
        assertNull(SyncPolicy.manifest(rootId, "Docs",
            List(SyncPolicy.MAX_ENTRIES + 1) { SyncPolicy.Entry("f$it", 1, sha, 0) }))
    }

    @Test
    fun `applied ops update the in memory manifest`() {
        val entries = mutableMapOf(
            "a.txt" to SyncPolicy.Entry("a.txt", 1, sha, 0),
            "old.txt" to SyncPolicy.Entry("old.txt", 2, sha, 0),
        )
        SyncPolicy.applyApplied(entries, listOf(
            SyncPolicy.SyncOp("phone_write", "new.txt", "", 3, "b".repeat(64), true),
            SyncPolicy.SyncOp("phone_delete", "a.txt", "", 0, sha, false),
            SyncPolicy.SyncOp("phone_rename", "moved.txt", "old.txt", 0, "", false),
        ))
        assertEquals(setOf("new.txt", "moved.txt"), entries.keys)
        assertEquals(2, entries["moved.txt"]!!.size)
    }
}
