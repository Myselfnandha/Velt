package com.tgpowersuite.app.ui

import com.tgpowersuite.app.core.CoreDialog
import org.junit.Assert.assertEquals
import org.junit.Test

class MainSessionViewModelTest {

    @Test
    fun mergeWithSavedMessagesReturnsOriginalListWhenSelfUserIdInvalid() {
        val dialogs = listOf(
            CoreDialog(chatId = 10L, title = "Movies", username = null, kind = "channel", unreadCount = 2),
        )
        assertEquals(dialogs, MainSessionViewModel.mergeWithSavedMessages(dialogs, 0L))
        assertEquals(dialogs, MainSessionViewModel.mergeWithSavedMessages(dialogs, -5L))
    }

    @Test
    fun mergeWithSavedMessagesPinsSavedMessagesFirstWithoutDuplicates() {
        val dialogs = listOf(
            CoreDialog(chatId = 10L, title = "Movies", username = null, kind = "channel", unreadCount = 2),
            CoreDialog(chatId = 999L, title = "Alice", username = "alice", kind = "user", unreadCount = 4),
            CoreDialog(chatId = 20L, title = "Series", username = null, kind = "group", unreadCount = 0),
        )

        val merged = MainSessionViewModel.mergeWithSavedMessages(dialogs, selfUserId = 999L)
        assertEquals(3, merged.size)
        assertEquals(999L, merged[0].chatId)
        assertEquals("Saved Messages", merged[0].title)
        assertEquals(MainSessionViewModel.KIND_SAVED_MESSAGES, merged[0].kind)
        assertEquals("alice", merged[0].username)
        assertEquals(4, merged[0].unreadCount)
        assertEquals(listOf(10L, 20L), merged.drop(1).map { it.chatId })
    }

    @Test
    fun mergeWithSavedMessagesSynthesizesSavedMessagesWhenAbsent() {
        val dialogs = listOf(
            CoreDialog(chatId = 10L, title = "Movies", username = null, kind = "channel", unreadCount = 1),
        )

        val merged = MainSessionViewModel.mergeWithSavedMessages(dialogs, selfUserId = 777L)
        assertEquals(2, merged.size)
        assertEquals(777L, merged[0].chatId)
        assertEquals("Saved Messages", merged[0].title)
        assertEquals(MainSessionViewModel.KIND_SAVED_MESSAGES, merged[0].kind)
        assertEquals(0, merged[0].unreadCount)
        assertEquals(10L, merged[1].chatId)
    }
}
