package dev.continuity.app.core

import java.time.Instant
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter

/**
 * Pure policy for a multi-page scan: page order, bounds, export naming and PDF placement.
 *
 * Capture is a visible system camera per page; this type holds no camera or storage access, so
 * ordering and geometry are unit-testable without a device. Edge detection and perspective
 * correction are not part of this policy and are reported as unimplemented.
 */
object ScanPolicy {
    const val MAX_PAGES = 40
    /** Longest edge kept when a captured page is written into the PDF. */
    const val MAX_EDGE = 2_200
    const val A4_WIDTH = 595f
    const val A4_HEIGHT = 842f
    const val PAGE_MARGIN = 24f
    const val MAX_SOURCE_BYTES = 64L * 1024 * 1024

    data class Page(val path: String, val addedAt: Long)

    fun add(pages: List<Page>, page: Page): List<Page>? =
        if (pages.size >= MAX_PAGES) null else pages + page

    fun remove(pages: List<Page>, index: Int): List<Page> =
        if (index !in pages.indices) pages else pages.filterIndexed { i, _ -> i != index }

    /** Move one page to [to]; out-of-range indexes return the list unchanged. */
    fun move(pages: List<Page>, from: Int, to: Int): List<Page> {
        if (from !in pages.indices || to !in pages.indices || from == to) return pages
        val copy = pages.toMutableList()
        val page = copy.removeAt(from)
        copy.add(to, page)
        return copy
    }

    fun pageFileName(index: Int): String = "page-%02d.jpg".format(index + 1)

    /** UTC name, deterministic for tests: `scan-20261211-120000.pdf`. */
    fun pdfName(epochMillis: Long): String {
        val stamp = DateTimeFormatter.ofPattern("yyyyMMdd-HHmmss")
            .withZone(ZoneOffset.UTC)
            .format(Instant.ofEpochMilli(epochMillis))
        return "scan-$stamp.pdf"
    }

    /** Fit inside [maxEdge] without upscaling; always at least one pixel per side. */
    fun fit(width: Int, height: Int, maxEdge: Int = MAX_EDGE): Pair<Int, Int> {
        require(width > 0 && height > 0) { "image has no pixels" }
        require(maxEdge > 0) { "maxEdge must be positive" }
        val longest = maxOf(width, height)
        if (longest <= maxEdge) return width to height
        val scale = maxEdge.toDouble() / longest
        return maxOf(1, (width * scale).toInt()) to maxOf(1, (height * scale).toInt())
    }

    /** Rect that centres the page image on an A4 sheet without cropping it. */
    fun placement(width: Int, height: Int, pageWidth: Float = A4_WIDTH,
                  pageHeight: Float = A4_HEIGHT, margin: Float = PAGE_MARGIN): FloatArray {
        require(width > 0 && height > 0)
        val availableWidth = pageWidth - margin * 2
        val availableHeight = pageHeight - margin * 2
        require(availableWidth > 0f && availableHeight > 0f) { "page is smaller than its margin" }
        val scale = minOf(availableWidth / width, availableHeight / height)
        val drawnWidth = width * scale
        val drawnHeight = height * scale
        val left = (pageWidth - drawnWidth) / 2f
        val top = (pageHeight - drawnHeight) / 2f
        return floatArrayOf(left, top, left + drawnWidth, top + drawnHeight)
    }

    /** Safe output name for a saved PDF; never trusts a provider-supplied display name. */
    fun exportName(base: String): String {
        // A provider display name may contain a path; only its leaf is ever used, and a leading
        // dot is removed so the export cannot become a hidden file.
        val leaf = base.substringAfterLast('/').substringAfterLast('\\')
        val cleaned = leaf
            .filter { it.isLetterOrDigit() || it == '-' || it == '_' || it == '.' }
            .trimStart('.')
            .ifEmpty { "scan" }
        return if (cleaned.endsWith(".pdf") && cleaned.length > 4) cleaned else "$cleaned.pdf"
    }
}
