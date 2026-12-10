package dev.continuity.app.core

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.net.Uri
import android.os.Build
import android.provider.MediaStore
import android.util.Base64
import android.util.Size
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream

/**
 * Scoped recent-photo shelf. The app never asks for broad storage and never scans the whole
 * gallery. Android 14+ partial visual-media access returns only the user-selected photos; when
 * that is denied the system picker remains the fallback. Thumbnails are bounded and only leave
 * the phone as an explicit response to a paired desktop request.
 */
object PhotoShelf {
    const val MAX_ITEMS = 50
    const val MAX_THUMB_B64 = 64 * 1024

    data class Photo(
        val id: String,
        val uri: Uri,
        val name: String,
        val mime: String,
        val size: Long,
        val date: String,
    )

    fun permissionGranted(context: Context): Boolean {
        val images = context.checkSelfPermission(Manifest.permission.READ_MEDIA_IMAGES) ==
            PackageManager.PERMISSION_GRANTED
        if (images) return true
        return Build.VERSION.SDK_INT >= 34 &&
            context.checkSelfPermission(Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED) ==
            PackageManager.PERMISSION_GRANTED
    }

    fun query(context: Context, limit: Int = 40): List<Photo> {
        require(limit in 1..MAX_ITEMS)
        if (!permissionGranted(context)) return emptyList()
        val collection = MediaStore.Images.Media.EXTERNAL_CONTENT_URI
        val projection = arrayOf(
            MediaStore.Images.Media._ID,
            MediaStore.Images.Media.DISPLAY_NAME,
            MediaStore.Images.Media.MIME_TYPE,
            MediaStore.Images.Media.SIZE,
            MediaStore.Images.Media.DATE_MODIFIED,
        )
        val photos = mutableListOf<Photo>()
        context.contentResolver.query(
            collection, projection, null, null,
            "${MediaStore.Images.Media.DATE_MODIFIED} DESC",
        )?.use { cursor ->
            val idColumn = cursor.getColumnIndexOrThrow(MediaStore.Images.Media._ID)
            val nameColumn = cursor.getColumnIndexOrThrow(MediaStore.Images.Media.DISPLAY_NAME)
            val mimeColumn = cursor.getColumnIndexOrThrow(MediaStore.Images.Media.MIME_TYPE)
            val sizeColumn = cursor.getColumnIndexOrThrow(MediaStore.Images.Media.SIZE)
            val dateColumn = cursor.getColumnIndexOrThrow(MediaStore.Images.Media.DATE_MODIFIED)
            while (cursor.moveToNext() && photos.size < limit) {
                val id = cursor.getLong(idColumn)
                val mime = cursor.getString(mimeColumn) ?: "image/jpeg"
                if (mime !in setOf("image/jpeg", "image/png", "image/webp", "image/heic",
                        "image/heif")) continue
                val name = (cursor.getString(nameColumn) ?: "photo-$id").take(120)
                photos += Photo(
                    id = "media:$id",
                    uri = Uri.withAppendedPath(collection, id.toString()),
                    name = name,
                    mime = mime,
                    size = cursor.getLong(sizeColumn).coerceAtLeast(0),
                    date = cursor.getLong(dateColumn).toString(),
                )
            }
        }
        return photos
    }

    fun thumbnail(context: Context, uri: Uri): String {
        return runCatching {
            val bitmap = context.contentResolver.loadThumbnail(uri, Size(160, 160), null)
            var quality = 72
            var bytes: ByteArray
            do {
                val out = ByteArrayOutputStream()
                bitmap.compress(Bitmap.CompressFormat.JPEG, quality, out)
                bytes = out.toByteArray()
                quality -= 12
            } while (bytes.size > 40 * 1024 && quality > 20)
            bitmap.recycle()
            if (bytes.size > MAX_THUMB_B64) "" else
                Base64.encodeToString(bytes, Base64.NO_WRAP)
        }.getOrDefault("")
    }

    fun payload(context: Context, limit: Int = 40): JSONObject {
        val items = JSONArray()
        for (photo in query(context, limit)) {
            items.put(JSONObject()
                .put("id", photo.id)
                .put("name", photo.name)
                .put("mime", photo.mime)
                .put("size", photo.size)
                .put("date", photo.date)
                .put("thumbnail", thumbnail(context, photo.uri)))
        }
        return JSONObject().put("items", items)
    }
}
