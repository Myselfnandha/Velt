package com.tgpowersuite.app.tv.ui.screens

import android.content.Context
import android.graphics.BitmapFactory
import android.os.SystemClock
import android.util.Log
import android.util.LruCache
import android.widget.Toast
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import com.tgpowersuite.app.TgPowerApp
import com.tgpowersuite.app.core.CoreMessage
import com.tgpowersuite.app.core.TelemetryClient
import com.tgpowersuite.app.data.CredentialStore
import com.tgpowersuite.app.data.LocalDbHelper
import com.tgpowersuite.app.tv.ui.models.TvChatCategory
import com.tgpowersuite.app.tv.ui.models.TvContinueItem
import com.tgpowersuite.app.tv.ui.models.TvDialogItem
import com.tgpowersuite.app.tv.ui.models.TvEpisodeInfo
import com.tgpowersuite.app.tv.ui.models.TvForumTopicItem
import com.tgpowersuite.app.tv.ui.models.TvGridSort
import com.tgpowersuite.app.tv.ui.models.TvMediaItem
import com.tgpowersuite.app.tv.ui.player.TvPlayerRequest
import com.tgpowersuite.app.ui.MainSessionViewModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.isActive
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext

private val tvThumbSemaphore = Semaphore(4)

private object AndroidTvThumbCache {
    private val cache = object : LruCache<String, ImageBitmap>(256) {}
    fun get(key: String): ImageBitmap? = cache.get(key)
    fun put(key: String, bmp: ImageBitmap) {
        cache.put(key, bmp)
    }
}

private object AndroidTvChatPhotoCache {
    private data class Entry(val photoId: String?, val bitmap: ImageBitmap)

    private val cache = object : LruCache<Long, Entry>(128) {}
    private val pendingRefresh = java.util.concurrent.ConcurrentHashMap.newKeySet<Long>()

    fun get(chatId: Long, photoId: String?): ImageBitmap? {
        val entry = cache.get(chatId) ?: return null
        if (!photoId.isNullOrBlank() && entry.photoId != photoId) {
            cache.remove(chatId)
            return null
        }
        return entry.bitmap
    }

    fun put(chatId: Long, photoId: String?, bmp: ImageBitmap) {
        cache.put(chatId, Entry(photoId, bmp))
    }

    fun consumeRefreshFlag(chatId: Long): Boolean = pendingRefresh.remove(chatId)

    fun invalidateAllForRefresh(chatIds: Collection<Long>) {
        cache.evictAll()
        pendingRefresh.addAll(chatIds)
    }

    fun invalidateIfChanged(oldPhotoIds: Map<Long, String?>, newPhotoIds: Map<Long, String?>) {
        for ((chatId, newId) in newPhotoIds) {
            if (!newId.isNullOrBlank() && oldPhotoIds[chatId] != newId) {
                cache.remove(chatId)
            }
        }
    }
}

@Composable
fun TvCinemaScreen(
    isVisible: Boolean = true,
    onPlayMedia3: (TvPlayerRequest) -> Unit,
    onPlayExternalVlc: (CoreMessage, String, Long) -> Unit,
    onFocusHeader: (() -> Unit)? = null,
    onRegisterDownFromHeader: ((() -> Boolean)?) -> Unit = {},
    sessionVm: MainSessionViewModel? = null,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val tvPrefs = remember { context.getSharedPreferences("tv_ui_prefs", Context.MODE_PRIVATE) }
    val sharedDialogs = if (sessionVm != null) sessionVm.dialogs.collectAsState().value else emptyList()

    var rawMessages by remember { mutableStateOf<List<CoreMessage>>(emptyList()) }
    var dialogs by remember { mutableStateOf<List<TvDialogItem>>(emptyList()) }
    var dialogPhotoIds by remember { mutableStateOf<Map<Long, String?>>(emptyMap()) }

    LaunchedEffect(sharedDialogs) {
        if (dialogs.isEmpty() && sharedDialogs.isNotEmpty()) {
            val newPhotoIds = sharedDialogs.associate { it.chatId to it.photoId }
            AndroidTvChatPhotoCache.invalidateIfChanged(dialogPhotoIds, newPhotoIds)
            dialogPhotoIds = newPhotoIds
            dialogs = sharedDialogs.map {
                TvDialogItem(it.chatId, it.title, it.username, it.kind, it.unreadCount, isForum = it.isForum)
            }.distinctBy { it.chatId }
        }
    }
    var photoRefreshEpoch by remember { mutableStateOf(0) }
    var topics by remember { mutableStateOf<List<TvForumTopicItem>>(emptyList()) }
    var selectedTopic by remember { mutableStateOf<TvForumTopicItem?>(null) }
    var showTopicPicker by remember { mutableStateOf(false) }
    var loadingTopics by remember { mutableStateOf(false) }
    var topicsAttemptedChatId by remember { mutableStateOf<Long?>(null) }
    var topicsJob by remember { mutableStateOf<Job?>(null) }
    var selectedChatId by remember {
        mutableStateOf<Long?>(
            if (tvPrefs.contains("selected_chat_id")) {
                tvPrefs.getLong("selected_chat_id", -1L).takeIf { it != -1L && it != 0L }
            } else {
                null
            }
        )
    }
    var selectedChatName by remember { mutableStateOf(tvPrefs.getString("selected_chat_name", "Saved Messages") ?: "Saved Messages") }
    var userClearedChat by remember { mutableStateOf(false) }
    val initialFilter = remember { TvCinemaFilter.ALL }
    val initialSort = remember {
        runCatching { TvCinemaSort.valueOf(tvPrefs.getString("cinema_sort", TvCinemaSort.NEWEST.name)!!) }.getOrDefault(TvCinemaSort.NEWEST)
    }
    val initialViewMode = remember {
        runCatching { TvCinemaViewMode.valueOf(tvPrefs.getString("cinema_view_mode", TvCinemaViewMode.COMPACT.name)!!) }.getOrDefault(TvCinemaViewMode.COMPACT)
    }
    val initialShowDock = remember { tvPrefs.getBoolean("show_chat_dock", true) }
    val initialSearchQuery = remember { tvPrefs.getString("cinema_search", "") ?: "" }
    val initialSeriesTitle = remember { tvPrefs.getString("selected_series_title", null) }
    val initialSeasonNum = remember { if (tvPrefs.contains("selected_season_num")) tvPrefs.getInt("selected_season_num", -1).takeIf { it >= 0 } else null }
    val initialYearLabel = remember { tvPrefs.getString("selected_year_label", null) }
    val initialDockFilter = remember {
        runCatching { DockChatFilter.valueOf(tvPrefs.getString("dock_filter", DockChatFilter.ALL.name)!!) }.getOrDefault(DockChatFilter.ALL)
    }
    val creds = TgPowerApp.instance.credentialStore
    val initialGridSort = remember {
        runCatching { TvGridSort.valueOf(creds.gridSortOrder) }.getOrDefault(TvGridSort.NEWEST)
    }
    val initialChatCategory = remember {
        runCatching {
            TvChatCategory.valueOf(tvPrefs.getString("chat_category", TvChatCategory.ALL.name)!!)
        }.getOrDefault(TvChatCategory.ALL)
    }
    val playbackSummaryText = remember(creds.tvPlayerEngine, creds.tvDecoderMode, creds.tvSubtitleSizeSp) {
        val engineLabel = when (creds.tvPlayerEngine) {
            "libmpv" -> "mpvNova"
            "exoplayer" -> "ExoPlayer"
            "external" -> "External"
            else -> creds.tvPlayerEngine
        }
        "$engineLabel · ${creds.tvDecoderMode.uppercase()} · Subtitles ${creds.tvSubtitleSizeSp}"
    }
    val initialDockSearch = remember { tvPrefs.getString("dock_search", "") ?: "" }
    var continueItems by remember { mutableStateOf<List<TvContinueItem>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var loadJob by remember { mutableStateOf<Job?>(null) }
    var oldestLoadedMsgId by remember { mutableStateOf<Long?>(null) }
    var hasMoreOlder by remember { mutableStateOf(false) }
    var loadingMore by remember { mutableStateOf(false) }
    var loadMoreJob by remember { mutableStateOf<Job?>(null) }

    var loadNotice by remember { mutableStateOf<String?>(null) }
    var streamJob by remember { mutableStateOf<Job?>(null) }

    fun resetPagination() {
        loadMoreJob?.cancel()
        loadMoreJob = null
        loadingMore = false
        oldestLoadedMsgId = null
        hasMoreOlder = false
    }

    fun loadTopics(chatId: Long) {
        topicsJob?.cancel()
        topicsAttemptedChatId = chatId
        loadingTopics = true
        showTopicPicker = true
        topics = emptyList()
        topicsJob = scope.launch {
            try {
                val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrNull()
                val fetchedTopics = if (api != null) {
                    withContext(Dispatchers.IO) {
                        runCatching { api.getForumTopics(chatId = chatId, limit = 100) }
                            .getOrDefault(emptyList())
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
                    }
                } else {
                    emptyList()
                }
                if (!isActive || selectedChatId != chatId) return@launch
                topics = fetchedTopics
                if (fetchedTopics.isEmpty()) {
                    showTopicPicker = false
                }
            } catch (cancelled: kotlinx.coroutines.CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                if (isActive && selectedChatId == chatId) {
                    topics = emptyList()
                    showTopicPicker = false
                }
            } finally {
                if (isActive && selectedChatId == chatId) loadingTopics = false
            }
        }
    }

    fun loadCinema(forceRefresh: Boolean = false) {
        loadJob?.cancel()
        resetPagination()
        loadJob = scope.launch {
            loading = true
            loadNotice = null
            try {
                val db = TgPowerApp.instance.localDb
                val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = forceRefresh).getOrNull()
                if (dialogs.isEmpty() && !forceRefresh && sharedDialogs.isNotEmpty()) {
                    val newPhotoIds = sharedDialogs.associate { it.chatId to it.photoId }
                    AndroidTvChatPhotoCache.invalidateIfChanged(dialogPhotoIds, newPhotoIds)
                    dialogPhotoIds = newPhotoIds
                    dialogs = sharedDialogs.map {
                        TvDialogItem(it.chatId, it.title, it.username, it.kind, it.unreadCount, isForum = it.isForum)
                    }.distinctBy { it.chatId }
                }
                if (api != null && (dialogs.isEmpty() || forceRefresh)) {
                    val fetchedCoreDialogs = withContext(Dispatchers.IO) {
                        runCatching { api.getDialogs(limit = 500) }.getOrNull()
                    }
                    if (!fetchedCoreDialogs.isNullOrEmpty()) {
                        val newPhotoIds = fetchedCoreDialogs.associate { it.chatId to it.photoId }
                        if (forceRefresh) {
                            AndroidTvChatPhotoCache.invalidateAllForRefresh(newPhotoIds.keys)
                            photoRefreshEpoch++
                        } else {
                            AndroidTvChatPhotoCache.invalidateIfChanged(dialogPhotoIds, newPhotoIds)
                        }
                        dialogPhotoIds = newPhotoIds
                        dialogs = fetchedCoreDialogs.map {
                            TvDialogItem(it.chatId, it.title, it.username, it.kind, it.unreadCount, isForum = it.isForum)
                        }.distinctBy { it.chatId }
                    }
                }
                var selfUserId = TgPowerApp.instance.credentialStore.getAccountMetadata(0)?.userId?.takeIf { it > 0L }
                if (selfUserId == null && api != null) {
                    selfUserId = withContext(Dispatchers.IO) {
                        runCatching {
                            api.getAccounts().firstOrNull { it.slot == 0 && it.authorized }?.userId?.takeIf { it > 0L }
                        }.getOrNull()
                    }
                }
                val targetId = selectedChatId?.takeIf { it != 0L }
                if (targetId == null) {
                    if (!userClearedChat) {
                        val me = dialogs.firstOrNull {
                            it.kind == "saved_messages" || it.kind == "saved" || (selfUserId != null && it.chatId == selfUserId)
                        }
                        val resolvedId = me?.chatId?.takeIf { it != 0L } ?: selfUserId
                        if (resolvedId != null) {
                            val resolvedTitle = me?.title?.takeIf { it.isNotBlank() } ?: "Saved Messages"
                            selectedChatId = resolvedId
                            selectedChatName = resolvedTitle
                            tvPrefs.edit()
                                .putLong("selected_chat_id", resolvedId)
                                .putString("selected_chat_name", resolvedTitle)
                                .apply()
                            return@launch
                        }
                    }
                } else if (selectedTopic == null && !showTopicPicker && topicsAttemptedChatId != targetId && dialogs.firstOrNull { it.chatId == targetId }?.isForum == true) {
                    loadTopics(targetId)
                    return@launch
                }
                suspend fun cached(id: Long) = withContext(Dispatchers.IO) {
                    db.getCachedLibrary(chatId = id, limit = 500)
                        .map { it.toCoreMessage() }
                        .distinctBy { it.messageId }
                        .sortedWith(compareByDescending<CoreMessage> { it.date }.thenByDescending { it.messageId })
                }
                if (api != null && targetId != null) {
                    val activeTopicId = selectedTopic?.id
                    val fetchedResult = withContext(Dispatchers.IO) {
                        runCatching {
                            api.getMessages(chatId = targetId, limit = 100, offsetId = 0L, filter = "video", topicId = activeTopicId)
                        }
                    }
                    if (!isActive || targetId != selectedChatId || activeTopicId != selectedTopic?.id) return@launch
                    val page = fetchedResult.getOrNull()
                    if (page != null) {
                        val videos = page
                            .filter { it.media?.kind == "video" }
                            .distinctBy { it.chatId to it.messageId }
                            .sortedWith(compareByDescending<CoreMessage> { it.date }.thenByDescending { it.messageId })
                        rawMessages = videos
                        val minId = page.minOfOrNull { it.messageId }
                        oldestLoadedMsgId = minId
                        hasMoreOlder = minId != null && minId > 1L
                    } else {
                        if (rawMessages.isEmpty()) {
                            rawMessages = cached(targetId)
                            oldestLoadedMsgId = null
                            hasMoreOlder = false
                        }
                        loadNotice = if (rawMessages.isEmpty()) "Could not load videos. Try Refresh."
                            else "Refresh failed · Showing saved results"
                    }
                } else if (targetId != null) {
                    if (rawMessages.isEmpty()) {
                        rawMessages = cached(targetId)
                        oldestLoadedMsgId = null
                        hasMoreOlder = false
                    }
                    loadNotice = if (rawMessages.isEmpty()) "Offline · No cached videos" else "Offline · Saved results"
                } else {
                    rawMessages = emptyList()
                    oldestLoadedMsgId = null
                    hasMoreOlder = false
                    loadNotice = "Choose a chat or reconnect Telegram"
                }
            } catch (cancelled: kotlinx.coroutines.CancellationException) {
                throw cancelled
            } catch (failure: Exception) {
                loadNotice = "Could not update the library. Try Refresh."
            } finally {
                if (isActive) loading = false
            }
        }
    }

    fun loadMoreOlderVideos() {
        val targetId = selectedChatId?.takeIf { it != 0L } ?: return
        if (loading || loadingMore || !hasMoreOlder) return
        val cursor = oldestLoadedMsgId?.takeIf { it > 1L } ?: return
        val activeTopicId = selectedTopic?.id
        loadMoreJob?.cancel()
        loadMoreJob = scope.launch {
            loadingMore = true
            try {
                val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrNull()
                if (api == null) {
                    loadNotice = "Offline · Cannot load older videos"
                    return@launch
                }
                val fetchedResult = withContext(Dispatchers.IO) {
                    runCatching {
                        api.getMessages(
                            chatId = targetId,
                            limit = 100,
                            offsetId = cursor,
                            filter = "video",
                            topicId = activeTopicId,
                        )
                    }
                }
                if (!isActive || targetId != selectedChatId || activeTopicId != selectedTopic?.id) return@launch
                val page = fetchedResult.getOrNull()
                if (page == null) {
                    loadNotice = "Could not load older videos. Try again."
                    return@launch
                }
                val olderPage = page.filter { it.messageId < cursor }
                if (olderPage.isEmpty()) {
                    hasMoreOlder = false
                    return@launch
                }
                val nextOldest = olderPage.minOf { it.messageId }
                val olderVideos = olderPage.filter { it.media?.kind == "video" }
                if (olderVideos.isNotEmpty()) {
                    rawMessages = (rawMessages + olderVideos)
                        .distinctBy { it.chatId to it.messageId }
                        .sortedWith(compareByDescending<CoreMessage> { it.date }.thenByDescending { it.messageId })
                }
                oldestLoadedMsgId = nextOldest
                hasMoreOlder = nextOldest > 1L
                loadNotice = null
            } catch (cancelled: kotlinx.coroutines.CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                if (isActive && targetId == selectedChatId && activeTopicId == selectedTopic?.id) {
                    loadNotice = "Could not load older videos. Try again."
                }
            } finally {
                if (isActive && targetId == selectedChatId && activeTopicId == selectedTopic?.id) {
                    loadingMore = false
                }
            }
        }
    }

    LaunchedEffect(selectedChatId, selectedTopic?.id, showTopicPicker, loadingTopics) {
        if (showTopicPicker || loadingTopics) return@LaunchedEffect
        loadCinema(forceRefresh = false)
    }
    LaunchedEffect(isVisible) {
        if (isVisible) {
            val db = TgPowerApp.instance.localDb
            continueItems = withContext(Dispatchers.IO) {
                try {
                    db.getContinueWatching(limit = 20).map {
                        TvContinueItem(it.chatId, it.messageId, it.title, it.positionMs, it.durationMs)
                    }
                } catch (cancelled: kotlinx.coroutines.CancellationException) {
                    throw cancelled
                } catch (failure: Exception) {
                    emptyList()
                }
            }
        }
    }

    val mediaItems = remember(rawMessages) {
        rawMessages.map { msg ->
            val media = msg.media
            val title = media?.filename?.takeIf { it.isNotBlank() } ?: msg.text.ifBlank { "Video #${msg.messageId}" }
            val ep = LocalDbHelper.parseEpisodeInfo(title)
            TvMediaItem(
                chatId = msg.chatId,
                messageId = msg.messageId,
                title = title,
                filename = media?.filename.orEmpty(),
                sizeBytes = media?.sizeBytes ?: 0L,
                durationSecs = media?.durationSecs ?: 0,
                height = media?.height ?: 0,
                dateEpoch = msg.date,
                episodeInfo = ep?.let { TvEpisodeInfo(it.showTitle, it.season, it.episode) },
                hasThumb = media?.hasThumb ?: false,
            )
        }
    }

    LaunchedEffect(isVisible) { if (!isVisible) streamJob?.cancel() }

    fun launchStream(item: TvMediaItem, resumeMs: Long, useVlc: Boolean) {
        if (!isVisible || streamJob?.isActive == true) return
        val msg = rawMessages.firstOrNull { it.chatId == item.chatId && it.messageId == item.messageId } ?: return
        val media = msg.media ?: return
        streamJob = scope.launch {
            try {
                val fileName = media.filename.takeIf { it.isNotBlank() }
                val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = true).getOrNull()
                if (api == null) {
                    Toast.makeText(context, "Core not ready", Toast.LENGTH_SHORT).show()
                    return@launch
                }
                val effectiveChatId = msg.chatId.takeIf { it != 0L }
                    ?: selectedChatId?.takeIf { it != 0L }
                    ?: TgPowerApp.instance.credentialStore.getAccountMetadata(0)?.userId?.takeIf { it > 0L }
                    ?: 0L
                val resolveStartElapsedMs = SystemClock.elapsedRealtime()
                val streamResult = withContext(Dispatchers.IO) {
                    runCatching {
                        api.getStreamUrl(chatId = effectiveChatId, messageId = msg.messageId, filename = fileName)
                    }.recoverCatching {
                        val refreshedApi = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = true).getOrThrow()
                        refreshedApi.getStreamUrl(chatId = effectiveChatId, messageId = msg.messageId, filename = fileName)
                    }
                }
                val resolveElapsedMs = (SystemClock.elapsedRealtime() - resolveStartElapsedMs).coerceAtLeast(0L)
                val safeMime = media.mimeType
                    ?.substringBefore(';')
                    ?.trim()
                    ?.lowercase(java.util.Locale.ROOT)
                    ?.takeIf { it.length in 1..64 && Regex("^[a-z0-9.+-]+/[a-z0-9.+-]+$").matches(it) }
                val resBucket = when {
                    media.height >= 2000 -> "4k"
                    media.height >= 1000 -> "1080p"
                    media.height >= 700 -> "720p"
                    media.height > 0 -> "sd"
                    else -> "unknown"
                }
                val streamMeta = buildMap<String, Any?> {
                    if (safeMime != null) put("mime", safeMime)
                    put("resolution", resBucket)
                }
                val stream = streamResult.getOrElse { err ->
                    TelemetryClient.track(
                        context = context,
                        event = "stream_error",
                        player = if (useVlc) "vlc" else "media3",
                        durationMs = resolveElapsedMs,
                        errorCode = err::class.java.simpleName,
                        meta = streamMeta,
                    )
                    android.util.Log.e(
                        "TvCinemaScreen",
                        "getStreamUrl failed for chat=${msg.chatId} msg=${msg.messageId}",
                        err,
                    )
                    Toast.makeText(
                        context,
                        "Failed to resolve stream URL: ${err.message ?: err::class.java.simpleName}",
                        Toast.LENGTH_LONG,
                    ).show()
                    return@launch
                }
                TelemetryClient.track(
                    context = context,
                    event = "stream_start",
                    player = if (useVlc) "vlc" else "media3",
                    durationMs = resolveElapsedMs,
                    meta = streamMeta,
                )
                if (useVlc) {
                    onPlayExternalVlc(msg, stream.url, resumeMs)
                } else {
                    onPlayMedia3(
                        TvPlayerRequest(
                            title = item.title,
                            streamUrl = stream.url,
                            chatId = effectiveChatId,
                            messageId = msg.messageId,
                            durationSec = media.durationSecs,
                            resumePositionMs = resumeMs,
                            fileSize = media.sizeBytes,
                            mimeType = media.mimeType,
                        ),
                    )
                }
            } catch (cancelled: kotlinx.coroutines.CancellationException) {
                throw cancelled
            } catch (failure: Exception) {
                Toast.makeText(context, "Cannot start playback", Toast.LENGTH_SHORT).show()
            }
        }
    }

    TvCinemaContent(
        dialogs = dialogs,
        selectedChatId = selectedChatId,
        selectedChatName = selectedChatName,
        videos = mediaItems,
        continueItems = continueItems,
        loading = loading,
        loadingMore = loadingMore,
        hasMore = hasMoreOlder,
        onLoadMore = { loadMoreOlderVideos() },
        isVisible = isVisible,
        loadNotice = loadNotice,
        topics = topics,
        selectedTopic = selectedTopic,
        showTopicPicker = showTopicPicker,
        loadingTopics = loadingTopics,
        onSelectTopic = { topic ->
            resetPagination()
            selectedTopic = topic
            showTopicPicker = false
            rawMessages = emptyList()
            loadNotice = null
            loading = true
        },
        onBackToTopics = {
            val activeIsForum = dialogs.firstOrNull { it.chatId == selectedChatId }?.isForum == true
            if (activeIsForum && topics.isNotEmpty()) {
                showTopicPicker = true
            }
        },
        onBackToChats = {
            topicsJob?.cancel()
            resetPagination()
            showTopicPicker = false
            loadingTopics = false
            selectedTopic = null
            topics = emptyList()
            userClearedChat = true
            selectedChatId = null
            rawMessages = emptyList()
            tvPrefs.edit()
                .remove("selected_chat_id")
                .remove("selected_chat_name")
                .putBoolean("show_chat_dock", true)
                .apply()
        },
        onSelectChat = { id, name ->
            if (id != null && id != 0L) {
                userClearedChat = false
            }
            val resolvedId = id?.takeIf { it != 0L }
                ?: TgPowerApp.instance.credentialStore.getAccountMetadata(0)?.userId?.takeIf { it > 0L }
            val targetDialog = dialogs.firstOrNull { it.chatId == resolvedId }
            if (resolvedId != selectedChatId) {
                loadJob?.cancel()
                topicsJob?.cancel()
                streamJob?.cancel()
                resetPagination()
                rawMessages = emptyList()
                topics = emptyList()
                selectedTopic = null
                loadNotice = null
                if (targetDialog?.isForum == true && resolvedId != null) {
                    loading = false
                    selectedChatId = resolvedId
                    selectedChatName = name
                    loadTopics(resolvedId)
                } else {
                    topicsAttemptedChatId = null
                    loadingTopics = false
                    showTopicPicker = false
                    loading = true
                    selectedChatId = resolvedId
                    selectedChatName = name
                }
            } else {
                selectedChatId = resolvedId
                selectedChatName = name
                if (targetDialog?.isForum == true && !showTopicPicker && resolvedId != null) {
                    loadTopics(resolvedId)
                }
            }
            tvPrefs.edit()
                .putLong("selected_chat_id", resolvedId ?: -1L)
                .putString("selected_chat_name", name)
                .apply()
        },
        selfUserId = TgPowerApp.instance.credentialStore.getAccountMetadata(0)?.userId?.takeIf { it > 0L },
        initialFilter = initialFilter,
        initialSort = initialSort,
        initialViewMode = initialViewMode,
        initialShowChatDock = initialShowDock,
        initialSearchQuery = initialSearchQuery,
        initialSeriesTitle = initialSeriesTitle,
        initialSeasonNum = initialSeasonNum,
        initialYearLabel = initialYearLabel,
        initialDockFilter = initialDockFilter,
        initialDockSearch = initialDockSearch,
        initialGridSort = initialGridSort,
        onGridSortChange = { sort ->
            creds.gridSortOrder = sort.name
            tvPrefs.edit().putString("cinema_sort", sort.name).apply()
        },
        initialChatCategory = initialChatCategory,
        onChatCategoryChange = { category ->
            tvPrefs.edit().putString("chat_category", category.name).apply()
        },
        playbackSummaryText = playbackSummaryText,
        onFocusHeader = onFocusHeader,
        onRegisterDownFromHeader = onRegisterDownFromHeader,
        onFilterChange = { tvPrefs.edit().putString("cinema_filter", it.name).apply() },
        onSortChange = { tvPrefs.edit().putString("cinema_sort", it.name).apply() },
        onViewModeChange = { tvPrefs.edit().putString("cinema_view_mode", it.name).apply() },
        onToggleChatDock = { tvPrefs.edit().putBoolean("show_chat_dock", it).apply() },
        onSearchQueryChange = { tvPrefs.edit().putString("cinema_search", it).apply() },
        onSeriesSelectionChange = { title, season ->
            tvPrefs.edit().apply {
                if (title != null) putString("selected_series_title", title) else remove("selected_series_title")
                if (season != null) putInt("selected_season_num", season) else remove("selected_season_num")
            }.apply()
        },
        onYearSelectionChange = { year ->
            tvPrefs.edit().apply {
                if (year != null) putString("selected_year_label", year) else remove("selected_year_label")
            }.apply()
        },
        onDockFilterChange = { tvPrefs.edit().putString("dock_filter", it.name).apply() },
        onDockSearchChange = { tvPrefs.edit().putString("dock_search", it).apply() },
        onRefresh = {
            val activeId = selectedChatId
            if (showTopicPicker && activeId != null && dialogs.firstOrNull { it.chatId == activeId }?.isForum == true) {
                loadTopics(activeId)
            } else {
                loadCinema(forceRefresh = true)
            }
        },
        onPlay = { item, resumeMs ->
            val useExternal = creds.tvPlayerEngine == CredentialStore.TV_ENGINE_EXTERNAL
            launchStream(item, resumeMs, useVlc = useExternal)
        },
        onPlayVlc = { item, resumeMs -> launchStream(item, resumeMs, useVlc = true) },
        thumbProvider = { chatId, messageId ->
            val key = "${chatId}_${messageId}"
            var bmp by remember(key) { mutableStateOf(AndroidTvThumbCache.get(key)) }
            LaunchedEffect(key, isVisible) {
                if (!isVisible || bmp != null || chatId == 0L || messageId == 0L) return@LaunchedEffect
                val loaded = withContext(Dispatchers.IO) {
                    tvThumbSemaphore.withPermit {
                        val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrNull() ?: return@withPermit null
                        var result: ImageBitmap? = null
                        for (attempt in 0..1) {
                            val attemptRes = runCatching {
                                val bytes = api.fetchThumbnailBytes(chatId = chatId, messageId = messageId) ?: return@runCatching null
                                BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap()
                            }
                            attemptRes.exceptionOrNull()?.let { err ->
                                if (err is kotlinx.coroutines.CancellationException) throw err
                            }
                            result = attemptRes.getOrNull()
                            if (result != null) break
                            attemptRes.exceptionOrNull()?.let { err ->
                                Log.w("TvCinemaScreen", "Thumb fetch failed (attempt ${attempt + 1}) for $key: ${err.message}", err)
                            }
                            if (attempt == 0) delay(400L)
                        }
                        result
                    }
                }
                if (loaded != null) {
                    AndroidTvThumbCache.put(key, loaded)
                    bmp = loaded
                }
            }
            bmp
        },
        chatPhotoProvider = { chatId ->
            val photoId = dialogPhotoIds[chatId]
            var bmp by remember(chatId, photoId, photoRefreshEpoch) {
                mutableStateOf(AndroidTvChatPhotoCache.get(chatId, photoId))
            }
            LaunchedEffect(chatId, photoId, photoRefreshEpoch, isVisible) {
                if (!isVisible || bmp != null || chatId == 0L) return@LaunchedEffect
                val shouldRefresh = AndroidTvChatPhotoCache.consumeRefreshFlag(chatId)
                val loaded = withContext(Dispatchers.IO) {
                    val photoRes = runCatching {
                        val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrNull() ?: return@runCatching null
                        val bytes = api.fetchChatPhotoBytes(
                            chatId = chatId,
                            photoId = photoId,
                            refresh = shouldRefresh,
                        ) ?: return@runCatching null
                        BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap()
                    }
                    photoRes.exceptionOrNull()?.let { err ->
                        if (err is kotlinx.coroutines.CancellationException) throw err
                    }
                    photoRes.getOrNull()
                }
                if (loaded != null) {
                    AndroidTvChatPhotoCache.put(chatId, photoId, loaded)
                    bmp = loaded
                }
            }
            bmp
        },
    )
}
