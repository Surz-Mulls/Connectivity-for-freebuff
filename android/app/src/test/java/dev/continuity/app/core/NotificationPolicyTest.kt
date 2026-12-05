package dev.continuity.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class NotificationPolicyTest {
    @Test
    fun secretNotificationsAreAlwaysRedacted() {
        val content = NotificationPolicy.content(
            secret = true, private = false, includeSensitive = true,
            title = "Bank", text = "code 123456",
        )
        assertEquals("Private notification", content.title)
        assertEquals("Notification content is not mirrored (Android secret visibility)", content.text)
        assertEquals(true, content.sensitive)
    }

    @Test
    fun privateNotificationsRespectTheSensitiveOptIn() {
        val hidden = NotificationPolicy.content(
            secret = false, private = true, includeSensitive = false,
            title = "Chat", text = "hello",
        )
        assertEquals("Private notification", hidden.title)
        assertEquals("Notification content is hidden by your privacy settings", hidden.text)
        val shared = NotificationPolicy.content(
            secret = false, private = true, includeSensitive = true,
            title = "Chat", text = "hello",
        )
        assertEquals("Chat", shared.title)
        assertEquals("hello", shared.text)
        assertEquals(true, shared.sensitive)
    }

    @Test
    fun publicNotificationsPassThrough() {
        val content = NotificationPolicy.content(
            secret = false, private = false, includeSensitive = false,
            title = "Build", text = "finished",
        )
        assertEquals("Build", content.title)
        assertEquals("finished", content.text)
        assertEquals(false, content.sensitive)
    }

    @Test
    fun onlyTheExactReplyActionIsAccepted() {
        val replies = setOf(0, 2)
        assertEquals(0, NotificationPolicy.replyIndex("a0", 3, replies))
        assertEquals(2, NotificationPolicy.replyIndex("a2", 3, replies))
        assertNull(NotificationPolicy.replyIndex("a1", 3, replies))
        assertNull(NotificationPolicy.replyIndex("a9", 3, replies))
        assertNull(NotificationPolicy.replyIndex("a-1", 3, replies))
        assertNull(NotificationPolicy.replyIndex("dismiss", 3, replies))
        assertNull(NotificationPolicy.replyIndex("", 3, replies))
    }
}
