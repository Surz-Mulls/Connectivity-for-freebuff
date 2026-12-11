package dev.continuity.app.core

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ScanPolicyTest {
    private fun page(index: Int) = ScanPolicy.Page("/tmp/page-$index.jpg", index.toLong())

    @Test
    fun `page order can be changed and is bounded`() {
        val pages = listOf(page(0), page(1), page(2))
        assertEquals(listOf(0, 2, 1), ScanPolicy.move(pages, 1, 2).map {
            it.path.substringAfterLast('-').substringBefore('.').toInt()
        })
        assertEquals(pages, ScanPolicy.move(pages, 0, 9))
        assertEquals(listOf(0, 2), ScanPolicy.remove(pages, 1).map {
            it.path.substringAfterLast('-').substringBefore('.').toInt()
        })
        assertEquals(pages, ScanPolicy.remove(pages, 9))
    }

    @Test
    fun `page list refuses more than the cap`() {
        var pages: List<ScanPolicy.Page>? = emptyList()
        repeat(ScanPolicy.MAX_PAGES) { pages = ScanPolicy.add(pages!!, page(it)) }
        assertEquals(ScanPolicy.MAX_PAGES, pages!!.size)
        assertNull(ScanPolicy.add(pages, page(99)))
    }

    @Test
    fun `fit never upscales and keeps the aspect ratio`() {
        assertEquals(1000 to 500, ScanPolicy.fit(1000, 500))
        val (width, height) = ScanPolicy.fit(4000, 2000, 2200)
        assertEquals(2200, width)
        assertEquals(1100, height)
        val (tallWidth, tallHeight) = ScanPolicy.fit(1000, 4000, 2200)
        assertEquals(550, tallWidth)
        assertEquals(2200, tallHeight)
    }

    @Test
    fun `placement centres a portrait page inside an a4 sheet`() {
        val rect = ScanPolicy.placement(1000, 1414)
        val width = rect[2] - rect[0]
        val height = rect[3] - rect[1]
        assertTrue(rect[0] >= ScanPolicy.PAGE_MARGIN - 0.01f)
        assertTrue(rect[1] >= ScanPolicy.PAGE_MARGIN - 0.01f)
        assertTrue(rect[2] <= ScanPolicy.A4_WIDTH - ScanPolicy.PAGE_MARGIN + 0.01f)
        assertTrue(rect[3] <= ScanPolicy.A4_HEIGHT - ScanPolicy.PAGE_MARGIN + 0.01f)
        assertEquals(1000.0 / 1414.0, (width / height).toDouble(), 1e-3)
        assertEquals(ScanPolicy.A4_WIDTH / 2f, (rect[0] + rect[2]) / 2f, 0.01f)
        assertEquals(ScanPolicy.A4_HEIGHT / 2f, (rect[1] + rect[3]) / 2f, 0.01f)
    }

    @Test
    fun `pdf names and export names are safe`() {
        val name = ScanPolicy.pdfName(0)
        assertEquals("scan-19700101-000000.pdf", name)
        assertEquals("scan-notes.pdf", ScanPolicy.exportName("scan-notes"))
        assertEquals("scan-notes.pdf", ScanPolicy.exportName("scan-notes.pdf"))
        assertEquals("scan.pdf", ScanPolicy.exportName("../../scan.pdf"))
    }
}
