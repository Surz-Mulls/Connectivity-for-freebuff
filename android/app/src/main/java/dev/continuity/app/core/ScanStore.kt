package dev.continuity.app.core

import android.content.ContentValues
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.pdf.PdfDocument
import android.net.Uri
import android.os.Environment
import android.provider.MediaStore
import java.io.File

/**
 * Multi-page scan storage: visible per-page captures in the app cache and one PDF in Downloads.
 * Every page is decoded with a bounded sample size; nothing is written to shared storage until the
 * user presses Save PDF, and that write goes through MediaStore with IS_PENDING.
 */
object ScanStore {
    private fun directory(context: Context): File =
        File(context.cacheDir, "scan").apply { mkdirs() }

    fun newPageFile(context: Context): File =
        File.createTempFile("page-", ".jpg", directory(context))

    fun clear(context: Context) {
        directory(context).listFiles()?.forEach { it.delete() }
    }

    /** @return the public PDF document, or null when the export failed. */
    fun writePdf(context: Context, pages: List<File>, name: String): Uri? {
        if (pages.isEmpty()) return null
        val document = PdfDocument()
        try {
            pages.forEachIndexed { index, file ->
                if (!file.isFile || file.length() > ScanPolicy.MAX_SOURCE_BYTES) return null
                val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
                BitmapFactory.decodeFile(file.absolutePath, bounds)
                val width = bounds.outWidth
                val height = bounds.outHeight
                if (width <= 0 || height <= 0) return null
                val (targetWidth, targetHeight) = ScanPolicy.fit(width, height)
                val options = BitmapFactory.Options().apply {
                    inSampleSize = sampleSize(width, height, targetWidth, targetHeight)
                }
                val bitmap = BitmapFactory.decodeFile(file.absolutePath, options) ?: return null
                val page = document.startPage(
                    PdfDocument.PageInfo.Builder(
                        ScanPolicy.A4_WIDTH.toInt(), ScanPolicy.A4_HEIGHT.toInt(), index + 1
                    ).create()
                )
                page.canvas.drawColor(Color.WHITE)
                val rect = ScanPolicy.placement(bitmap.width, bitmap.height)
                page.canvas.drawBitmap(
                    bitmap, null,
                    RectF(rect[0], rect[1], rect[2], rect[3]),
                    Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)
                )
                document.finishPage(page)
                bitmap.recycle()
            }
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, ScanPolicy.exportName(name))
                put(MediaStore.Downloads.MIME_TYPE, "application/pdf")
                put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS)
                put(MediaStore.Downloads.IS_PENDING, 1)
            }
            val collection = MediaStore.Downloads.EXTERNAL_CONTENT_URI
            val uri = context.contentResolver.insert(collection, values) ?: return null
            val stream = runCatching { context.contentResolver.openOutputStream(uri) }
                .getOrNull()
            if (stream == null) {
                context.contentResolver.delete(uri, null, null)
                return null
            }
            val ok = runCatching {
                stream.use { document.writeTo(it) }
                true
            }.getOrDefault(false)
            if (!ok) {
                context.contentResolver.delete(uri, null, null)
                return null
            }
            context.contentResolver.update(
                uri, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null
            )
            return uri
        } catch (exc: Exception) {
            return null
        } finally {
            document.close()
        }
    }

    fun readBounds(file: File): Pair<Int, Int>? {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(file.absolutePath, bounds)
        return if (bounds.outWidth > 0 && bounds.outHeight > 0)
            bounds.outWidth to bounds.outHeight else null
    }

    private fun sampleSize(width: Int, height: Int, targetWidth: Int, targetHeight: Int): Int {
        var sample = 1
        while (width / (sample * 2) >= targetWidth && height / (sample * 2) >= targetHeight) {
            sample *= 2
        }
        return sample
    }
}
