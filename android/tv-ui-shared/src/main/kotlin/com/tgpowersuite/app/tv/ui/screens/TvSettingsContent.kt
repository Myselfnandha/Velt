package com.tgpowersuite.app.tv.ui.screens

import com.tgpowersuite.app.tv.ui.components.TvChoice
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloatAsState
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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.automirrored.rounded.Logout
import androidx.compose.material.icons.rounded.Bolt
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.DarkMode
import androidx.compose.material.icons.rounded.Delete
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.LocalFireDepartment
import androidx.compose.material.icons.rounded.Memory
import androidx.compose.material.icons.rounded.Palette
import androidx.compose.material.icons.rounded.People
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.Smartphone
import androidx.compose.material.icons.rounded.Storage
import androidx.compose.material.icons.rounded.WbSunny
import androidx.compose.material.icons.rounded.Wifi
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.zIndex
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.tgpowersuite.app.tv.ui.components.TvActionButton
import com.tgpowersuite.app.tv.ui.components.TvBadge
import com.tgpowersuite.app.tv.ui.components.TvDpadTextField
import com.tgpowersuite.app.tv.ui.components.TvFocusPill
import com.tgpowersuite.app.tv.ui.components.TvPrimaryButton
import com.tgpowersuite.app.tv.ui.components.TvSecondaryButton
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
    STORAGE("Storage & offline", "Cache usage, clearing temporary chunks, and offline library saving", Icons.Rounded.Storage),
    DEVICES("Devices & pairing", "LAN access status, pairing codes, and paired device management", Icons.Rounded.Smartphone),
    APPEARANCE("Appearance", "Interface theme previews and visual style", Icons.Rounded.Palette),
    SYSTEM("System", "Playback diagnostics, backend connection test, and reset", Icons.Rounded.Memory),
}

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
    autoTimeTheme: Boolean = true,
    dayTheme: TPotThemeMode = TPotThemeMode.LIGHT,
    nightTheme: TPotThemeMode = TPotThemeMode.CYBER_EMERALD,
    onToggleAutoTimeTheme: (Boolean) -> Unit = {},
    onSelectDayTheme: (TPotThemeMode) -> Unit = {},
    onSelectNightTheme: (TPotThemeMode) -> Unit = {},
    initialAudioLang: String = "Tamil -> English -> Regional -> File's default",
    initialSubtitleLang: String = "English -> Tamil -> Hindi -> Any (Default)",
    initialMultiAccount: Boolean = true,
    initialSaveCompleted: Boolean = false,
    onAudioLangChange: (String) -> Unit = {},
    onSubtitleLangChange: (String) -> Unit = {},
    onMultiAccountChange: (Boolean) -> Unit = {},
    onSaveCompletedChange: (Boolean) -> Unit = {},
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
) {
    val p = LocalTPotPalette.current
    var category by remember { mutableStateOf(TvSettingsCategory.PLAYBACK) }
    val categoryRequesters = remember { List(TvSettingsCategory.entries.size) { FocusRequester() } }
    var audioLang by remember(initialAudioLang) { mutableStateOf(initialAudioLang) }
    var subtitleLang by remember(initialSubtitleLang) { mutableStateOf(initialSubtitleLang) }
    var multiAccountEnabled by remember(initialMultiAccount) { mutableStateOf(initialMultiAccount) }
    var saveCompletedVideos by remember(initialSaveCompleted) { mutableStateOf(initialSaveCompleted) }
    var lanUrl by remember(initialLanUrl) { mutableStateOf(initialLanUrl) }
    var lanToken by remember(initialLanToken) { mutableStateOf(initialLanToken) }
    var pairingCode by remember { mutableStateOf<String?>(null) }

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val isCompact = maxWidth < 700.dp

        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(horizontal = if (isCompact) 12.dp else TvTokens.ScreenPadding, vertical = 14.dp)
                .focusProperties {
                    @Suppress("DEPRECATION")
                    enter = {
                        if (!isCompact) categoryRequesters[category.ordinal] else FocusRequester.Default
                    }
                }
                .focusGroup(),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            // Web UI Settings Header
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Box(
                    modifier = Modifier
                        .size(36.dp)
                        .clip(RoundedCornerShape(8.dp))
                        .background(p.bgSurfaceAlt)
                        .border(1.dp, p.borderSubtle, RoundedCornerShape(8.dp)),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(Icons.Rounded.Settings, contentDescription = null, tint = p.textSecondary, modifier = Modifier.size(18.dp))
                }
                Column {
                    Text("Settings", color = p.textPrimary, fontSize = 16.sp, fontWeight = FontWeight.Bold)
                    Text(
                        "Changes apply to this TV.",
                        color = p.textSecondary,
                        fontSize = 11.sp,
                    )
                }
            }
            Box(modifier = Modifier.fillMaxWidth().height(1.dp).background(p.borderSubtle))

            val renderCategoryChip: @Composable (TvSettingsCategory, Modifier) -> Unit = { cat, chipModifier ->
                val selected = category == cat
                val interaction = remember { MutableInteractionSource() }
                val focused by interaction.collectIsFocusedAsState()
                val pressed by interaction.collectIsPressedAsState()
                val scale by animateFloatAsState(
                    targetValue = when {
                        pressed -> TvTokens.PressScale
                        focused -> TvTokens.FocusScale
                        else -> 1f
                    },
                    label = "catChipScale",
                )
                Row(
                    modifier = chipModifier
                        .zIndex(if (focused) 1f else 0f)
                        .graphicsLayer { scaleX = scale; scaleY = scale }
                        .clip(RoundedCornerShape(999.dp))
                        .background(if (selected) p.bgSurfaceAlt else Color.Transparent)
                        .border(
                            width = if (focused) TvTokens.FocusRingWidth else if (selected) 1.dp else 0.dp,
                            color = when {
                                focused -> p.accentBright
                                selected -> p.borderSubtle
                                else -> Color.Transparent
                            },
                            shape = RoundedCornerShape(999.dp),
                        )
                        .clickable(interactionSource = interaction, indication = null) { category = cat }
                        .padding(horizontal = 14.dp, vertical = 9.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Icon(cat.icon, contentDescription = null, tint = if (selected) p.textPrimary else p.textSecondary, modifier = Modifier.size(16.dp))
                    Text(
                        text = cat.label,
                        color = if (selected) p.textPrimary else p.textSecondary,
                        fontSize = 12.sp,
                        fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                        maxLines = 1,
                    )
                }
            }

            if (isCompact) {
                LazyRow(
                    modifier = Modifier.fillMaxWidth().focusGroup(),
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
                    // Left Sidebar
                    Column(
                        modifier = Modifier
                            .width(235.dp)
                            .fillMaxHeight()
                            .verticalScroll(rememberScrollState())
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

                val detailState = androidx.compose.foundation.lazy.rememberLazyListState()
                androidx.compose.runtime.LaunchedEffect(category) { detailState.scrollToItem(0) }
                // Right Detail Pane
                LazyColumn(
                    state = detailState,
                    modifier = Modifier.weight(1f).fillMaxHeight().focusGroup(),
                    verticalArrangement = Arrangement.spacedBy(14.dp),
                ) {
                item {
                    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Text(category.label, color = p.textPrimary, fontSize = 15.sp, fontWeight = FontWeight.Bold)
                        Text(category.subtitle, color = p.textSecondary, fontSize = 11.sp)
                    }
                }

                when (category) {
                    TvSettingsCategory.PLAYBACK -> {
                        item {
                            SettingsGroupCard {
                                SettingsRow(
                                    title = "Default player",
                                    description = "Choose whether clicking Play opens external VLC Media Player or built-in Media3.",
                                ) {
                                    TvChoice("Default player", if (useVlcPlayer) "VLC Media" else "Media3 TV",
                                        listOf("Media3 TV", "VLC Media")) { onSelectPlayer(it == "VLC Media") }
                                }
                                SettingsDivider()
                                SettingsRow(
                                    title = "Audio language fallback",
                                    description = "Order in which audio tracks are selected when a video has multiple languages.",
                                ) {
                                    TvChoice("Audio language", audioLang, listOf("Tamil -> English -> Regional -> File's default", "English -> Tamil -> File's default")) {
                                        audioLang = it
                                        onAudioLangChange(it)
                                    }
                                }
                                SettingsDivider()
                                SettingsRow(
                                    title = "Subtitle fallback",
                                    description = "Explicit fallback chain for embedded and sidecar subtitles before turning subtitles off.",
                                ) {
                                    TvChoice("Subtitles", subtitleLang, listOf("English -> Tamil -> Hindi -> Any (Default)", "Tamil -> English -> Off")) {
                                        subtitleLang = it
                                        onSubtitleLangChange(it)
                                    }
                                }
                            }
                        }
                        item {
                            SettingsGroupCard {
                                SettingsRow(
                                    title = "Advanced playback",
                                    description = "Buffering and seek prefetch tuning for VLC Media.",
                                ) {
                                    Icon(Icons.AutoMirrored.Rounded.KeyboardArrowRight, contentDescription = null, tint = p.textSecondary)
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
                                        onClick = onLogout,
                                        compact = true,
                                        accentColor = p.danger,
                                    )
                                }
                                SettingsDivider()
                                SettingsRow(
                                    title = "Multi-account downloads",
                                    description = "Distributes media chunk downloads across connected MTProto sessions to reduce throttling.",
                                    badgeText = if (multiAccountEnabled) "Enabled" else "Off",
                                    badgeBg = if (p.isDark) Color(0xFF2B1C06) else p.accentAmber.copy(alpha = 0.14f),
                                    badgeFg = p.accentAmber,
                                ) {
                                    TvFocusSwitch(
                                        checked = multiAccountEnabled,
                                        onCheckedChange = {
                                            multiAccountEnabled = it
                                            onMultiAccountChange(it)
                                        },
                                    )
                                }
                                SettingsDivider()
                                SettingsRow(
                                    title = "Additional accounts",
                                    description = "Add distinct Telegram accounts for multi-account download pooling.",
                                ) {
                                    TvSecondaryButton(
                                        label = "+ Add account",
                                        onClick = {},
                                        enabled = false,
                                        compact = true,
                                        accentColor = p.accentAmber,
                                    )
                                }
                            }
                        }
                    }

                    TvSettingsCategory.STORAGE -> {
                        item {
                            SettingsGroupCard {
                                SettingsRow(
                                    title = "Temporary stream cache",
                                    description = "Reclaimable temporary video preview chunks and metadata. Does not delete saved offline videos.",
                                ) {
                                    TvSecondaryButton(
                                        label = "Clear cache",
                                        icon = Icons.Rounded.Delete,
                                        onClick = onClearCache,
                                        compact = true,
                                        accentColor = p.danger,
                                    )
                                }
                                SettingsDivider()
                                SettingsRow(
                                    title = "Save completed videos",
                                    description = "Automatically saves fully streamed videos and synced subtitles into your local offline library.",
                                ) {
                                    TvFocusSwitch(
                                        checked = saveCompletedVideos,
                                        onCheckedChange = {
                                            saveCompletedVideos = it
                                            onSaveCompletedChange(it)
                                        },
                                    )
                                }
                                SettingsDivider()
                                SettingsRow(
                                    title = "Destination folder",
                                    description = "Completed videos are organized into Movies, TV seasons, and side-by-side subtitles.",
                                ) {
                                    Column(
                                        modifier = Modifier
                                            .width(260.dp)
                                            .clip(RoundedCornerShape(8.dp))
                                            .background(p.bgRoot.copy(alpha = 0.75f))
                                            .border(1.dp, p.borderSubtle, RoundedCornerShape(8.dp))
                                            .padding(10.dp),
                                        verticalArrangement = Arrangement.spacedBy(3.dp),
                                    ) {
                                        Text("~/Movies/Telegram_Cinema/", color = p.textPrimary, fontSize = 10.sp, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.Bold)
                                        Text("• Movies/Title (Year)/Title.mp4", color = p.textSecondary, fontSize = 9.sp, fontFamily = FontFamily.Monospace)
                                        Text("• TV_Shows/Season XX/Episode.mp4", color = p.textSecondary, fontSize = 9.sp, fontFamily = FontFamily.Monospace)
                                    }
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
                                            .clip(RoundedCornerShape(8.dp))
                                            .background(p.bgRoot)
                                            .border(1.dp, p.borderSubtle, RoundedCornerShape(8.dp))
                                            .padding(horizontal = 10.dp, vertical = 6.dp),
                                    ) {
                                        Text(lanUrl.ifBlank { "Not configured" }, color = p.textPrimary, fontSize = 11.sp, fontFamily = FontFamily.Monospace)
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
                                        TvPrimaryButton(label = "Save LAN Config", onClick = { onSaveLanConfig(lanUrl.trim(), lanToken.trim()) }, compact = true)
                                        TvSecondaryButton(
                                            label = pairingCode?.let { "Code: $it" } ?: "Generate pairing code",
                                            onClick = { pairingCode = ((100000..999999).random()).toString() },
                                            compact = true,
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
                                ) {
                                    TvFocusSwitch(
                                        checked = autoTimeTheme,
                                        onCheckedChange = onToggleAutoTimeTheme,
                                    )
                                }
                                if (autoTimeTheme) {
                                    SettingsDivider()
                                    Row(
                                        modifier = Modifier.fillMaxWidth().padding(16.dp),
                                        horizontalArrangement = Arrangement.spacedBy(14.dp),
                                    ) {
                                        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                            Text("Day Theme (06:00 – 18:00)", color = p.textPrimary, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                                TPotThemeMode.entries.forEach { m ->
                                                    TvFocusPill(
                                                        label = m.displayName.substringBefore(" "),
                                                        selected = dayTheme == m,
                                                        onClick = { onSelectDayTheme(m) },
                                                    )
                                                }
                                            }
                                        }
                                        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                            Text("Night Theme (18:00 – 06:00)", color = p.textPrimary, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                                TPotThemeMode.entries.forEach { m ->
                                                    TvFocusPill(
                                                        label = m.displayName.substringBefore(" "),
                                                        selected = nightTheme == m,
                                                        onClick = { onSelectNightTheme(m) },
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
                                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                                    Row(
                                        modifier = Modifier.fillMaxWidth(),
                                        horizontalArrangement = Arrangement.SpaceBetween,
                                        verticalAlignment = Alignment.CenterVertically,
                                    ) {
                                        Column {
                                            Text("Interface theme", color = p.textPrimary, fontSize = 13.sp, fontWeight = FontWeight.Bold)
                                            Text("Select a visual theme. Changes apply immediately across all views.", color = p.textSecondary, fontSize = 11.sp)
                                        }
                                        TvBadge(currentTheme.displayName, p.bgSurfaceAlt, p.textPrimary)
                                    }

                                    // 2x2 Theme Grid matching Web UI
                                    val modes = TPotThemeMode.entries
                                    modes.chunked(2).forEach { rowModes ->
                                        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                                            rowModes.forEach { mode ->
                                                val preview = paletteFor(mode)
                                                val active = currentTheme == mode
                                                val interaction = remember { MutableInteractionSource() }
                                                val focused by interaction.collectIsFocusedAsState()
                                                val pressed by interaction.collectIsPressedAsState()
                                                val scale by animateFloatAsState(
                                                    targetValue = when {
                                                        pressed -> TvTokens.PressScale
                                                        focused -> TvTokens.FocusScale
                                                        else -> 1f
                                                    },
                                                    label = "themeCardScale",
                                                )
                                                val themeIcon = when (mode) {
                                                    TPotThemeMode.CYBER_EMERALD -> Icons.Rounded.Bolt
                                                    TPotThemeMode.CRIMSON_NEON -> Icons.Rounded.LocalFireDepartment
                                                    TPotThemeMode.DARK -> Icons.Rounded.DarkMode
                                                    TPotThemeMode.LIGHT -> Icons.Rounded.WbSunny
                                                }
                                                Column(
                                                    modifier = Modifier
                                                        .weight(1f)
                                                        .zIndex(if (focused) 1f else 0f)
                                                        .graphicsLayer { scaleX = scale; scaleY = scale }
                                                        .clip(RoundedCornerShape(10.dp))
                                                        .background(if (active) p.accentDim.copy(alpha = 0.45f) else p.bgRoot.copy(alpha = 0.65f))
                                                        .border(
                                                            width = if (focused) TvTokens.FocusRingWidth else if (active) 1.5.dp else 1.dp,
                                                            color = when {
                                                                focused -> p.accentBright
                                                                active -> p.accentBlue
                                                                else -> p.borderSubtle
                                                            },
                                                            shape = RoundedCornerShape(10.dp),
                                                        )
                                                        .clickable(interactionSource = interaction, indication = null) { onSelectTheme(mode) }
                                                        .padding(14.dp),
                                                    verticalArrangement = Arrangement.spacedBy(8.dp),
                                                ) {
                                                    Row(
                                                        modifier = Modifier.fillMaxWidth(),
                                                        verticalAlignment = Alignment.CenterVertically,
                                                        horizontalArrangement = Arrangement.SpaceBetween,
                                                    ) {
                                                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                                            Box(modifier = Modifier.size(12.dp).clip(CircleShape).background(preview.accent))
                                                            Icon(themeIcon, contentDescription = null, tint = preview.accentBright, modifier = Modifier.size(14.dp))
                                                        }
                                                        if (active) {
                                                            Box(
                                                                modifier = Modifier
                                                                    .size(18.dp)
                                                                    .clip(CircleShape)
                                                                    .background(if (p.isDark) p.textPrimary else p.accentBright),
                                                                contentAlignment = Alignment.Center,
                                                            ) {
                                                                Icon(
                                                                    Icons.Rounded.Check,
                                                                    contentDescription = "Active",
                                                                    tint = if (p.isDark) p.bgRoot else p.onAccent,
                                                                    modifier = Modifier.size(12.dp),
                                                                )
                                                            }
                                                        }
                                                    }
                                                    Text(mode.displayName, color = p.textPrimary, fontSize = 13.sp, fontWeight = FontWeight.Bold)
                                                    Text(mode.subtitle, color = p.textSecondary, fontSize = 10.sp)
                                                }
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
                                    title = "Last playback diagnostics",
                                    description = "Breaks down where startup and seek delays occurred for the most recent stream.",
                                ) {
                                    TvSecondaryButton(label = "Refresh", icon = Icons.Rounded.Refresh, onClick = onRunHealthCheck, compact = true)
                                }
                                SettingsDivider()
                                DiagTimingRow("Play clicked -> first HTTP request", "—")
                                SettingsDivider()
                                DiagTimingRow("First request -> Time to first byte", "—")
                                SettingsDivider()
                                DiagTimingRow("Seek request -> first byte of new range", "—")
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
                                    title = "App updates",
                                    description = "Current: v$appVersion · $updateStatusText",
                                    badgeText = availableUpdateTag?.let { "Latest: $it" },
                                    badgeBg = p.accentDim,
                                    badgeFg = p.accentBright,
                                ) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                                    ) {
                                        Text("Auto-update", color = p.textSecondary, fontSize = 11.sp)
                                        TvFocusSwitch(
                                            checked = autoUpdateEnabled,
                                            onCheckedChange = onToggleAutoUpdate,
                                        )
                                        TvSecondaryButton(
                                            label = "Check for updates",
                                            icon = Icons.Rounded.Refresh,
                                            onClick = onCheckForUpdates,
                                            compact = true,
                                        )
                                    }
                                }
                                SettingsDivider()
                                SettingsRow(
                                    title = "Minor updates",
                                    description = "Include stable minor & patch updates (default is major updates only).",
                                ) {
                                    TvFocusSwitch(
                                        checked = minorUpdatesEnabled,
                                        onCheckedChange = onToggleMinorUpdates,
                                    )
                                }
                                SettingsDivider()
                                SettingsRow(
                                    title = "Beta-testing updates",
                                    description = "Include pre-release and beta builds.",
                                ) {
                                    TvFocusSwitch(
                                        checked = betaUpdatesEnabled,
                                        onCheckedChange = onToggleBetaUpdates,
                                    )
                                }
                                if (availableUpdateTag != null) {
                                    SettingsDivider()
                                    Column(
                                        modifier = Modifier.fillMaxWidth().padding(16.dp),
                                        verticalArrangement = Arrangement.spacedBy(10.dp),
                                    ) {
                                        Text(
                                            text = "New release $availableUpdateTag available",
                                            color = p.textPrimary,
                                            fontSize = 13.sp,
                                            fontWeight = FontWeight.Bold,
                                        )
                                        if (!availableUpdateNotes.isNullOrBlank()) {
                                            Text(
                                                text = availableUpdateNotes.take(400),
                                                color = p.textSecondary,
                                                fontSize = 10.sp,
                                                fontFamily = FontFamily.Monospace,
                                                modifier = Modifier
                                                    .fillMaxWidth()
                                                    .clip(RoundedCornerShape(8.dp))
                                                    .background(p.bgRoot.copy(alpha = 0.75f))
                                                    .border(1.dp, p.borderSubtle, RoundedCornerShape(8.dp))
                                                    .padding(10.dp),
                                            )
                                        }
                                        if (updateDownloadPercent != null) {
                                            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                                LinearProgressIndicator(
                                                    progress = { (updateDownloadPercent / 100f).coerceIn(0f, 1f) },
                                                    modifier = Modifier.fillMaxWidth().height(5.dp).clip(RoundedCornerShape(999.dp)),
                                                    color = p.accent,
                                                    trackColor = p.bgSurfaceAlt,
                                                )
                                                Text(
                                                    text = "Downloading APK... $updateDownloadPercent%",
                                                    color = p.accentBright,
                                                    fontSize = 10.sp,
                                                    fontFamily = FontFamily.Monospace,
                                                )
                                            }
                                        } else {
                                            TvPrimaryButton(
                                                label = "Download & Install Update",
                                                icon = Icons.Rounded.Download,
                                                onClick = onDownloadAndInstallUpdate,
                                                compact = true,
                                            )
                                        }
                                    }
                                }
                            }
                        }
                        item {
                            SettingsGroupCard {
                                SettingsRow(
                                    title = "Telemetry",
                                    description = "Collects usage data to help tpot.g enhance performance and features.",
                                ) {
                                    TvFocusSwitch(
                                        checked = telemetryEnabled,
                                        onCheckedChange = onToggleTelemetry,
                                    )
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
                                        onClick = {
                                            val defaultAudio = "Tamil -> English -> Regional -> File's default"
                                            val defaultSub = "English -> Tamil -> Hindi -> Any (Default)"
                                            audioLang = defaultAudio
                                            subtitleLang = defaultSub
                                            multiAccountEnabled = true
                                            saveCompletedVideos = false
                                            onAudioLangChange(defaultAudio)
                                            onSubtitleLangChange(defaultSub)
                                            onMultiAccountChange(true)
                                            onSaveCompletedChange(false)
                                            onSelectPlayer(false)
                                            onSelectTheme(TPotThemeMode.CYBER_EMERALD)
                                            onSelectDayTheme(TPotThemeMode.LIGHT)
                                            onSelectNightTheme(TPotThemeMode.CYBER_EMERALD)
                                            onToggleAutoTimeTheme(true)
                                            onToggleAutoUpdate(true)
                                            onToggleMinorUpdates(false)
                                            onToggleBetaUpdates(false)
                                            onToggleTelemetry(true)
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

@Composable
private fun TvFocusSwitch(
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
) {
    val p = LocalTPotPalette.current
    val interactionSource = remember { MutableInteractionSource() }
    val focused by interactionSource.collectIsFocusedAsState()
    val scale by animateFloatAsState(
        targetValue = if (focused) TvTokens.FocusScale else 1f,
        label = "tvSwitchScale",
    )
    val trackColor by animateColorAsState(
        targetValue = if (checked) p.accent else if (p.isDark) p.bgSurfaceAlt else Color(0xFFD4D4D8),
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
            .zIndex(if (focused) 1f else 0f)
            .graphicsLayer { scaleX = scale; scaleY = scale }
            .clip(RoundedCornerShape(999.dp))
            .border(
                width = if (focused) 2.5.dp else 0.dp,
                color = if (focused) (if (p.isDark) Color.White else p.textPrimary) else Color.Transparent,
                shape = RoundedCornerShape(999.dp),
            )
            .clickable(interactionSource = interactionSource, indication = null) {
                onCheckedChange(!checked)
            }
            .padding(3.dp),
        contentAlignment = Alignment.Center,
    ) {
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
}

@Composable
private fun SettingsGroupCard(content: @Composable ColumnScope.() -> Unit) {
    val p = LocalTPotPalette.current
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .background(p.bgSurface.copy(alpha = 0.72f))
            .border(1.dp, p.borderSubtle, RoundedCornerShape(10.dp)),
        content = content,
    )
}

@Composable
private fun SettingsDivider() {
    val p = LocalTPotPalette.current
    Box(modifier = Modifier.fillMaxWidth().height(1.dp).background(p.borderSubtle))
}

@Composable
private fun SettingsRow(
    title: String,
    description: String,
    badgeText: String? = null,
    badgeBg: Color = Color.Transparent,
    badgeFg: Color = Color.Unspecified,
    trailing: @Composable () -> Unit,
) {
    val p = LocalTPotPalette.current
    val resolvedBadgeFg = if (badgeFg == Color.Unspecified) p.textPrimary else badgeFg
    BoxWithConstraints(modifier = Modifier.fillMaxWidth()) {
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
                    Text(description, color = p.textSecondary, fontSize = 11.sp)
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
                    Text(description, color = p.textSecondary, fontSize = 11.sp)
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
        Text(label, color = p.textSecondary, fontSize = 11.sp)
        Text(value, color = p.textPrimary, fontSize = 11.sp, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.SemiBold)
    }
}
