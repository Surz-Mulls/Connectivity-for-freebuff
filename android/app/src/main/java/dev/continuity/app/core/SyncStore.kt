package dev.continuity.app.core

import android.content.Context
import android.net.Uri
import android.provider.DocumentsContract
import androidx.documentfile.provider.DocumentFile
import java.io.File
import java.security.MessageDigest
import java.util.UUID

/**
 * SAF adapter for one user-selected tree. It never resolves a raw filesystem path and never asks
 * for broad storage permission: every read and write goes through the persisted tree grant.
 *
 * Scan is all-or-nothing. A file that cannot be hashed, or a folder that exceeds a limit, fails
 * the whole scan: silently omitting an entry would look like a deletion to the desktop.
 */
class SyncStore(private val context: Context, private val treeUri: Uri) {
    private val resolver get() = context.contentResolver
    private val root: DocumentFile? = DocumentFile.fromTreeUri(context, treeUri)

    fun folderLabel(): String = root?.name?.take(120) ?: "Phone folder"

    fun scan(rootId: String): org.json.JSONObject? {
        val tree = root ?: return null
        val entries = ArrayList<SyncPolicy.Entry>()

        fun walk(directory: DocumentFile, prefix: String, depth: Int): Boolean {
            if (depth > SyncPolicy.MAX_DEPTH) return false
            for (child in directory.listFiles()) {
                val name = child.name ?: return false
                if (name.startsWith(".continuity")) continue
                val rel = if (prefix.isEmpty()) name else "$prefix/$name"
                val safe = SyncPolicy.safeRel(rel) ?: return false
                if (child.isDirectory) {
                    if (!walk(child, safe, depth + 1)) return false
                    continue
                }
                if (!child.isFile) return false
                if (entries.size >= SyncPolicy.MAX_ENTRIES) return false
                val size = child.length()
                if (size < 0L || size > SyncPolicy.MAX_FILE_BYTES) return false
                val digest = sha256(child.uri) ?: return false
                entries += SyncPolicy.Entry(safe, size, digest, child.lastModified() * 1_000_000L)
            }
            return true
        }

        if (!walk(tree, "", 1)) return null
        return SyncPolicy.manifest(rootId, folderLabel(), entries)
    }

    fun importFile(rel: String, source: File, replace: Boolean): Boolean {
        val safe = SyncPolicy.safeRel(rel) ?: return false
        val name = SyncPolicy.safeName(safe.substringAfterLast('/')) ?: return false
        if (!source.isFile || source.length() > SyncPolicy.MAX_FILE_BYTES) return false
        val parent = ensureParent(safe) ?: return false
        val existing = parent.findFile(name)
        if (existing != null && (!replace || existing.isDirectory)) return false
        val expected = sha256(source) ?: return false
        val stagingName = ".continuity-${UUID.randomUUID()}-$name.part"
        val staged = parent.createFile("application/octet-stream", stagingName) ?: return false
        val verified = runCatching {
            resolver.openOutputStream(staged.uri, "wt")?.use { output ->
                source.inputStream().use { input -> input.copyTo(output, SyncPolicy.CHUNK) }
            } ?: return false
            staged.length() == source.length() && sha256(staged.uri) == expected
        }.getOrDefault(false)
        if (!verified) {
            staged.delete()
            return false
        }
        // DocumentsProvider has no universal atomic replace API. Keep the old document intact
        // through staging and verification; publish with delete+rename only after verification.
        if (existing != null && !existing.delete()) {
            staged.delete()
            return false
        }
        val published = runCatching {
            DocumentsContract.renameDocument(resolver, staged.uri, name) != null
        }.getOrDefault(false)
        if (!published) staged.delete()
        return published
    }

    fun exportFile(rel: String, destination: File): Boolean {
        val safe = SyncPolicy.safeRel(rel) ?: return false
        val document = find(safe) ?: return false
        if (!document.isFile) return false
        val size = document.length()
        if (size < 0L || size > SyncPolicy.MAX_FILE_BYTES) return false
        return runCatching {
            resolver.openInputStream(document.uri)?.use { input ->
                destination.outputStream().use { output ->
                    input.copyTo(output, SyncPolicy.CHUNK)
                }
            } ?: return false
            destination.length() == size
        }.getOrDefault(false)
    }

    fun delete(rel: String): Boolean {
        val safe = SyncPolicy.safeRel(rel) ?: return false
        val document = find(safe) ?: return false
        if (document.isDirectory) return false
        return runCatching { document.delete() }.getOrDefault(false)
    }

    fun move(from: String, to: String): Boolean {
        val sourceRel = SyncPolicy.safeRel(from) ?: return false
        val targetRel = SyncPolicy.safeRel(to) ?: return false
        val source = find(sourceRel) ?: return false
        if (source.isDirectory) return false
        val parent = ensureParent(targetRel) ?: return false
        val name = SyncPolicy.safeName(targetRel.substringAfterLast('/')) ?: return false
        if (parent.findFile(name) != null) return false
        val moved = runCatching {
            val sourceParent = source.parentFile ?: return false
            DocumentsContract.moveDocument(
                resolver, source.uri, sourceParent.uri, parent.uri
            ) ?: return false
        }.getOrNull() ?: return false
        if (moved.lastPathSegment?.substringAfterLast('/') == name) return true
        return runCatching {
            DocumentsContract.renameDocument(resolver, moved, name) != null
        }.getOrDefault(false)
    }

    fun find(rel: String): DocumentFile? {
        val safe = SyncPolicy.safeRel(rel) ?: return null
        var current = root ?: return null
        val parts = safe.split('/')
        for ((index, part) in parts.withIndex()) {
            val child = current.findFile(part) ?: return null
            if (index < parts.lastIndex && !child.isDirectory) return null
            if (index == parts.lastIndex && !child.isFile) return null
            current = child
        }
        return current
    }

    private fun ensureParent(rel: String): DocumentFile? {
        var current = root ?: return null
        val parts = SyncPolicy.safeRel(rel)?.split('/') ?: return null
        for (part in parts.dropLast(1)) {
            val existing = current.findFile(part)
            current = when {
                existing == null -> current.createDirectory(part) ?: return null
                existing.isDirectory -> existing
                else -> return null
            }
        }
        return current
    }

    private fun sha256(file: File): String? = runCatching {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(SyncPolicy.CHUNK)
            var total = 0L
            while (true) {
                val read = input.read(buffer)
                if (read <= 0) break
                total += read
                if (total > SyncPolicy.MAX_FILE_BYTES) return null
                digest.update(buffer, 0, read)
            }
        }
        digest.digest().joinToString("") { "%02x".format(it) }
    }.getOrNull()

    private fun sha256(uri: Uri): String? = runCatching {
        val digest = MessageDigest.getInstance("SHA-256")
        resolver.openInputStream(uri)?.use { input ->
            val buffer = ByteArray(SyncPolicy.CHUNK)
            var total = 0L
            while (true) {
                val read = input.read(buffer)
                if (read <= 0) break
                total += read
                if (total > SyncPolicy.MAX_FILE_BYTES) return null
                digest.update(buffer, 0, read)
            }
        } ?: return null
        digest.digest().joinToString("") { "%02x".format(it) }
    }.getOrNull()

    /** Wipe staging files this app created for a finished run; never touches user documents. */
    fun clearCache(directory: File) {
        directory.listFiles()?.forEach { it.delete() }
    }
}
