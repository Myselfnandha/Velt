package com.tgpowersuite.app.tv.ui

import android.content.Context
import android.widget.Toast
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.dp
import androidx.compose.ui.zIndex
import com.tgpowersuite.app.TgPowerApp
import com.tgpowersuite.app.core.AppUpdater
import com.tgpowersuite.app.core.CoreMedia
import com.tgpowersuite.app.core.CoreMessage
import com.tgpowersuite.app.service.ExternalPlayerLauncher
import com.tgpowersuite.app.tv.ui.auth.TvAuthGateScreen
import com.tgpowersuite.app.tv.ui.components.TvFixedCanvas
import com.tgpowersuite.app.tv.ui.components.TvMtprotoBootingScreen
import com.tgpowersuite.app.tv.ui.components.TvNavTab
import com.tgpowersuite.app.tv.ui.components.TvTopHeader
import com.tgpowersuite.app.tv.ui.components.TvUpdatePromptDialog
import com.tgpowersuite.app.tv.ui.player.TvPlayerRequest
import com.tgpowersuite.app.tv.ui.player.TvPlayerRequestSaver
import com.tgpowersuite.app.tv.ui.player.TvPlayerScreen
import com.tgpowersuite.app.tv.ui.screens.LocalTvBackHandler
import com.tgpowersuite.app.tv.ui.screens.TvCinemaScreen
import com.tgpowersuite.app.tv.ui.screens.TvDashboardScreen
import com.tgpowersuite.app.tv.ui.screens.TvSettingsScreen
import com.tgpowersuite.app.tv.ui.theme.LocalTPotPalette
import com.tgpowersuite.app.tv.ui.theme.TPotTheme
import com.tgpowersuite.app.tv.ui.theme.TPotThemeMode
import com.tgpowersuite.app.tv.ui.theme.isDaytimeNow
import com.tgpowersuite.app.tv.ui.theme.resolveAdaptiveTheme
import com.tgpowersuite.app.ui.GateState
import com.tgpowersuite.app.ui.MainSessionViewModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * Shared Compose shell hosting auth gate, adaptive theming, top navigation,
 * Cinema/Dashboard/Settings screens, OTA update prompt, and Media3 player overlay.
 */
@Composable
fun TvAppShell(
    sessionVm: MainSessionViewModel,
    useFixedCanvas: Boolean,
    applySystemBarInsets: Boolean,
    onLaunchExternalVlc: (msg: CoreMessage, streamUrl: String, resumePositionMs: Long) -> Unit,
    onSessionReady: () -> Unit = {},
) {
    val context = LocalContext.current
    val updateScope = rememberCoroutineScope()
    var availableRelease by remember { mutableStateOf<AppUpdater.ReleaseInfo?>(null) }
    var showUpdatePrompt by remember { mutableStateOf(false) }
    var updateDownloadPct by remember { mutableStateOf<Int?>(null) }
    var updateError by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(Unit) {
        if (AppUpdater.isAutoCheckEnabled(context)) {
            val res = AppUpdater.checkForUpdates(context)
            if (res is AppUpdater.UpdateCheckResult.UpdateAvailable) {
                availableRelease = res.release
            }
        }
    }

    val creds = TgPowerApp.instance.credentialStore
    val uiPrefs = remember(context) { context.getSharedPreferences("tv_ui_prefs", Context.MODE_PRIVATE) }
    var themeMode by remember { mutableStateOf(TPotThemeMode.fromKey(creds.suiteTheme)) }
    var autoTimeTheme by remember { mutableStateOf(uiPrefs.getBoolean("auto_time_theme", true)) }
    var dayTheme by remember { mutableStateOf(TPotThemeMode.fromKey(uiPrefs.getString("day_theme", TPotThemeMode.LIGHT.key))) }
    var nightTheme by remember { mutableStateOf(TPotThemeMode.fromKey(uiPrefs.getString("night_theme", TPotThemeMode.CYBER_EMERALD.key))) }
    var isDayClock by remember { mutableStateOf(isDaytimeNow()) }

    LaunchedEffect(autoTimeTheme) {
        while (autoTimeTheme) {
            isDayClock = isDaytimeNow()
            delay(60_000L)
        }
    }

    val effectiveTheme = resolveAdaptiveTheme(autoTimeTheme, themeMode, dayTheme, nightTheme, isDayClock)
    val gateState by sessionVm.gateState.collectAsState()

    LaunchedEffect(gateState) {
        if (gateState is GateState.Ready) {
            onSessionReady()
        }
    }

    var activeTab by rememberSaveable { mutableStateOf(TvNavTab.CINEMA) }
    var playerRequest by rememberSaveable(stateSaver = TvPlayerRequestSaver) {
        mutableStateOf<TvPlayerRequest?>(null)
    }
    var needsStreamRefresh by remember { mutableStateOf(playerRequest != null) }

    fun playOrFallbackToMedia3(msg: CoreMessage, streamUrl: String, resumePositionMs: Long = 0L) {
        val players = ExternalPlayerLauncher.getInstalledPlayers(context)
        if (players.none { it.packageName == "org.videolan.vlc" }) {
            val title = msg.media?.filename?.takeIf { it.isNotBlank() }
                ?: msg.text.ifBlank { "Video #${msg.messageId}" }
            Toast.makeText(context, "VLC not installed; opening built-in Media3 player", Toast.LENGTH_SHORT).show()
            playerRequest = TvPlayerRequest(
                title = title,
                streamUrl = streamUrl,
                chatId = msg.chatId,
                messageId = msg.messageId,
                durationSec = msg.media?.durationSecs ?: 0,
                resumePositionMs = resumePositionMs,
                fileSize = msg.media?.sizeBytes ?: 0L,
                mimeType = msg.media?.mimeType,
            )
        } else {
            onLaunchExternalVlc(msg, streamUrl, resumePositionMs)
        }
    }

    TPotTheme(mode = effectiveTheme) {
        val p = LocalTPotPalette.current
        val activePlayer = playerRequest
        val baseDensity = LocalDensity.current

        val rootModifier = Modifier
            .fillMaxSize()
            .background(p.bgRoot)
            .let { mod ->
                if (applySystemBarInsets) {
                    mod.statusBarsPadding().navigationBarsPadding().imePadding()
                } else {
                    mod
                }
            }

        BoxWithConstraints(modifier = rootModifier) {
            val shouldUseFixedCanvas = useFixedCanvas ||
                (maxWidth > maxHeight && (maxWidth.value * baseDensity.density) >= 1280f)

            val renderContent: @Composable () -> Unit = {
                CompositionLocalProvider(
                    LocalTvBackHandler provides { enabled, onBack ->
                        BackHandler(
                            enabled = enabled && activeTab == TvNavTab.CINEMA && activePlayer == null && !showUpdatePrompt,
                            onBack = onBack,
                        )
                    },
                ) {
                    Box(modifier = Modifier.fillMaxSize()) {
                        when {
                            gateState is GateState.Checking || gateState is GateState.StartingCore -> {
                                TvMtprotoBootingScreen(
                                    statusText = if (gateState is GateState.Checking) {
                                        "Restoring Telegram session..."
                                    } else {
                                        "Booting MTProto Engine..."
                                    },
                                )
                            }

                            gateState !is GateState.Ready -> {
                                TvAuthGateScreen(
                                    gateState = gateState,
                                    sessionVm = sessionVm,
                                )
                            }

                            else -> {
                                val slot0 = creds.getAccountMetadata(0)
                                val userLabel = slot0?.username?.let { "@$it" }
                                    ?: slot0?.name?.takeIf { it.isNotBlank() }
                                    ?: "Authorized"
                                val userStatus = when (activeTab) {
                                    TvNavTab.CINEMA -> "Video library"
                                    TvNavTab.DASHBOARD -> "Watchlist · Sniffer"
                                    TvNavTab.SETTINGS -> "TV preferences"
                                }

                                Column(modifier = Modifier.fillMaxSize().background(p.bgRoot)) {
                                    TvTopHeader(
                                        activeTab = activeTab,
                                        onSelectTab = {
                                            activeTab = it
                                            uiPrefs.edit().putString("active_tab", it.name).apply()
                                        },
                                        userLabel = userLabel,
                                        userStatus = userStatus,
                                        updateBadgeLabel = when {
                                            updateDownloadPct != null -> "${updateDownloadPct}%"
                                            availableRelease != null -> "Update ${availableRelease!!.tagName}"
                                            else -> null
                                        },
                                        onClickUpdateBadge = {
                                            updateError = null
                                            showUpdatePrompt = true
                                        },
                                    )

                                    Box(modifier = Modifier.weight(1f).fillMaxSize()) {
                                        val isCinemaActive = activeTab == TvNavTab.CINEMA
                                        Box(
                                            modifier = Modifier
                                                .fillMaxSize()
                                                .zIndex(if (isCinemaActive) 1f else 0f)
                                                .alpha(if (isCinemaActive) 1f else 0f)
                                                .focusProperties { canFocus = isCinemaActive && activePlayer == null && !showUpdatePrompt },
                                        ) {
                                            TvCinemaScreen(
                                                isVisible = isCinemaActive && activePlayer == null && !showUpdatePrompt,
                                                onPlayMedia3 = { playerRequest = it },
                                                onPlayExternalVlc = { msg, url, resumeMs ->
                                                    playOrFallbackToMedia3(msg, url, resumeMs)
                                                },
                                            )
                                        }
                                        if (activeTab == TvNavTab.DASHBOARD) {
                                            Box(modifier = Modifier.fillMaxSize().zIndex(2f).background(p.bgRoot)) {
                                                TvDashboardScreen()
                                            }
                                        } else if (activeTab == TvNavTab.SETTINGS) {
                                            Box(modifier = Modifier.fillMaxSize().zIndex(2f).background(p.bgRoot)) {
                                                TvSettingsScreen(
                                                    currentTheme = effectiveTheme,
                                                    onSelectTheme = { mode ->
                                                        autoTimeTheme = false
                                                        uiPrefs.edit().putBoolean("auto_time_theme", false).apply()
                                                        themeMode = mode
                                                        creds.suiteTheme = mode.key
                                                    },
                                                    sessionVm = sessionVm,
                                                    autoTimeTheme = autoTimeTheme,
                                                    dayTheme = dayTheme,
                                                    nightTheme = nightTheme,
                                                    onToggleAutoTimeTheme = { enabled ->
                                                        autoTimeTheme = enabled
                                                        uiPrefs.edit().putBoolean("auto_time_theme", enabled).apply()
                                                    },
                                                    onSelectDayTheme = { mode ->
                                                        dayTheme = mode
                                                        uiPrefs.edit().putString("day_theme", mode.key).apply()
                                                    },
                                                    onSelectNightTheme = { mode ->
                                                        nightTheme = mode
                                                        uiPrefs.edit().putString("night_theme", mode.key).apply()
                                                    },
                                                )
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        if (showUpdatePrompt && availableRelease != null) {
                            val rel = availableRelease!!
                            TvUpdatePromptDialog(
                                versionTag = rel.tagName,
                                releaseNotes = rel.releaseNotes,
                                downloadPercent = updateDownloadPct,
                                errorMessage = updateError,
                                onDownloadAndInstall = {
                                    updateError = null
                                    updateScope.launch {
                                        updateDownloadPct = 0
                                        val res = AppUpdater.downloadApk(context, rel) { pct ->
                                            updateDownloadPct = pct
                                        }
                                        updateDownloadPct = null
                                        res.onSuccess { file ->
                                            when (val launched = AppUpdater.installApk(context, file)) {
                                                AppUpdater.InstallLaunchResult.Launched -> showUpdatePrompt = false
                                                AppUpdater.InstallLaunchResult.NeedsUnknownSourcesPermission -> {
                                                    updateError = "Allow 'Install unknown apps' in Android Settings, then retry."
                                                }
                                                is AppUpdater.InstallLaunchResult.Error -> {
                                                    updateError = launched.message
                                                }
                                            }
                                        }.onFailure { err ->
                                            updateError = err.message ?: "Download failed"
                                        }
                                    }
                                },
                                onDismiss = { showUpdatePrompt = false },
                            )
                        }
                    }
                }
            }

            if (shouldUseFixedCanvas) {
                TvFixedCanvas(overscanPadding = 12.dp) {
                    renderContent()
                }
            } else {
                renderContent()
            }

            // Tab back navigation: return from DASHBOARD/SETTINGS to CINEMA
            BackHandler(enabled = gateState is GateState.Ready && activePlayer == null && !showUpdatePrompt && activeTab != TvNavTab.CINEMA) {
                activeTab = TvNavTab.CINEMA
                uiPrefs.edit().putString("active_tab", TvNavTab.CINEMA.name).apply()
            }

            // Modal back navigation: dismiss update prompt
            BackHandler(enabled = showUpdatePrompt) {
                showUpdatePrompt = false
            }

            LaunchedEffect(gateState, needsStreamRefresh, activePlayer?.chatId, activePlayer?.messageId) {
                if (gateState is GateState.Ready && needsStreamRefresh && activePlayer != null) {
                    val req = activePlayer
                    val refreshedUrl = withContext(Dispatchers.IO) {
                        runCatching {
                            val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = true).getOrNull()
                            api?.getStreamUrl(
                                chatId = req.chatId,
                                messageId = req.messageId,
                                filename = req.title,
                            )?.url
                        }.getOrNull()
                    }
                    if (!refreshedUrl.isNullOrBlank() && refreshedUrl != req.streamUrl) {
                        playerRequest = req.copy(streamUrl = refreshedUrl)
                    }
                    needsStreamRefresh = false
                }
            }

            if (gateState is GateState.Ready && activePlayer != null && !needsStreamRefresh) {
                TvPlayerScreen(
                    request = activePlayer,
                    onClose = { playerRequest = null },
                    onOpenExternalVlc = { resumeMs ->
                        val fakeMsg = CoreMessage(
                            chatId = activePlayer.chatId,
                            messageId = activePlayer.messageId,
                            senderName = "",
                            text = activePlayer.title,
                            date = 0L,
                            links = emptyList(),
                            media = CoreMedia(
                                kind = "video",
                                filename = activePlayer.title,
                                mimeType = activePlayer.mimeType ?: "",
                                sizeBytes = activePlayer.fileSize,
                                durationSecs = activePlayer.durationSec,
                                width = 0,
                                height = 0,
                                dcId = 0,
                                docId = 0L,
                                accessHash = 0L,
                                fileRefB64 = "",
                                hasThumb = false,
                            ),
                        )
                        playerRequest = null
                        playOrFallbackToMedia3(fakeMsg, activePlayer.streamUrl, resumeMs)
                    },
                )
            }
        }
    }
}
