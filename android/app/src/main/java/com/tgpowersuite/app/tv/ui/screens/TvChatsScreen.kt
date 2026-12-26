package com.tgpowersuite.app.tv.ui.screens

import android.graphics.BitmapFactory
import android.util.LruCache
import android.widget.Toast
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import com.tgpowersuite.app.TgPowerApp
import com.tgpowersuite.app.tv.ui.models.TvChatMsgItem
import com.tgpowersuite.app.tv.ui.models.TvDialogItem
import com.tgpowersuite.app.tv.ui.models.TvForumTopicItem
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.Locale

@Composable
fun TvChatsScreen() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var dialogs by remember { mutableStateOf<List<TvDialogItem>>(emptyList()) }
    var selectedDialog by remember { mutableStateOf<TvDialogItem?>(null) }
    var topics by remember { mutableStateOf<List<TvForumTopicItem>>(emptyList()) }
    var selectedTopic by remember { mutableStateOf<TvForumTopicItem?>(null) }
    var showTopicPicker by remember { mutableStateOf(false) }
    var loadingTopics by remember { mutableStateOf(false) }
    var messages by remember { mutableStateOf<List<TvChatMsgItem>>(emptyList()) }
    var loadingDialogs by remember { mutableStateOf(true) }
    var loadingMessages by remember { mutableStateOf(false) }

    val photoCache = remember { object : LruCache<Long, ImageBitmap>(64) {} }
    var dialogPhotoIds by remember { mutableStateOf<Map<Long, String?>>(emptyMap()) }

    fun loadDialogs() {
        scope.launch {
            loadingDialogs = true
            val loadedCore = withContext(Dispatchers.IO) {
                val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrNull() ?: return@withContext emptyList()
                runCatching { api.getDialogs(limit = 500) }.getOrDefault(emptyList())
            }
            dialogPhotoIds = loadedCore.associate { it.chatId to it.photoId }
            val loaded = loadedCore.map {
                TvDialogItem(it.chatId, it.title, it.username, it.kind, it.unreadCount, isForum = it.isForum)
            }
            val selfUserId = TgPowerApp.instance.credentialStore.getAccountMetadata(0)?.userId?.takeIf { it > 0L }
            val existingSaved = loaded.firstOrNull {
                it.kind == "saved_messages" || it.kind == "saved" || (selfUserId != null && it.chatId == selfUserId)
            }
            val merged = when {
                existingSaved != null && existingSaved.kind != "saved_messages" ->
                    listOf(existingSaved.copy(kind = "saved_messages", title = existingSaved.title.ifBlank { "Saved Messages" })) +
                        loaded.filterNot { it.chatId == existingSaved.chatId }
                existingSaved == null && selfUserId != null ->
                    listOf(TvDialogItem(chatId = selfUserId, title = "Saved Messages", username = null, kind = "saved_messages", unreadCount = 0)) +
                        loaded
                else -> loaded
            }
            dialogs = merged
            if (selectedDialog == null) {
                selectedDialog = merged.firstOrNull {
                    it.kind == "saved_messages" || (selfUserId != null && it.chatId == selfUserId)
                }
            }
            loadingDialogs = false
        }
    }

    LaunchedEffect(Unit) { loadDialogs() }

    var refresh by remember { mutableStateOf(0) }
    LaunchedEffect(selectedDialog?.chatId) {
        val dlg = selectedDialog ?: run {
            topics = emptyList()
            selectedTopic = null
            showTopicPicker = false
            loadingTopics = false
            return@LaunchedEffect
        }
        if (dlg.isForum) {
            loadingTopics = true
            showTopicPicker = true
            selectedTopic = null
            topics = emptyList()
            messages = emptyList()
            val fetchedTopics = withContext(Dispatchers.IO) {
                val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrNull() ?: return@withContext emptyList()
                try {
                    api.getForumTopics(chatId = dlg.chatId, limit = 100)
                        .map {
                            TvForumTopicItem(
                                id = it.id,
                                title = it.title,
                                iconColor = it.iconColor,
                                unreadCount = it.unreadCount,
                                lastDateSec = it.lastDateSec,
                                closed = it.closed,
                                pinned = it.pinned,
                            )
                        }
                } catch (e: CancellationException) {
                    throw e
                } catch (_: Exception) {
                    // fall back to flat messages if topic fetch fails
                    emptyList()
                }
            }
            if (!isActive || selectedDialog?.chatId != dlg.chatId) return@LaunchedEffect
            topics = fetchedTopics
            loadingTopics = false
            if (fetchedTopics.isEmpty()) {
                showTopicPicker = false
            }
        } else {
            topics = emptyList()
            selectedTopic = null
            showTopicPicker = false
            loadingTopics = false
        }
    }

    LaunchedEffect(selectedDialog?.chatId, selectedTopic?.id, showTopicPicker, refresh) {
        val dlg = selectedDialog ?: return@LaunchedEffect
        if (showTopicPicker || (dlg.isForum && loadingTopics)) return@LaunchedEffect
        val topicId = selectedTopic?.id
        loadingMessages = true
        val fetchedMessages = withContext(Dispatchers.IO) {
            val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrNull() ?: return@withContext emptyList()
            try {
                api.getMessages(chatId = dlg.chatId, limit = 50, topicId = topicId).map { msg ->
                    TvChatMsgItem(
                        messageId = msg.messageId,
                        text = msg.text,
                        mediaBadge = msg.media?.let { it.filename.ifBlank { it.kind.uppercase(Locale.US) } },
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                emptyList()
            }
        }
        if (!isActive || selectedDialog?.chatId != dlg.chatId || selectedTopic?.id != topicId) return@LaunchedEffect
        messages = fetchedMessages
        loadingMessages = false
    }

    TvChatsContent(
        dialogs = dialogs,
        selectedDialog = selectedDialog,
        messages = messages,
        loadingDialogs = loadingDialogs,
        loadingMessages = loadingMessages,
        topics = topics,
        selectedTopic = selectedTopic,
        showTopicPicker = showTopicPicker,
        loadingTopics = loadingTopics,
        onSelectTopic = { topic ->
            selectedTopic = topic
            showTopicPicker = false
            messages = emptyList()
            loadingMessages = true
        },
        onBackToTopics = {
            if (selectedDialog?.isForum == true && topics.isNotEmpty()) {
                showTopicPicker = true
            }
        },
        onBackToChats = {
            selectedDialog = null
            selectedTopic = null
            topics = emptyList()
            messages = emptyList()
            showTopicPicker = false
            loadingTopics = false
            loadingMessages = false
        },
        chatPhotoProvider = { chatId ->
            val photoId = dialogPhotoIds[chatId]
            var bmp by remember(chatId, photoId) { mutableStateOf(photoCache.get(chatId)) }
            LaunchedEffect(chatId, photoId) {
                if (bmp != null || chatId == 0L) return@LaunchedEffect
                val loaded = withContext(Dispatchers.IO) {
                    runCatching {
                        val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrNull()
                            ?: return@runCatching null
                        val bytes = api.fetchChatPhotoBytes(chatId = chatId, photoId = photoId)
                            ?: return@runCatching null
                        BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap()
                    }.getOrNull()
                }
                if (loaded != null) {
                    photoCache.put(chatId, loaded)
                    bmp = loaded
                }
            }
            bmp
        },
        onRefreshDialogs = { loadDialogs() },
        onSelectDialog = {
            if (it.chatId != selectedDialog?.chatId) {
                messages = emptyList()
                topics = emptyList()
                selectedTopic = null
                if (it.isForum) {
                    loadingTopics = true
                    showTopicPicker = true
                    loadingMessages = false
                } else {
                    loadingTopics = false
                    showTopicPicker = false
                    loadingMessages = true
                }
            }
            selectedDialog = it
        },
        selfUserId = TgPowerApp.instance.credentialStore.getAccountMetadata(0)?.userId?.takeIf { it > 0L },
        onSendMessage = { chatId, txt ->
            val sentTopicId = if (selectedDialog?.chatId == chatId) selectedTopic?.id else null
            val replyTo = sentTopicId?.toLong()
            scope.launch {
                val sent = withContext(Dispatchers.IO) {
                    val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrNull() ?: return@withContext null
                    runCatching { api.sendMessage(chatId = chatId, text = txt, replyTo = replyTo) }.getOrNull()
                }
                if (sent != null) {
                    if (selectedDialog?.chatId == chatId && selectedTopic?.id == sentTopicId) refresh++
                } else {
                    Toast.makeText(context, "Failed to send message", Toast.LENGTH_SHORT).show()
                }
            }
        },
    )
}
