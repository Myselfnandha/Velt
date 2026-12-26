package com.tgpowersuite.tv.preview

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Canvas
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.Paint
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Window
import androidx.compose.ui.window.application
import androidx.compose.ui.window.rememberWindowState
import com.tgpowersuite.app.tv.ui.auth.TvAuthGateContent
import com.tgpowersuite.app.tv.ui.auth.TvAuthPhase
import com.tgpowersuite.app.tv.ui.components.TvBadge
import com.tgpowersuite.app.tv.ui.components.TvFixedCanvas
import com.tgpowersuite.app.tv.ui.components.TvFocusPill
import com.tgpowersuite.app.tv.ui.components.TvNavTab
import com.tgpowersuite.app.tv.ui.components.TvTopHeader
import com.tgpowersuite.app.tv.ui.models.TvChatMsgItem
import com.tgpowersuite.app.tv.ui.models.TvContinueItem
import com.tgpowersuite.app.tv.ui.models.TvDetectionItem
import com.tgpowersuite.app.tv.ui.models.TvDialogItem
import com.tgpowersuite.app.tv.ui.models.TvEpisodeInfo
import com.tgpowersuite.app.tv.ui.models.TvForumTopicItem
import com.tgpowersuite.app.tv.ui.models.TvMediaItem
import com.tgpowersuite.app.tv.ui.models.TvWatchlistItem
import com.tgpowersuite.app.tv.ui.screens.TvCinemaContent
import com.tgpowersuite.app.tv.ui.screens.TvCinemaFilter
import com.tgpowersuite.app.tv.ui.screens.TvCinemaSort
import com.tgpowersuite.app.tv.ui.screens.TvCinemaViewMode
import com.tgpowersuite.app.tv.ui.screens.TvDashboardContent
import com.tgpowersuite.app.tv.ui.screens.TvSettingsContent
import com.tgpowersuite.app.tv.ui.theme.LocalTPotPalette
import com.tgpowersuite.app.tv.ui.theme.TPotTheme
import com.tgpowersuite.app.tv.ui.theme.TPotThemeMode
import com.tgpowersuite.app.tv.ui.theme.isDaytimeNow
import com.tgpowersuite.app.tv.ui.theme.resolveAdaptiveTheme
import kotlinx.coroutines.delay
import java.util.prefs.Preferences

private enum class PreviewSurface { MAIN_APP, AUTH_GATE }

fun main() = application {
    Window(
        onCloseRequest = ::exitApplication,
        title = "TPot.G PRO — Android TV Live UI Preview (1920x1080 dp)",
        state = rememberWindowState(width = 1920.dp, height = 1080.dp),
    ) {
        TvPreviewApp()
    }
}

@Composable
private fun TvPreviewApp() {
    val prefs = remember { Preferences.userRoot().node("com/tgpowersuite/tv/preview") }
    var themeMode by remember { mutableStateOf(TPotThemeMode.fromKey(prefs.get("theme_mode", TPotThemeMode.CYBER_EMERALD.key))) }
    var autoTimeTheme by remember { mutableStateOf(prefs.getBoolean("auto_time_theme", true)) }
    var dayTheme by remember { mutableStateOf(TPotThemeMode.fromKey(prefs.get("day_theme", TPotThemeMode.LIGHT.key))) }
    var nightTheme by remember { mutableStateOf(TPotThemeMode.fromKey(prefs.get("night_theme", TPotThemeMode.CYBER_EMERALD.key))) }
    var isDayClock by remember { mutableStateOf(isDaytimeNow()) }
    LaunchedEffect(autoTimeTheme) {
        while (autoTimeTheme) {
            isDayClock = isDaytimeNow()
            delay(60_000L)
        }
    }
    val effectiveTheme = resolveAdaptiveTheme(autoTimeTheme, themeMode, dayTheme, nightTheme, isDayClock)
    var surface by remember { mutableStateOf(PreviewSurface.MAIN_APP) }
    var authPhase by remember { mutableStateOf(TvAuthPhase.QR) }
    var activeTab by remember {
        mutableStateOf(runCatching { TvNavTab.valueOf(prefs.get("active_tab", TvNavTab.CINEMA.name)) }.getOrDefault(TvNavTab.CINEMA))
    }
    var toastText by remember { mutableStateOf<String?>(null) }

    val nowSec = remember { System.currentTimeMillis() / 1000L }
    val mockDialogs = remember {
        listOf(
            TvDialogItem(1L, "Saved Messages (Personal Cloud)", "myself_nandha", "saved_messages", 0),
            TvDialogItem(2L, "MOVIE TIME", "movietime", "channel", 7),
            TvDialogItem(3L, "Tamil Web Series Group", "tamil_web_series_group", "supergroup", 374, isForum = true),
            TvDialogItem(4L, "Quality Pixels", "QualityPixels", "channel", 78),
            TvDialogItem(5L, "Auto Movie Bot Group", null, "supergroup", 44),
        )
    }
    val mockTopics = remember(nowSec) {
        listOf(
            TvForumTopicItem(1, "General Discussion", iconColor = 0x6FB9F0, unreadCount = 12, lastDateSec = nowSec - 1800, pinned = true),
            TvForumTopicItem(101, "4K UHD Releases", iconColor = 0x21C8AB, unreadCount = 84, lastDateSec = nowSec - 3600 * 3, pinned = true),
            TvForumTopicItem(102, "Tamil Web Series 2026", iconColor = 0xFB6F5F, unreadCount = 142, lastDateSec = nowSec - 86400),
            TvForumTopicItem(103, "Movie Requests", iconColor = 0xFFD67E, unreadCount = 36, lastDateSec = nowSec - 86400 * 2),
            TvForumTopicItem(104, "Subtitles & Audio Tracks", iconColor = 0xCB86DB, unreadCount = 0, lastDateSec = nowSec - 86400 * 5),
            TvForumTopicItem(105, "Archive (2024)", iconColor = 0x8EEE98, unreadCount = 0, lastDateSec = nowSec - 86400 * 120, closed = true),
        )
    }
    val mockVideos = remember {
        listOf(
            TvMediaItem(1L, 101L, "Heart Beat WE", "Heart.Beat.2026.S03E81.1080p.mkv", 1_202_590_842L, 5207, 1080, nowSec, TvEpisodeInfo("Heart Beat", 3, 81)),
            TvMediaItem(1L, 102L, "Ramayana Rise of a Legend (2026) HDTC", "Ramayana.2026.HDTC.1080p.mkv", 1_997_159_792L, 10572, 1080, nowSec),
            TvMediaItem(1L, 103L, "CC Ramayana part001 (2026)", "CC.Ramayana.2026.part001.1080p.mkv", 4_187_593_113L, 4736, 1080, nowSec),
            TvMediaItem(1L, 104L, "Celebrity Master Chef S01E43", "Celebrity.Master.Chef.S01E43.720p.mkv", 585_076_408L, 3920, 720, nowSec - 86400, TvEpisodeInfo("Celebrity Master Chef", 1, 43)),
            TvMediaItem(1L, 105L, "The Court Bloodlines S01E60", "The.Court.S01E60.1080p.mkv", 613_805_916L, 1658, 1080, nowSec - 86400, TvEpisodeInfo("The Court", 1, 60)),
            TvMediaItem(1L, 106L, "Heart Beat S02E73", "Heart.Beat.2025.S02E73.1080p.mkv", 2_458_868_776L, 5448, 1080, nowSec - 172800, TvEpisodeInfo("Heart Beat", 2, 73)),
        )
    }
    val mockContinue = remember {
        listOf(
            TvContinueItem(1L, 101L, "Heart Beat WE", 3_120_000L, 5_207_000L),
            TvContinueItem(1L, 105L, "The Court Bloodlines S01E60", 810_000L, 1_658_000L),
        )
    }

    var selectedCinemaChatId by remember {
        val saved = prefs.getLong("selected_chat_id", -1L)
        mutableStateOf<Long?>(if (saved == -1L) null else saved)
    }
    var selectedCinemaChatName by remember { mutableStateOf(prefs.get("selected_chat_name", "Saved Messages")) }
    var selectedCinemaTopic by remember { mutableStateOf<TvForumTopicItem?>(null) }
    var showCinemaTopicPicker by remember {
        val isForum = mockDialogs.firstOrNull { it.chatId == selectedCinemaChatId }?.isForum == true
        mutableStateOf(isForum)
    }
    val initialCinemaFilter = remember {
        runCatching { TvCinemaFilter.valueOf(prefs.get("cinema_filter", TvCinemaFilter.ALL.name)) }.getOrDefault(TvCinemaFilter.ALL)
    }
    val initialCinemaSort = remember {
        runCatching { TvCinemaSort.valueOf(prefs.get("cinema_sort", TvCinemaSort.NEWEST.name)) }.getOrDefault(TvCinemaSort.NEWEST)
    }
    val initialCinemaViewMode = remember {
        runCatching { TvCinemaViewMode.valueOf(prefs.get("cinema_view_mode", TvCinemaViewMode.COMPACT.name)) }.getOrDefault(TvCinemaViewMode.COMPACT)
    }
    val initialShowDock = remember { prefs.getBoolean("show_chat_dock", true) }
    var audioLang by remember { mutableStateOf(prefs.get("audio_lang", "Tamil -> English -> Regional -> File's default")) }
    var subtitleLang by remember { mutableStateOf(prefs.get("subtitle_lang", "English -> Tamil -> Hindi -> Any (Default)")) }
    var multiAccount by remember { mutableStateOf(prefs.getBoolean("multi_account", true)) }
    var selectedDialog by remember { mutableStateOf<TvDialogItem?>(mockDialogs.first()) }
    val chatMsgs = remember {
        mutableStateListOf(
            TvChatMsgItem(1L, "Playing smoothly on Android TV built-in Media3 player!", "Heart.Beat.S03E81.1080p.mkv"),
            TvChatMsgItem(2L, "Ramayana Rise of a Legend HDTC uploaded to Saved Messages.", "Ramayana.2026.1080p.mkv"),
        )
    }
    val rules = remember {
        mutableStateListOf(
            TvWatchlistItem(1L, "Heart Beat", "Tamil Web Series", true, 3, 81),
            TvWatchlistItem(2L, "The Court", "Quality Pixels", true, 1, 60),
        )
    }
    val detections = remember {
        listOf(
            TvDetectionItem(1L, "S03E84", "Heart.Beat.S03E84.1080p.mkv", 1_180_000_000L, false),
            TvDetectionItem(2L, "S01E61", "The.Court.S01E61.1080p.mkv", 590_000_000L, true),
        )
    }

    var useVlc by remember { mutableStateOf(prefs.getBoolean("use_vlc", false)) }
    var diagStatus by remember { mutableStateOf("Healthy · Active accounts: 1 (Preview Mock)") }

    var apiId by remember { mutableStateOf("30662321") }
    var apiHash by remember { mutableStateOf("cf007e0155c41fd1aa9b114b592377e0") }
    var phone by remember { mutableStateOf("+1 555 014 8820") }
    var otp by remember { mutableStateOf("") }
    var twoFa by remember { mutableStateOf("") }

    TPotTheme(mode = effectiveTheme) {
        val p = LocalTPotPalette.current
        Column(modifier = Modifier.fillMaxSize().background(p.bgRoot)) {
            Row(
                modifier = Modifier.fillMaxWidth().background(p.bgSurfaceAlt).padding(horizontal = 14.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                TvBadge("LIVE PREVIEW", p.accentAmber, p.onAccent)
                TvFocusPill(label = "Main App", selected = surface == PreviewSurface.MAIN_APP, onClick = { surface = PreviewSurface.MAIN_APP })
                TvFocusPill(label = "Auth Gate", selected = surface == PreviewSurface.AUTH_GATE, onClick = { surface = PreviewSurface.AUTH_GATE })
                if (surface == PreviewSurface.AUTH_GATE) {
                    TvFocusPill(label = "API", selected = authPhase == TvAuthPhase.API_CREDS, onClick = { authPhase = TvAuthPhase.API_CREDS })
                    TvFocusPill(label = "QR", selected = authPhase == TvAuthPhase.QR, onClick = { authPhase = TvAuthPhase.QR })
                    TvFocusPill(label = "Phone", selected = authPhase == TvAuthPhase.PHONE, onClick = { authPhase = TvAuthPhase.PHONE })
                    TvFocusPill(label = "2FA", selected = authPhase == TvAuthPhase.TWO_FACTOR, onClick = { authPhase = TvAuthPhase.TWO_FACTOR })
                }
                Spacer(Modifier.weight(1f))
                if (toastText != null) {
                    Text(toastText!!, color = p.accentBright, fontSize = 11.sp, fontFamily = FontFamily.Monospace)
                }
                TvFocusPill(
                    label = "Theme: ${themeMode.displayName}",
                    selected = false,
                    onClick = {
                        val all = TPotThemeMode.entries
                        themeMode = all[(themeMode.ordinal + 1) % all.size]
                    },
                )
            }

            TvFixedCanvas(modifier = Modifier.weight(1f).fillMaxWidth()) {
                Box(modifier = Modifier.fillMaxSize()) {
                when (surface) {
                    PreviewSurface.AUTH_GATE -> TvAuthGateContent(
                        phase = authPhase,
                        loadingMessage = "Booting embedded Rust MTProto engine...",
                        apiIdText = apiId,
                        apiHashText = apiHash,
                        onApiIdChange = { apiId = it },
                        onApiHashChange = { apiHash = it },
                        onSaveApiCreds = { authPhase = TvAuthPhase.QR },
                        qrBitmap = null,
                        qrStatus = "Preview Mode — Scan QR or switch to Main App",
                        onRefreshQr = { toastText = "Refreshed QR" },
                        phoneText = phone,
                        onPhoneChange = { phone = it },
                        onSendPhoneCode = { authPhase = TvAuthPhase.OTP },
                        otpText = otp,
                        onOtpChange = { otp = it },
                        onVerifyOtp = { authPhase = TvAuthPhase.TWO_FACTOR },
                        onChangePhone = { authPhase = TvAuthPhase.PHONE },
                        twoFaText = twoFa,
                        twoFaHint = "my-hint",
                        onTwoFaChange = { twoFa = it },
                        onVerifyTwoFa = { surface = PreviewSurface.MAIN_APP },
                        backToQrLabel = "Back to QR Login",
                        onBackFromTwoFa = { authPhase = TvAuthPhase.QR },
                        onSwitchToQr = { authPhase = TvAuthPhase.QR },
                        onSwitchToPhone = { authPhase = TvAuthPhase.PHONE },
                        onRetry = { authPhase = TvAuthPhase.QR },
                        busy = false,
                        errorMsg = null,
                    )

                    PreviewSurface.MAIN_APP -> Column(modifier = Modifier.fillMaxSize()) {
                        TvTopHeader(
                            activeTab = activeTab,
                            onSelectTab = {
                                activeTab = it
                                prefs.put("active_tab", it.name)
                            },
                            userLabel = "@myself_nandha",
                            userStatus = "Preview · Live",
                        )
                        Box(modifier = Modifier.weight(1f).fillMaxWidth()) {
                            when (activeTab) {
                                TvNavTab.CINEMA -> {
                                    val isForum = mockDialogs.firstOrNull { it.chatId == selectedCinemaChatId }?.isForum == true
                                    TvCinemaContent(
                                        dialogs = mockDialogs,
                                        selectedChatId = selectedCinemaChatId,
                                        selectedChatName = selectedCinemaChatName,
                                        videos = mockVideos,
                                        continueItems = mockContinue,
                                        loading = false,
                                        onSelectChat = { id, name ->
                                            selectedCinemaChatId = id
                                            selectedCinemaChatName = name
                                            prefs.putLong("selected_chat_id", id ?: -1L)
                                            prefs.put("selected_chat_name", name)
                                            val forumSelected = mockDialogs.firstOrNull { it.chatId == id }?.isForum == true
                                            selectedCinemaTopic = null
                                            showCinemaTopicPicker = forumSelected
                                        },
                                        onRefresh = { toastText = "Cinema refreshed" },
                                        onPlay = { item, _ -> toastText = "Play: ${item.title}" },
                                        thumbProvider = { _, msgId -> mockPreviewThumb(msgId) },
                                        initialFilter = initialCinemaFilter,
                                        initialSort = initialCinemaSort,
                                        initialViewMode = initialCinemaViewMode,
                                        initialShowChatDock = initialShowDock,
                                        onFilterChange = { prefs.put("cinema_filter", it.name) },
                                        onSortChange = { prefs.put("cinema_sort", it.name) },
                                        onViewModeChange = { prefs.put("cinema_view_mode", it.name) },
                                        onToggleChatDock = { prefs.putBoolean("show_chat_dock", it) },
                                        topics = if (isForum) mockTopics else emptyList(),
                                        selectedTopic = selectedCinemaTopic,
                                        showTopicPicker = isForum && showCinemaTopicPicker,
                                        loadingTopics = false,
                                        onSelectTopic = { topic ->
                                            selectedCinemaTopic = topic
                                            showCinemaTopicPicker = false
                                            toastText = "Topic: ${topic?.title ?: "All Topics"}"
                                        },
                                        onBackToTopics = { showCinemaTopicPicker = true },
                                    )
                                }
                                TvNavTab.SETTINGS -> TvSettingsContent(
                                    currentTheme = effectiveTheme,
                                    useVlcPlayer = useVlc,
                                    accountSummary = "Nandha (@myself_nandha)",
                                    initialLanUrl = "http://192.168.1.10:8000",
                                    initialLanToken = "preview-token",
                                    diagStatus = diagStatus,
                                    onSelectTheme = {
                                        autoTimeTheme = false
                                        themeMode = it
                                        prefs.putBoolean("auto_time_theme", false)
                                        prefs.put("theme_mode", it.key)
                                    },
                                    onSelectPlayer = {
                                        useVlc = it
                                        prefs.putBoolean("use_vlc", it)
                                    },
                                    onLogout = { surface = PreviewSurface.AUTH_GATE; authPhase = TvAuthPhase.QR },
                                    onClearCache = { toastText = "Stream cache cleared" },
                                    onSaveLanConfig = { url, _ -> toastText = "Saved LAN: $url" },
                                    onRunHealthCheck = { diagStatus = "Healthy · Preview OK (${System.currentTimeMillis() % 1000}ms)" },
                                    autoTimeTheme = autoTimeTheme,
                                    dayTheme = dayTheme,
                                    nightTheme = nightTheme,
                                    onToggleAutoTimeTheme = {
                                        autoTimeTheme = it
                                        prefs.putBoolean("auto_time_theme", it)
                                    },
                                    onSelectDayTheme = {
                                        dayTheme = it
                                        prefs.put("day_theme", it.key)
                                    },
                                    onSelectNightTheme = {
                                        nightTheme = it
                                        prefs.put("night_theme", it.key)
                                    },
                                    initialAudioLang = audioLang,
                                    initialSubtitleLang = subtitleLang,
                                    initialMultiAccount = multiAccount,
                                    onAudioLangChange = { audioLang = it; prefs.put("audio_lang", it) },
                                    onSubtitleLangChange = { subtitleLang = it; prefs.put("subtitle_lang", it) },
                                    onMultiAccountChange = { multiAccount = it; prefs.putBoolean("multi_account", it) },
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

private val previewThumbCache = mutableMapOf<Long, ImageBitmap>()

private fun mockPreviewThumb(messageId: Long): ImageBitmap {
    return previewThumbCache.getOrPut(messageId) {
        val w = 320
        val h = 180
        val bmp = ImageBitmap(w, h)
        val canvas = Canvas(bmp)
        val palettes = listOf(
            Triple(Color(0xFF0E2A38), Color(0xFF10B981), Color(0xFF0EA5E9)),
            Triple(Color(0xFF2B1228), Color(0xFFF59E0B), Color(0xFFEF4444)),
            Triple(Color(0xFF1E1B3A), Color(0xFF38BDF8), Color(0xFF8B5CF6)),
            Triple(Color(0xFF0D2818), Color(0xFF34D399), Color(0xFFFBBF24)),
        )
        val (bg, c1, c2) = palettes[(messageId % palettes.size).toInt().coerceAtLeast(0)]
        val paint = Paint()
        paint.color = bg
        canvas.drawRect(0f, 0f, w.toFloat(), h.toFloat(), paint)
        paint.color = c1.copy(alpha = 0.38f)
        canvas.drawCircle(androidx.compose.ui.geometry.Offset(w * 0.28f, h * 0.38f), 95f, paint)
        paint.color = c2.copy(alpha = 0.32f)
        canvas.drawCircle(androidx.compose.ui.geometry.Offset(w * 0.78f, h * 0.65f), 110f, paint)
        paint.color = Color.White.copy(alpha = 0.14f)
        canvas.drawRect(0f, h * 0.72f, w.toFloat(), h.toFloat(), paint)
        bmp
    }
}
