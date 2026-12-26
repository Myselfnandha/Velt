package com.tgpowersuite.app.tv.ui.screens

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.automirrored.rounded.Logout
import androidx.compose.material.icons.rounded.Bolt
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.DarkMode
import androidx.compose.material.icons.rounded.Delete
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.Memory
import androidx.compose.material.icons.rounded.Palette
import androidx.compose.material.icons.rounded.People
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.Smartphone
import androidx.compose.material.icons.rounded.Storage
import androidx.compose.material.icons.rounded.Wifi
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.zIndex
import com.tgpowersuite.app.tv.ui.components.LocalTvLastFocus
import com.tgpowersuite.app.tv.ui.components.TvBadge
import com.tgpowersuite.app.tv.ui.components.TvDpadTextField
import com.tgpowersuite.app.tv.ui.components.TvFocusPill
import com.tgpowersuite.app.tv.ui.components.TvPrimaryButton
import com.tgpowersuite.app.tv.ui.components.TvSecondaryButton
import com.tgpowersuite.app.tv.ui.components.requestFocusWithRetry
import com.tgpowersuite.app.tv.ui.components.tvFocusCard
import com.tgpowersuite.app.tv.ui.models.TvUpdateState
import com.tgpowersuite.app.tv.ui.theme.LocalTPotPalette
import com.tgpowersuite.app.tv.ui.theme.TPotThemeMode
import com.tgpowersuite.app.tv.ui.theme.TvTokens
import com.tgpowersuite.app.tv.ui.theme.isDaytimeNow
import com.tgpowersuite.app.tv.ui.theme.paletteFor

private enum class TvSettingsCategory(
    val label: String,
    val subtitle: String,
    val icon: ImageVector,
) {
    PLAYBACK("Playback", "Default player, audio & subtitle fallbacks, and advanced buffering", Icons.Rounded.PlayArrow),
    ACCOUNTS("Telegram accounts", "Primary session, additional accounts, and multi-account downloads", Icons.Rounded.People),
    STORAGE("Storage & cache", "Temporary stream cache and automatic cleanup", Icons.Rounded.Storage),
    DEVICES("Devices & pairing", "LAN access status, pairing codes, and paired device management", Icons.Rounded.Smartphone),
    APPEARANCE("Appearance", "Interface theme previews and visual style", Icons.Rounded.Palette),
    SYSTEM("System", "Playback diagnostics, app updates, telemetry, and reset", Icons.Rounded.Memory),
}

private data class TvDrawerOption(
    val label: String,
    val subtitle: String? = null,
    val selected: Boolean = false,
    val onSelect: () -> Unit,
)

private data class TvSettingsDrawerSpec(
    val title: String,
    val options: List<TvDrawerOption>,
    val returnFocus: FocusRequester? = null,
)

private data class PlayerEngineOption(
    val key: String,
    val label: String,
    val subtitle: String,
)

private val PLAYER_ENGINE_OPTIONS = listOf(
    PlayerEngineOption(
        key = "exoplayer",
        label = "Default player",
        subtitle = "Media3 ExoPlayer with native Dolby Vision, HDR10, Atmos, and 5.1 / 7.1 bitstream passthrough on Android TV.",
    ),
    PlayerEngineOption(
        key = "libmpv",
        label = "New player",
        subtitle = "Built-in mpvNova (libmpv) player.",
    ),
)

private val DECODER_OPTIONS = listOf("HW+", "HW", "SW")

private val SUBTITLE_SIZE_OPTIONS = listOf("18 sp", "20 sp", "24 sp", "28 sp", "32 sp", "34 sp")

private val AUDIO_FALLBACK_OPTIONS = listOf(
    "Tamil -> English -> Regional -> File's default",
    "English -> Tamil -> File's default",
)

private val SUBTITLE_FALLBACK_OPTIONS = listOf(
    "English -> Tamil -> Hindi -> Any (Default)",
    "Tamil -> English -> Off",
)

private val AVAILABLE_THEMES = listOf(
    TPotThemeMode.ONYX_DARK,
    TPotThemeMode.MIDNIGHT_EMERALD,
)

private val LocalSettingsDetailFocusTracker =
    compositionLocalOf<((String, FocusRequester) -> Unit)?> { null }

@OptIn(ExperimentalComposeUiApi::class)
@Composable
fun TvSettingsContent(
    currentTheme: TPotThemeMode,
    useVlcPlayer: Boolean,
    accountSummary: String,
    initialLanUrl: String,
    initialLanToken: String,
    diagStatus: String,
    onSelectTheme: (TPotThemeMode) -> Unit,
    onSelectPlayer: (Boolean) -> Unit,
    onLogout: () -> Unit,
    onClearCache: () -> Unit,
    onSaveLanConfig: (String, String) -> Unit,
    onRunHealthCheck: () -> Unit,
    autoTimeTheme: Boolean = false,
    dayTheme: TPotThemeMode = TPotThemeMode.ONYX_DARK,
    nightTheme: TPotThemeMode = TPotThemeMode.MIDNIGHT_EMERALD,
    onToggleAutoTimeTheme: (Boolean) -> Unit = {},
    onSelectDayTheme: (TPotThemeMode) -> Unit = {},
    onSelectNightTheme: (TPotThemeMode) -> Unit = {},
    initialAudioLang: String = AUDIO_FALLBACK_OPTIONS.first(),
    initialSubtitleLang: String = SUBTITLE_FALLBACK_OPTIONS.first(),
    initialMultiAccount: Boolean = true,
    onAudioLangChange: (String) -> Unit = {},
    onSubtitleLangChange: (String) -> Unit = {},
    onMultiAccountChange: (Boolean) -> Unit = {},
    appVersion: String = "—",
    autoUpdateEnabled: Boolean = true,
    minorUpdatesEnabled: Boolean = false,
    betaUpdatesEnabled: Boolean = false,
    updateStatusText: String = "Ready",
    availableUpdateTag: String? = null,
    availableUpdateNotes: String? = null,
    updateDownloadPercent: Int? = null,
    onToggleAutoUpdate: (Boolean) -> Unit = {},
    onToggleMinorUpdates: (Boolean) -> Unit = {},
    onToggleBetaUpdates: (Boolean) -> Unit = {},
    onCheckForUpdates: () -> Unit = {},
    onDownloadAndInstallUpdate: () -> Unit = {},
    telemetryEnabled: Boolean = true,
    onToggleTelemetry: (Boolean) -> Unit = {},
    playerEngine: String = "libmpv",
    decoderMode: String = "HW+",
    subtitleSizeSp: Int = 24,
    onSelectPlayerEngine: ((String) -> Unit)? = null,
    onSelectDecoderMode: (String) -> Unit = {},
    onSelectSubtitleSize: (Int) -> Unit = {},
    initialBuiltInPlayerEngine: String? = null,
    onSelectBuiltInPlayerEngine: ((String) -> Unit)? = null,
    onToggleExternalPlayer: ((Boolean) -> Unit)? = null,
    updateState: TvUpdateState? = null,
    updateReadyToInstall: Boolean = false,
    onInstallUpdate: (() -> Unit)? = null,
    telemetryMetrics: List<Pair<String, String>> = emptyList(),
    onEnterSystem: () -> Unit = {},
    onRegisterDownFromHeader: ((() -> Boolean)?) -> Unit = {},
) {
    val p = LocalTPotPalette.current
    val lastFocus = LocalTvLastFocus.current
    var category by rememberSaveable { mutableStateOf(TvSettingsCategory.PLAYBACK) }
    var lastFocusedInDetailPane by rememberSaveable { mutableStateOf(false) }
    var lastFocusedDetailTitle by rememberSaveable { mutableStateOf<String?>(null) }
    var savedScrollIndex by rememberSaveable { mutableIntStateOf(0) }
    var savedScrollOffset by rememberSaveable { mutableIntStateOf(0) }
    var lastDetailRequester by remember { mutableStateOf<FocusRequester?>(null) }
    var resumeRestoreNonce by remember { mutableIntStateOf(0) }
    val detailStates = remember {
        TvSettingsCategory.entries.associateWith { LazyListState() }
    }
    val detailState = detailStates.getValue(category)
    val categoryRequesters = remember { List(TvSettingsCategory.entries.size) { FocusRequester() } }
    var activeDrawer by remember { mutableStateOf<TvSettingsDrawerSpec?>(null) }

    LocalTvOnResume.current {
        if (activeDrawer == null) {
            resumeRestoreNonce++
        }
    }

    LaunchedEffect(resumeRestoreNonce) {
        if (resumeRestoreNonce == 0 || activeDrawer != null) return@LaunchedEffect
        val targetState = detailStates.getValue(category)
        if (savedScrollIndex > 0 || savedScrollOffset > 0) {
            runCatching { targetState.scrollToItem(savedScrollIndex, savedScrollOffset) }
        }
        val restored = if (lastFocusedInDetailPane) {
            val req = lastDetailRequester
            if (req != null) requestFocusWithRetry(req) else false
        } else {
            false
        }
        if (!restored) {
            requestFocusWithRetry(categoryRequesters[category.ordinal])
        }
    }

    val defaultPlayerFocus = remember { FocusRequester() }
    val externalPlayerFocus = remember { FocusRequester() }
    val decoderFocus = remember { FocusRequester() }
    val subtitleSizeFocus = remember { FocusRequester() }
    val audioFocus = remember { FocusRequester() }
    val subtitleFocus = remember { FocusRequester() }
    val advancedFocus = remember { FocusRequester() }

    LaunchedEffect(Unit) {
        requestFocusWithRetry(categoryRequesters[category.ordinal])
    }

    LaunchedEffect(category) {
        if (category == TvSettingsCategory.SYSTEM) {
            onEnterSystem()
        }
    }

    DisposableEffect(category) {
        onRegisterDownFromHeader {
            runCatching {
                categoryRequesters[category.ordinal].requestFocus()
                true
            }.getOrDefault(false)
        }
        onDispose { onRegisterDownFromHeader(null) }
    }

    var audioLang by remember(initialAudioLang) { mutableStateOf(initialAudioLang) }
    var subtitleLang by remember(initialSubtitleLang) { mutableStateOf(initialSubtitleLang) }
    var multiAccountEnabled by remember(initialMultiAccount) { mutableStateOf(initialMultiAccount) }
    var lanUrl by remember(initialLanUrl) { mutableStateOf(initialLanUrl) }
    var lanToken by remember(initialLanToken) { mutableStateOf(initialLanToken) }
    val logoutFocus = remember { FocusRequester() }
    val clearCacheFocus = remember { FocusRequester() }
    val resetPrefsFocus = remember { FocusRequester() }

    val resolvedVersion = updateState?.currentVersion?.takeIf { it.isNotBlank() } ?: appVersion
    val resolvedAutoUpdate = updateState?.autoUpdateEnabled ?: autoUpdateEnabled
    val resolvedMinorUpdates = updateState?.minorUpdatesEnabled ?: minorUpdatesEnabled
    val resolvedTelemetry = updateState?.telemetryEnabled ?: telemetryEnabled
    val resolvedStatusText = updateState?.statusMessage?.takeIf { it.isNotBlank() } ?: updateStatusText
    val resolvedAvailableTag = updateState?.availableVersion ?: availableUpdateTag
    val resolvedDownloadPercent = updateState?.downloadProgress ?: updateDownloadPercent
    val resolvedReadyToInstall = updateState?.isReadyToInstall == true || updateReadyToInstall
    val resolvedChecking = updateState?.isChecking == true

    var pendingReturnFocus by remember { mutableStateOf<FocusRequester?>(null) }

    val closeDrawer: () -> Unit = {
        pendingReturnFocus = activeDrawer?.returnFocus
        activeDrawer = null
    }

    LocalTvBackHandler.current(activeDrawer != null) {
        closeDrawer()
    }

    LaunchedEffect(activeDrawer) {
        if (activeDrawer == null) {
            val target = pendingReturnFocus
            pendingReturnFocus = null
            if (target != null) {
                val restored = requestFocusWithRetry(target)
                if (!restored) {
                    requestFocusWithRetry(categoryRequesters[category.ordinal])
                }
            }
        }
    }

    val isExternalPlayerEnabled = playerEngine == "external" || useVlcPlayer
    var builtInEngine by remember(initialBuiltInPlayerEngine) {
        mutableStateOf(
            when {
                initialBuiltInPlayerEngine == "exoplayer" || initialBuiltInPlayerEngine == "libmpv" -> initialBuiltInPlayerEngine
                playerEngine == "exoplayer" || playerEngine == "libmpv" -> playerEngine
                else -> "exoplayer"
            },
        )
    }
    LaunchedEffect(playerEngine) {
        if (playerEngine == "exoplayer" || playerEngine == "libmpv") {
            builtInEngine = playerEngine
        }
    }
    val selectedEngineOption = PLAYER_ENGINE_OPTIONS.firstOrNull { it.key == builtInEngine }
        ?: PLAYER_ENGINE_OPTIONS.first()
    val engineDisplay = selectedEngineOption.label

    Box(modifier = Modifier.fillMaxSize()) {
        BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
            val isCompact = maxWidth < 700.dp

            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(horizontal = if (isCompact) 12.dp else TvTokens.ScreenPadding, vertical = 14.dp)
                    .focusProperties {
                        canFocus = activeDrawer == null
                        @Suppress("DEPRECATION")
                        enter = {
                            if (activeDrawer != null) {
                                FocusRequester.Cancel
                            } else if (!isCompact) {
                                categoryRequesters[category.ordinal]
                            } else {
                                FocusRequester.Default
                            }
                        }
                    }
                    .focusGroup(),
                verticalArrangement = Arrangement.spacedBy(14.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    Box(
                        modifier = Modifier
                            .size(36.dp)
                            .clip(RoundedCornerShape(TvTokens.CardRadiusSmall))
                            .background(p.bgSurfaceAlt)
                            .border(1.dp, p.borderSubtle, RoundedCornerShape(TvTokens.CardRadiusSmall)),
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            Icons.Rounded.Settings,
                            contentDescription = null,
                            tint = p.textSecondary,
                            modifier = Modifier.size(18.dp),
                        )
                    }
                    Column {
                        Text("Settings", color = p.textPrimary, fontSize = 16.sp, fontWeight = FontWeight.Bold)
                        Text(
                            "Changes apply to this TV.",
                            color = p.textSecondary,
                            fontSize = 13.sp,
                        )
                    }
                }
                Box(modifier = Modifier.fillMaxWidth().height(1.dp).background(p.borderSubtle))

                val renderCategoryChip: @Composable (TvSettingsCategory, Modifier) -> Unit = { cat, chipModifier ->
                    val selected = category == cat
                    val interaction = remember { MutableInteractionSource() }
                    val focused by interaction.collectIsFocusedAsState()
                    val pressed by interaction.collectIsPressedAsState()
                    LaunchedEffect(focused) {
                        if (focused && category != cat) {
                            category = cat
                        }
                    }
                    val categoryShape = RoundedCornerShape(999.dp)
                    Row(
                        modifier = chipModifier
                            .onFocusChanged {
                                if (it.isFocused) {
                                    lastFocusedInDetailPane = false
                                    lastFocus?.remember(categoryRequesters[cat.ordinal])
                                }
                            }
                            .tvFocusCard(
                                focused = focused,
                                pressed = pressed,
                                shape = categoryShape,
                                scaleFactor = TvTokens.FocusScale,
                                baseBorderWidth = if (selected) 1.dp else 0.dp,
                                baseBorderColor = if (selected) p.borderSubtle else Color.Transparent,
                                elevation = 0.dp,
                                applyBackgroundTint = true,
                            )
                            .background(if (selected) p.bgSurfaceAlt else Color.Transparent, categoryShape)
                            .clickable(interactionSource = interaction, indication = null) { category = cat }
                            .padding(horizontal = 14.dp, vertical = 9.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        Icon(
                            cat.icon,
                            contentDescription = null,
                            tint = if (selected) p.textPrimary else p.textSecondary,
                            modifier = Modifier.size(16.dp),
                        )
                        Text(
                            text = cat.label,
                            color = if (selected) p.textPrimary else p.textSecondary,
                            fontSize = 13.sp,
                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                            maxLines = 1,
                        )
                    }
                }

                if (isCompact) {
                    LazyRow(
                        modifier = Modifier.fillMaxWidth().focusGroup(),
                        contentPadding = PaddingValues(horizontal = 6.dp, vertical = 6.dp),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        items(TvSettingsCategory.entries, key = { it.name }) { cat ->
                            renderCategoryChip(
                                cat,
                                Modifier.focusRequester(categoryRequesters[cat.ordinal]),
                            )
                        }
                    }
                }

                Row(
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(if (isCompact) 0.dp else 24.dp),
                ) {
                    if (!isCompact) {
                        Column(
                            modifier = Modifier
                                .width(235.dp)
                                .fillMaxHeight()
                                .verticalScroll(rememberScrollState())
                                .padding(horizontal = 8.dp, vertical = 6.dp)
                                .focusGroup(),
                            verticalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            TvSettingsCategory.entries.forEachIndexed { idx, cat ->
                                renderCategoryChip(
                                    cat,
                                    Modifier
                                        .fillMaxWidth()
                                        .focusRequester(categoryRequesters[idx])
                                        .focusProperties {
                                            up = if (idx > 0) categoryRequesters[idx - 1] else FocusRequester.Default
                                            down = if (idx < TvSettingsCategory.entries.lastIndex) categoryRequesters[idx + 1] else FocusRequester.Cancel
                                            left = FocusRequester.Cancel
                                            right = FocusRequester.Default
                                        },
                                )
                            }
                        }
                    }

                    val detailFocusTracker = remember(category, detailState) {
                        { title: String, req: FocusRequester ->
                            lastFocusedInDetailPane = true
                            lastFocusedDetailTitle = title
                            lastDetailRequester = req
                            savedScrollIndex = detailState.firstVisibleItemIndex
                            savedScrollOffset = detailState.firstVisibleItemScrollOffset
                        }
                    }

                    CompositionLocalProvider(LocalSettingsDetailFocusTracker provides detailFocusTracker) {
                    LazyColumn(
                        state = detailState,
                        modifier = Modifier
                            .weight(1f)
                            .fillMaxHeight()
                            .focusProperties {
                                @Suppress("DEPRECATION")
                                exit = { direction ->
                                    if (direction == androidx.compose.ui.focus.FocusDirection.Left && !isCompact) {
                                        categoryRequesters[category.ordinal]
                                    } else {
                                        FocusRequester.Default
                                    }
                                }
                            }
                            .focusGroup(),
                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 8.dp),
                        verticalArrangement = Arrangement.spacedBy(14.dp),
                    ) {
                        item {
                            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                Text(category.label, color = p.textPrimary, fontSize = 15.sp, fontWeight = FontWeight.Bold)
                                Text(category.subtitle, color = p.textSecondary, fontSize = 13.sp)
                            }
                        }

                        when (category) {
                            TvSettingsCategory.PLAYBACK -> {
                                item {
                                    SettingsGroupCard {
                                        SettingsRow(
                                            title = "Default player",
                                            description = selectedEngineOption.subtitle,
                                            modifier = Modifier.focusRequester(defaultPlayerFocus),
                                            onClick = {
                                                activeDrawer = TvSettingsDrawerSpec(
                                                    title = "Built-in player",
                                                    returnFocus = defaultPlayerFocus,
                                                    options = PLAYER_ENGINE_OPTIONS.map { option ->
                                                        TvDrawerOption(
                                                            label = option.label,
                                                            subtitle = option.subtitle,
                                                            selected = builtInEngine == option.key,
                                                            onSelect = {
                                                                builtInEngine = option.key
                                                                if (onSelectBuiltInPlayerEngine != null) {
                                                                    onSelectBuiltInPlayerEngine(option.key)
                                                                } else {
                                                                    onSelectPlayerEngine?.invoke(option.key)
                                                                    onSelectPlayer(false)
                                                                }
                                                            },
                                                        )
                                                    },
                                                )
                                            },
                                        ) {
                                            TvSettingsValuePill(
                                                value = engineDisplay,
                                            )
                                        }
                                        SettingsDivider()
                                        SettingsRow(
                                            title = "External player",
                                            description = "Launch videos in an external player (mpvNova, VLC, etc.) instead of the built-in player.",
                                            badgeText = if (isExternalPlayerEnabled) "On" else "Off",
                                            badgeBg = if (isExternalPlayerEnabled) p.accentDim else p.bgSurfaceAlt,
                                            badgeFg = if (isExternalPlayerEnabled) p.accentBright else p.textSecondary,
                                            modifier = Modifier.focusRequester(externalPlayerFocus),
                                            onClick = {
                                                val next = !isExternalPlayerEnabled
                                                if (onToggleExternalPlayer != null) {
                                                    onToggleExternalPlayer(next)
                                                } else if (next) {
                                                    onSelectPlayerEngine?.invoke("external")
                                                    onSelectPlayer(true)
                                                } else {
                                                    onSelectPlayerEngine?.invoke(builtInEngine)
                                                    onSelectPlayer(false)
                                                }
                                            },
                                        ) {
                                            TvFocusSwitch(checked = isExternalPlayerEnabled)
                                        }
                                        SettingsDivider()
                                        SettingsRow(
                                            title = "Decoder mode",
                                            description = "Hardware or software decoding for the built-in mpvNova / libmpv player.",
                                            modifier = Modifier.focusRequester(decoderFocus),
                                            onClick = {
                                                activeDrawer = TvSettingsDrawerSpec(
                                                    title = "Decoder mode",
                                                    returnFocus = decoderFocus,
                                                    options = DECODER_OPTIONS.map { option ->
                                                        TvDrawerOption(
                                                            label = option,
                                                            selected = decoderMode == option,
                                                            onSelect = { onSelectDecoderMode(option) },
                                                        )
                                                    },
                                                )
                                            },
                                        ) {
                                            TvSettingsValuePill(
                                                value = decoderMode,
                                            )
                                        }
                                        SettingsDivider()
                                        val currentSizeLabel = "${subtitleSizeSp} sp"
                                        SettingsRow(
                                            title = "Subtitle size",
                                            description = "Font size used for subtitles inside the built-in video player.",
                                            modifier = Modifier.focusRequester(subtitleSizeFocus),
                                            onClick = {
                                                activeDrawer = TvSettingsDrawerSpec(
                                                    title = "Subtitle size",
                                                    returnFocus = subtitleSizeFocus,
                                                    options = SUBTITLE_SIZE_OPTIONS.map { option ->
                                                        TvDrawerOption(
                                                            label = option,
                                                            selected = currentSizeLabel == option,
                                                            onSelect = {
                                                                option.substringBefore(" ").toIntOrNull()?.let(onSelectSubtitleSize)
                                                            },
                                                        )
                                                    },
                                                )
                                            },
                                        ) {
                                            TvSettingsValuePill(
                                                value = currentSizeLabel,
                                            )
                                        }
                                        SettingsDivider()
                                        SettingsRow(
                                            title = "Audio language fallback",
                                            description = "Order in which audio tracks are selected when a video has multiple languages.",
                                            modifier = Modifier.focusRequester(audioFocus),
                                            onClick = {
                                                activeDrawer = TvSettingsDrawerSpec(
                                                    title = "Audio language fallback",
                                                    returnFocus = audioFocus,
                                                    options = AUDIO_FALLBACK_OPTIONS.map { option ->
                                                        TvDrawerOption(
                                                            label = option,
                                                            selected = audioLang == option,
                                                            onSelect = {
                                                                audioLang = option
                                                                onAudioLangChange(option)
                                                            },
                                                        )
                                                    },
                                                )
                                            },
                                        ) {
                                            TvSettingsValuePill(
                                                value = audioLang,
                                                maxWidth = 420.dp,
                                            )
                                        }
                                        SettingsDivider()
                                        SettingsRow(
                                            title = "Subtitle fallback",
                                            description = "Explicit fallback chain for embedded and sidecar subtitles before turning subtitles off.",
                                            modifier = Modifier.focusRequester(subtitleFocus),
                                            onClick = {
                                                activeDrawer = TvSettingsDrawerSpec(
                                                    title = "Subtitle fallback",
                                                    returnFocus = subtitleFocus,
                                                    options = SUBTITLE_FALLBACK_OPTIONS.map { option ->
                                                        TvDrawerOption(
                                                            label = option,
                                                            selected = subtitleLang == option,
                                                            onSelect = {
                                                                subtitleLang = option
                                                                onSubtitleLangChange(option)
                                                            },
                                                        )
                                                    },
                                                )
                                            },
                                        ) {
                                            TvSettingsValuePill(
                                                value = subtitleLang,
                                                maxWidth = 420.dp,
                                            )
                                        }
                                    }
                                }
                                item {
                                    SettingsGroupCard {
                                        SettingsRow(
                                            title = "Adaptive buffering",
                                            description = "Streaming prefetch and seek cancellation are tuned automatically by the Rust MTProto core.",
                                            badgeText = "Auto",
                                            badgeBg = p.accentDim,
                                            badgeFg = p.accentBright,
                                        ) {
                                            TvSettingsValuePill(
                                                value = "Adaptive",
                                                showChevron = false,
                                            )
                                        }
                                    }
                                }
                            }

                            TvSettingsCategory.ACCOUNTS -> {
                                item {
                                    SettingsGroupCard {
                                        SettingsRow(
                                            title = "Primary account",
                                            description = accountSummary,
                                            badgeText = "Connected",
                                            badgeBg = p.accentDim,
                                            badgeFg = p.accentBright,
                                        ) {
                                            TvSecondaryButton(
                                                label = "Log Out",
                                                icon = Icons.AutoMirrored.Rounded.Logout,
                                                modifier = Modifier.focusRequester(logoutFocus),
                                                onClick = {
                                                    activeDrawer = TvSettingsDrawerSpec(
                                                        title = "Log out of this TV?",
                                                        returnFocus = logoutFocus,
                                                        options = listOf(
                                                            TvDrawerOption(
                                                                label = "Cancel",
                                                                selected = true,
                                                                onSelect = {},
                                                            ),
                                                            TvDrawerOption(
                                                                label = "Log Out",
                                                                selected = false,
                                                                onSelect = onLogout,
                                                            ),
                                                        ),
                                                    )
                                                },
                                                compact = true,
                                                accentColor = p.danger,
                                            )
                                        }
                                        SettingsDivider()
                                        SettingsRow(
                                            title = "Multi-account downloads",
                                            description = "Distributes media chunk downloads across connected MTProto sessions to reduce throttling.",
                                            badgeText = if (multiAccountEnabled) "Enabled" else "Off",
                                            badgeBg = p.accentAmber.copy(alpha = if (p.isDark) 0.18f else 0.14f),
                                            badgeFg = p.accentAmber,
                                            onClick = {
                                                val next = !multiAccountEnabled
                                                multiAccountEnabled = next
                                                onMultiAccountChange(next)
                                            },
                                        ) {
                                            TvFocusSwitch(checked = multiAccountEnabled)
                                        }
                                        SettingsDivider()
                                        SettingsRow(
                                            title = "Additional accounts",
                                            description = "Only the primary authorized account is active on this TV. Additional account login is not yet available on Android TV.",
                                            badgeText = "Primary only",
                                            badgeBg = p.bgSurfaceAlt,
                                            badgeFg = p.textSecondary,
                                        ) {
                                            TvSettingsValuePill(value = "1 connected")
                                        }
                                    }
                                }
                            }

                            TvSettingsCategory.STORAGE -> {
                                item {
                                    SettingsGroupCard {
                                        SettingsRow(
                                            title = "Temporary stream cache",
                                            description = "Reclaimable temporary video preview chunks and metadata. Automatically cleared when the app closes.",
                                        ) {
                                            TvSecondaryButton(
                                                label = "Clear cache",
                                                icon = Icons.Rounded.Delete,
                                                modifier = Modifier.focusRequester(clearCacheFocus),
                                                onClick = {
                                                    activeDrawer = TvSettingsDrawerSpec(
                                                        title = "Clear temporary cache?",
                                                        returnFocus = clearCacheFocus,
                                                        options = listOf(
                                                            TvDrawerOption(
                                                                label = "Cancel",
                                                                selected = true,
                                                                onSelect = {},
                                                            ),
                                                            TvDrawerOption(
                                                                label = "Clear cache",
                                                                selected = false,
                                                                onSelect = onClearCache,
                                                            ),
                                                        ),
                                                    )
                                                },
                                                compact = true,
                                                accentColor = p.danger,
                                            )
                                        }
                                        SettingsDivider()
                                        SettingsRow(
                                            title = "Automatic cleanup",
                                            description = "Temporary preview chunks, stream cache files, and orphaned staging data are cleared automatically on app startup and exit. Telegram sessions and settings are never removed.",
                                        ) {
                                            TvSettingsValuePill(value = "On start & exit")
                                        }
                                    }
                                }
                            }

                            TvSettingsCategory.DEVICES -> {
                                item {
                                    SettingsGroupCard {
                                        SettingsRow(
                                            title = "LAN access status",
                                            description = "Local server endpoint reachable by TVs, phones, and browsers on your network.",
                                        ) {
                                            Box(
                                                modifier = Modifier
                                                    .clip(RoundedCornerShape(TvTokens.CardRadiusSmall))
                                                    .background(p.bgRoot)
                                                    .border(1.dp, p.borderSubtle, RoundedCornerShape(TvTokens.CardRadiusSmall))
                                                    .padding(horizontal = 10.dp, vertical = 6.dp),
                                            ) {
                                                Text(
                                                    lanUrl.ifBlank { "Not configured" },
                                                    color = p.textPrimary,
                                                    fontSize = 12.sp,
                                                    fontFamily = FontFamily.Monospace,
                                                )
                                            }
                                        }
                                        SettingsDivider()
                                        Column(
                                            modifier = Modifier.fillMaxWidth().padding(16.dp),
                                            verticalArrangement = Arrangement.spacedBy(10.dp),
                                        ) {
                                            Text("Desktop / LAN Sync Endpoint", color = p.textPrimary, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                                            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                                TvDpadTextField(value = lanUrl, onValueChange = { lanUrl = it }, label = "LAN URL", modifier = Modifier.weight(1f))
                                                TvDpadTextField(value = lanToken, onValueChange = { lanToken = it }, label = "Token", modifier = Modifier.width(180.dp))
                                            }
                                            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                                                TvPrimaryButton(
                                                    label = "Save LAN Config",
                                                    onClick = { onSaveLanConfig(lanUrl.trim(), lanToken.trim()) },
                                                    compact = true,
                                                )
                                                Text(
                                                    text = "Applies to LAN sync on your local network.",
                                                    color = p.textSecondary,
                                                    fontSize = 12.sp,
                                                )
                                            }
                                        }
                                    }
                                }
                            }

                            TvSettingsCategory.APPEARANCE -> {
                                item {
                                    SettingsGroupCard {
                                        val isDay = isDaytimeNow()
                                        SettingsRow(
                                            title = "Adaptive time-based theme",
                                            description = "Automatically switches between your Day (06:00–18:00) and Night (18:00–06:00) themes.",
                                            badgeText = if (isDay) "Daytime" else "Nighttime",
                                            badgeBg = if (isDay) p.accentAmber.copy(alpha = 0.16f) else p.accentDim,
                                            badgeFg = if (isDay) p.accentAmber else p.accentBright,
                                            onClick = { onToggleAutoTimeTheme(!autoTimeTheme) },
                                        ) {
                                            TvFocusSwitch(checked = autoTimeTheme)
                                        }
                                        if (autoTimeTheme) {
                                            SettingsDivider()
                                            Row(
                                                modifier = Modifier.fillMaxWidth().padding(16.dp),
                                                horizontalArrangement = Arrangement.spacedBy(14.dp),
                                            ) {
                                                Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                                    Text("Day Theme (06:00 – 18:00)", color = p.textPrimary, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                                                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                                        AVAILABLE_THEMES.forEach { mode ->
                                                            TvFocusPill(
                                                                label = mode.displayName,
                                                                selected = dayTheme == mode,
                                                                onClick = { onSelectDayTheme(mode) },
                                                            )
                                                        }
                                                    }
                                                }
                                                Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                                    Text("Night Theme (18:00 – 06:00)", color = p.textPrimary, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                                                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                                        AVAILABLE_THEMES.forEach { mode ->
                                                            TvFocusPill(
                                                                label = mode.displayName,
                                                                selected = nightTheme == mode,
                                                                onClick = { onSelectNightTheme(mode) },
                                                            )
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                                item {
                                    SettingsGroupCard {
                                        Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                                            Row(
                                                modifier = Modifier.fillMaxWidth(),
                                                horizontalArrangement = Arrangement.SpaceBetween,
                                                verticalAlignment = Alignment.CenterVertically,
                                            ) {
                                                Column {
                                                    Text("Interface theme", color = p.textPrimary, fontSize = 13.sp, fontWeight = FontWeight.Bold)
                                                    Text(
                                                        text = if (autoTimeTheme) {
                                                            "Choose between Onyx Dark and Midnight Emerald. Press OK to apply (turns off adaptive schedule)."
                                                        } else {
                                                            "Choose between Onyx Dark and Midnight Emerald. Press OK to apply."
                                                        },
                                                        color = p.textSecondary,
                                                        fontSize = 13.sp,
                                                    )
                                                }
                                                TvBadge("${currentTheme.displayName} (${currentTheme.subtitle})", p.bgSurfaceAlt, p.textPrimary)
                                            }

                                            Row(
                                                modifier = Modifier
                                                    .fillMaxWidth()
                                                    .padding(horizontal = 4.dp, vertical = 4.dp),
                                                horizontalArrangement = Arrangement.spacedBy(20.dp),
                                            ) {
                                                AVAILABLE_THEMES.forEach { mode ->
                                                    val preview = paletteFor(mode)
                                                    val active = currentTheme == mode
                                                    val interaction = remember { MutableInteractionSource() }
                                                    val focused by interaction.collectIsFocusedAsState()
                                                    val pressed by interaction.collectIsPressedAsState()
                                                    val themeIcon = when (mode) {
                                                        TPotThemeMode.ONYX_DARK -> Icons.Rounded.DarkMode
                                                        TPotThemeMode.MIDNIGHT_EMERALD -> Icons.Rounded.Bolt
                                                    }
                                                    val cardLabel = "${mode.displayName} (${mode.subtitle})"
                                                    val themeCardShape = RoundedCornerShape(TvTokens.CardRadius)
                                                    Column(
                                                        modifier = Modifier
                                                            .weight(1f)
                                                            .tvFocusCard(
                                                                focused = focused,
                                                                pressed = pressed,
                                                                shape = themeCardShape,
                                                                scaleFactor = TvTokens.CardFocusScale,
                                                                baseBorderWidth = 1.dp,
                                                                baseBorderColor = if (active) p.accent.copy(alpha = 0.55f) else p.borderSubtle,
                                                                elevation = 0.dp,
                                                            )
                                                            .background(
                                                                color = if (active) p.accentDim.copy(alpha = 0.50f) else preview.bgRoot.copy(alpha = 0.85f),
                                                                shape = themeCardShape,
                                                            )
                                                            .clickable(interactionSource = interaction, indication = null) { onSelectTheme(mode) }
                                                            .padding(16.dp),
                                                        verticalArrangement = Arrangement.spacedBy(10.dp),
                                                    ) {
                                                        Row(
                                                            modifier = Modifier.fillMaxWidth(),
                                                            verticalAlignment = Alignment.CenterVertically,
                                                            horizontalArrangement = Arrangement.SpaceBetween,
                                                        ) {
                                                            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                                                Box(modifier = Modifier.size(14.dp).clip(CircleShape).background(preview.accent))
                                                                Box(modifier = Modifier.size(14.dp).clip(CircleShape).background(preview.bgSurfaceAlt).border(1.dp, preview.borderSubtle, CircleShape))
                                                                Icon(themeIcon, contentDescription = null, tint = preview.accentBright, modifier = Modifier.size(15.dp))
                                                            }
                                                            if (active) {
                                                                Box(
                                                                    modifier = Modifier
                                                                        .size(20.dp)
                                                                        .clip(CircleShape)
                                                                        .background(p.accent),
                                                                    contentAlignment = Alignment.Center,
                                                                ) {
                                                                    Icon(
                                                                        Icons.Rounded.Check,
                                                                        contentDescription = "Active",
                                                                        tint = p.onAccent,
                                                                        modifier = Modifier.size(13.dp),
                                                                    )
                                                                }
                                                            }
                                                        }
                                                        Text(cardLabel, color = preview.textPrimary, fontSize = 13.sp, fontWeight = FontWeight.Bold)
                                                        Text(
                                                            text = if (mode == TPotThemeMode.ONYX_DARK) {
                                                                "Monochrome slate canvas with crisp focus rings and calm contrast."
                                                            } else {
                                                                "Deep obsidian-emerald canvas with cyber core glow accents."
                                                            },
                                                            color = p.textSecondary,
                                                            fontSize = 13.sp,
                                                            lineHeight = 18.sp,
                                                        )
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }

                            TvSettingsCategory.SYSTEM -> {
                                item {
                                    SettingsGroupCard {
                                        SettingsRow(
                                            title = "App updates",
                                            description = "Current: v$resolvedVersion · $resolvedStatusText",
                                            badgeText = when {
                                                resolvedReadyToInstall -> "Ready to install"
                                                resolvedAvailableTag != null -> "Update: $resolvedAvailableTag"
                                                else -> null
                                            },
                                            badgeBg = p.accentDim,
                                            badgeFg = p.accentBright,
                                        ) {
                                            TvSecondaryButton(
                                                label = "Check for update",
                                                icon = Icons.Rounded.Refresh,
                                                onClick = onCheckForUpdates,
                                                loading = resolvedChecking,
                                                compact = true,
                                            )
                                        }
                                        SettingsDivider()
                                        SettingsRow(
                                            title = "Auto update",
                                            description = "Automatically check and download new releases in the background.",
                                            onClick = { onToggleAutoUpdate(!resolvedAutoUpdate) },
                                        ) {
                                            TvFocusSwitch(checked = resolvedAutoUpdate)
                                        }
                                        SettingsDivider()
                                        SettingsRow(
                                            title = "Minor update",
                                            description = "Include stable minor & patch updates (default is major updates only).",
                                            onClick = { onToggleMinorUpdates(!resolvedMinorUpdates) },
                                        ) {
                                            TvFocusSwitch(checked = resolvedMinorUpdates)
                                        }
                                        if (resolvedAvailableTag != null || resolvedDownloadPercent != null || resolvedReadyToInstall) {
                                            SettingsDivider()
                                            Column(
                                                modifier = Modifier.fillMaxWidth().padding(16.dp),
                                                verticalArrangement = Arrangement.spacedBy(10.dp),
                                            ) {
                                                if (resolvedAvailableTag != null) {
                                                    Text(
                                                        text = if (resolvedReadyToInstall) {
                                                            "Update $resolvedAvailableTag is ready to install"
                                                        } else {
                                                            "New release $resolvedAvailableTag available"
                                                        },
                                                        color = p.textPrimary,
                                                        fontSize = 13.sp,
                                                        fontWeight = FontWeight.Bold,
                                                    )
                                                }
                                                if (!availableUpdateNotes.isNullOrBlank()) {
                                                    Text(
                                                        text = availableUpdateNotes.take(400),
                                                        color = p.textSecondary,
                                                        fontSize = 12.sp,
                                                        fontFamily = FontFamily.Monospace,
                                                        modifier = Modifier
                                                            .fillMaxWidth()
                                                            .clip(RoundedCornerShape(TvTokens.CardRadiusSmall))
                                                            .background(p.bgRoot.copy(alpha = 0.75f))
                                                            .border(1.dp, p.borderSubtle, RoundedCornerShape(TvTokens.CardRadiusSmall))
                                                            .padding(10.dp),
                                                    )
                                                }
                                                when {
                                                    resolvedDownloadPercent != null -> {
                                                        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                                            LinearProgressIndicator(
                                                                progress = { (resolvedDownloadPercent / 100f).coerceIn(0f, 1f) },
                                                                modifier = Modifier.fillMaxWidth().height(5.dp).clip(RoundedCornerShape(999.dp)),
                                                                color = p.accent,
                                                                trackColor = p.bgSurfaceAlt,
                                                            )
                                                            Text(
                                                                text = "Downloading APK... $resolvedDownloadPercent%",
                                                                color = p.accentBright,
                                                                fontSize = 12.sp,
                                                                fontFamily = FontFamily.Monospace,
                                                            )
                                                        }
                                                    }
                                                    resolvedReadyToInstall -> {
                                                        TvPrimaryButton(
                                                            label = "Install update",
                                                            icon = Icons.Rounded.Download,
                                                            onClick = { (onInstallUpdate ?: onDownloadAndInstallUpdate)() },
                                                            compact = true,
                                                        )
                                                    }
                                                    else -> {
                                                        TvPrimaryButton(
                                                            label = "Install update",
                                                            icon = Icons.Rounded.Download,
                                                            onClick = onDownloadAndInstallUpdate,
                                                            compact = true,
                                                        )
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                                item {
                                    SettingsGroupCard {
                                        SettingsRow(
                                            title = "Telemetry",
                                            description = "Collects anonymous usage data to help TPot.G improve performance and reliability.",
                                            onClick = { onToggleTelemetry(!resolvedTelemetry) },
                                        ) {
                                            TvFocusSwitch(checked = resolvedTelemetry)
                                        }
                                    }
                                }
                                item {
                                    SettingsGroupCard {
                                        SettingsRow(
                                            title = "Last playback diagnostics",
                                            description = "Live Rust core telemetry for recent streaming chunks, latency, and cache hits.",
                                        ) {
                                            TvSecondaryButton(label = "Refresh", icon = Icons.Rounded.Refresh, onClick = onRunHealthCheck, compact = true)
                                        }
                                        val diagRows = if (telemetryMetrics.isNotEmpty()) {
                                            telemetryMetrics
                                        } else {
                                            listOf(
                                                "Chunks served" to "—",
                                                "Avg latency" to "—",
                                                "Timeouts / Retries" to "—",
                                                "Cache hits (RAM / Disk)" to "—",
                                                "Active streams / Runner drops" to "—",
                                            )
                                        }
                                        diagRows.forEach { (label, value) ->
                                            SettingsDivider()
                                            DiagTimingRow(label, value)
                                        }
                                    }
                                }
                                item {
                                    SettingsGroupCard {
                                        SettingsRow(
                                            title = "Latency · Core Health",
                                            description = diagStatus,
                                        ) {
                                            TvSecondaryButton(label = "Test connection", icon = Icons.Rounded.Wifi, onClick = onRunHealthCheck, compact = true)
                                        }
                                    }
                                }
                                item {
                                    SettingsGroupCard {
                                        SettingsRow(
                                            title = "Reset preferences",
                                            description = "Restore playback, appearance, and sync preferences to factory defaults. Sessions stay intact.",
                                        ) {
                                            TvSecondaryButton(
                                                label = "Reset preferences",
                                                modifier = Modifier.focusRequester(resetPrefsFocus),
                                                onClick = {
                                                    activeDrawer = TvSettingsDrawerSpec(
                                                        title = "Reset all preferences?",
                                                        returnFocus = resetPrefsFocus,
                                                        options = listOf(
                                                            TvDrawerOption(
                                                                label = "Cancel",
                                                                selected = true,
                                                                onSelect = {},
                                                            ),
                                                            TvDrawerOption(
                                                                label = "Reset preferences",
                                                                selected = false,
                                                                onSelect = {
                                                                    val defaultAudio = AUDIO_FALLBACK_OPTIONS.first()
                                                                    val defaultSub = SUBTITLE_FALLBACK_OPTIONS.first()
                                                                    audioLang = defaultAudio
                                                                    subtitleLang = defaultSub
                                                                    multiAccountEnabled = true
                                                                    onAudioLangChange(defaultAudio)
                                                                    onSubtitleLangChange(defaultSub)
                                                                    onMultiAccountChange(true)
                                                                    onSelectPlayerEngine?.invoke("libmpv")
                                                                    onSelectPlayer(false)
                                                                    onSelectTheme(TPotThemeMode.MIDNIGHT_EMERALD)
                                                                    onSelectDayTheme(TPotThemeMode.ONYX_DARK)
                                                                    onSelectNightTheme(TPotThemeMode.MIDNIGHT_EMERALD)
                                                                    onToggleAutoTimeTheme(false)
                                                                    onToggleAutoUpdate(true)
                                                                    onToggleMinorUpdates(false)
                                                                    onToggleBetaUpdates(false)
                                                                    onToggleTelemetry(true)
                                                                },
                                                            ),
                                                        ),
                                                    )
                                                },
                                                compact = true,
                                                accentColor = p.danger,
                                            )
                                        }
                                    }
                                }
                            }
                        }
                    }
                    }
                }
            }
        }

        AnimatedVisibility(
            visible = activeDrawer != null,
            enter = fadeIn(),
            exit = fadeOut(),
            modifier = Modifier.fillMaxSize().zIndex(20f),
        ) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Color.Black.copy(alpha = 0.56f))
                    .focusProperties { canFocus = false }
                    .clickable(
                        interactionSource = remember { MutableInteractionSource() },
                        indication = null,
                        onClick = closeDrawer,
                    ),
            )
        }

        AnimatedVisibility(
            visible = activeDrawer != null,
            enter = slideInHorizontally(initialOffsetX = { it }) + fadeIn(),
            exit = slideOutHorizontally(targetOffsetX = { it }) + fadeOut(),
            modifier = Modifier.align(Alignment.CenterEnd).zIndex(21f),
        ) {
            activeDrawer?.let { spec ->
                TvSettingsChoiceDrawer(
                    spec = spec,
                    onClose = closeDrawer,
                )
            }
        }
    }
}

@OptIn(ExperimentalComposeUiApi::class)
@Composable
private fun TvSettingsChoiceDrawer(
    spec: TvSettingsDrawerSpec,
    onClose: () -> Unit,
) {
    val p = LocalTPotPalette.current
    val optionRequesters = remember(spec) { List(spec.options.size + 1) { FocusRequester() } }
    val selectedIndex = remember(spec) { spec.options.indexOfFirst { it.selected }.coerceAtLeast(0) }

    LaunchedEffect(spec) {
        requestFocusWithRetry(optionRequesters[selectedIndex])
    }

    val drawerShape = RoundedCornerShape(
        topStart = TvTokens.DrawerRadius,
        bottomStart = TvTokens.DrawerRadius,
    )

    Column(
        modifier = Modifier
            .fillMaxHeight()
            .widthIn(min = 320.dp, max = 400.dp)
            .fillMaxWidth(0.34f)
            .clip(drawerShape)
            .background(p.bgSurface)
            .border(1.dp, p.borderSubtle, drawerShape)
            .padding(horizontal = 24.dp, vertical = 28.dp)
            .verticalScroll(rememberScrollState())
            .focusGroup()
            .onPreviewKeyEvent { ev ->
                if (ev.type == KeyEventType.KeyDown && ev.key == Key.Escape) {
                    onClose()
                    true
                } else {
                    false
                }
            },
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text(
            text = spec.title,
            color = p.textPrimary,
            fontSize = 22.sp,
            fontWeight = FontWeight.Bold,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.padding(bottom = 8.dp),
        )

        spec.options.forEachIndexed { idx, option ->
            TvDrawerOptionPill(
                label = option.label,
                subtitle = option.subtitle,
                selected = option.selected,
                modifier = Modifier
                    .fillMaxWidth()
                    .focusRequester(optionRequesters[idx])
                    .focusProperties {
                        up = if (idx > 0) optionRequesters[idx - 1] else FocusRequester.Cancel
                        down = optionRequesters[idx + 1]
                        left = FocusRequester.Cancel
                        right = FocusRequester.Cancel
                    },
                onClick = {
                    option.onSelect()
                    onClose()
                },
            )
        }

        Spacer(Modifier.height(4.dp))

        TvDrawerOptionPill(
            label = "Back",
            selected = false,
            modifier = Modifier
                .fillMaxWidth()
                .focusRequester(optionRequesters.last())
                .focusProperties {
                    up = if (spec.options.isNotEmpty()) optionRequesters[spec.options.lastIndex] else FocusRequester.Cancel
                    down = FocusRequester.Cancel
                    left = FocusRequester.Cancel
                    right = FocusRequester.Cancel
                },
            onClick = onClose,
        )
    }
}

@Composable
private fun TvDrawerOptionPill(
    label: String,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    subtitle: String? = null,
) {
    val p = LocalTPotPalette.current
    val interaction = remember { MutableInteractionSource() }
    val focused by interaction.collectIsFocusedAsState()
    val pressed by interaction.collectIsPressedAsState()
    val bgColor by animateColorAsState(
        targetValue = when {
            selected -> p.accent
            else -> p.bgRoot.copy(alpha = if (p.isDark) 0.55f else 0.9f)
        },
        label = "drawerPillBg",
    )
    val contentColor = if (selected) p.onAccent else p.textPrimary
    val shape = RoundedCornerShape(TvTokens.PillRadius)

    Box(
        modifier = modifier
            .then(
                if (subtitle.isNullOrBlank()) {
                    Modifier.height(50.dp)
                } else {
                    Modifier
                },
            )
            .tvFocusCard(
                focused = focused,
                pressed = pressed,
                shape = shape,
                scaleFactor = TvTokens.FocusScale,
                baseBorderWidth = 1.dp,
                baseBorderColor = if (selected) p.accent else p.borderSubtle,
                focusedBorderColor = if (selected) Color.White.copy(alpha = 0.92f) else p.accentBright,
                elevation = 0.dp,
            )
            .background(bgColor, shape)
            .clickable(interactionSource = interaction, indication = null, onClick = onClick)
            .padding(horizontal = 20.dp, vertical = if (subtitle.isNullOrBlank()) 0.dp else 12.dp),
        contentAlignment = if (subtitle.isNullOrBlank()) Alignment.Center else Alignment.CenterStart,
    ) {
        if (subtitle.isNullOrBlank()) {
            Text(
                text = label,
                color = contentColor,
                fontSize = 14.sp,
                fontWeight = if (selected) FontWeight.Bold else FontWeight.SemiBold,
                textAlign = TextAlign.Center,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        } else {
            Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                Text(
                    text = label,
                    color = contentColor,
                    fontSize = 14.sp,
                    fontWeight = if (selected) FontWeight.Bold else FontWeight.SemiBold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = subtitle,
                    color = if (selected) contentColor.copy(alpha = 0.86f) else p.textSecondary,
                    fontSize = 12.sp,
                    lineHeight = 16.sp,
                    maxLines = 3,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

@Composable
private fun TvSettingsValuePill(
    value: String,
    modifier: Modifier = Modifier,
    showChevron: Boolean = false,
    maxWidth: androidx.compose.ui.unit.Dp = 240.dp,
) {
    val p = LocalTPotPalette.current
    val shape = RoundedCornerShape(TvTokens.ButtonRadius)

    Row(
        modifier = modifier
            .widthIn(max = maxWidth)
            .clip(shape)
            .background(p.bgRoot.copy(alpha = 0.72f))
            .padding(horizontal = 14.dp, vertical = 9.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Text(
            text = value,
            color = p.textPrimary,
            fontSize = 12.sp,
            fontWeight = FontWeight.SemiBold,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        if (showChevron) {
            Icon(
                imageVector = Icons.AutoMirrored.Rounded.KeyboardArrowRight,
                contentDescription = null,
                tint = p.textSecondary,
                modifier = Modifier.size(16.dp),
            )
        }
    }
}

@Composable
private fun TvFocusSwitch(
    checked: Boolean,
) {
    val p = LocalTPotPalette.current
    val trackColor by animateColorAsState(
        targetValue = if (checked) p.accent else if (p.isDark) p.bgSurfaceAlt else p.borderSubtle,
        label = "tvSwitchTrack",
    )
    val thumbColor by animateColorAsState(
        targetValue = if (checked) p.onAccent else Color.White,
        label = "tvSwitchThumbColor",
    )
    val thumbOffset by animateDpAsState(
        targetValue = if (checked) 25.dp else 3.dp,
        label = "tvSwitchThumbOffset",
    )
    Box(
        modifier = Modifier
            .size(width = 50.dp, height = 28.dp)
            .clip(RoundedCornerShape(999.dp))
            .background(trackColor)
            .then(
                if (!checked) {
                    Modifier.border(1.dp, p.borderSubtle, RoundedCornerShape(999.dp))
                } else {
                    Modifier
                },
            ),
        contentAlignment = Alignment.CenterStart,
    ) {
        Box(
            modifier = Modifier
                .offset(x = thumbOffset)
                .size(22.dp)
                .clip(CircleShape)
                .background(thumbColor),
        )
    }
}

@Composable
private fun SettingsGroupCard(content: @Composable ColumnScope.() -> Unit) {
    val p = LocalTPotPalette.current
    val cardShape = RoundedCornerShape(TvTokens.CardRadius)
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .background(p.bgSurface.copy(alpha = 0.78f), cardShape)
            .border(1.dp, p.borderSubtle, cardShape)
            .padding(horizontal = 4.dp, vertical = 4.dp),
        content = content,
    )
}

@Composable
private fun SettingsDivider() {
    val p = LocalTPotPalette.current
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 12.dp)
            .height(1.dp)
            .background(p.borderSubtle),
    )
}

@Composable
private fun SettingsRow(
    title: String,
    description: String,
    modifier: Modifier = Modifier,
    badgeText: String? = null,
    badgeBg: Color = Color.Transparent,
    badgeFg: Color = Color.Unspecified,
    onClick: (() -> Unit)? = null,
    trailing: @Composable () -> Unit,
) {
    val p = LocalTPotPalette.current
    val lastFocus = LocalTvLastFocus.current
    val detailFocusTracker = LocalSettingsDetailFocusTracker.current
    val resolvedBadgeFg = if (badgeFg == Color.Unspecified) p.textPrimary else badgeFg
    val rowInteraction = remember { MutableInteractionSource() }
    val rowFocused by rowInteraction.collectIsFocusedAsState()
    val rowPressed by rowInteraction.collectIsPressedAsState()
    val rowFocus = remember { FocusRequester() }
    val rowShape = RoundedCornerShape(TvTokens.CardRadiusSmall)
    val interactiveModifier = if (onClick != null) {
        modifier
            .fillMaxWidth()
            .padding(horizontal = 2.dp, vertical = 2.dp)
            .focusRequester(rowFocus)
            .onFocusChanged {
                if (it.isFocused) {
                    lastFocus?.remember(rowFocus)
                    detailFocusTracker?.invoke(title, rowFocus)
                }
            }
            .tvFocusCard(
                focused = rowFocused,
                pressed = rowPressed,
                shape = rowShape,
                scaleFactor = 1.0f,
                borderWidth = TvTokens.FocusRingWidth,
                elevation = 0.dp,
                applyBackgroundTint = true,
            )
            .clickable(interactionSource = rowInteraction, indication = null, onClick = onClick)
    } else {
        modifier.fillMaxWidth()
    }

    BoxWithConstraints(modifier = interactiveModifier) {
        if (maxWidth < 500.dp) {
            Column(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 12.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(title, color = p.textPrimary, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                        if (badgeText != null) {
                            TvBadge(badgeText, badgeBg, resolvedBadgeFg)
                        }
                    }
                    Text(description, color = p.textSecondary, fontSize = 13.sp)
                }
                trailing()
            }
        } else {
            Row(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 14.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(16.dp),
            ) {
                Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(title, color = p.textPrimary, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                        if (badgeText != null) {
                            TvBadge(badgeText, badgeBg, resolvedBadgeFg)
                        }
                    }
                    Text(description, color = p.textSecondary, fontSize = 13.sp)
                }
                trailing()
            }
        }
    }
}

@Composable
private fun DiagTimingRow(label: String, value: String) {
    val p = LocalTPotPalette.current
    Row(
        modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(label, color = p.textSecondary, fontSize = 13.sp)
        Text(value, color = p.textPrimary, fontSize = 12.sp, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.SemiBold)
    }
}
