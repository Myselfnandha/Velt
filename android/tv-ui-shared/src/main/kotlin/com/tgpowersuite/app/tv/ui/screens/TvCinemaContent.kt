package com.tgpowersuite.app.tv.ui.screens

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandHorizontally
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkHorizontally
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyGridState
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.itemsIndexed
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Bookmark
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.PushPin
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.focus.FocusDirection
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.zIndex
import com.tgpowersuite.app.tv.ui.components.LocalTvLastFocus
import com.tgpowersuite.app.tv.ui.components.TvIconButton
import com.tgpowersuite.app.tv.ui.components.TvSecondaryButton
import com.tgpowersuite.app.tv.ui.components.TvSortPill
import com.tgpowersuite.app.tv.ui.components.TvThumbBox
import com.tgpowersuite.app.tv.ui.components.TvTopicSelectorPane
import com.tgpowersuite.app.tv.ui.components.requestFocusWithRetry
import com.tgpowersuite.app.tv.ui.components.tvFocusCard
import com.tgpowersuite.app.tv.ui.models.TvChatCategory
import com.tgpowersuite.app.tv.ui.models.TvContinueItem
import com.tgpowersuite.app.tv.ui.models.TvDialogItem
import com.tgpowersuite.app.tv.ui.models.TvFormatters
import com.tgpowersuite.app.tv.ui.models.TvForumTopicItem
import com.tgpowersuite.app.tv.ui.models.TvGridSort
import com.tgpowersuite.app.tv.ui.models.TvMediaItem
import com.tgpowersuite.app.tv.ui.theme.LocalTPotPalette
import com.tgpowersuite.app.tv.ui.theme.TvTokens
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale

enum class TvCinemaFilter(val label: String) {
    ALL("All Videos"),
    MOVIES("Movies"),
    SERIES("Series"),
}

enum class TvCinemaSort(val label: String) {
    NEWEST("Newest"),
    SIZE("Largest"),
    NAME("A-Z");

    fun toGridSort(): TvGridSort = when (this) {
        NEWEST -> TvGridSort.NEWEST
        SIZE -> TvGridSort.LARGEST
        NAME -> TvGridSort.NAME
    }
}

enum class TvCinemaViewMode {
    LARGE,
    COMPACT,
    STANDARD,
}

enum class DockChatFilter(val label: String) {
    ALL("All"),
    CHANNELS("Channels"),
    CHATS("Chats"),
    GROUPS("Groups"),
    BOTS("Bots"),
    SAVED("Saved"),
    CONTACTS("Contacts");

    fun toChatCategory(): TvChatCategory = when (this) {
        ALL, SAVED -> TvChatCategory.ALL
        CHANNELS -> TvChatCategory.CHANNELS
        CHATS, CONTACTS -> TvChatCategory.PRIVATE
        GROUPS -> TvChatCategory.GROUPS
        BOTS -> TvChatCategory.BOTS
    }
}

private fun TvGridSort.toLegacyCinemaSort(): TvCinemaSort = when (this) {
    TvGridSort.NEWEST, TvGridSort.OLDEST -> TvCinemaSort.NEWEST
    TvGridSort.LARGEST, TvGridSort.SMALLEST -> TvCinemaSort.SIZE
    TvGridSort.NAME -> TvCinemaSort.NAME
}

private fun TvChatCategory.toLegacyDockFilter(): DockChatFilter = when (this) {
    TvChatCategory.ALL -> DockChatFilter.ALL
    TvChatCategory.CHANNELS -> DockChatFilter.CHANNELS
    TvChatCategory.GROUPS, TvChatCategory.SUPERGROUPS -> DockChatFilter.GROUPS
    TvChatCategory.PRIVATE -> DockChatFilter.CHATS
    TvChatCategory.BOTS -> DockChatFilter.BOTS
}

/**
 * Platform-provided back handler hook so shared Compose UI (`tv-ui-shared`) can intercept
 * system back presses on Android without pulling `androidx.activity` into desktop `:tv-preview`.
 */
val LocalTvBackHandler = compositionLocalOf<@Composable (enabled: Boolean, onBack: () -> Unit) -> Unit> {
    { _, _ -> }
}

/**
 * Platform-provided resume hook so shared Compose UI (`tv-ui-shared`) can observe Android
 * `Lifecycle.Event.ON_RESUME` without pulling `androidx.lifecycle` into desktop `:tv-preview`.
 */
val LocalTvOnResume = compositionLocalOf<@Composable (onResume: () -> Unit) -> Unit> {
    { _ -> }
}

@Composable
fun TvCinemaContent(
    dialogs: List<TvDialogItem>,
    selectedChatId: Long?,
    selectedChatName: String,
    videos: List<TvMediaItem>,
    continueItems: List<TvContinueItem>,
    loading: Boolean,
    onSelectChat: (Long?, String) -> Unit,
    onRefresh: () -> Unit,
    onPlay: (TvMediaItem, Long) -> Unit,
    onPlayVlc: (TvMediaItem, Long) -> Unit = onPlay,
    thumbProvider: @Composable (Long, Long) -> ImageBitmap? = { _, _ -> null },
    chatPhotoProvider: @Composable (Long) -> ImageBitmap? = { null },
    initialFilter: TvCinemaFilter = TvCinemaFilter.ALL,
    initialSort: TvCinemaSort = TvCinemaSort.NEWEST,
    initialViewMode: TvCinemaViewMode = TvCinemaViewMode.COMPACT,
    initialShowChatDock: Boolean = true,
    initialSearchQuery: String = "",
    initialSeriesTitle: String? = null,
    initialSeasonNum: Int? = null,
    initialYearLabel: String? = null,
    initialDockFilter: DockChatFilter = DockChatFilter.ALL,
    initialDockSearch: String = "",
    onFilterChange: (TvCinemaFilter) -> Unit = {},
    onSortChange: (TvCinemaSort) -> Unit = {},
    onViewModeChange: (TvCinemaViewMode) -> Unit = {},
    onToggleChatDock: (Boolean) -> Unit = {},
    onSearchQueryChange: (String) -> Unit = {},
    onSeriesSelectionChange: (String?, Int?) -> Unit = { _, _ -> },
    onYearSelectionChange: (String?) -> Unit = {},
    onDockFilterChange: (DockChatFilter) -> Unit = {},
    onDockSearchChange: (String) -> Unit = {},
    selfUserId: Long? = null,
    isVisible: Boolean = true,
    loadNotice: String? = null,
    topics: List<TvForumTopicItem> = emptyList(),
    selectedTopic: TvForumTopicItem? = null,
    showTopicPicker: Boolean = false,
    loadingTopics: Boolean = false,
    onSelectTopic: (TvForumTopicItem?) -> Unit = {},
    onBackToTopics: () -> Unit = {},
    initialGridSort: TvGridSort? = null,
    onGridSortChange: (TvGridSort) -> Unit = {},
    initialChatCategory: TvChatCategory? = null,
    onChatCategoryChange: (TvChatCategory) -> Unit = {},
    onBackToChats: () -> Unit = {},
    playbackSummaryText: String = "mpvNova · HW+ · Subtitles 24",
    onFocusHeader: (() -> Unit)? = null,
    onRegisterDownFromHeader: ((() -> Boolean)?) -> Unit = {},
    loadingMore: Boolean = false,
    hasMore: Boolean = false,
    onLoadMore: () -> Unit = {},
) {
    val p = LocalTPotPalette.current
    val lastFocus = LocalTvLastFocus.current

    var gridSort by remember(initialGridSort, initialSort) {
        mutableStateOf(initialGridSort ?: initialSort.toGridSort())
    }
    var sortMenuOpen by remember { mutableStateOf(false) }

    var searchQuery by remember { mutableStateOf(initialSearchQuery) }
    var dockSearch by remember { mutableStateOf(initialDockSearch) }

    var chatCategory by remember(initialChatCategory, initialDockFilter) {
        mutableStateOf(initialChatCategory ?: initialDockFilter.toChatCategory())
    }

    var showChatDock by remember {
        mutableStateOf(
            when {
                selectedChatId == null -> true
                showTopicPicker -> true
                else -> initialShowChatDock
            },
        )
    }

    var detailVideo by remember(selectedChatId, selectedTopic?.id) { mutableStateOf<TvMediaItem?>(null) }
    var wasDetailOpen by remember { mutableStateOf(false) }

    val dockListState = rememberLazyListState()
    val selectedDialog = remember(dialogs, selectedChatId) {
        dialogs.firstOrNull { it.chatId == selectedChatId }
    }
    val isSelectedSupergroup = selectedDialog?.isSupergroup == true || selectedDialog?.isForum == true
    val showingTopicsInDock = showTopicPicker && selectedDialog != null && isSelectedSupergroup

    LaunchedEffect(showingTopicsInDock) {
        // pop the dock back open if forum topics finish loading while folded
        if (showingTopicsInDock && !showChatDock) {
            showChatDock = true
            onToggleChatDock(true)
        }
    }

    val firstMediaFocus = remember { FocusRequester() }
    val firstVisibleMediaFocus = remember { FocusRequester() }
    val restoreMediaFocus = remember { FocusRequester() }
    val emptyRefreshFocus = remember { FocusRequester() }
    val gridSearchFocus = remember { FocusRequester() }
    val refreshButtonFocus = remember { FocusRequester() }
    val dockCategoryFocus = remember { FocusRequester() }
    val activeDockCategoryFocus = remember { FocusRequester() }
    LaunchedEffect(detailVideo != null, isVisible) {
        val closed = wasDetailOpen && detailVideo == null
        wasDetailOpen = detailVideo != null
        if (closed && isVisible) {
            if (!requestFocusWithRetry(restoreMediaFocus) &&
                !requestFocusWithRetry(firstVisibleMediaFocus)
            ) {
                requestFocusWithRetry(firstMediaFocus)
            }
        }
    }
    val sortMenuTriggerFocus = remember { FocusRequester() }
    var wasSortMenuOpen by remember { mutableStateOf(false) }

    LaunchedEffect(sortMenuOpen) {
        if (wasSortMenuOpen && !sortMenuOpen) {
            requestFocusWithRetry(sortMenuTriggerFocus)
        }
        wasSortMenuOpen = sortMenuOpen
    }
    val mediaAreaFocus = remember { FocusRequester() }
    val selectedChatFocus = remember { FocusRequester() }
    val firstVisibleChatFocus = remember { FocusRequester() }
    val topicFirstFocus = remember { FocusRequester() }
    var pendingDockFocusToolbar by remember { mutableStateOf(false) }
    var pendingFocusGridAfterLoad by remember { mutableStateOf(false) }
    var didRequestInitialFocus by remember { mutableStateOf(false) }
    var cinemaHasFocus by remember { mutableStateOf(false) }

    val gridScopeKey = "$selectedChatId:${selectedTopic?.id}"
    val gridState = rememberLazyGridState()
    var anchorMediaKey by rememberSaveable(gridScopeKey) { mutableStateOf<String?>(null) }
    var savedGridIndex by rememberSaveable(gridScopeKey) { mutableStateOf(0) }
    var savedGridOffset by rememberSaveable(gridScopeKey) { mutableStateOf(0) }
    var hasPlayedSinceVisible by rememberSaveable(gridScopeKey) { mutableStateOf(false) }
    var lastFocusedChatId by rememberSaveable { mutableStateOf<Long?>(null) }
    var savedDockIndex by rememberSaveable { mutableStateOf(0) }
    var savedDockOffset by rememberSaveable { mutableStateOf(0) }
    var resumeRestoreNonce by remember { mutableStateOf(0) }
    var dockResumeRestoreNonce by remember { mutableStateOf(0) }
    var wasVisible by remember { mutableStateOf(isVisible) }

    val savePlaybackAnchor: (TvMediaItem) -> Unit = { media ->
        anchorMediaKey = media.mediaKey
        savedGridIndex = gridState.firstVisibleItemIndex
        savedGridOffset = gridState.firstVisibleItemScrollOffset
        hasPlayedSinceVisible = true
    }

    val saveDockAnchor: (Long?) -> Unit = { chatId ->
        lastFocusedChatId = chatId
        savedDockIndex = dockListState.firstVisibleItemIndex
        savedDockOffset = dockListState.firstVisibleItemScrollOffset
    }

    LocalTvOnResume.current {
        if (!isVisible) return@current
        when {
            showChatDock && !showingTopicsInDock && lastFocusedChatId != null -> dockResumeRestoreNonce++
            (hasPlayedSinceVisible || anchorMediaKey != null) && !showChatDock && detailVideo == null -> resumeRestoreNonce++
        }
    }

    LaunchedEffect(dockResumeRestoreNonce) {
        if (dockResumeRestoreNonce == 0) return@LaunchedEffect
        if (!isVisible || !showChatDock || showingTopicsInDock) return@LaunchedEffect
        withFrameNanos { }
        if (dockListState.firstVisibleItemIndex != savedDockIndex ||
            dockListState.firstVisibleItemScrollOffset != savedDockOffset
        ) {
            runCatching {
                dockListState.scrollToItem(savedDockIndex, savedDockOffset)
            }
            withFrameNanos { }
        }
        if (!requestFocusWithRetry(selectedChatFocus)) {
            requestFocusWithRetry(firstVisibleChatFocus)
        }
    }

    LaunchedEffect(isVisible) {
        val becameVisible = !wasVisible && isVisible
        wasVisible = isVisible
        if (becameVisible && (hasPlayedSinceVisible || anchorMediaKey != null) && !showChatDock && detailVideo == null) {
            resumeRestoreNonce++
        }
    }

    val sortedFilteredVideos = remember(videos, gridSort, searchQuery) {
        val q = searchQuery.trim().lowercase(Locale.US)
        val base = videos.filter { item ->
            q.isEmpty() ||
                item.title.lowercase(Locale.US).contains(q) ||
                item.filename.lowercase(Locale.US).contains(q)
        }
        when (gridSort) {
            TvGridSort.NEWEST -> base.sortedWith(compareByDescending<TvMediaItem> { it.dateEpoch }.thenByDescending { it.messageId })
            TvGridSort.OLDEST -> base.sortedWith(compareBy<TvMediaItem> { it.dateEpoch }.thenBy { it.messageId })
            TvGridSort.LARGEST -> base.sortedWith(compareByDescending<TvMediaItem> { it.sizeBytes }.thenByDescending { it.messageId })
            TvGridSort.SMALLEST -> base.sortedWith(compareBy<TvMediaItem> { it.sizeBytes }.thenBy { it.messageId })
            TvGridSort.NAME -> base.sortedWith(compareBy<TvMediaItem> { it.title.lowercase(Locale.US) }.thenBy { it.messageId })
        }
    }

    LaunchedEffect(resumeRestoreNonce) {
        if (resumeRestoreNonce == 0) return@LaunchedEffect
        if (!isVisible || showChatDock || detailVideo != null) return@LaunchedEffect
        if (sortedFilteredVideos.isEmpty()) return@LaunchedEffect
        withFrameNanos { }
        if (hasPlayedSinceVisible &&
            (gridState.firstVisibleItemIndex != savedGridIndex ||
                gridState.firstVisibleItemScrollOffset != savedGridOffset)
        ) {
            runCatching {
                gridState.scrollToItem(savedGridIndex, savedGridOffset)
            }
            withFrameNanos { }
        }
        val restored = requestFocusWithRetry(restoreMediaFocus) ||
            requestFocusWithRetry(firstVisibleMediaFocus) ||
            requestFocusWithRetry(firstMediaFocus)
        if (restored) {
            hasPlayedSinceVisible = false
        }
    }

    val handleSelectDialog: (TvDialogItem) -> Unit = { dlg ->
        val supergroup = dlg.isSupergroup || dlg.isForum
        onSelectChat(dlg.chatId, dlg.title)
        if (supergroup) {
            showChatDock = true
            onToggleChatDock(true)
        } else {
            showChatDock = false
            onToggleChatDock(false)
        }
    }

    val handleSelectTopic: (TvForumTopicItem?) -> Unit = { topic ->
        onSelectTopic(topic)
        showChatDock = false
        onToggleChatDock(false)
    }

    val focusGridFromDock: () -> Boolean = {
        restoreMediaFocus.tryTvFocus() ||
            firstVisibleMediaFocus.tryTvFocus() ||
            firstMediaFocus.tryTvFocus() ||
            emptyRefreshFocus.tryTvFocus() ||
            gridSearchFocus.tryTvFocus()
    }
    val focusDockToolbar: () -> Boolean = {
        if (showingTopicsInDock) {
            topicFirstFocus.tryTvFocus()
        } else {
            activeDockCategoryFocus.tryTvFocus() ||
                dockCategoryFocus.tryTvFocus()
        }
    }

    val handleBackToChats: () -> Unit = {
        onBackToChats()
        onSelectChat(null, "")
        showChatDock = true
        onToggleChatDock(true)
    }

    LocalTvBackHandler.current(isVisible && detailVideo != null) {
        detailVideo = null
    }
    LocalTvBackHandler.current(isVisible && detailVideo == null && showingTopicsInDock) {
        handleBackToChats()
    }
    LocalTvBackHandler.current(isVisible && detailVideo == null && !showingTopicsInDock && !showChatDock) {
        if (selectedTopic != null || isSelectedSupergroup) {
            onBackToTopics()
        }
        showChatDock = true
        onToggleChatDock(true)
    }

    DisposableEffect(isVisible, showChatDock, showingTopicsInDock, selectedChatId, sortedFilteredVideos.size) {
        if (isVisible) {
            onRegisterDownFromHeader {
                when {
                    showChatDock && showingTopicsInDock -> topicFirstFocus.tryTvFocus()
                    showChatDock -> activeDockCategoryFocus.tryTvFocus() || dockCategoryFocus.tryTvFocus() || selectedChatFocus.tryTvFocus() || firstVisibleChatFocus.tryTvFocus()
                    sortedFilteredVideos.isNotEmpty() -> restoreMediaFocus.tryTvFocus() || firstVisibleMediaFocus.tryTvFocus() || firstMediaFocus.tryTvFocus() || gridSearchFocus.tryTvFocus()
                    else -> emptyRefreshFocus.tryTvFocus() || gridSearchFocus.tryTvFocus() || sortMenuTriggerFocus.tryTvFocus() || refreshButtonFocus.tryTvFocus()
                }
            }
        }
        onDispose {
            if (isVisible) onRegisterDownFromHeader(null)
        }
    }

    var sawLoadingForScope by remember(selectedChatId, selectedTopic?.id) { mutableStateOf(loading || loadingTopics) }
    LaunchedEffect(loading, loadingTopics) {
        if (loading || loadingTopics) {
            sawLoadingForScope = true
        }
    }

    var wasShowChatDock by remember { mutableStateOf(showChatDock) }
    LaunchedEffect(showChatDock) {
        val dockClosed = wasShowChatDock && !showChatDock
        val dockOpened = !wasShowChatDock && showChatDock
        wasShowChatDock = showChatDock
        if (!isVisible) return@LaunchedEffect
        if (dockClosed) {
            pendingFocusGridAfterLoad = true
            if (sortedFilteredVideos.isNotEmpty()) {
                repeat(4) { attempt ->
                    withFrameNanos { }
                    if (attempt > 0) kotlinx.coroutines.delay(50L)
                    if (restoreMediaFocus.tryTvFocus() ||
                        firstVisibleMediaFocus.tryTvFocus() ||
                        firstMediaFocus.tryTvFocus()
                    ) {
                        pendingFocusGridAfterLoad = false
                        return@LaunchedEffect
                    }
                }
            }
        } else if (dockOpened) {
            pendingFocusGridAfterLoad = false
            val targetToolbar = pendingDockFocusToolbar
            pendingDockFocusToolbar = false
            if (targetToolbar) {
                repeat(4) { attempt ->
                    withFrameNanos { }
                    if (attempt > 0) kotlinx.coroutines.delay(50L)
                    if (focusDockToolbar()) return@LaunchedEffect
                }
            }
            if (showingTopicsInDock) {
                requestFocusWithRetry(topicFirstFocus)
            } else if (!requestFocusWithRetry(selectedChatFocus)) {
                requestFocusWithRetry(firstVisibleChatFocus)
            }
        }
    }

    LaunchedEffect(pendingFocusGridAfterLoad, loading, loadingTopics, sawLoadingForScope, sortedFilteredVideos.isNotEmpty(), showChatDock, isVisible, selectedChatId, selectedTopic?.id) {
        if (!isVisible || showChatDock || !pendingFocusGridAfterLoad) return@LaunchedEffect
        if (loading || loadingTopics) return@LaunchedEffect
        if (sortedFilteredVideos.isNotEmpty()) {
            repeat(4) { attempt ->
                withFrameNanos { }
                if (attempt > 0) kotlinx.coroutines.delay(50L)
                if (restoreMediaFocus.tryTvFocus() ||
                    firstVisibleMediaFocus.tryTvFocus() ||
                    firstMediaFocus.tryTvFocus()
                ) {
                    pendingFocusGridAfterLoad = false
                    return@LaunchedEffect
                }
            }
        } else {
            if (!sawLoadingForScope) {
                kotlinx.coroutines.delay(250L)
                if (loading || loadingTopics || sortedFilteredVideos.isNotEmpty() || showChatDock || !pendingFocusGridAfterLoad) {
                    return@LaunchedEffect
                }
            }
            pendingFocusGridAfterLoad = false
            if (!requestFocusWithRetry(emptyRefreshFocus)) {
                requestFocusWithRetry(gridSearchFocus)
            }
        }
    }

    LaunchedEffect(isVisible, showChatDock, selectedChatId, sortedFilteredVideos.isNotEmpty(), loading, loadingTopics) {
        if (!isVisible) return@LaunchedEffect
        if (!didRequestInitialFocus && !cinemaHasFocus) {
            val ok = when {
                showChatDock && showingTopicsInDock -> requestFocusWithRetry(topicFirstFocus)
                showChatDock -> requestFocusWithRetry(selectedChatFocus) || requestFocusWithRetry(firstVisibleChatFocus)
                sortedFilteredVideos.isNotEmpty() -> requestFocusWithRetry(restoreMediaFocus) || requestFocusWithRetry(firstVisibleMediaFocus) || requestFocusWithRetry(firstMediaFocus)
                loading || loadingTopics -> false
                else -> requestFocusWithRetry(emptyRefreshFocus) || requestFocusWithRetry(gridSearchFocus) || requestFocusWithRetry(sortMenuTriggerFocus) || requestFocusWithRetry(refreshButtonFocus)
            }
            if (ok) didRequestInitialFocus = true
        } else if (!showChatDock && !loading && !loadingTopics && sortedFilteredVideos.isEmpty() && !cinemaHasFocus) {
            requestFocusWithRetry(emptyRefreshFocus) || requestFocusWithRetry(gridSearchFocus) || requestFocusWithRetry(sortMenuTriggerFocus) || requestFocusWithRetry(refreshButtonFocus)
        }
    }

    BoxWithConstraints(
        modifier = Modifier
            .fillMaxSize()
            .background(p.bgRoot)
            .onFocusChanged { cinemaHasFocus = it.hasFocus },
    ) {
        val totalWidth = maxWidth
        val dockWidth = (totalWidth * TvTokens.DockWidthFraction).coerceIn(240.dp, 360.dp)

        Row(
            modifier = Modifier
                .fillMaxSize()
                .focusProperties { canFocus = detailVideo == null },
        ) {
            AnimatedVisibility(
                visible = showChatDock,
                enter = expandHorizontally(
                    animationSpec = tween(240),
                    expandFrom = Alignment.Start,
                ) + fadeIn(tween(180)),
                exit = shrinkHorizontally(
                    animationSpec = tween(220),
                    shrinkTowards = Alignment.Start,
                ) + fadeOut(tween(160)),
            ) {
                Row(modifier = Modifier.width(dockWidth).fillMaxHeight()) {
                    Column(
                        modifier = Modifier
                            .weight(1f)
                            .fillMaxHeight()
                            .focusGroup()
                            .background(p.bgSurface)
                            .padding(horizontal = 14.dp, vertical = 14.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        if (showingTopicsInDock) {
                            val activeDialog = requireNotNull(selectedDialog)
                            TvTopicSelectorPane(
                                topics = topics,
                                selectedTopic = selectedTopic,
                                loading = loadingTopics,
                                onSelectTopic = handleSelectTopic,
                                headerSubtitle = activeDialog.title,
                                initialFocusRequester = topicFirstFocus,
                                onBackToChats = handleBackToChats,
                                onFocusHeader = onFocusHeader,
                                onFocusRight = focusGridFromDock,
                                modifier = Modifier.fillMaxSize(),
                            )
                        } else {
                            Text(
                                text = "Chats (${dialogs.size})",
                                color = p.textPrimary,
                                fontSize = 18.sp,
                                fontWeight = FontWeight.Bold,
                                maxLines = 1,
                            )

                            val dockCategoryPills = remember {
                                listOf(
                                    TvChatCategory.ALL to "All",
                                    TvChatCategory.CHANNELS to "Channel",
                                    TvChatCategory.GROUPS to "Group",
                                    TvChatCategory.BOTS to "Bot",
                                    TvChatCategory.PRIVATE to "Contact",
                                )
                            }
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .horizontalScroll(rememberScrollState())
                                    .onPreviewKeyEvent { ev ->
                                        if (ev.type == KeyEventType.KeyDown && ev.key == Key.DirectionUp && onFocusHeader != null) {
                                            onFocusHeader()
                                            true
                                        } else {
                                            false
                                        }
                                    }
                                    .padding(vertical = 2.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                dockCategoryPills.forEachIndexed { idx, (cat, label) ->
                                    val active = chatCategory == cat ||
                                        (cat == TvChatCategory.GROUPS && chatCategory == TvChatCategory.SUPERGROUPS)
                                    val pillInteraction = remember { MutableInteractionSource() }
                                    val pillFocused by pillInteraction.collectIsFocusedAsState()
                                    val pillPressed by pillInteraction.collectIsPressedAsState()
                                    Box(
                                        modifier = Modifier
                                            .then(if (idx == 0) Modifier.focusRequester(dockCategoryFocus) else Modifier)
                                            .then(if (active) Modifier.focusRequester(activeDockCategoryFocus) else Modifier)
                                            .onPreviewKeyEvent { ev ->
                                                if (ev.type == KeyEventType.KeyDown &&
                                                    ev.key == Key.DirectionRight &&
                                                    idx == dockCategoryPills.lastIndex &&
                                                    selectedChatId != null
                                                ) {
                                                    focusGridFromDock()
                                                } else {
                                                    false
                                                }
                                            }
                                            .tvFocusCard(
                                                focused = pillFocused,
                                                pressed = pillPressed,
                                                shape = RoundedCornerShape(999.dp),
                                                scaleFactor = TvTokens.FocusScale,
                                                baseBorderWidth = 1.dp,
                                                baseBorderColor = if (active) p.accentBright.copy(alpha = 0.7f) else p.borderSubtle,
                                                elevation = 0.dp,
                                                applyBackgroundTint = false,
                                            )
                                            .clip(RoundedCornerShape(999.dp))
                                            .background(if (active) p.accentDim else p.bgSurfaceAlt.copy(alpha = 0.75f))
                                            .clickable(interactionSource = pillInteraction, indication = null) {
                                                chatCategory = cat
                                                onChatCategoryChange(cat)
                                                onDockFilterChange(cat.toLegacyDockFilter())
                                            }
                                            .padding(horizontal = 10.dp, vertical = 5.dp),
                                        contentAlignment = Alignment.Center,
                                    ) {
                                        Text(
                                            text = label,
                                            color = if (active) p.accentBright else p.textSecondary,
                                            fontSize = 12.sp,
                                            fontWeight = if (active) FontWeight.Bold else FontWeight.Medium,
                                            maxLines = 1,
                                        )
                                    }
                                }
                            }

                            var dockSearchFocused by remember { mutableStateOf(false) }
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(horizontal = 2.dp, vertical = 2.dp)
                                    .height(38.dp)
                                    .tvFocusCard(
                                        focused = dockSearchFocused,
                                        shape = RoundedCornerShape(10.dp),
                                        scaleFactor = TvTokens.FocusScale,
                                        baseBorderWidth = 1.dp,
                                        baseBorderColor = p.borderSubtle,
                                        elevation = 0.dp,
                                        applyBackgroundTint = false,
                                    )
                                    .background(
                                        p.bgRoot.copy(alpha = if (p.isDark) 0.78f else 0.94f),
                                        RoundedCornerShape(10.dp),
                                    )
                                    .padding(horizontal = 10.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                Icon(
                                    imageVector = Icons.Rounded.Search,
                                    contentDescription = null,
                                    tint = p.textMuted,
                                    modifier = Modifier.size(15.dp),
                                )
                                Box(modifier = Modifier.weight(1f)) {
                                    if (dockSearch.isEmpty()) {
                                        Text(
                                            text = "Search chats...",
                                            color = p.textMuted,
                                            fontSize = 13.sp,
                                            maxLines = 1,
                                        )
                                    }
                                    TvGatedSearchField(
                                        value = dockSearch,
                                        onValueChange = {
                                            dockSearch = it
                                            onDockSearchChange(it)
                                        },
                                        textStyle = TextStyle(color = p.textPrimary, fontSize = 13.sp),
                                        cursorColor = p.accent,
                                        onFocusStateChange = { dockSearchFocused = it },
                                        onRightOut = {
                                            if (selectedChatId != null) focusGridFromDock() else false
                                        },
                                    )
                                }
                                if (dockSearch.isNotEmpty()) {
                                    TvIconButton(
                                        icon = Icons.Rounded.Close,
                                        contentDescription = "Clear search",
                                        compact = true,
                                        onClick = {
                                            dockSearch = ""
                                            onDockSearchChange("")
                                        },
                                    )
                                }
                            }

                            val dockDialogs = remember(dialogs, dockSearch, chatCategory, selfUserId) {
                                val q = dockSearch.trim().lowercase(Locale.US)
                                dialogs.filter { d ->
                                    if (d.kind == "saved_messages" || d.kind == "saved" || (selfUserId != null && d.chatId == selfUserId)) {
                                        return@filter false
                                    }
                                    val matchesQuery = q.isEmpty() ||
                                        d.title.lowercase(Locale.US).contains(q) ||
                                        (d.username?.lowercase(Locale.US)?.contains(q) == true)
                                    val matchesCat = when (chatCategory) {
                                        TvChatCategory.GROUPS ->
                                            d.category == TvChatCategory.GROUPS || d.category == TvChatCategory.SUPERGROUPS
                                        else -> d.matchesCategory(chatCategory)
                                    }
                                    matchesQuery && matchesCat
                                }
                            }
                            val savedDialog = remember(dialogs, selfUserId) {
                                dialogs.firstOrNull {
                                    it.kind == "saved_messages" || it.kind == "saved" || (selfUserId != null && it.chatId == selfUserId)
                                }
                            }
                            val resolvedSavedChatId = savedDialog?.chatId ?: selfUserId
                            val showSavedInDock = chatCategory == TvChatCategory.ALL &&
                                (dockSearch.isBlank() || "saved messages".contains(dockSearch.trim().lowercase(Locale.US)))
                            val savedIsSelected = resolvedSavedChatId != null && selectedChatId == resolvedSavedChatId
                            val hasSelectedInDock = (showSavedInDock && savedIsSelected) ||
                                dockDialogs.any { it.chatId == selectedChatId }
                            val firstVisibleLazyIdx by remember(dockListState) {
                                derivedStateOf {
                                    dockListState.layoutInfo.visibleItemsInfo
                                        .firstOrNull { it.offset >= -it.size / 2 }
                                        ?.index ?: dockListState.firstVisibleItemIndex
                                }
                            }

                            if (loading && dialogs.isEmpty()) {
                                Box(modifier = Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
                                    CircularProgressIndicator(color = p.accent, strokeWidth = 2.5.dp, modifier = Modifier.size(28.dp))
                                }
                            } else {
                                LazyColumn(
                                    state = dockListState,
                                    modifier = Modifier.weight(1f).fillMaxWidth().focusGroup(),
                                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 8.dp),
                                    verticalArrangement = Arrangement.spacedBy(4.dp),
                                ) {
                                    if (showSavedInDock) {
                                        item(key = "saved_messages") {
                                            val attachFocus = if (lastFocusedChatId != null) {
                                                resolvedSavedChatId != null && lastFocusedChatId == resolvedSavedChatId
                                            } else {
                                                savedIsSelected || !hasSelectedInDock
                                            }
                                            val attachFirstVisible = firstVisibleLazyIdx == 0
                                            val rowInteraction = remember { MutableInteractionSource() }
                                            val rowFocused by rowInteraction.collectIsFocusedAsState()
                                            val rowPressed by rowInteraction.collectIsPressedAsState()
                                            val rowFocus = remember { FocusRequester() }
                                            Row(
                                                modifier = Modifier
                                                    .fillMaxWidth()
                                                    .focusRequester(rowFocus)
                                                    .then(if (attachFocus) Modifier.focusRequester(selectedChatFocus) else Modifier)
                                                    .then(if (attachFirstVisible) Modifier.focusRequester(firstVisibleChatFocus) else Modifier)
                                                    .onFocusChanged {
                                                        if (it.isFocused) {
                                                            saveDockAnchor(resolvedSavedChatId)
                                                            lastFocus?.remember(rowFocus)
                                                        }
                                                    }
                                                    .onPreviewKeyEvent { ev ->
                                                        if (ev.type == KeyEventType.KeyDown && ev.key == Key.DirectionRight && selectedChatId != null) {
                                                            focusGridFromDock()
                                                        } else {
                                                            false
                                                        }
                                                    }
                                                    .tvFocusCard(
                                                        focused = rowFocused,
                                                        pressed = rowPressed,
                                                        shape = RoundedCornerShape(12.dp),
                                                        scaleFactor = TvTokens.FocusScale,
                                                        elevation = 0.dp,
                                                    )
                                                    .background(
                                                        if (savedIsSelected) p.accentDim else Color.Transparent,
                                                        RoundedCornerShape(12.dp),
                                                    )
                                                    .clickable(interactionSource = rowInteraction, indication = null) {
                                                        saveDockAnchor(resolvedSavedChatId)
                                                        onSelectChat(resolvedSavedChatId, savedDialog?.title ?: "Saved Messages")
                                                        showChatDock = false
                                                        onToggleChatDock(false)
                                                    }
                                                    .padding(horizontal = 10.dp, vertical = 8.dp),
                                                verticalAlignment = Alignment.CenterVertically,
                                                horizontalArrangement = Arrangement.spacedBy(12.dp),
                                            ) {
                                                Box(
                                                    modifier = Modifier
                                                        .size(TvTokens.AvatarSizeMedium)
                                                        .clip(CircleShape)
                                                        .background(p.accentBlue.copy(alpha = 0.20f)),
                                                    contentAlignment = Alignment.Center,
                                                ) {
                                                    Icon(
                                                        imageVector = Icons.Rounded.Bookmark,
                                                        contentDescription = null,
                                                        tint = p.accentBlue,
                                                        modifier = Modifier.size(18.dp),
                                                    )
                                                }
                                                Text(
                                                    text = "Saved Messages",
                                                    color = p.textPrimary,
                                                    fontSize = 14.sp,
                                                    fontWeight = if (savedIsSelected) FontWeight.Bold else FontWeight.SemiBold,
                                                    maxLines = 1,
                                                    overflow = TextOverflow.Ellipsis,
                                                    modifier = Modifier.weight(1f),
                                                )
                                                Icon(
                                                    imageVector = Icons.Rounded.PushPin,
                                                    contentDescription = null,
                                                    tint = p.textMuted,
                                                    modifier = Modifier.size(13.dp),
                                                )
                                            }
                                        }
                                    }

                                    itemsIndexed(dockDialogs, key = { _, it -> it.chatId }) { idx, dlg ->
                                        val isSelected = selectedChatId == dlg.chatId
                                        val attachFocus = if (lastFocusedChatId != null && dockDialogs.any { it.chatId == lastFocusedChatId }) {
                                            lastFocusedChatId == dlg.chatId
                                        } else {
                                            isSelected || (!hasSelectedInDock && !showSavedInDock && idx == 0)
                                        }
                                        val offset = if (showSavedInDock) 1 else 0
                                        val attachFirstVisible = (idx + offset) == firstVisibleLazyIdx
                                        val avatarLabel = remember(dlg.title) {
                                            dlg.title.trim().firstOrNull()?.uppercaseChar()?.toString() ?: "#"
                                        }
                                        val badgeColor = remember(dlg.chatId) {
                                            val palette = listOf(
                                                Color(0xFF0EA5E9), Color(0xFF10B981), Color(0xFF8B5CF6), Color(0xFFF59E0B),
                                                Color(0xFFEF4444), Color(0xFF06B6D4), Color(0xFFEC4899), Color(0xFF14B8A6),
                                            )
                                            palette[((dlg.chatId % palette.size) + palette.size).toInt() % palette.size]
                                        }
                                        val interaction = remember { MutableInteractionSource() }
                                        val focused by interaction.collectIsFocusedAsState()
                                        val pressed by interaction.collectIsPressedAsState()
                                        val rowFocus = remember { FocusRequester() }
                                        Row(
                                            modifier = Modifier
                                                .fillMaxWidth()
                                                .focusRequester(rowFocus)
                                                .then(if (attachFocus) Modifier.focusRequester(selectedChatFocus) else Modifier)
                                                .then(if (attachFirstVisible) Modifier.focusRequester(firstVisibleChatFocus) else Modifier)
                                                .onFocusChanged {
                                                    if (it.isFocused) {
                                                        saveDockAnchor(dlg.chatId)
                                                        lastFocus?.remember(rowFocus)
                                                    }
                                                }
                                                .onPreviewKeyEvent { ev ->
                                                    if (ev.type == KeyEventType.KeyDown && ev.key == Key.DirectionRight && selectedChatId != null) {
                                                        focusGridFromDock()
                                                    } else {
                                                        false
                                                    }
                                                }
                                                .tvFocusCard(
                                                    focused = focused,
                                                    pressed = pressed,
                                                    shape = RoundedCornerShape(12.dp),
                                                    scaleFactor = TvTokens.FocusScale,
                                                    elevation = 0.dp,
                                                )
                                                .background(
                                                    if (isSelected) p.accentDim else Color.Transparent,
                                                    RoundedCornerShape(12.dp),
                                                )
                                                .clickable(interactionSource = interaction, indication = null) {
                                                    saveDockAnchor(dlg.chatId)
                                                    handleSelectDialog(dlg)
                                                }
                                                .padding(horizontal = 10.dp, vertical = 8.dp),
                                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                                            verticalAlignment = Alignment.CenterVertically,
                                        ) {
                                            val chatPhoto = chatPhotoProvider(dlg.chatId)
                                            Box(
                                                modifier = Modifier
                                                    .size(TvTokens.AvatarSizeMedium)
                                                    .clip(CircleShape)
                                                    .background(badgeColor),
                                                contentAlignment = Alignment.Center,
                                            ) {
                                                if (chatPhoto != null) {
                                                    Image(
                                                        bitmap = chatPhoto,
                                                        contentDescription = dlg.title,
                                                        contentScale = ContentScale.Crop,
                                                        modifier = Modifier.fillMaxSize(),
                                                    )
                                                } else {
                                                    Text(
                                                        text = avatarLabel,
                                                        color = Color.White,
                                                        fontSize = 14.sp,
                                                        fontWeight = FontWeight.Bold,
                                                    )
                                                }
                                            }
                                            Text(
                                                text = dlg.title,
                                                color = if (isSelected) p.textPrimary else p.textSecondary,
                                                fontSize = 14.sp,
                                                fontWeight = if (isSelected || dlg.hasUnread) FontWeight.SemiBold else FontWeight.Medium,
                                                maxLines = 1,
                                                overflow = TextOverflow.Ellipsis,
                                                modifier = Modifier.weight(1f),
                                            )
                                            if (dlg.hasUnread) {
                                                Box(
                                                    modifier = Modifier
                                                        .clip(RoundedCornerShape(999.dp))
                                                        .background(p.accentBlue)
                                                        .padding(horizontal = 8.dp, vertical = 2.dp),
                                                ) {
                                                    Text(
                                                        text = dlg.unreadCount.toString(),
                                                        color = Color.White,
                                                        fontSize = 12.sp,
                                                        fontWeight = FontWeight.Bold,
                                                    )
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                    Box(modifier = Modifier.width(1.dp).fillMaxHeight().background(p.borderSubtle))
                }
            }

            BoxWithConstraints(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxHeight()
                    .background(p.bgRoot)
                    .padding(horizontal = 22.dp, vertical = 16.dp),
            ) {
                val mediaWidth = maxWidth
                val columns = adaptiveFiveColumnCount(mediaWidth)

                if (selectedChatId == null) {
                    Box(modifier = Modifier.fillMaxSize())
                } else {
                    Column(
                        modifier = Modifier.fillMaxSize(),
                        verticalArrangement = Arrangement.spacedBy(14.dp),
                    ) {
                        if (loadNotice != null) {
                            Text(
                                text = loadNotice,
                                color = p.accentAmber,
                                fontSize = 13.sp,
                            )
                        }

                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .focusGroup()
                                .onPreviewKeyEvent { ev ->
                                    if (ev.type == KeyEventType.KeyDown && ev.key == Key.DirectionUp && onFocusHeader != null) {
                                        onFocusHeader()
                                        true
                                    } else {
                                        false
                                    }
                                },
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(10.dp),
                                modifier = Modifier.weight(1f),
                            ) {
                                if (selectedChatName.isNotBlank()) {
                                    Text(
                                        text = if (selectedTopic != null) "$selectedChatName · ${selectedTopic.title}" else selectedChatName,
                                        color = p.textPrimary,
                                        fontSize = 18.sp,
                                        fontWeight = FontWeight.Bold,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                }
                            }

                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(10.dp),
                            ) {
                                var libSearchFocused by remember { mutableStateOf(false) }
                                Row(
                                    modifier = Modifier
                                        .widthIn(min = 190.dp, max = 280.dp)
                                        .height(38.dp)
                                        .tvFocusCard(
                                            focused = libSearchFocused,
                                            shape = RoundedCornerShape(999.dp),
                                            scaleFactor = TvTokens.FocusScale,
                                            baseBorderWidth = 1.dp,
                                            baseBorderColor = p.borderSubtle,
                                            applyBackgroundTint = false,
                                        )
                                        .clip(RoundedCornerShape(999.dp))
                                        .background(p.bgSurface)
                                        .padding(horizontal = 12.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                                ) {
                                    Icon(
                                        imageVector = Icons.Rounded.Search,
                                        contentDescription = null,
                                        tint = p.textMuted,
                                        modifier = Modifier.size(16.dp),
                                    )
                                    Box(modifier = Modifier.weight(1f)) {
                                        if (searchQuery.isEmpty()) {
                                            Text(
                                                text = "Search files...",
                                                color = p.textMuted,
                                                fontSize = 13.sp,
                                                maxLines = 1,
                                            )
                                        }
                                        TvGatedSearchField(
                                            value = searchQuery,
                                            onValueChange = {
                                                searchQuery = it
                                                onSearchQueryChange(it)
                                            },
                                            textStyle = TextStyle(color = p.textPrimary, fontSize = 13.sp),
                                            cursorColor = p.accent,
                                            modifier = Modifier.focusRequester(gridSearchFocus),
                                            onFocusStateChange = { libSearchFocused = it },
                                            onLeftOut = {
                                                if (showChatDock) {
                                                    focusDockToolbar()
                                                } else {
                                                    pendingDockFocusToolbar = true
                                                    showChatDock = true
                                                    onToggleChatDock(true)
                                                    true
                                                }
                                            },
                                            onDownOut = {
                                                if (sortedFilteredVideos.isNotEmpty()) {
                                                    restoreMediaFocus.tryTvFocus() ||
                                                        firstVisibleMediaFocus.tryTvFocus() ||
                                                        firstMediaFocus.tryTvFocus()
                                                } else {
                                                    false
                                                }
                                            },
                                        )
                                    }
                                    if (searchQuery.isNotEmpty()) {
                                        TvIconButton(
                                            icon = Icons.Rounded.Close,
                                            contentDescription = "Clear search",
                                            compact = true,
                                            onClick = {
                                                searchQuery = ""
                                                onSearchQueryChange("")
                                            },
                                        )
                                    }
                                }

                                Box {
                                    TvSortPill(
                                        sort = gridSort,
                                        selected = sortMenuOpen,
                                        onClick = { sortMenuOpen = true },
                                        modifier = Modifier.focusRequester(sortMenuTriggerFocus),
                                    )
                                    DropdownMenu(
                                        expanded = sortMenuOpen,
                                        onDismissRequest = { sortMenuOpen = false },
                                        modifier = Modifier
                                            .background(p.bgSurface)
                                            .border(1.dp, p.borderSubtle, RoundedCornerShape(12.dp)),
                                    ) {
                                        TvGridSort.entries.forEach { option ->
                                            val active = gridSort == option
                                            val itemInteraction = remember { MutableInteractionSource() }
                                            val itemFocused by itemInteraction.collectIsFocusedAsState()
                                            DropdownMenuItem(
                                                interactionSource = itemInteraction,
                                                contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
                                                modifier = Modifier
                                                    .padding(horizontal = 6.dp, vertical = 2.dp)
                                                    .clip(RoundedCornerShape(8.dp))
                                                    .background(
                                                        when {
                                                            itemFocused -> p.bgSurfaceAlt
                                                            active -> p.accentDim.copy(alpha = 0.45f)
                                                            else -> Color.Transparent
                                                        },
                                                    )
                                                    .border(
                                                        width = if (itemFocused) 2.dp else 0.dp,
                                                        color = if (itemFocused) p.accentBright else Color.Transparent,
                                                        shape = RoundedCornerShape(8.dp),
                                                    ),
                                                text = {
                                                    Row(
                                                        verticalAlignment = Alignment.CenterVertically,
                                                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                                                    ) {
                                                        Text(
                                                            text = option.label,
                                                            color = if (active) p.accentBright else p.textPrimary,
                                                            fontSize = 13.sp,
                                                            fontWeight = if (active) FontWeight.Bold else FontWeight.Medium,
                                                        )
                                                        if (active) {
                                                            Icon(
                                                                imageVector = Icons.Rounded.Check,
                                                                contentDescription = null,
                                                                tint = p.accentBright,
                                                                modifier = Modifier.size(15.dp),
                                                            )
                                                        }
                                                    }
                                                },
                                                onClick = {
                                                    gridSort = option
                                                    onGridSortChange(option)
                                                    onSortChange(option.toLegacyCinemaSort())
                                                    sortMenuOpen = false
                                                },
                                            )
                                        }
                                    }
                                }

                                TvIconButton(
                                    icon = Icons.Rounded.Refresh,
                                    contentDescription = "Refresh",
                                    compact = true,
                                    loading = loading,
                                    modifier = Modifier.focusRequester(refreshButtonFocus),
                                    onClick = onRefresh,
                                )
                            }
                        }

                        Box(modifier = Modifier.weight(1f).fillMaxWidth()) {
                            when {
                                (loading || loadingTopics) && sortedFilteredVideos.isEmpty() -> {
                                    CinemaSkeletonGrid(columns = columns)
                                }
                                showingTopicsInDock && sortedFilteredVideos.isEmpty() -> {
                                    Column(
                                        modifier = Modifier.align(Alignment.Center),
                                        horizontalAlignment = Alignment.CenterHorizontally,
                                        verticalArrangement = Arrangement.spacedBy(8.dp),
                                    ) {
                                        Text(
                                            text = "Select a topic to browse videos",
                                            color = p.textPrimary,
                                            fontSize = 16.sp,
                                            fontWeight = FontWeight.SemiBold,
                                        )
                                        Text(
                                            text = "Use the topic list on the left",
                                            color = p.textMuted,
                                            fontSize = 13.sp,
                                        )
                                    }
                                }
                                sortedFilteredVideos.isEmpty() -> {
                                    val isSearchEmpty = searchQuery.isNotBlank()
                                    Column(
                                        modifier = Modifier.align(Alignment.Center),
                                        horizontalAlignment = Alignment.CenterHorizontally,
                                        verticalArrangement = Arrangement.spacedBy(10.dp),
                                    ) {
                                        Text(
                                            text = when {
                                                loadNotice != null -> "Library unavailable"
                                                isSearchEmpty -> "No results for \"${searchQuery.trim()}\""
                                                else -> "No videos in this chat yet"
                                            },
                                            color = p.textPrimary,
                                            fontSize = 16.sp,
                                            fontWeight = FontWeight.Bold,
                                        )
                                        if (isSearchEmpty) {
                                            TvSecondaryButton(
                                                label = "Clear search",
                                                modifier = Modifier
                                                    .focusRequester(emptyRefreshFocus)
                                                    .onPreviewKeyEvent { ev ->
                                                        if (ev.type == KeyEventType.KeyDown && ev.key == Key.DirectionLeft) {
                                                            pendingDockFocusToolbar = false
                                                            showChatDock = true
                                                            onToggleChatDock(true)
                                                            true
                                                        } else {
                                                            false
                                                        }
                                                    },
                                                onClick = {
                                                    searchQuery = ""
                                                    onSearchQueryChange("")
                                                },
                                            )
                                        } else {
                                            TvSecondaryButton(
                                                label = "Refresh",
                                                modifier = Modifier
                                                    .focusRequester(emptyRefreshFocus)
                                                    .onPreviewKeyEvent { ev ->
                                                        if (ev.type == KeyEventType.KeyDown && ev.key == Key.DirectionLeft) {
                                                            pendingDockFocusToolbar = false
                                                            showChatDock = true
                                                            onToggleChatDock(true)
                                                            true
                                                        } else {
                                                            false
                                                        }
                                                    },
                                                onClick = onRefresh,
                                            )
                                        }
                                    }
                                }
                                else -> {
                                CinemaCardsArea(
                                    videos = sortedFilteredVideos,
                                    columns = columns,
                                    grouped = gridSort == TvGridSort.NEWEST || gridSort == TvGridSort.OLDEST,
                                    history = continueItems,
                                    visible = isVisible,
                                    thumbProvider = thumbProvider,
                                    gridState = gridState,
                                    anchor = anchorMediaKey,
                                    onAnchorChange = { anchorMediaKey = it },
                                    firstPlayFocusRequester = firstMediaFocus,
                                    firstVisibleFocusRequester = firstVisibleMediaFocus,
                                    restoreFocusRequester = restoreMediaFocus,
                                    mediaAreaFocusRequester = mediaAreaFocus,
                                    leftDockFocusRequester = when {
                                        !showChatDock -> null
                                        showingTopicsInDock -> topicFirstFocus
                                        else -> selectedChatFocus
                                    },
                                    leftDockFallbackFocusRequester = when {
                                        !showChatDock || showingTopicsInDock -> null
                                        else -> firstVisibleChatFocus
                                    },
                                    onOpenDockFromLeftEdge = {
                                        pendingDockFocusToolbar = false
                                        showChatDock = true
                                        onToggleChatDock(true)
                                    },
                                    onFocusTopToolbar = { col ->
                                        when {
                                            col >= columns - 1 ->
                                                refreshButtonFocus.tryTvFocus() ||
                                                    sortMenuTriggerFocus.tryTvFocus() ||
                                                    gridSearchFocus.tryTvFocus()
                                            columns >= 3 && col == columns - 2 ->
                                                sortMenuTriggerFocus.tryTvFocus() ||
                                                    gridSearchFocus.tryTvFocus() ||
                                                    refreshButtonFocus.tryTvFocus()
                                            else ->
                                                gridSearchFocus.tryTvFocus() ||
                                                    sortMenuTriggerFocus.tryTvFocus() ||
                                                    refreshButtonFocus.tryTvFocus()
                                        }
                                    },
                                    onCardClick = { media ->
                                        anchorMediaKey = media.mediaKey
                                        savedGridIndex = gridState.firstVisibleItemIndex
                                        savedGridOffset = gridState.firstVisibleItemScrollOffset
                                        detailVideo = media
                                    },
                                    onQuickPlay = { media, resumeMs ->
                                        savePlaybackAnchor(media)
                                        onPlay(media, resumeMs)
                                    },
                                    loadingMore = loadingMore,
                                    hasMore = hasMore && !loading,
                                    onLoadMore = onLoadMore,
                                )
                                }
                            }
                        }
                    }
                }
            }
        }

        val activeDetail = detailVideo
        if (activeDetail != null && isVisible) {
            val watch = continueItems.firstOrNull {
                it.chatId == activeDetail.chatId && it.messageId == activeDetail.messageId
            }
            val resumeMs = watch?.let {
                if (it.durationMs <= 0 || it.positionMs < it.durationMs) it.positionMs.coerceAtLeast(0L) else 0L
            } ?: 0L
            val nextEp = remember(sortedFilteredVideos, activeDetail) {
                activeDetail.episodeInfo?.let { ep ->
                    sortedFilteredVideos
                        .filter { c ->
                            c.episodeInfo?.let {
                                it.showTitle == ep.showTitle && it.season == ep.season && it.episode > ep.episode
                            } == true
                        }
                        .minByOrNull { it.episodeInfo!!.episode }
                }
            }
            CinemaDetailHeroOverlay(
                video = activeDetail,
                chatName = selectedChatName,
                resumeMs = resumeMs,
                playbackSummaryText = playbackSummaryText,
                nextEpisode = nextEp,
                thumbProvider = thumbProvider,
                onDismiss = { detailVideo = null },
                onPlay = { ms ->
                    savePlaybackAnchor(activeDetail)
                    detailVideo = null
                    onPlay(activeDetail, ms)
                },
                onPlayExternal = {
                    savePlaybackAnchor(activeDetail)
                    detailVideo = null
                    onPlayVlc(activeDetail, resumeMs)
                },
                onPlayNext = { next ->
                    savePlaybackAnchor(next)
                    detailVideo = null
                    onPlay(next, 0L)
                },
            )
        }
    }
}

@OptIn(ExperimentalComposeUiApi::class)
@Composable
private fun CinemaDetailHeroOverlay(
    video: TvMediaItem,
    chatName: String,
    resumeMs: Long,
    playbackSummaryText: String,
    nextEpisode: TvMediaItem?,
    thumbProvider: @Composable (Long, Long) -> ImageBitmap?,
    onDismiss: () -> Unit,
    onPlay: (Long) -> Unit,
    onPlayExternal: () -> Unit,
    onPlayNext: (TvMediaItem) -> Unit,
) {
    val p = LocalTPotPalette.current
    val thumb = if (video.hasThumb) thumbProvider(video.chatId, video.messageId) else null
    val playFocus = remember { FocusRequester() }

    LaunchedEffect(video.mediaKey) {
        requestFocusWithRetry(playFocus)
    }

    val formatExt = remember(video.filename) {
        val ext = video.filename.substringAfterLast('.', "").uppercase(Locale.US)
        if (ext.length in 2..5) ext else "VIDEO"
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .zIndex(20f)
            .focusProperties {
                @Suppress("DEPRECATION")
                exit = { FocusRequester.Cancel }
            }
            .onPreviewKeyEvent { ev ->
                if (ev.type == KeyEventType.KeyDown && ev.key == Key.Escape) {
                    onDismiss()
                    true
                } else {
                    false
                }
            }
            .background(p.bgRoot.copy(alpha = 0.94f)),
    ) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .focusProperties { canFocus = false }
                .clickable(
                    interactionSource = remember { MutableInteractionSource() },
                    indication = null,
                    onClick = onDismiss,
                ),
        )
        if (thumb != null) {
            Image(
                bitmap = thumb,
                contentDescription = null,
                contentScale = ContentScale.Crop,
                modifier = Modifier
                    .fillMaxSize()
                    .alpha(0.14f),
            )
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(
                        Brush.horizontalGradient(
                            colors = listOf(
                                p.bgRoot.copy(alpha = 0.96f),
                                p.bgRoot.copy(alpha = 0.80f),
                                p.bgRoot.copy(alpha = 0.88f),
                            ),
                        ),
                    ),
            )
        }

        Row(
            modifier = Modifier
                .align(Alignment.Center)
                .fillMaxWidth(0.90f)
                .clickable(
                    interactionSource = remember { MutableInteractionSource() },
                    indication = null,
                    onClick = {},
                ),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(36.dp),
        ) {
            Box(
                modifier = Modifier
                    .widthIn(min = 260.dp, max = 380.dp)
                    .weight(0.38f)
                    .aspectRatio(16f / 9f)
                    .clip(RoundedCornerShape(10.dp))
                    .background(p.bgSurface)
                    .border(1.dp, p.borderSubtle, RoundedCornerShape(10.dp)),
            ) {
                TvThumbBox(thumb, Modifier.fillMaxSize())
            }

            Column(
                modifier = Modifier.weight(0.62f),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                if (chatName.isNotBlank()) {
                    Text(
                        text = chatName,
                        color = p.accentBright,
                        fontSize = 14.sp,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }

                Text(
                    text = video.title,
                    color = p.textPrimary,
                    fontSize = 28.sp,
                    lineHeight = 34.sp,
                    fontWeight = FontWeight.ExtraBold,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )

                Row(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    if (video.sizeBytes > 0L) {
                        Box(
                            modifier = Modifier
                                .clip(RoundedCornerShape(6.dp))
                                .background(p.bgSurfaceAlt.copy(alpha = 0.85f))
                                .padding(horizontal = 10.dp, vertical = 4.dp),
                        ) {
                            Text(
                                text = TvFormatters.formatBytes(video.sizeBytes),
                                color = p.textPrimary,
                                fontSize = 12.sp,
                                fontWeight = FontWeight.SemiBold,
                            )
                        }
                    }
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(6.dp))
                            .background(p.accent.copy(alpha = 0.22f))
                            .padding(horizontal = 10.dp, vertical = 4.dp),
                    ) {
                        Text(
                            text = formatExt,
                            color = p.accentBright,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.Bold,
                        )
                    }
                    if (video.height > 0) {
                        Box(
                            modifier = Modifier
                                .clip(RoundedCornerShape(6.dp))
                                .background(p.bgSurfaceAlt.copy(alpha = 0.85f))
                                .padding(horizontal = 10.dp, vertical = 4.dp),
                        ) {
                            Text(
                                text = if (video.height >= 2160) "4K" else "${video.height}p",
                                color = p.textPrimary,
                                fontSize = 12.sp,
                                fontWeight = FontWeight.SemiBold,
                            )
                        }
                    }
                }

                if (video.filename.isNotBlank() && !video.filename.equals(video.title, ignoreCase = true)) {
                    Text(
                        text = video.filename,
                        color = p.textSecondary,
                        fontSize = 14.sp,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                }

                Text(
                    text = playbackSummaryText,
                    color = p.textSecondary,
                    fontSize = 13.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )

                Spacer(Modifier.height(4.dp))

                Row(
                    horizontalArrangement = Arrangement.spacedBy(14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    val playInteraction = remember { MutableInteractionSource() }
                    val playFocused by playInteraction.collectIsFocusedAsState()
                    val playPressed by playInteraction.collectIsPressedAsState()
                    Row(
                        modifier = Modifier
                            .focusRequester(playFocus)
                            .tvFocusCard(
                                focused = playFocused,
                                pressed = playPressed,
                                shape = RoundedCornerShape(10.dp),
                                scaleFactor = TvTokens.FocusScale,
                                baseBorderWidth = 1.5.dp,
                                baseBorderColor = p.accentBright.copy(alpha = 0.7f),
                            )
                            .clip(RoundedCornerShape(10.dp))
                            .background(p.accent)
                            .clickable(interactionSource = playInteraction, indication = null) {
                                onPlay(resumeMs)
                            }
                            .padding(horizontal = 24.dp, vertical = 12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Rounded.PlayArrow,
                            contentDescription = null,
                            tint = p.onAccent,
                            modifier = Modifier.size(18.dp),
                        )
                        Text(
                            text = if (resumeMs > 0L) {
                                "Resume · ${TvFormatters.formatDurationSecs((resumeMs / 1000L).toInt())}"
                            } else {
                                "Play"
                            },
                            color = p.onAccent,
                            fontSize = 15.sp,
                            fontWeight = FontWeight.Bold,
                        )
                    }

                    val extInteraction = remember { MutableInteractionSource() }
                    val extFocused by extInteraction.collectIsFocusedAsState()
                    val extPressed by extInteraction.collectIsPressedAsState()
                    Box(
                        modifier = Modifier
                            .tvFocusCard(
                                focused = extFocused,
                                pressed = extPressed,
                                shape = RoundedCornerShape(10.dp),
                                scaleFactor = TvTokens.FocusScale,
                                baseBorderWidth = 1.dp,
                                baseBorderColor = p.borderSubtle,
                            )
                            .clip(RoundedCornerShape(10.dp))
                            .background(p.bgSurfaceAlt)
                            .clickable(interactionSource = extInteraction, indication = null) {
                                onPlayExternal()
                            }
                            .padding(horizontal = 20.dp, vertical = 12.dp),
                    ) {
                        Text(
                            text = "Open in external player",
                            color = p.textPrimary,
                            fontSize = 14.sp,
                            fontWeight = FontWeight.Medium,
                        )
                    }

                    if (resumeMs > 0L) {
                        TvSecondaryButton(
                            label = "Start over",
                            onClick = { onPlay(0L) },
                            compact = true,
                        )
                    }
                    if (nextEpisode != null) {
                        TvSecondaryButton(
                            label = "Next · E${nextEpisode.episodeInfo?.episode}",
                            onClick = { onPlayNext(nextEpisode) },
                            compact = true,
                        )
                    }
                }
            }
        }
    }
}

private fun FocusRequester.tryTvFocus(): Boolean = runCatching {
    val result: Any? = requestFocus()
    result != false
}.getOrDefault(false)

private data class Shelf(val key: String, val title: String, val media: List<TvMediaItem>)
private val TvMediaItem.mediaKey get() = "$chatId:$messageId"

private val shelfIsoFormatter = object : ThreadLocal<SimpleDateFormat>() {
    override fun initialValue(): SimpleDateFormat = SimpleDateFormat("yyyy-MM-dd", Locale.US)
}
private val shelfPrettyFormatter = object : ThreadLocal<SimpleDateFormat>() {
    override fun initialValue(): SimpleDateFormat = SimpleDateFormat("EEE, MMM d, yyyy", Locale.getDefault())
}

private fun dateShelves(videos: List<TvMediaItem>, now: Calendar): List<Shelf> {
    val iso = shelfIsoFormatter.get()!!.apply { timeZone = now.timeZone }
    val pretty = shelfPrettyFormatter.get()!!.apply { timeZone = now.timeZone }
    val today = iso.format(now.time)
    val yesterday = iso.format((now.clone() as Calendar).apply { add(Calendar.DATE, -1) }.time)
    return videos.groupBy { iso.format(Date(it.dateEpoch * 1000L)) }.map { (key, entries) ->
        val date = pretty.format(Date(entries.first().dateEpoch * 1000L))
        Shelf(
            key = key,
            title = when (key) {
                today -> "Today · $date"
                yesterday -> "Yesterday · $date"
                else -> date
            },
            media = entries,
        )
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun CinemaCardsArea(
    videos: List<TvMediaItem>,
    columns: Int,
    history: List<TvContinueItem>,
    thumbProvider: @Composable (Long, Long) -> ImageBitmap?,
    gridState: LazyGridState,
    anchor: String?,
    onAnchorChange: (String) -> Unit,
    firstPlayFocusRequester: FocusRequester,
    firstVisibleFocusRequester: FocusRequester,
    restoreFocusRequester: FocusRequester,
    mediaAreaFocusRequester: FocusRequester,
    leftDockFocusRequester: FocusRequester?,
    leftDockFallbackFocusRequester: FocusRequester? = null,
    onOpenDockFromLeftEdge: () -> Unit,
    onFocusTopToolbar: (Int) -> Boolean,
    visible: Boolean,
    grouped: Boolean = false,
    onCardClick: (TvMediaItem) -> Unit,
    onQuickPlay: (TvMediaItem, Long) -> Unit,
    loadingMore: Boolean = false,
    hasMore: Boolean = false,
    onLoadMore: () -> Unit = {},
) {
    val p = LocalTPotPalette.current
    val lastFocus = LocalTvLastFocus.current
    var now by remember { mutableStateOf(Calendar.getInstance()) }
    LaunchedEffect(visible, grouped) {
        while (visible && grouped) {
            val next = Calendar.getInstance()
            if (next.timeZone != now.timeZone ||
                next.get(Calendar.DAY_OF_YEAR) != now.get(Calendar.DAY_OF_YEAR) ||
                next.get(Calendar.YEAR) != now.get(Calendar.YEAR)
            ) {
                now = next
            }
            kotlinx.coroutines.delay(60_000L)
        }
    }
    val shelves = remember(videos, grouped, now) {
        if (grouped) dateShelves(videos, now) else listOf(Shelf("flat", "", videos))
    }
    val progress = remember(history) { history.associateBy { it.chatId to it.messageId } }
    val shortDateFmt = remember(now.timeZone) {
        SimpleDateFormat("MMM d", Locale.getDefault()).apply { timeZone = now.timeZone }
    }
    val grid = gridState
    val first = shelves.firstOrNull()?.media?.firstOrNull()?.mediaKey
    val firstVisibleMediaKey by remember(grid) {
        derivedStateOf {
            grid.layoutInfo.visibleItemsInfo
                .firstOrNull { item ->
                    val key = item.key as? String ?: return@firstOrNull false
                    !key.startsWith("date:") && item.offset.y >= -item.size.height / 2
                }
                ?.key as? String
        }
    }
    val nearBottom by remember(grid, columns) {
        derivedStateOf {
            val total = grid.layoutInfo.totalItemsCount
            val lastVisible = grid.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0
            total > 0 && lastVisible >= (total - columns * 2).coerceAtLeast(0)
        }
    }
    LaunchedEffect(nearBottom, hasMore, loadingMore, videos.size) {
        if (visible && nearBottom && hasMore && !loadingMore) {
            onLoadMore()
        }
    }

    LazyVerticalGrid(
        columns = GridCells.Fixed(columns),
        state = grid,
        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 12.dp),
        horizontalArrangement = Arrangement.spacedBy(TvTokens.CardGap),
        verticalArrangement = Arrangement.spacedBy(18.dp),
        modifier = Modifier.fillMaxSize().focusRequester(mediaAreaFocusRequester).focusGroup(),
    ) {
        shelves.forEachIndexed { shelfIndex, shelf ->
            if (grouped) {
                item(key = "date:${shelf.key}", span = { GridItemSpan(maxLineSpan) }) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                        modifier = Modifier.padding(top = 4.dp, bottom = 2.dp),
                    ) {
                        Text(
                            text = shelf.title,
                            color = p.textPrimary,
                            fontSize = 13.sp,
                            fontWeight = FontWeight.Bold,
                        )
                        Text(
                            text = "${shelf.media.size}",
                            color = p.textMuted,
                            fontSize = 12.sp,
                            fontFamily = FontFamily.Monospace,
                        )
                        Box(Modifier.weight(1f).height(1.dp).background(p.borderSubtle))
                    }
                }
            }
            itemsIndexed(shelf.media, key = { _, video -> video.mediaKey }) { index, video ->
                val watch = progress[video.chatId to video.messageId]
                val duration = watch?.durationMs?.takeIf { it > 0 } ?: video.durationSecs * 1000L
                val fraction = if (duration > 0) ((watch?.positionMs ?: 0L).toFloat() / duration).coerceIn(0f, 1f) else 0f
                val dateLabel = remember(video.dateEpoch, shortDateFmt) {
                    if (video.dateEpoch > 0L) {
                        shortDateFmt.format(Date(video.dateEpoch * 1000L))
                    } else null
                }
                val meta = listOfNotNull(
                    video.episodeInfo?.let { "S%02dE%02d".format(it.season, it.episode) } ?: dateLabel,
                    if (video.sizeBytes > 0) TvFormatters.formatBytes(video.sizeBytes) else null,
                ).joinToString(" · ")
                val cardInteraction = remember { MutableInteractionSource() }
                val cardFocused by cardInteraction.collectIsFocusedAsState()
                var nodeFocused by remember { mutableStateOf(false) }
                val effectiveFocused = nodeFocused || cardFocused
                val cardPressed by cardInteraction.collectIsPressedAsState()
                val isFirstVisible = firstVisibleMediaKey == video.mediaKey || (firstVisibleMediaKey == null && first == video.mediaKey)
                val isTopRow = shelfIndex == 0 && index < columns
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .then(if (first == video.mediaKey) Modifier.focusRequester(firstPlayFocusRequester) else Modifier)
                        .then(if (isFirstVisible) Modifier.focusRequester(firstVisibleFocusRequester) else Modifier)
                        .then(if (anchor == video.mediaKey) Modifier.focusRequester(restoreFocusRequester) else Modifier)
                        .tvFocusCard(
                            focused = effectiveFocused,
                            pressed = cardPressed,
                            shape = RoundedCornerShape(10.dp),
                            scaleFactor = TvTokens.CardFocusScale,
                        )
                        .onFocusChanged {
                            nodeFocused = it.isFocused
                            if (it.isFocused) {
                                onAnchorChange(video.mediaKey)
                                lastFocus?.remember(restoreFocusRequester)
                            }
                        }
                        .onPreviewKeyEvent { event ->
                            if (event.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                            when {
                                event.key == Key.DirectionLeft && index % columns == 0 -> {
                                    onAnchorChange(video.mediaKey)
                                    if (leftDockFocusRequester != null) {
                                        leftDockFocusRequester.tryTvFocus() ||
                                            (leftDockFallbackFocusRequester?.tryTvFocus() == true)
                                    } else {
                                        onOpenDockFromLeftEdge()
                                        true
                                    }
                                }
                                event.key == Key.DirectionUp && isTopRow -> {
                                    onAnchorChange(video.mediaKey)
                                    onFocusTopToolbar(index % columns)
                                }
                                else -> false
                            }
                        }
                        .background(p.bgRoot, RoundedCornerShape(10.dp))
                        .combinedClickable(
                            interactionSource = cardInteraction,
                            indication = null,
                            onLongClickLabel = "Quick play",
                            onLongClick = {
                                onAnchorChange(video.mediaKey)
                                val resumeMs = watch?.let {
                                    if (it.durationMs <= 0 || it.positionMs < it.durationMs) it.positionMs.coerceAtLeast(0L) else 0L
                                } ?: 0L
                                onQuickPlay(video, resumeMs)
                            },
                            onClick = {
                                onAnchorChange(video.mediaKey)
                                onCardClick(video)
                            },
                        )
                        .padding(bottom = 6.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .aspectRatio(16f / 9f)
                            .clip(RoundedCornerShape(10.dp)),
                    ) {
                        TvThumbBox(
                            if (video.hasThumb) thumbProvider(video.chatId, video.messageId) else null,
                            Modifier.fillMaxSize(),
                        )
                        if (video.durationSecs > 0) {
                            Box(
                                modifier = Modifier
                                    .align(Alignment.BottomEnd)
                                    .padding(6.dp)
                                    .clip(RoundedCornerShape(5.dp))
                                    .background(Color.Black.copy(alpha = 0.78f))
                                    .padding(horizontal = 5.dp, vertical = 2.dp),
                            ) {
                                Text(
                                    text = TvFormatters.formatDurationSecs(video.durationSecs),
                                    color = Color.White,
                                    fontSize = 12.sp,
                                    fontWeight = FontWeight.SemiBold,
                                )
                            }
                        }
                        if (fraction > 0f) {
                            Box(
                                modifier = Modifier
                                    .align(Alignment.BottomStart)
                                    .fillMaxWidth()
                                    .height(3.dp)
                                    .background(Color.Black.copy(alpha = 0.45f)),
                            ) {
                                Box(
                                    modifier = Modifier
                                        .fillMaxWidth(fraction)
                                        .fillMaxHeight()
                                        .background(p.accent),
                                )
                            }
                        }
                    }
                    Column(
                        modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 2.dp),
                        verticalArrangement = Arrangement.spacedBy(2.dp),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text(
                                text = video.title,
                                color = p.textPrimary,
                                fontSize = 13.sp,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                fontWeight = FontWeight.Bold,
                                modifier = Modifier.weight(1f),
                            )
                            Text(
                                text = "···",
                                color = p.textSecondary,
                                fontSize = 14.sp,
                                fontWeight = FontWeight.Bold,
                                modifier = Modifier.padding(start = 6.dp),
                            )
                        }
                        Text(
                            text = meta.ifBlank { "Video" },
                            color = p.textSecondary,
                            fontSize = 13.sp,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }
        }
        if (loadingMore || hasMore) {
            item(key = "load_more_footer", span = { GridItemSpan(maxLineSpan) }) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(vertical = 14.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    if (loadingMore) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            CircularProgressIndicator(
                                color = p.accent,
                                strokeWidth = 2.dp,
                                modifier = Modifier.size(18.dp),
                            )
                            Text(
                                text = "Loading older videos...",
                                color = p.textMuted,
                                fontSize = 13.sp,
                            )
                        }
                    } else {
                        TvSecondaryButton(
                            label = "Load older videos",
                            onClick = onLoadMore,
                            compact = true,
                        )
                    }
                }
            }
        }
    }
}

private fun adaptiveFiveColumnCount(availableWidth: Dp): Int = when {
    availableWidth >= 820.dp -> 5
    availableWidth >= 660.dp -> 4
    availableWidth >= 480.dp -> 3
    else -> 2
}

@Composable
private fun TvGatedSearchField(
    value: String,
    onValueChange: (String) -> Unit,
    textStyle: TextStyle,
    cursorColor: Color,
    modifier: Modifier = Modifier,
    onFocusStateChange: (Boolean) -> Unit = {},
    onLeftOut: (() -> Boolean)? = null,
    onRightOut: (() -> Boolean)? = null,
    onDownOut: (() -> Boolean)? = null,
) {
    val focusManager = LocalFocusManager.current
    val keyboard = LocalSoftwareKeyboardController.current
    var isEditing by remember { mutableStateOf(false) }

    LocalTvBackHandler.current(isEditing) {
        isEditing = false
        keyboard?.hide()
    }

    LaunchedEffect(isEditing) {
        if (isEditing) {
            withFrameNanos { }
            keyboard?.show()
        }
    }

    BasicTextField(
        value = value,
        onValueChange = onValueChange,
        readOnly = !isEditing,
        singleLine = true,
        textStyle = textStyle,
        cursorBrush = SolidColor(cursorColor),
        modifier = modifier
            .fillMaxWidth()
            .onFocusChanged {
                onFocusStateChange(it.isFocused)
                if (!it.isFocused) isEditing = false
            }
            .onPreviewKeyEvent { ev ->
                if (ev.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                when (ev.key) {
                    Key.DirectionCenter, Key.Enter, Key.NumPadEnter -> {
                        if (!isEditing) {
                            isEditing = true
                            true
                        } else {
                            false
                        }
                    }
                    Key.Back, Key.Escape -> {
                        if (isEditing) {
                            isEditing = false
                            keyboard?.hide()
                            true
                        } else {
                            false
                        }
                    }
                    Key.DirectionDown -> {
                        isEditing = false
                        keyboard?.hide()
                        if (onDownOut != null && onDownOut()) {
                            true
                        } else {
                            focusManager.moveFocus(FocusDirection.Down)
                        }
                    }
                    Key.DirectionUp -> {
                        isEditing = false
                        keyboard?.hide()
                        focusManager.moveFocus(FocusDirection.Up)
                    }
                    Key.DirectionLeft -> {
                        if (!isEditing) {
                            if (onLeftOut != null) {
                                onLeftOut()
                            } else {
                                focusManager.moveFocus(FocusDirection.Left)
                            }
                        } else {
                            false
                        }
                    }
                    Key.DirectionRight -> {
                        if (!isEditing) {
                            if (onRightOut != null) {
                                onRightOut()
                            } else {
                                focusManager.moveFocus(FocusDirection.Right)
                                true
                            }
                        } else {
                            false
                        }
                    }
                    else -> false
                }
            },
    )
}

@Composable
private fun CinemaSkeletonGrid(columns: Int) {
    val p = LocalTPotPalette.current
    val pulse = rememberInfiniteTransition(label = "skeletonPulse")
    val alpha by pulse.animateFloat(
        initialValue = 0.35f,
        targetValue = 0.78f,
        animationSpec = infiniteRepeatable(tween(900), RepeatMode.Reverse),
        label = "skeletonAlpha",
    )
    LazyVerticalGrid(
        columns = GridCells.Fixed(columns.coerceAtLeast(1)),
        horizontalArrangement = Arrangement.spacedBy(TvTokens.CardGap),
        verticalArrangement = Arrangement.spacedBy(18.dp),
        contentPadding = PaddingValues(horizontal = 4.dp, vertical = 6.dp),
        modifier = Modifier.fillMaxSize(),
    ) {
        items(columns * 2) {
            Column(
                modifier = Modifier.fillMaxWidth(),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .aspectRatio(16f / 9f)
                        .clip(RoundedCornerShape(10.dp))
                        .background(p.bgSurfaceAlt.copy(alpha = alpha)),
                )
                Box(
                    modifier = Modifier
                        .fillMaxWidth(0.76f)
                        .height(12.dp)
                        .clip(RoundedCornerShape(4.dp))
                        .background(p.bgSurfaceAlt.copy(alpha = alpha)),
                )
                Box(
                    modifier = Modifier
                        .fillMaxWidth(0.48f)
                        .height(10.dp)
                        .clip(RoundedCornerShape(4.dp))
                        .background(p.bgSurfaceAlt.copy(alpha = alpha)),
                )
            }
        }
    }
}
