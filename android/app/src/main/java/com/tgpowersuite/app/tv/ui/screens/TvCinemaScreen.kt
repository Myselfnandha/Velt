package com.tgpowersuite.app.tv.ui.screens

import android.content.Context
import android.graphics.BitmapFactory
import android.util.Log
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
import com.tgpowersuite.app.core.CoreMessage
import com.tgpowersuite.app.core.TelemetryClient
import com.tgpowersuite.app.data.LocalDbHelper
import com.tgpowersuite.app.tv.ui.models.TvContinueItem
import com.tgpowersuite.app.tv.ui.models.TvDialogItem
import com.tgpowersuite.app.tv.ui.models.TvEpisodeInfo
import com.tgpowersuite.app.tv.ui.models.TvMediaItem
import com.tgpowersuite.app.tv.ui.player.TvPlayerRequest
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
    private val cache = object : LruCache<Long, ImageBitmap>(128) {}
    fun get(chatId: Long): ImageBitmap? = cache.get(chatId)
    fun put(chatId: Long, bmp: ImageBitmap) {
        cache.put(chatId, bmp)
    }
}

@Composable
fun TvCinemaScreen(
    isVisible: Boolean = true,
    onPlayMedia3: (TvPlayerRequest) -> Unit,
    onPlayExternalVlc: (CoreMessage, String, Long) -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val tvPrefs = remember { context.getSharedPreferences("tv_ui_prefs", Context.MODE_PRIVATE) }

    var rawMessages by remember { mutableStateOf<List<CoreMessage>>(emptyList()) }
    var dialogs by remember { mutableStateOf<List<TvDialogItem>>(emptyList()) }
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
    val initialDockSearch = remember { tvPrefs.getString("dock_search", "") ?: "" }
    var continueItems by remember { mutableStateOf<List<TvContinueItem>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var loadJob by remember { mutableStateOf<Job?>(null) }

    var loadNotice by remember { mutableStateOf<String?>(null) }
    var streamJob by remember { mutableStateOf<Job?>(null) }

    fun loadCinema(forceRefresh: Boolean = false) {
        loadJob?.cancel()
        loadJob = scope.launch {
            loading = true
            loadNotice = null
            try {
                val db = TgPowerApp.instance.localDb
                val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = forceRefresh).getOrNull()
                if (api != null && (dialogs.isEmpty() || forceRefresh)) {
                    val fetchedDialogs = withContext(Dispatchers.IO) {
                        runCatching { api.getDialogs(limit = 500) }.getOrNull()?.map {
                            TvDialogItem(it.chatId, it.title, it.username, it.kind, it.unreadCount)
                        }
                    }
                    if (!fetchedDialogs.isNullOrEmpty()) {
                        dialogs = fetchedDialogs.distinctBy { it.chatId }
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
                        // The effect keyed to the resolved ID owns the first fetch.
                        return@launch
                    }
                }
                suspend fun cached(id: Long) = withContext(Dispatchers.IO) {
                    db.getCachedLibrary(limit = 250).filter { it.chatId == id }
                        .map { it.toCoreMessage() }.distinctBy { it.messageId }
                }
                if (api != null && targetId != null) {
                    val fetchedResult = withContext(Dispatchers.IO) {
                        runCatching {
                            api.getMessages(chatId = targetId, limit = 100, filter = "video")
                                .filter { it.media?.kind == "video" }
                        }
                    }
                    if (!isActive || targetId != selectedChatId) return@launch
                    val result = fetchedResult.getOrNull()
                    if (result != null) {
                        rawMessages = result.distinctBy { it.chatId to it.messageId }
                    } else {
                        if (rawMessages.isEmpty()) rawMessages = cached(targetId)
                        loadNotice = if (rawMessages.isEmpty()) "Could not load videos. Try Refresh."
                            else "Refresh failed · Showing saved results"
                    }
                } else if (targetId != null) {
                    if (rawMessages.isEmpty()) rawMessages = cached(targetId)
                    loadNotice = if (rawMessages.isEmpty()) "Offline · No cached videos" else "Offline · Saved results"
                } else {
                    rawMessages = emptyList()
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

    LaunchedEffect(selectedChatId) { loadCinema(forceRefresh = false) }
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
                val streamResult = withContext(Dispatchers.IO) {
                    runCatching {
                        api.getStreamUrl(chatId = effectiveChatId, messageId = msg.messageId, filename = fileName)
                    }.recoverCatching {
                        val refreshedApi = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = true).getOrThrow()
                        refreshedApi.getStreamUrl(chatId = effectiveChatId, messageId = msg.messageId, filename = fileName)
                    }
                }
                val stream = streamResult.getOrElse { err ->
                    TelemetryClient.track(
                        context = context,
                        event = "stream_error",
                        player = if (useVlc) "vlc" else "media3",
                        errorCode = err::class.java.simpleName,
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
        isVisible = isVisible,
        loadNotice = loadNotice,
        onSelectChat = { id, name ->
            val resolvedId = id?.takeIf { it != 0L }
                ?: TgPowerApp.instance.credentialStore.getAccountMetadata(0)?.userId?.takeIf { it > 0L }
            if (resolvedId != selectedChatId) {
                loadJob?.cancel()
                streamJob?.cancel()
                rawMessages = emptyList()
                loadNotice = null
                loading = true
            }
            selectedChatId = resolvedId
            selectedChatName = name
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
        onRefresh = { loadCinema(forceRefresh = true) },
        onPlay = { item, resumeMs ->
            val preferVlc = TgPowerApp.instance.credentialStore.preferredPlayerPackage != null
            launchStream(item, resumeMs, useVlc = preferVlc)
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
            var bmp by remember(chatId) { mutableStateOf(AndroidTvChatPhotoCache.get(chatId)) }
            LaunchedEffect(chatId, isVisible) {
                if (!isVisible || bmp != null || chatId == 0L) return@LaunchedEffect
                val loaded = withContext(Dispatchers.IO) {
                    runCatching {
                        val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrNull() ?: return@runCatching null
                        val bytes = api.fetchChatPhotoBytes(chatId = chatId) ?: return@runCatching null
                        BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap()
                    }.getOrNull()
                }
                if (loaded != null) {
                    AndroidTvChatPhotoCache.put(chatId, loaded)
                    bmp = loaded
                }
            }
            bmp
        },
    )
}
