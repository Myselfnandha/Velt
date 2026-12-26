package com.tgpowersuite.app.tv.ui

import android.app.Activity
import android.content.Context
import android.graphics.BitmapFactory
import android.util.Log
import android.widget.Toast
import com.tgpowersuite.app.BuildConfig
import com.tgpowersuite.app.tv.player.StreamAuthHeaders
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material3.Icon
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.focus.FocusDirection
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.zIndex
import com.tgpowersuite.app.TgPowerApp
import com.tgpowersuite.app.core.AppUpdater
import com.tgpowersuite.app.core.CoreMedia
import com.tgpowersuite.app.core.CoreMessage
import com.tgpowersuite.app.core.RustCoreBridge
import com.tgpowersuite.app.data.CredentialStore
import com.tgpowersuite.app.service.ExternalPlayerLauncher
import com.tgpowersuite.app.tv.player.MpvNovaPlayerActivity
import com.tgpowersuite.app.tv.ui.auth.TvAuthGateScreen
import com.tgpowersuite.app.tv.ui.components.LocalTvLastFocus
import com.tgpowersuite.app.tv.ui.components.TvFixedCanvas
import com.tgpowersuite.app.tv.ui.components.TvIconButton
import com.tgpowersuite.app.tv.ui.components.TvLastFocusHolder
import com.tgpowersuite.app.tv.ui.components.TvMtprotoBootingScreen
import com.tgpowersuite.app.tv.ui.components.TvNavTab
import com.tgpowersuite.app.tv.ui.components.TvTopHeader
import com.tgpowersuite.app.tv.ui.components.TvUpdateBadgePill
import com.tgpowersuite.app.tv.ui.components.TvUpdatePromptDialog
import com.tgpowersuite.app.tv.ui.components.requestFocusWithRetry
import com.tgpowersuite.app.tv.ui.models.TvAccountBadge
import com.tgpowersuite.app.tv.ui.player.TvPlayerRequest
import com.tgpowersuite.app.tv.ui.player.TvPlayerRequestSaver
import com.tgpowersuite.app.tv.ui.player.TvPlayerScreen
import com.tgpowersuite.app.tv.ui.screens.LocalTvBackHandler
import com.tgpowersuite.app.tv.ui.screens.LocalTvOnResume
import com.tgpowersuite.app.tv.ui.screens.TvCinemaScreen
import com.tgpowersuite.app.tv.ui.screens.TvSettingsScreen
import com.tgpowersuite.app.tv.ui.theme.LocalTPotPalette
import com.tgpowersuite.app.tv.ui.theme.TPotTheme
import com.tgpowersuite.app.tv.ui.theme.TPotThemeMode
import com.tgpowersuite.app.tv.ui.theme.isDaytimeNow
import com.tgpowersuite.app.tv.ui.theme.resolveAdaptiveTheme
import com.tgpowersuite.app.ui.GateState
import com.tgpowersuite.app.ui.MainSessionViewModel
import com.tgpowersuite.app.update.ApkUpdateInstaller
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlin.math.roundToInt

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
    onRegisterDpadFocusRecovery: ((() -> Boolean)?) -> Unit = {},
) {
    val context = LocalContext.current
    val updateScope = rememberCoroutineScope()
    val creds = TgPowerApp.instance.credentialStore
    var availableRelease by remember { mutableStateOf<AppUpdater.ReleaseInfo?>(null) }
    var readyUpdate by remember { mutableStateOf<ApkUpdateInstaller.ReadyUpdate?>(null) }
    var showUpdatePrompt by remember { mutableStateOf(false) }
    var showStartupUpdatePill by remember { mutableStateOf(false) }
    var updateDownloadPct by remember { mutableStateOf<Int?>(null) }
    var updateError by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(Unit) {
        val autoEnabled = !BuildConfig.DEBUG && creds.autoUpdateEnabled && AppUpdater.isAutoCheckEnabled(context)
        if (autoEnabled) {
            val (res, ready) = ApkUpdateInstaller.checkAndMaybeDownload(
                context = context,
                autoDownload = true,
                onProgress = { pct -> updateDownloadPct = pct },
            )
            updateDownloadPct = null
            if (res is AppUpdater.UpdateCheckResult.UpdateAvailable) {
                availableRelease = res.release
                readyUpdate = ready
                showStartupUpdatePill = true
            }
        }
    }

    fun formatUpdateInstallError(raw: String): String {
        val looksLikeSigningMismatch =
            raw.contains("sign", ignoreCase = true) ||
                raw.contains("cert", ignoreCase = true) ||
                raw.contains("incompatible", ignoreCase = true) ||
                raw.contains("conflict", ignoreCase = true)
        return if (BuildConfig.DEBUG && looksLikeSigningMismatch) {
            "Installed app uses a different signing key (debug vs release). Reinstall matching release APK."
        } else {
            raw
        }
    }

    val uiPrefs = remember(context) { context.getSharedPreferences("tv_ui_prefs", Context.MODE_PRIVATE) }
    var themeMode by remember { mutableStateOf(TPotThemeMode.fromKey(creds.suiteTheme)) }
    var autoTimeTheme by remember { mutableStateOf(uiPrefs.getBoolean("auto_time_theme", false)) }
    var dayTheme by remember { mutableStateOf(TPotThemeMode.fromKey(uiPrefs.getString("day_theme", TPotThemeMode.ONYX_DARK.key))) }
    var nightTheme by remember { mutableStateOf(TPotThemeMode.fromKey(uiPrefs.getString("night_theme", TPotThemeMode.MIDNIGHT_EMERALD.key))) }
    var isDayClock by remember { mutableStateOf(isDaytimeNow()) }

    LaunchedEffect(autoTimeTheme) {
        while (autoTimeTheme) {
            isDayClock = isDaytimeNow()
            delay(60_000L)
        }
    }

    val effectiveTheme = resolveAdaptiveTheme(autoTimeTheme, themeMode, dayTheme, nightTheme, isDayClock)
    val gateState by sessionVm.gateState.collectAsState()

    var sawOnboarding by remember { mutableStateOf(false) }
    var onboardingBrandRect by remember { mutableStateOf<Rect?>(null) }
    var runBrandGlide by remember { mutableStateOf(false) }
    val brandGlideProgress = remember { Animatable(0f) }

    LaunchedEffect(gateState) {
        if (gateState !is GateState.Ready && gateState !is GateState.Checking && gateState !is GateState.StartingCore) {
            sawOnboarding = true
        }
        if (gateState is GateState.Ready) {
            if (sawOnboarding) {
                sawOnboarding = false
                runBrandGlide = true
                brandGlideProgress.snapTo(0f)
                brandGlideProgress.animateTo(
                    targetValue = 1f,
                    animationSpec = tween(durationMillis = 520, easing = FastOutSlowInEasing),
                )
                runBrandGlide = false
            }
            onSessionReady()
        }
    }

    var activeTab by rememberSaveable { mutableStateOf(TvNavTab.CINEMA) }
    var playerRequest by rememberSaveable(stateSaver = TvPlayerRequestSaver) {
        mutableStateOf<TvPlayerRequest?>(null)
    }
    var pendingMpvRequest by remember { mutableStateOf<TvPlayerRequest?>(null) }
    var needsStreamRefresh by remember { mutableStateOf(playerRequest != null) }

    val mpvNovaLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.StartActivityForResult(),
    ) { result ->
        val pending = pendingMpvRequest
        pendingMpvRequest = null
        if (result.resultCode == Activity.RESULT_OK && result.data != null) {
            val data = result.data!!
            val finalPosMs = data.getLongExtra(MpvNovaPlayerActivity.EXTRA_FINAL_POS_MS, 0L)
            val durationMs = data.getLongExtra(MpvNovaPlayerActivity.EXTRA_DURATION_MS, 0L)
            val mediaId = data.getStringExtra(MpvNovaPlayerActivity.EXTRA_MEDIA_ID).orEmpty()
            val parts = mediaId.split("_")
            val chatId = pending?.chatId ?: parts.getOrNull(0)?.toLongOrNull() ?: 0L
            val msgId = pending?.messageId ?: parts.getOrNull(1)?.toLongOrNull() ?: 0L
            if (chatId != 0L && msgId != 0L) {
                updateScope.launch(Dispatchers.IO) {
                    val db = TgPowerApp.instance.localDb
                    val shouldClear = finalPosMs < 2_000L ||
                        (durationMs > 10_000L && finalPosMs >= (durationMs * 0.95).toLong())
                    if (shouldClear) {
                        db.deleteContinueWatching(chatId, msgId)
                    } else {
                        val title = pending?.title.orEmpty().ifBlank { "Video #$msgId" }
                        db.upsertContinueWatching(
                            chatId = chatId,
                            messageId = msgId,
                            title = title,
                            filename = title,
                            positionMs = finalPosMs,
                            durationMs = durationMs.coerceAtLeast((pending?.durationSec ?: 0) * 1000L),
                        )
                    }
                }
            }
        }
    }

    fun launchMpvNova(req: TvPlayerRequest, forceEngine: String = CredentialStore.TV_ENGINE_LIBMPV) {
        pendingMpvRequest = req
        val authToken = if (StreamAuthHeaders.isLocalCoreUrl(req.streamUrl)) RustCoreBridge.authToken else null
        val intent = MpvNovaPlayerActivity.createIntent(
            context = context,
            mediaUrl = req.streamUrl,
            title = req.title,
            mediaId = "${req.chatId}_${req.messageId}",
            startPosMs = req.resumePositionMs,
            authToken = authToken,
            forceEngine = forceEngine,
        )
        mpvNovaLauncher.launch(intent)
    }

    fun playOrFallbackToMedia3(msg: CoreMessage, streamUrl: String, resumePositionMs: Long = 0L) {
        val title = msg.media?.filename?.takeIf { it.isNotBlank() }
            ?: msg.text.ifBlank { "Video #${msg.messageId}" }
        val req = TvPlayerRequest(
            title = title,
            streamUrl = streamUrl,
            chatId = msg.chatId,
            messageId = msg.messageId,
            durationSec = msg.media?.durationSecs ?: 0,
            resumePositionMs = resumePositionMs,
            fileSize = msg.media?.sizeBytes ?: 0L,
            mimeType = msg.media?.mimeType,
        )
        val hasExternal = ExternalPlayerLauncher.findPreferredMpvPackage(context) != null ||
            ExternalPlayerLauncher.getInstalledPlayers(context).any { it.packageName == "org.videolan.vlc" }
        if (!hasExternal) {
            Toast.makeText(context, "No external player installed; opening built-in mpvNova player", Toast.LENGTH_SHORT).show()
            launchMpvNova(req, forceEngine = CredentialStore.TV_ENGINE_LIBMPV)
        } else {
            onLaunchExternalVlc(msg, streamUrl, resumePositionMs)
        }
    }

    fun playByEnginePreference(req: TvPlayerRequest) {
        when (creds.tvPlayerEngine) {
            CredentialStore.TV_ENGINE_LIBMPV -> launchMpvNova(req, forceEngine = CredentialStore.TV_ENGINE_LIBMPV)
            CredentialStore.TV_ENGINE_EXOPLAYER -> playerRequest = req
            CredentialStore.TV_ENGINE_EXTERNAL -> {
                val fakeMsg = CoreMessage(
                    chatId = req.chatId,
                    messageId = req.messageId,
                    senderName = "",
                    text = req.title,
                    date = 0L,
                    links = emptyList(),
                    media = CoreMedia(
                        kind = "video",
                        filename = req.title,
                        mimeType = req.mimeType ?: "video/mp4",
                        sizeBytes = req.fileSize,
                        durationSecs = req.durationSec,
                        width = 0,
                        height = 0,
                        dcId = 0,
                        docId = 0L,
                        accessHash = 0L,
                        fileRefB64 = "",
                        hasThumb = false,
                    ),
                )
                playOrFallbackToMedia3(fakeMsg, req.streamUrl, req.resumePositionMs)
            }
            else -> launchMpvNova(req, forceEngine = CredentialStore.TV_ENGINE_LIBMPV)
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
                val lastFocusHolder = remember { TvLastFocusHolder() }
                LaunchedEffect(activeTab) {
                    if (BuildConfig.DEBUG) {
                        Log.d("TvFocusTrace", "tab_changed tab=$activeTab")
                    }
                    lastFocusHolder.clear()
                }
                CompositionLocalProvider(
                    LocalTvLastFocus provides lastFocusHolder,
                    LocalTvBackHandler provides { enabled, onBack ->
                        BackHandler(
                            enabled = enabled && activePlayer == null && !showUpdatePrompt,
                            onBack = {
                                if (BuildConfig.DEBUG) {
                                    Log.d("TvFocusTrace", "local_back_invoked tab=$activeTab")
                                }
                                onBack()
                            },
                        )
                    },
                    LocalTvOnResume provides { onResume ->
                        val currentOnResume by rememberUpdatedState(onResume)
                        val resumeOwner = LocalLifecycleOwner.current
                        DisposableEffect(resumeOwner) {
                            val observer = LifecycleEventObserver { _, event ->
                                if (event == Lifecycle.Event.ON_RESUME) {
                                    currentOnResume()
                                }
                            }
                            resumeOwner.lifecycle.addObserver(observer)
                            onDispose { resumeOwner.lifecycle.removeObserver(observer) }
                        }
                    },
                ) {
                    var shellHasFocus by remember { mutableStateOf(false) }
                    Box(
                        modifier = Modifier.fillMaxSize().onFocusChanged {
                            shellHasFocus = it.hasFocus
                            if (BuildConfig.DEBUG) {
                                Log.d("TvFocusTrace", "shell_focus hasFocus=${it.hasFocus} tab=$activeTab")
                            }
                        },
                    ) {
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
                                    brandIconAlpha = if (runBrandGlide) 0f else 1f,
                                    onBrandIconPositioned = { rect -> onboardingBrandRect = rect },
                                )
                            }

                            else -> {
                                val slot0 = creds.getAccountMetadata(0)
                                val userLabel = slot0?.username?.let { "@$it" }
                                    ?: slot0?.name?.takeIf { it.isNotBlank() }
                                    ?: "Authorized"
                                val userStatus = when (activeTab) {
                                    TvNavTab.CINEMA -> "Video library"
                                    TvNavTab.SETTINGS -> "TV preferences"
                                }
                                var accountAvatarBitmap by remember(slot0?.userId) {
                                    mutableStateOf<ImageBitmap?>(null)
                                }
                                LaunchedEffect(slot0?.userId) {
                                    val uid = slot0?.userId?.takeIf { it > 0L } ?: return@LaunchedEffect
                                    val loaded = withContext(Dispatchers.IO) {
                                        runCatching {
                                            val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrNull()
                                                ?: return@runCatching null
                                            val bytes = api.fetchChatPhotoBytes(chatId = uid)
                                                ?: return@runCatching null
                                            BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap()
                                        }.getOrNull()
                                    }
                                    if (loaded != null) {
                                        accountAvatarBitmap = loaded
                                    }
                                }

                                val activeHeaderFocus = remember { FocusRequester() }
                                var previousActiveTab by remember { mutableStateOf(activeTab) }
                                var onDownToContent by remember(activeTab) { mutableStateOf<(() -> Boolean)?>(null) }
                                var rootHasFocus by remember { mutableStateOf(false) }
                                var resumeTick by remember { mutableIntStateOf(0) }
                                val isWindowFocused = LocalWindowInfo.current.isWindowFocused
                                val lifecycleOwner = LocalLifecycleOwner.current

                                LaunchedEffect(activeTab) {
                                    val returningFromSettings =
                                        previousActiveTab != TvNavTab.CINEMA && activeTab == TvNavTab.CINEMA
                                    previousActiveTab = activeTab
                                    if (returningFromSettings && activePlayer == null && !showUpdatePrompt) {
                                        withFrameNanos { }
                                        val ok = requestFocusWithRetry(activeHeaderFocus)
                                        if (BuildConfig.DEBUG) {
                                            Log.d("TvFocusTrace", "restore_header_on_cinema ok=$ok")
                                        }
                                    }
                                }

                                DisposableEffect(lifecycleOwner) {
                                    val observer = LifecycleEventObserver { _, event ->
                                        if (event == Lifecycle.Event.ON_RESUME) {
                                            resumeTick++
                                        }
                                    }
                                    lifecycleOwner.lifecycle.addObserver(observer)
                                    onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
                                }

                                val focusManager = LocalFocusManager.current
                                val recoverFocus: () -> Boolean = {
                                    if (lastFocusHolder.restore()) {
                                        true
                                    } else {
                                        val focusedHeader = runCatching {
                                            activeHeaderFocus.requestFocus()
                                            true
                                        }.getOrDefault(false)
                                        if (focusedHeader) {
                                            true
                                        } else {
                                            runCatching { focusManager.moveFocus(FocusDirection.Next) }.getOrDefault(false)
                                        }
                                    }
                                }

                                DisposableEffect(Unit) {
                                    onRegisterDpadFocusRecovery {
                                        if (activePlayer == null && !showUpdatePrompt && !rootHasFocus) {
                                            recoverFocus()
                                        } else {
                                            false
                                        }
                                    }
                                    onDispose { onRegisterDpadFocusRecovery(null) }
                                }

                                LaunchedEffect(activeTab, activePlayer == null, showUpdatePrompt, isWindowFocused, shellHasFocus, resumeTick) {
                                    // never leave tv with zero focused nodes after overlays or external intents close
                                    if (activePlayer == null && !showUpdatePrompt && isWindowFocused && !shellHasFocus) {
                                        withFrameNanos { }
                                        delay(300L)
                                        if (!shellHasFocus) {
                                            if (!lastFocusHolder.restore()) {
                                                if (!requestFocusWithRetry(activeHeaderFocus)) {
                                                    runCatching { focusManager.moveFocus(FocusDirection.Next) }
                                                }
                                            }
                                        }
                                    }
                                }

                                Column(
                                    modifier = Modifier
                                        .fillMaxSize()
                                        .background(p.bgRoot)
                                        .onFocusChanged { rootHasFocus = it.hasFocus }
                                        .onPreviewKeyEvent { ev ->
                                            if (ev.type == KeyEventType.KeyDown && !shellHasFocus &&
                                                activePlayer == null && !showUpdatePrompt &&
                                                (ev.key == Key.DirectionUp || ev.key == Key.DirectionDown ||
                                                    ev.key == Key.DirectionLeft || ev.key == Key.DirectionRight)
                                            ) {
                                                recoverFocus()
                                                true
                                            } else {
                                                false
                                            }
                                        }
                                        .focusProperties { canFocus = activePlayer == null && !showUpdatePrompt },
                                ) {
                                    TvTopHeader(
                                        activeTab = activeTab,
                                        onSelectTab = {
                                            activeTab = it
                                            uiPrefs.edit().putString("active_tab", it.name).apply()
                                        },
                                        userLabel = userLabel,
                                        userStatus = userStatus,
                                        activeTabFocusRequester = activeHeaderFocus,
                                        accountBadge = TvAccountBadge(
                                            name = userLabel,
                                            isConnected = true,
                                        ),
                                        accountAvatarBitmap = accountAvatarBitmap,
                                        updateBadgeLabel = when {
                                            updateDownloadPct != null -> "Downloading ${updateDownloadPct}%"
                                            readyUpdate?.apkFile?.exists() == true -> "Install update"
                                            availableRelease != null -> "Update ${availableRelease!!.tagName}"
                                            else -> null
                                        },
                                        updateVersion = availableRelease?.tagName,
                                        updateReadyToInstall = readyUpdate?.apkFile?.exists() == true,
                                        onDownFromHeader = {
                                            val handler = onDownToContent
                                            if (handler != null) {
                                                if (!handler.invoke()) {
                                                    lastFocusHolder.restore()
                                                }
                                            } else if (!lastFocusHolder.restore()) {
                                                runCatching { focusManager.moveFocus(FocusDirection.Next) }
                                            }
                                        },
                                        onClickUpdateBadge = {
                                            val ready = readyUpdate
                                            if (ready != null && ready.apkFile.exists()) {
                                                when (val launched = ApkUpdateInstaller.launchInstaller(context, ready.apkFile)) {
                                                    ApkUpdateInstaller.InstallResult.Launched -> {
                                                        showStartupUpdatePill = false
                                                    }
                                                    ApkUpdateInstaller.InstallResult.NeedsUnknownSourcesPermission -> {
                                                        updateError = "Allow 'Install unknown apps' in Android Settings, then retry."
                                                        showUpdatePrompt = true
                                                    }
                                                    is ApkUpdateInstaller.InstallResult.Error -> {
                                                        updateError = formatUpdateInstallError(launched.message)
                                                        showUpdatePrompt = true
                                                    }
                                                }
                                            } else {
                                                updateError = null
                                                showUpdatePrompt = true
                                            }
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
                                                onPlayMedia3 = { playByEnginePreference(it) },
                                                onPlayExternalVlc = { msg, url, resumeMs ->
                                                    playOrFallbackToMedia3(msg, url, resumeMs)
                                                },
                                                onFocusHeader = {
                                                    runCatching { activeHeaderFocus.requestFocus() }
                                                },
                                                onRegisterDownFromHeader = { handler ->
                                                    onDownToContent = handler
                                                },
                                                sessionVm = sessionVm,
                                            )
                                        }
                                        if (activeTab == TvNavTab.SETTINGS) {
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
                                                    onRegisterDownFromHeader = { handler ->
                                                        onDownToContent = handler
                                                    },
                                                )
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        if (runBrandGlide) {
                            val t = brandGlideProgress.value
                            val startRect = onboardingBrandRect
                            val startSizePx = startRect?.width ?: with(LocalDensity.current) { 48.dp.toPx() }
                            val startX = startRect?.left ?: with(LocalDensity.current) { 260.dp.toPx() }
                            val startY = startRect?.top ?: with(LocalDensity.current) { 180.dp.toPx() }
                            val targetSizePx = with(LocalDensity.current) { 30.dp.toPx() }
                            val targetX = with(LocalDensity.current) { 18.dp.toPx() }
                            val targetY = with(LocalDensity.current) { 12.dp.toPx() }
                            val curX = startX + (targetX - startX) * t
                            val curY = startY + (targetY - startY) * t
                            val curSizeDp = with(LocalDensity.current) { (startSizePx + (targetSizePx - startSizePx) * t).toDp() }
                            val curRadiusDp = with(LocalDensity.current) { (14f + (8f - 14f) * t).dp }
                            Box(
                                modifier = Modifier
                                    .zIndex(20f)
                                    .offset { IntOffset(curX.roundToInt(), curY.roundToInt()) }
                                    .size(curSizeDp)
                                    .shadow((12f * (1f - t)).dp, RoundedCornerShape(curRadiusDp), ambientColor = p.accent, spotColor = p.accent)
                                    .clip(RoundedCornerShape(curRadiusDp))
                                    .background(Brush.linearGradient(listOf(p.accent, p.accentBright)))
                                    .alpha(1f - (t * 0.15f)),
                                contentAlignment = Alignment.Center,
                            ) {
                                Icon(
                                    imageVector = Icons.Rounded.PlayArrow,
                                    contentDescription = null,
                                    tint = p.onAccent,
                                    modifier = Modifier.size(curSizeDp * 0.56f),
                                )
                            }
                        }

                        val startupRel = availableRelease
                        val isReady = readyUpdate?.apkFile?.exists() == true
                        AnimatedVisibility(
                            visible = gateState is GateState.Ready &&
                                showStartupUpdatePill &&
                                startupRel != null &&
                                activePlayer == null &&
                                !showUpdatePrompt &&
                                (isReady || updateDownloadPct == null),
                            enter = fadeIn() + slideInVertically { it / 2 },
                            exit = fadeOut() + slideOutVertically { it / 2 },
                            modifier = Modifier
                                .align(Alignment.BottomEnd)
                                .padding(18.dp)
                                .zIndex(15f),
                        ) {
                            Surface(
                                shape = RoundedCornerShape(24.dp),
                                color = p.bgSurface.copy(alpha = 0.96f),
                                shadowElevation = 10.dp,
                            ) {
                                Row(
                                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                                ) {
                                    TvUpdateBadgePill(
                                        label = if (isReady) "Install update" else "Update ${startupRel?.tagName.orEmpty()}",
                                        version = startupRel?.tagName,
                                        isReady = isReady,
                                        compact = false,
                                        onClick = {
                                            val ready = readyUpdate
                                            if (ready != null && ready.apkFile.exists()) {
                                                when (val launched = ApkUpdateInstaller.launchInstaller(context, ready.apkFile)) {
                                                    ApkUpdateInstaller.InstallResult.Launched -> {
                                                        showStartupUpdatePill = false
                                                    }
                                                    ApkUpdateInstaller.InstallResult.NeedsUnknownSourcesPermission -> {
                                                        updateError = "Allow 'Install unknown apps' in Android Settings, then retry."
                                                        showUpdatePrompt = true
                                                    }
                                                    is ApkUpdateInstaller.InstallResult.Error -> {
                                                        updateError = formatUpdateInstallError(launched.message)
                                                        showUpdatePrompt = true
                                                    }
                                                }
                                            } else {
                                                updateError = null
                                                showUpdatePrompt = true
                                            }
                                        },
                                    )
                                    TvIconButton(
                                        icon = Icons.Rounded.Close,
                                        contentDescription = "Dismiss update prompt",
                                        compact = true,
                                        onClick = { showStartupUpdatePill = false },
                                    )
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
                                    val cached = readyUpdate
                                    if (cached != null && cached.apkFile.exists()) {
                                        when (val launched = ApkUpdateInstaller.launchInstaller(context, cached.apkFile)) {
                                            ApkUpdateInstaller.InstallResult.Launched -> {
                                                showUpdatePrompt = false
                                                showStartupUpdatePill = false
                                            }
                                            ApkUpdateInstaller.InstallResult.NeedsUnknownSourcesPermission -> {
                                                updateError = "Allow 'Install unknown apps' in Android Settings, then retry."
                                            }
                                            is ApkUpdateInstaller.InstallResult.Error -> {
                                                updateError = formatUpdateInstallError(launched.message)
                                            }
                                        }
                                        return@TvUpdatePromptDialog
                                    }
                                    updateScope.launch {
                                        updateDownloadPct = 0
                                        val res = AppUpdater.downloadApk(context, rel) { pct ->
                                            updateDownloadPct = pct
                                        }
                                        updateDownloadPct = null
                                        res.onSuccess { file ->
                                            val ready = ApkUpdateInstaller.ReadyUpdate(rel, file)
                                            readyUpdate = ready
                                            when (val launched = ApkUpdateInstaller.launchInstaller(context, file)) {
                                                ApkUpdateInstaller.InstallResult.Launched -> {
                                                    showUpdatePrompt = false
                                                    showStartupUpdatePill = false
                                                }
                                                ApkUpdateInstaller.InstallResult.NeedsUnknownSourcesPermission -> {
                                                    updateError = "Allow 'Install unknown apps' in Android Settings, then retry."
                                                }
                                                is ApkUpdateInstaller.InstallResult.Error -> {
                                                    updateError = formatUpdateInstallError(launched.message)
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

            BackHandler(enabled = gateState is GateState.Ready && activePlayer == null && !showUpdatePrompt && activeTab != TvNavTab.CINEMA) {
                if (BuildConfig.DEBUG) {
                    Log.d("TvFocusTrace", "tab_back_to_cinema from=$activeTab")
                }
                activeTab = TvNavTab.CINEMA
                uiPrefs.edit().putString("active_tab", TvNavTab.CINEMA.name).apply()
            }

            if (shouldUseFixedCanvas) {
                TvFixedCanvas(overscanPadding = 0.dp) {
                    renderContent()
                }
            } else {
                renderContent()
            }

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
