@file:OptIn(androidx.media3.common.util.UnstableApi::class)

package com.tgpowersuite.app.tv.ui.player

import com.tgpowersuite.app.tv.ui.components.TvSidePanel
import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import android.net.Uri
import android.os.Bundle
import android.os.SystemClock
import android.view.KeyEvent
import android.view.ViewGroup
import android.view.WindowManager
import androidx.activity.compose.BackHandler
import androidx.annotation.OptIn
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.focusable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.rounded.Audiotrack
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.FastForward
import androidx.compose.material.icons.rounded.FastRewind
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Speed
import androidx.compose.material.icons.rounded.Subtitles
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.ripple
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.Saver
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shadow
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.input.pointer.PointerIcon
import androidx.compose.ui.input.pointer.pointerHoverIcon
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.zIndex
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.PlaybackParameters
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.Tracks
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.SeekParameters
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.extractor.DefaultExtractorsFactory
import androidx.media3.session.MediaSession
import androidx.media3.ui.CaptionStyleCompat
import androidx.media3.ui.PlayerView
import com.tgpowersuite.app.TgPowerApp
import com.tgpowersuite.app.core.TelemetryClient
import com.tgpowersuite.app.tv.player.SeekAccumulator
import com.tgpowersuite.app.tv.ui.components.TvActionButton
import com.tgpowersuite.app.tv.ui.components.TvBadge
import com.tgpowersuite.app.tv.ui.components.TvPrimaryButton
import com.tgpowersuite.app.tv.ui.components.TvSecondaryButton
import com.tgpowersuite.app.tv.ui.components.requestFocusWithRetry
import com.tgpowersuite.app.tv.ui.theme.LocalTPotPalette
import com.tgpowersuite.app.tv.ui.theme.TvTokens
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.Locale

private val playerProgressIoScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

data class TvPlayerRequest(
    val title: String,
    val streamUrl: String,
    val chatId: Long,
    val messageId: Long,
    val durationSec: Int,
    val resumePositionMs: Long = 0L,
    val fileSize: Long = 0L,
    val mimeType: String? = null,
)

val TvPlayerRequestSaver: Saver<TvPlayerRequest?, Bundle> = Saver(
    save = { req ->
        Bundle().apply {
            if (req != null) {
                putBoolean("has_req", true)
                putString("title", req.title)
                putString("streamUrl", req.streamUrl)
                putLong("chatId", req.chatId)
                putLong("messageId", req.messageId)
                putInt("durationSec", req.durationSec)
                putLong("resumePositionMs", req.resumePositionMs)
                putLong("fileSize", req.fileSize)
                putString("mimeType", req.mimeType)
            }
        }
    },
    restore = { bundle ->
        if (!bundle.getBoolean("has_req", false)) return@Saver null
        TvPlayerRequest(
            title = bundle.getString("title") ?: return@Saver null,
            streamUrl = bundle.getString("streamUrl") ?: return@Saver null,
            chatId = bundle.getLong("chatId"),
            messageId = bundle.getLong("messageId"),
            durationSec = bundle.getInt("durationSec"),
            resumePositionMs = bundle.getLong("resumePositionMs"),
            fileSize = bundle.getLong("fileSize"),
            mimeType = bundle.getString("mimeType"),
        )
    },
)

private tailrec fun Context.findActivity(): Activity? = when (this) {
    is Activity -> this
    is ContextWrapper -> baseContext.findActivity()
    else -> null
}

private enum class TrackBadgeTone {
    PREMIUM,
    LOSSLESS,
    CODEC,
    CHANNEL,
}

private data class TrackBadge(
    val text: String,
    val tone: TrackBadgeTone,
)

private data class TrackOption(
    val label: String,
    val badges: List<TrackBadge> = emptyList(),
    val group: Tracks.Group,
    val trackIndex: Int,
    val selected: Boolean,
)

@OptIn(UnstableApi::class)
@Composable
fun TvPlayerScreen(
    request: TvPlayerRequest,
    onClose: () -> Unit,
    onOpenExternalVlc: (Long) -> Unit,
) {
    val context = LocalContext.current
    val p = LocalTPotPalette.current
    val playerPalette = remember(p) {
        if (p.isDark) {
            p
        } else {
            p.copy(
                isDark = true,
                bgRoot = Color(0xFF070C10),
                bgSurface = Color(0xFF141D24),
                bgSurfaceAlt = Color(0xFF1D2832),
                borderSubtle = Color(0xFF334155),
                accentBright = Color(0xFF65EBD4),
                accentDim = Color(0xFF0B2E26),
                onAccent = Color(0xFF081012),
                textPrimary = Color(0xFFF8FAFC),
                textSecondary = Color(0xFFCBD5E1),
                textMuted = Color(0xFF94A3B8),
            )
        }
    }

    DisposableEffect(context) {
        val window = context.findActivity()?.window
        window?.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        onDispose {
            window?.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
    }

    var playbackError by remember { mutableStateOf<String?>(null) }

    val tvPrefs = remember { context.getSharedPreferences("tv_ui_prefs", android.content.Context.MODE_PRIVATE) }
    var subtitleStyle by remember { mutableStateOf(SubtitleStylePrefs.loadFrom(tvPrefs)) }
    val playbackStartElapsedMs = remember(request.streamUrl) { SystemClock.elapsedRealtime() }

    val player = remember(request.streamUrl) {
        val renderersFactory = DefaultRenderersFactory(context)
            .setEnableDecoderFallback(true)
        val httpFactory = DefaultHttpDataSource.Factory()
            .setAllowCrossProtocolRedirects(false)
            .setConnectTimeoutMs(15_000)
            .setReadTimeoutMs(30_000)
            .setDefaultRequestProperties(mapOf("Connection" to "close"))
        val extractorsFactory = DefaultExtractorsFactory()
            .setConstantBitrateSeekingEnabled(true)
            .setConstantBitrateSeekingAlwaysEnabled(true)
        val savedAudioCodes = resolvePrefLangCodes(tvPrefs.getString("audio_lang", null))
        val savedSubLabel = tvPrefs.getString("subtitle_lang", null)
        val savedSubEnabled = tvPrefs.getBoolean("subtitle_enabled", !savedSubLabel.equals("Off", ignoreCase = true))
        val savedSubCodes = resolvePrefLangCodes(savedSubLabel)

        val audioAttributes = AudioAttributes.Builder()
            .setUsage(C.USAGE_MEDIA)
            .setContentType(C.AUDIO_CONTENT_TYPE_MOVIE)
            .build()

        ExoPlayer.Builder(context, renderersFactory)
            .setAudioAttributes(audioAttributes,  true)
            .setWakeMode(C.WAKE_MODE_NETWORK)
            .setMediaSourceFactory(DefaultMediaSourceFactory(httpFactory, extractorsFactory))
            .build()
            .apply {
                setSeekParameters(SeekParameters.CLOSEST_SYNC)
                trackSelectionParameters = trackSelectionParameters.buildUpon().apply {
                    if (savedAudioCodes.isNotEmpty()) setPreferredAudioLanguages(*savedAudioCodes.toTypedArray())
                    if (!savedSubEnabled || savedSubLabel.equals("Off", ignoreCase = true)) {
                        setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true)
                    } else {
                        setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false)
                        if (savedSubCodes.isNotEmpty()) setPreferredTextLanguages(*savedSubCodes.toTypedArray())
                    }
                }.build()
                setMediaItem(MediaItem.fromUri(Uri.parse(request.streamUrl)))
                if (request.resumePositionMs > 2_000L) {
                    seekTo(request.resumePositionMs)
                }
                prepare()
                playWhenReady = true
            }
    }

    var isPlaying by remember { mutableStateOf(false) }
    var isBuffering by remember { mutableStateOf(true) }
    var currentPosMs by remember { mutableLongStateOf(request.resumePositionMs) }
    var bufferedPosMs by remember { mutableLongStateOf(0L) }
    var totalDurationMs by remember { mutableLongStateOf((request.durationSec * 1000L).coerceAtLeast(0L)) }
    var isScrubbing by remember { mutableStateOf(false) }
    var scrubTargetMs by remember { mutableLongStateOf(request.resumePositionMs) }
    val seekAccumulator = remember(request.streamUrl) { SeekAccumulator(debounceMs = 260L) }
    var seekFlushTick by remember { mutableIntStateOf(0) }
    var seekRepeatSeen by remember { mutableStateOf(false) }
    var hudVisible by remember { mutableStateOf(true) }
    var hudInteractionTick by remember { mutableIntStateOf(0) }
    var playbackSpeed by remember { mutableFloatStateOf(1f) }
    var showQuality by remember { mutableStateOf(false) }
    var showSpeed by remember { mutableStateOf(false) }
    var showAudioDialog by remember { mutableStateOf(false) }
    var showSubtitleDialog by remember { mutableStateOf(false) }
    var tracksSnapshot by remember { mutableStateOf<Tracks>(Tracks.EMPTY) }
    val rootFocus = remember { FocusRequester() }
    val backFocus = remember { FocusRequester() }
    val vlcFocus = remember { FocusRequester() }
    val seekbarFocus = remember { FocusRequester() }
    val rewFocus = remember { FocusRequester() }
    val playPauseFocus = remember { FocusRequester() }
    val fwdFocus = remember { FocusRequester() }
    val audioFocus = remember { FocusRequester() }
    val subtitlesFocus = remember { FocusRequester() }
    val speedFocus = remember { FocusRequester() }
    val qualityFocus = remember { FocusRequester() }
    val retryFocus = remember { FocusRequester() }
    var pendingDialogReturnTarget by remember { mutableStateOf<FocusRequester?>(null) }

    fun effectiveDurationMs(): Long {
        val playerDur = player.duration
        return when {
            playerDur > 0L && playerDur != C.TIME_UNSET -> playerDur
            totalDurationMs > 0L -> totalDurationMs
            else -> 0L
        }
    }

    fun seekToSafe(targetMs: Long) {
        val dur = effectiveDurationMs()
        val clamped = if (dur > 0L) targetMs.coerceIn(0L, dur) else targetMs.coerceAtLeast(0L)
        currentPosMs = clamped
        scrubTargetMs = clamped
        player.seekTo(clamped)
    }

    fun seekBySafe(deltaMs: Long) {
        val base = if (isScrubbing) scrubTargetMs else currentPosMs.coerceAtLeast(player.currentPosition.coerceAtLeast(0L))
        seekToSafe(base + deltaMs)
    }

    fun queueDebouncedSeek(deltaMs: Long) {
        val base = if (isScrubbing) scrubTargetMs else currentPosMs.coerceAtLeast(player.currentPosition.coerceAtLeast(0L))
        val target = seekAccumulator.addSeek(base, effectiveDurationMs(), deltaMs)
        currentPosMs = target
        scrubTargetMs = target
        seekFlushTick++
    }

    fun flushDebouncedSeek() {
        val target = seekAccumulator.flush() ?: return
        currentPosMs = target
        scrubTargetMs = target
        player.seekTo(target)
    }

    LaunchedEffect(seekFlushTick) {
        if (seekFlushTick > 0 && seekAccumulator.hasPending()) {
            delay(seekAccumulator.debounceMs)
            flushDebouncedSeek()
        }
    }

    fun snapshotPosAndDur(): Pair<Long, Long> {
        val pos = player.currentPosition.coerceAtLeast(0L)
        val dur = player.duration.takeIf { it > 0 } ?: totalDurationMs
        return pos to dur
    }

    fun persistProgress(pos: Long, dur: Long) {
        if (dur <= 0L) return
        val completed = pos >= (dur * 90L) / 100L
        if (completed) {
            playerProgressIoScope.launch {
                runCatching {
                    val db = TgPowerApp.instance.localDb
                    db.deleteContinueWatching(request.chatId, request.messageId)
                    db.markPlaybackCompleted(
                        chatId = request.chatId,
                        messageId = request.messageId,
                        title = request.title,
                        filename = request.title,
                    )
                }
            }
        } else if (pos >= 2_000L) {
            playerProgressIoScope.launch {
                runCatching {
                    TgPowerApp.instance.localDb.upsertContinueWatching(
                        chatId = request.chatId,
                        messageId = request.messageId,
                        title = request.title,
                        filename = request.title,
                        positionMs = pos,
                        durationMs = dur,
                    )
                }
            }
        }
    }

    fun saveProgressNow() {
        val (pos, dur) = snapshotPosAndDur()
        persistProgress(pos, dur)
    }

    fun retryPlayback() {
        playbackError = null
        isBuffering = true
        val resumeAt = currentPosMs.coerceAtLeast(player.currentPosition.coerceAtLeast(0L))
        if (resumeAt > 0L) {
            player.seekTo(resumeAt)
        }
        player.prepare()
        player.play()
        hudInteractionTick++
    }

    DisposableEffect(player) {
        val mediaSession = runCatching {
            MediaSession.Builder(context, player)
                .setId("TvPlayer-${System.identityHashCode(player)}")
                .build()
        }.getOrNull()
        var streamReadyReported = false
        val listener = object : Player.Listener {
            override fun onPlaybackStateChanged(playbackState: Int) {
                isBuffering = playbackState == Player.STATE_BUFFERING
                if (playbackState == Player.STATE_READY) {
                    playbackError = null
                    if (!streamReadyReported) {
                        streamReadyReported = true
                        val ttfbMs = (SystemClock.elapsedRealtime() - playbackStartElapsedMs).coerceAtLeast(0L)
                        TelemetryClient.track(
                            context = context,
                            event = "stream_ready",
                            player = "media3",
                            durationMs = ttfbMs,
                            meta = buildSanitizedPlaybackMeta(
                                tracks = tracksSnapshot,
                                fallbackMime = request.mimeType,
                                error = null,
                                decoderFallbackEnabled = true,
                            ),
                        )
                    }
                }
            }

            override fun onIsPlayingChanged(playing: Boolean) {
                isPlaying = playing
            }

            override fun onTracksChanged(tracks: Tracks) {
                tracksSnapshot = tracks
            }

            override fun onPlayerError(error: PlaybackException) {
                isBuffering = false
                val elapsedMs = (SystemClock.elapsedRealtime() - playbackStartElapsedMs).coerceAtLeast(0L)
                TelemetryClient.track(
                    context = context,
                    event = "player_error",
                    player = "media3",
                    durationMs = elapsedMs,
                    errorCode = error.errorCodeName,
                    meta = buildSanitizedPlaybackMeta(
                        tracks = tracksSnapshot,
                        fallbackMime = request.mimeType,
                        error = error,
                        decoderFallbackEnabled = true,
                    ),
                )
                playbackError = formatPlaybackError(error)
                hudVisible = true
            }
        }
        player.addListener(listener)
        onDispose {
            flushDebouncedSeek()
            saveProgressNow()
            player.removeListener(listener)
            mediaSession?.release()
            player.release()
        }
    }

    val lifecycleOwner = LocalLifecycleOwner.current
    DisposableEffect(lifecycleOwner, player) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_PAUSE || event == Lifecycle.Event.ON_STOP) {
                flushDebouncedSeek()
                player.pause()
                saveProgressNow()
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose {
            lifecycleOwner.lifecycle.removeObserver(observer)
        }
    }

    LaunchedEffect(player) {
        while (true) {
            if (!isScrubbing && !seekAccumulator.hasPending()) {
                val pos = player.currentPosition.coerceAtLeast(0L)
                currentPosMs = pos
            }
            bufferedPosMs = player.bufferedPosition.coerceAtLeast(0L)
            val d = player.duration
            if (d > 0L && d != C.TIME_UNSET) totalDurationMs = d
            delay(350L)
        }
    }

    LaunchedEffect(player) {
        // checkpoint watch position periodically in case playback gets killed
        while (true) {
            delay(10_000L)
            val (pos, dur) = snapshotPosAndDur()
            persistProgress(pos, dur)
        }
    }

    LaunchedEffect(hudVisible, isPlaying, playbackError, showAudioDialog, showSubtitleDialog, showSpeed, showQuality, hudInteractionTick, isScrubbing) {
        // tuck hud away once playback settles
        if (hudVisible && isPlaying && playbackError == null && !showAudioDialog && !showSubtitleDialog && !showSpeed && !showQuality && !isScrubbing) {
            delay(2_200L)
            hudVisible = false
        }
    }

    LaunchedEffect(playbackError) {
        if (playbackError != null) {
            requestFocusWithRetry(retryFocus)
        }
    }

    LaunchedEffect(hudVisible, playbackError, showAudioDialog, showSubtitleDialog, showSpeed, showQuality) {
        if (playbackError == null && !showAudioDialog && !showSubtitleDialog && !showSpeed && !showQuality) {
            val target = if (hudVisible) {
                pendingDialogReturnTarget ?: playPauseFocus
            } else {
                rootFocus
            }
            if (hudVisible) {
                pendingDialogReturnTarget = null
            }
            for (attempt in 0 until 6) {
                withFrameNanos {}
                if (runCatching { target.requestFocus() }.isSuccess) break
                delay(16L)
            }
        }
    }

    BackHandler {
        if (playbackError != null) {
            onClose()
        } else if (isScrubbing) {
            isScrubbing = false
            scrubTargetMs = currentPosMs
        } else if (hudVisible) {
            hudVisible = false
        } else {
            onClose()
        }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color.Black)
            .focusGroup()
            .focusRequester(rootFocus)
            .focusProperties {
                canFocus = !hudVisible && !showAudioDialog && !showSubtitleDialog && !showSpeed && !showQuality
            }
            .focusable()
            .onPreviewKeyEvent { ev ->
                if (ev.type == KeyEventType.KeyUp) {
                    when (ev.nativeKeyEvent.keyCode) {
                        KeyEvent.KEYCODE_DPAD_LEFT,
                        KeyEvent.KEYCODE_DPAD_RIGHT,
                        KeyEvent.KEYCODE_MEDIA_REWIND,
                        KeyEvent.KEYCODE_MEDIA_FAST_FORWARD -> {
                            if (seekRepeatSeen) {
                                seekRepeatSeen = false
                                flushDebouncedSeek()
                            }
                        }
                    }
                    return@onPreviewKeyEvent false
                }
                if (ev.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                hudInteractionTick++
                when (ev.nativeKeyEvent.keyCode) {
                    KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_DOWN -> {
                        if (!hudVisible) {
                            hudVisible = true
                            true
                        } else false
                    }
                    KeyEvent.KEYCODE_DPAD_LEFT -> {
                        if (!hudVisible && playbackError == null) {
                            if (ev.nativeKeyEvent.repeatCount > 0) seekRepeatSeen = true
                            val step = if (ev.nativeKeyEvent.repeatCount > 0) -30_000L else -10_000L
                            queueDebouncedSeek(step)
                            hudVisible = true
                            true
                        } else false
                    }
                    KeyEvent.KEYCODE_DPAD_RIGHT -> {
                        if (!hudVisible && playbackError == null) {
                            if (ev.nativeKeyEvent.repeatCount > 0) seekRepeatSeen = true
                            val step = if (ev.nativeKeyEvent.repeatCount > 0) 30_000L else 10_000L
                            queueDebouncedSeek(step)
                            hudVisible = true
                            true
                        } else false
                    }
                    KeyEvent.KEYCODE_MEDIA_REWIND -> {
                        if (ev.nativeKeyEvent.repeatCount > 0) seekRepeatSeen = true
                        val step = if (ev.nativeKeyEvent.repeatCount > 0) -30_000L else -10_000L
                        queueDebouncedSeek(step)
                        hudVisible = true
                        true
                    }
                    KeyEvent.KEYCODE_MEDIA_FAST_FORWARD -> {
                        if (ev.nativeKeyEvent.repeatCount > 0) seekRepeatSeen = true
                        val step = if (ev.nativeKeyEvent.repeatCount > 0) 30_000L else 10_000L
                        queueDebouncedSeek(step)
                        hudVisible = true
                        true
                    }
                    KeyEvent.KEYCODE_MEDIA_PLAY -> { flushDebouncedSeek(); player.play(); true }
                    KeyEvent.KEYCODE_MEDIA_PAUSE -> { flushDebouncedSeek(); player.pause(); hudVisible = true; true }
                    KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE, KeyEvent.KEYCODE_SPACE -> {
                        if (ev.nativeKeyEvent.repeatCount > 0) return@onPreviewKeyEvent true
                        flushDebouncedSeek()
                        if (player.isPlaying) player.pause() else player.play()
                        hudVisible = true
                        true
                    }
                    KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_ENTER -> {
                        if (!hudVisible) {
                            if (ev.nativeKeyEvent.repeatCount > 0) return@onPreviewKeyEvent true
                            if (player.isPlaying) player.pause() else player.play()
                            hudVisible = true
                            true
                        } else false
                    }
                    else -> false
                }
            }
            .pointerInput(hudVisible) {
                detectTapGestures(
                    onTap = {
                        hudInteractionTick++
                        hudVisible = !hudVisible
                    },
                )
            },
    ) {
        AndroidView(
            factory = { ctx ->
                PlayerView(ctx).apply {
                    keepScreenOn = true
                    useController = false
                    isFocusable = false
                    isFocusableInTouchMode = false
                    descendantFocusability = ViewGroup.FOCUS_BLOCK_DESCENDANTS
                    this.player = player
                    applySubtitleStyle(this, subtitleStyle)
                    layoutParams = ViewGroup.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        ViewGroup.LayoutParams.MATCH_PARENT,
                    )
                }
            },
            update = { view ->
                if (view.player !== player) {
                    view.player = player
                }
                applySubtitleStyle(view, subtitleStyle)
            },
            onRelease = { view ->
                view.player = null
            },
            modifier = Modifier.fillMaxSize(),
        )

        if (isBuffering && playbackError == null) {
            Box(
                modifier = Modifier
                    .align(Alignment.Center)
                    .size(56.dp)
                    .clip(CircleShape)
                    .background(Color.Black.copy(alpha = 0.55f)),
                contentAlignment = Alignment.Center,
            ) {
                CircularProgressIndicator(
                    color = playerPalette.accentBright,
                    strokeWidth = 3.dp,
                    modifier = Modifier.size(30.dp),
                )
            }
        }

        if (playbackError != null) {
            Column(
                modifier = Modifier
                    .align(Alignment.Center)
                    .padding(32.dp)
                    .widthIn(max = 520.dp)
                    .clip(RoundedCornerShape(14.dp))
                    .background(Color.Black.copy(alpha = 0.88f))
                    .border(1.dp, p.danger.copy(alpha = 0.7f), RoundedCornerShape(14.dp))
                    .padding(horizontal = 24.dp, vertical = 18.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Text(
                    text = playbackError!!,
                    color = Color.White,
                    fontSize = 14.sp,
                    fontWeight = FontWeight.Medium,
                    textAlign = TextAlign.Center,
                )
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    TvPrimaryButton(
                        label = "Retry",
                        onClick = { retryPlayback() },
                        modifier = Modifier.focusRequester(retryFocus),
                    )
                    TvSecondaryButton(
                        label = "Open in VLC",
                        icon = Icons.AutoMirrored.Rounded.OpenInNew,
                        onClick = {
                            saveProgressNow()
                            val posMs = player.currentPosition.coerceAtLeast(0L)
                            player.pause()
                            onOpenExternalVlc(posMs)
                        },
                        compact = true,
                    )
                }
            }
        }

        CompositionLocalProvider(LocalTPotPalette provides playerPalette) {
            AnimatedVisibility(
                visible = hudVisible,
            enter = fadeIn(),
            exit = fadeOut(),
            modifier = Modifier.fillMaxSize(),
        ) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .focusProperties { canFocus = hudVisible && playbackError == null }
                    .background(
                        Brush.verticalGradient(
                            colors = listOf(
                                Color.Black.copy(alpha = 0.78f),
                                Color.Transparent,
                                Color.Black.copy(alpha = 0.88f),
                            ),
                        ),
                    )
                    .padding(28.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth().align(Alignment.TopStart),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(14.dp),
                ) {
                    TvSecondaryButton(
                        label = "Back",
                        icon = Icons.AutoMirrored.Rounded.ArrowBack,
                        onClick = {
                            hudInteractionTick++
                            saveProgressNow()
                            onClose()
                        },
                        modifier = Modifier
                            .focusRequester(backFocus)
                            .focusProperties {
                                up = backFocus
                                left = backFocus
                                right = vlcFocus
                                down = seekbarFocus
                            },
                        compact = true,
                    )
                    Text(
                        text = request.title,
                        color = Color.White,
                        fontSize = 18.sp,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                    val activeVideoBadges = remember(tracksSnapshot) {
                        extractTracks(tracksSnapshot, C.TRACK_TYPE_VIDEO)
                            .firstOrNull { it.selected }
                            ?.badges
                            .orEmpty()
                    }
                    if (activeVideoBadges.isNotEmpty()) {
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            activeVideoBadges.forEach { badge ->
                                TrackQualityBadge(badge)
                            }
                        }
                    }
                    TvSecondaryButton(
                        label = "Open in VLC",
                        icon = Icons.AutoMirrored.Rounded.OpenInNew,
                        onClick = {
                            hudInteractionTick++
                            saveProgressNow()
                            val posMs = player.currentPosition.coerceAtLeast(0L)
                            player.pause()
                            onOpenExternalVlc(posMs)
                        },
                        modifier = Modifier
                            .focusRequester(vlcFocus)
                            .focusProperties {
                                up = vlcFocus
                                left = backFocus
                                right = vlcFocus
                                down = seekbarFocus
                            },
                        compact = true,
                    )
                }

                Column(
                    modifier = Modifier.fillMaxWidth().align(Alignment.BottomStart),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    val safeDurationMs = effectiveDurationMs().coerceAtLeast(1L)
                    val displayPosMs = if (isScrubbing) scrubTargetMs else currentPosMs
                    YouTubeTimelineSeekBar(
                        currentPosMs = displayPosMs,
                        bufferedPosMs = bufferedPosMs,
                        durationMs = safeDurationMs,
                        isScrubbing = isScrubbing,
                        baselinePosMs = currentPosMs,
                        accentColor = playerPalette.accentBright,
                        focusRequester = seekbarFocus,
                        upFocus = backFocus,
                        downFocus = playPauseFocus,
                        onTogglePlayPause = {
                            hudInteractionTick++
                            if (player.isPlaying) player.pause() else player.play()
                        },
                        onScrubStart = { targetMs ->
                            hudInteractionTick++
                            isScrubbing = true
                            scrubTargetMs = targetMs
                        },
                        onScrubMove = { targetMs ->
                            hudInteractionTick++
                            isScrubbing = true
                            scrubTargetMs = targetMs
                        },
                        onScrubCommit = { targetMs ->
                            hudInteractionTick++
                            isScrubbing = false
                            seekToSafe(targetMs)
                        },
                        onScrubCancel = {
                            isScrubbing = false
                            scrubTargetMs = currentPosMs
                        },
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = "${formatPlayerMs(displayPosMs)} / ${formatPlayerMs(safeDurationMs)}",
                            color = Color.White,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.SemiBold,
                            fontFamily = FontFamily.Monospace,
                        )
                        if (isScrubbing) {
                            Text(
                                text = "Press OK to jump · Left/Right to scrub",
                                color = playerPalette.accentBright,
                                fontSize = 12.sp,
                                fontWeight = FontWeight.Medium,
                            )
                        }
                    }

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        TvSecondaryButton(
                            label = "-10s",
                            icon = Icons.Rounded.FastRewind,
                            onClick = {
                                hudInteractionTick++
                                seekBySafe(-10_000L)
                            },
                            modifier = Modifier
                                .focusRequester(rewFocus)
                                .focusProperties {
                                    up = seekbarFocus
                                    down = rewFocus
                                    left = rewFocus
                                    right = playPauseFocus
                                },
                            compact = true,
                        )
                        TvPrimaryButton(
                            label = if (isPlaying) "Pause" else "Play",
                            icon = if (isPlaying) Icons.Rounded.Pause else Icons.Rounded.PlayArrow,
                            onClick = {
                                hudInteractionTick++
                                if (player.isPlaying) player.pause() else player.play()
                            },
                            modifier = Modifier
                                .focusRequester(playPauseFocus)
                                .focusProperties {
                                    up = seekbarFocus
                                    down = playPauseFocus
                                    left = rewFocus
                                    right = fwdFocus
                                },
                        )
                        TvSecondaryButton(
                            label = "+10s",
                            icon = Icons.Rounded.FastForward,
                            onClick = {
                                hudInteractionTick++
                                seekBySafe(10_000L)
                            },
                            modifier = Modifier
                                .focusRequester(fwdFocus)
                                .focusProperties {
                                    up = seekbarFocus
                                    down = fwdFocus
                                    left = playPauseFocus
                                    right = audioFocus
                                },
                            compact = true,
                        )
                        Spacer(Modifier.weight(1f))
                        TvSecondaryButton(
                            label = "Audio",
                            icon = Icons.Rounded.Audiotrack,
                            onClick = {
                                hudInteractionTick++
                                pendingDialogReturnTarget = audioFocus
                                showAudioDialog = true
                            },
                            modifier = Modifier
                                .focusRequester(audioFocus)
                                .focusProperties {
                                    up = seekbarFocus
                                    down = audioFocus
                                    left = fwdFocus
                                    right = subtitlesFocus
                                },
                            compact = true,
                        )
                        TvSecondaryButton(
                            label = "Subtitles",
                            icon = Icons.Rounded.Subtitles,
                            onClick = {
                                hudInteractionTick++
                                pendingDialogReturnTarget = subtitlesFocus
                                showSubtitleDialog = true
                            },
                            modifier = Modifier
                                .focusRequester(subtitlesFocus)
                                .focusProperties {
                                    up = seekbarFocus
                                    down = subtitlesFocus
                                    left = audioFocus
                                    right = speedFocus
                                },
                            compact = true,
                        )
                        val hasQualityButton = extractTracks(tracksSnapshot, C.TRACK_TYPE_VIDEO).size > 1
                        TvSecondaryButton(
                            label = "${playbackSpeed}x",
                            icon = Icons.Rounded.Speed,
                            onClick = {
                                hudInteractionTick++
                                pendingDialogReturnTarget = speedFocus
                                showSpeed = true
                            },
                            modifier = Modifier
                                .focusRequester(speedFocus)
                                .focusProperties {
                                    up = seekbarFocus
                                    down = speedFocus
                                    left = subtitlesFocus
                                    right = if (hasQualityButton) qualityFocus else speedFocus
                                },
                            compact = true,
                        )
                        if (hasQualityButton) {
                            TvSecondaryButton(
                                label = "Quality",
                                onClick = {
                                    hudInteractionTick++
                                    pendingDialogReturnTarget = qualityFocus
                                    showQuality = true
                                },
                                modifier = Modifier
                                    .focusRequester(qualityFocus)
                                    .focusProperties {
                                        up = seekbarFocus
                                        down = qualityFocus
                                        left = speedFocus
                                        right = qualityFocus
                                    },
                                compact = true,
                            )
                        }
                    }
                }
            }
        }

        if (showSpeed) TvSidePanel("Playback speed", { showSpeed = false }) { first ->
            listOf(1f, 1.25f, 1.5f, 2f).forEachIndexed { i, speed ->
                TvActionButton("${speed}×", {
                    player.playbackParameters = PlaybackParameters(speed)
                    playbackSpeed = speed
                    showSpeed = false
                }, if (i == 0) first else Modifier.fillMaxWidth(), primary = playbackSpeed == speed)
            }
        }
        if (showQuality) TrackPickerDialog(
            title = "Video quality", options = extractTracks(tracksSnapshot, C.TRACK_TYPE_VIDEO),
            onSelect = { opt ->
                player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                    .setOverrideForType(TrackSelectionOverride(opt.group.mediaTrackGroup, opt.trackIndex)).build()
                showQuality = false
            },
            onDisable = {
                player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                    .clearOverridesOfType(C.TRACK_TYPE_VIDEO).build()
                showQuality = false
            }, onDismiss = { showQuality = false }, resetLabel = "Automatic"
        )
        if (showAudioDialog) {
            TrackPickerDialog(
                title = "Audio Track",
                options = extractTracks(tracksSnapshot, C.TRACK_TYPE_AUDIO),
                onSelect = { opt ->
                    player.trackSelectionParameters = player.trackSelectionParameters
                        .buildUpon()
                        .setOverrideForType(TrackSelectionOverride(opt.group.mediaTrackGroup, opt.trackIndex))
                        .build()
                    val fmt = opt.group.getTrackFormat(opt.trackIndex)
                    formatLangPrefName(fmt.language)?.let { prefName ->
                        tvPrefs.edit().putString("audio_lang", prefName).apply()
                    }
                    showAudioDialog = false
                },
                onDisable = null,
                onDismiss = { showAudioDialog = false },
            )
        }

        if (showSubtitleDialog) {
            SubtitlePickerDialog(
                options = extractTracks(tracksSnapshot, C.TRACK_TYPE_TEXT),
                style = subtitleStyle,
                onStyleChange = { updated ->
                    subtitleStyle = updated
                    updated.saveTo(tvPrefs)
                },
                onSelect = { opt ->
                    player.trackSelectionParameters = player.trackSelectionParameters
                        .buildUpon()
                        .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false)
                        .setOverrideForType(TrackSelectionOverride(opt.group.mediaTrackGroup, opt.trackIndex))
                        .build()
                    val fmt = opt.group.getTrackFormat(opt.trackIndex)
                    val prefName = formatLangPrefName(fmt.language) ?: opt.label
                    tvPrefs.edit()
                        .putBoolean("subtitle_enabled", true)
                        .putString("subtitle_lang", prefName)
                        .apply()
                    showSubtitleDialog = false
                },
                onDisable = {
                    player.trackSelectionParameters = player.trackSelectionParameters
                        .buildUpon()
                        .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true)
                        .build()
                    tvPrefs.edit()
                        .putBoolean("subtitle_enabled", false)
                        .putString("subtitle_lang", "Off")
                        .apply()
                    showSubtitleDialog = false
                },
                onDismiss = { showSubtitleDialog = false },
            )
        }
        }
    }
}

private fun resolvePrefLangCodes(pref: String?): List<String> {
    if (pref.isNullOrBlank()) return emptyList()
    val lower = pref.lowercase(Locale.ROOT)
    val codes = mutableListOf<String>()
    if ("tamil" in lower || lower == "ta" || lower == "tam") codes += listOf("ta", "tam")
    if ("english" in lower || lower == "en" || lower == "eng") codes += listOf("en", "eng")
    if ("hindi" in lower || lower == "hi" || lower == "hin") codes += listOf("hi", "hin")
    if ("telugu" in lower || lower == "te" || lower == "tel") codes += listOf("te", "tel")
    if ("malayalam" in lower || lower == "ml" || lower == "mal") codes += listOf("ml", "mal")
    if ("kannada" in lower || lower == "kn" || lower == "kan") codes += listOf("kn", "kan")
    if (codes.isEmpty() && lower != "off" && !lower.contains("default") && !lower.contains("any")) {
        codes += lower.take(3)
    }
    return codes.distinct()
}

private fun formatLangPrefName(rawLang: String?): String? {
    val clean = rawLang?.trim()?.lowercase(Locale.ROOT).orEmpty()
    if (clean.isBlank() || clean == "und") return null
    val display = Locale.forLanguageTag(clean).getDisplayLanguage(Locale.ENGLISH)
    return display.takeIf { it.isNotBlank() && !it.equals(clean, ignoreCase = true) }
        ?: clean.uppercase(Locale.US)
}

private val DTS_LABEL_REGEX = Regex("""\bdts\b""")
private val HDR_LABEL_REGEX = Regex("""\bhdr\b""")

private fun extractAudioBadges(fmt: androidx.media3.common.Format): List<TrackBadge> {
    val mime = fmt.sampleMimeType?.lowercase(Locale.ROOT).orEmpty()
    val codecs = fmt.codecs?.lowercase(Locale.ROOT).orEmpty()
    val labelLower = fmt.label?.lowercase(Locale.ROOT).orEmpty()

    val isAtmos = mime == "audio/eac3-joc" ||
        "joc" in codecs ||
        "ec+3" in codecs ||
        "atmos" in labelLower

    val codecBadge = when {
        mime == "audio/true-hd" ||
            mime == "audio/mlp" ||
            "truehd" in codecs ||
            "mlpa" in codecs ||
            "truehd" in labelLower ||
            "true-hd" in labelLower -> TrackBadge("TrueHD", TrackBadgeTone.LOSSLESS)

        mime == "audio/vnd.dts.hd;profile=lbr" ||
            "dtse" in codecs -> TrackBadge("DTS", TrackBadgeTone.CODEC)

        mime == "audio/vnd.dts.hd" ||
            "dts-hd" in labelLower ||
            "dtshd" in labelLower ||
            "dts-ma" in labelLower ||
            "dtsh" in codecs ||
            "dtsl" in codecs -> TrackBadge("DTS-HD", TrackBadgeTone.LOSSLESS)

        mime == "audio/vnd.dts" ||
            "dtsc" in codecs ||
            DTS_LABEL_REGEX.containsMatchIn(labelLower) -> TrackBadge("DTS", TrackBadgeTone.CODEC)

        mime == "audio/eac3" ||
            mime == "audio/eac3-joc" ||
            "ec-3" in codecs ||
            "ec+3" in codecs ||
            "eac3" in codecs -> TrackBadge("DD+", TrackBadgeTone.CODEC)

        mime == "audio/ac3" ||
            "ac-3" in codecs ||
            "ac3" in codecs -> TrackBadge("AC3", TrackBadgeTone.CODEC)

        mime == "audio/flac" || "flac" in codecs -> TrackBadge("FLAC", TrackBadgeTone.LOSSLESS)
        mime == "audio/opus" || "opus" in codecs -> TrackBadge("OPUS", TrackBadgeTone.CODEC)
        mime == "audio/mp4a-latm" || "mp4a" in codecs || "aac" in codecs -> TrackBadge("AAC", TrackBadgeTone.CODEC)
        mime == "audio/mpeg" -> TrackBadge("MP3", TrackBadgeTone.CODEC)
        else -> fmt.codecs
            ?.substringBefore('.')
            ?.uppercase(Locale.US)
            ?.takeIf { it.isNotBlank() && it.length <= 6 }
            ?.let { TrackBadge(it, TrackBadgeTone.CODEC) }
    }

    val channelBadge = when {
        fmt.channelCount >= 8 -> TrackBadge("7.1", TrackBadgeTone.CHANNEL)
        fmt.channelCount == 6 -> TrackBadge("5.1", TrackBadgeTone.CHANNEL)
        fmt.channelCount == 3 -> TrackBadge("2.1", TrackBadgeTone.CHANNEL)
        fmt.channelCount == 2 -> TrackBadge("2.0", TrackBadgeTone.CHANNEL)
        fmt.channelCount == 1 -> TrackBadge("Mono", TrackBadgeTone.CHANNEL)
        fmt.channelCount > 0 -> TrackBadge("${fmt.channelCount}ch", TrackBadgeTone.CHANNEL)
        else -> null
    }

    return buildList {
        if (isAtmos) add(TrackBadge("ATMOS", TrackBadgeTone.PREMIUM))
        if (codecBadge != null) add(codecBadge)
        if (channelBadge != null) add(channelBadge)
    }
}

private fun extractVideoBadges(fmt: androidx.media3.common.Format): List<TrackBadge> {
    val mime = fmt.sampleMimeType?.lowercase(Locale.ROOT).orEmpty()
    val codecs = fmt.codecs?.lowercase(Locale.ROOT).orEmpty()
    val labelLower = fmt.label?.lowercase(Locale.ROOT).orEmpty()

    val isDolbyVision = mime == "video/dolby-vision" ||
        "dvhe" in codecs ||
        "dvav" in codecs ||
        "dva1" in codecs ||
        "dvh1" in codecs
    val isHdr10Plus = "hdr10+" in labelLower ||
        "hdr10plus" in labelLower ||
        "hdr10+" in codecs
    val colorTransfer = fmt.colorInfo?.colorTransfer
    val isHdr = colorTransfer == C.COLOR_TRANSFER_ST2084 ||
        colorTransfer == C.COLOR_TRANSFER_HLG ||
        HDR_LABEL_REGEX.containsMatchIn(labelLower)

    return buildList {
        when {
            isDolbyVision -> add(TrackBadge("DV", TrackBadgeTone.PREMIUM))
            isHdr10Plus -> add(TrackBadge("HDR10+", TrackBadgeTone.PREMIUM))
            isHdr -> add(TrackBadge("HDR", TrackBadgeTone.LOSSLESS))
        }
    }
}

private fun extractTracks(tracks: Tracks, trackType: Int): List<TrackOption> {
    val result = mutableListOf<TrackOption>()
    for (group in tracks.groups) {
        if (group.type != trackType) continue
        for (i in 0 until group.length) {
            if (!group.isTrackSupported(i)) continue
            val fmt = group.getTrackFormat(i)
            val langName = formatLangPrefName(fmt.language)
            val trackTitle = fmt.label?.trim()?.takeIf { it.isNotBlank() && !it.equals("und", ignoreCase = true) }
            val badges = when (trackType) {
                C.TRACK_TYPE_AUDIO -> extractAudioBadges(fmt)
                C.TRACK_TYPE_VIDEO -> extractVideoBadges(fmt)
                else -> emptyList()
            }
            val parts = buildList {
                if (trackType == C.TRACK_TYPE_VIDEO && fmt.height > 0) add("${fmt.height}p")
                if (langName != null) add(langName)
                if (trackTitle != null && !trackTitle.equals(langName, ignoreCase = true)) add(trackTitle)
            }
            val label = parts.joinToString(" · ").ifBlank { "Track ${result.size + 1}" }
            result.add(
                TrackOption(
                    label = label,
                    badges = badges,
                    group = group,
                    trackIndex = i,
                    selected = group.isTrackSelected(i),
                ),
            )
        }
    }
    return result
}

@Composable
private fun TrackQualityBadge(badge: TrackBadge) {
    val p = LocalTPotPalette.current
    val (bg, fg) = when (badge.tone) {
        TrackBadgeTone.PREMIUM -> p.accentAmber.copy(alpha = 0.22f) to p.accentAmber
        TrackBadgeTone.LOSSLESS -> p.accentBlue.copy(alpha = 0.22f) to p.accentBlue
        TrackBadgeTone.CODEC -> p.accentDim to p.accentBright
        TrackBadgeTone.CHANNEL -> p.textPrimary.copy(alpha = 0.12f) to p.textSecondary
    }
    TvBadge(text = badge.text, bgColor = bg, textColor = fg)
}

@Composable
private fun TrackPickerRow(
    label: String,
    badges: List<TrackBadge>,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val p = LocalTPotPalette.current
    val interactionSource = remember { MutableInteractionSource() }
    val focused by interactionSource.collectIsFocusedAsState()
    val pressed by interactionSource.collectIsPressedAsState()
    val scale by animateFloatAsState(
        targetValue = when {
            pressed -> TvTokens.PressScale
            focused -> TvTokens.FocusScale
            else -> 1f
        },
        animationSpec = spring(
            dampingRatio = Spring.DampingRatioNoBouncy,
            stiffness = Spring.StiffnessMediumLow,
        ),
        label = "trackRowScale",
    )
    val targetBg = when {
        pressed -> p.accent.copy(alpha = 0.26f).compositeOver(p.bgSurfaceAlt)
        focused -> p.accent.copy(alpha = 0.22f).compositeOver(p.bgSurfaceAlt)
        selected -> p.accent.copy(alpha = 0.14f).compositeOver(p.bgSurfaceAlt)
        else -> p.bgSurfaceAlt.copy(alpha = 0.65f)
    }
    val bg by animateColorAsState(targetBg, label = "trackRowBg")
    val borderColor = when {
        focused -> p.accentBright
        selected -> p.accent.copy(alpha = 0.72f)
        else -> p.borderSubtle.copy(alpha = 0.75f)
    }
    val borderWidth = when {
        focused -> 3.dp
        selected -> 1.5.dp
        else -> TvTokens.BorderThin
    }
    val shape = RoundedCornerShape(TvTokens.ButtonRadius)

    Surface(
        modifier = modifier
            .fillMaxWidth()
            .zIndex(if (focused) 1f else 0f)
            .scale(scale)
            .clip(shape)
            .pointerHoverIcon(PointerIcon.Hand)
            .clickable(
                interactionSource = interactionSource,
                indication = ripple(color = p.accentBright),
                onClick = onClick,
            ),
        shape = shape,
        color = bg,
        shadowElevation = 0.dp,
        tonalElevation = 0.dp,
        border = BorderStroke(width = borderWidth, color = borderColor),
    ) {
        BoxWithConstraints(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 14.dp, vertical = 12.dp),
        ) {
            val rowMaxWidth = maxWidth
            val isNarrow = rowMaxWidth < 420.dp
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(if (isNarrow) 8.dp else 10.dp),
            ) {
                if (selected) {
                    Icon(
                        imageVector = Icons.Rounded.Check,
                        contentDescription = "Selected",
                        tint = p.accentBright,
                        modifier = Modifier.size(18.dp),
                    )
                }
                Text(
                    text = label,
                    color = if (selected || focused) p.textPrimary else p.textSecondary,
                    fontSize = 14.sp,
                    fontWeight = if (selected) FontWeight.Bold else FontWeight.SemiBold,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                if (badges.isNotEmpty()) {
                    Row(
                        modifier = Modifier.widthIn(max = rowMaxWidth * if (isNarrow) 0.42f else 0.55f),
                        horizontalArrangement = Arrangement.spacedBy(if (isNarrow) 4.dp else 6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        badges.forEach { badge ->
                            TrackQualityBadge(badge)
                        }
                    }
                }
            }
        }
    }
}

private enum class SubtitleTextSize(val label: String, val fraction: Float, val previewSp: Float) {
    SMALL("Small", 0.040f, 12f),
    NORMAL("Normal", 0.0533f, 15f),
    LARGE("Large", 0.068f, 18f),
    XL("XL", 0.084f, 21f),
}

private enum class SubtitleTextColor(val label: String, val argb: Int) {
    WHITE("White", 0xFFFFFFFF.toInt()),
    YELLOW("Yellow", 0xFFFFE500.toInt()),
    CYAN("Cyan", 0xFF00E5FF.toInt()),
    GREEN("Green", 0xFF69F0AE.toInt()),
}

private enum class SubtitleBackground(val label: String, val bgArgb: Int, val edgeType: Int) {
    NONE("None", android.graphics.Color.TRANSPARENT, CaptionStyleCompat.EDGE_TYPE_NONE),
    SHADOW("Shadow", android.graphics.Color.TRANSPARENT, CaptionStyleCompat.EDGE_TYPE_DROP_SHADOW),
    BOX("Box", 0xB3000000.toInt(), CaptionStyleCompat.EDGE_TYPE_NONE),
    SOLID("Solid", 0xFF000000.toInt(), CaptionStyleCompat.EDGE_TYPE_NONE),
}

private enum class SubtitlePosition(val label: String, val bottomPaddingFraction: Float) {
    LOW("Low", 0.04f),
    NORMAL("Normal", 0.08f),
    HIGH("High", 0.15f),
}

private data class SubtitleStylePrefs(
    val textSize: SubtitleTextSize = SubtitleTextSize.NORMAL,
    val textColor: SubtitleTextColor = SubtitleTextColor.WHITE,
    val background: SubtitleBackground = SubtitleBackground.SHADOW,
    val position: SubtitlePosition = SubtitlePosition.NORMAL,
) {
    val isCustomized: Boolean
        get() = this != DEFAULT

    fun saveTo(prefs: SharedPreferences) {
        prefs.edit()
            .putString(KEY_SIZE, textSize.name)
            .putString(KEY_COLOR, textColor.name)
            .putString(KEY_BG, background.name)
            .putString(KEY_POS, position.name)
            .apply()
    }

    companion object {
        val DEFAULT = SubtitleStylePrefs()
        private const val KEY_SIZE = "sub_style_size"
        private const val KEY_COLOR = "sub_style_color"
        private const val KEY_BG = "sub_style_bg"
        private const val KEY_POS = "sub_style_pos"

        fun loadFrom(prefs: SharedPreferences): SubtitleStylePrefs {
            val size = prefs.getString(KEY_SIZE, null)
                ?.let { runCatching { SubtitleTextSize.valueOf(it) }.getOrNull() }
                ?: DEFAULT.textSize
            val color = prefs.getString(KEY_COLOR, null)
                ?.let { runCatching { SubtitleTextColor.valueOf(it) }.getOrNull() }
                ?: DEFAULT.textColor
            val bg = prefs.getString(KEY_BG, null)
                ?.let { runCatching { SubtitleBackground.valueOf(it) }.getOrNull() }
                ?: DEFAULT.background
            val pos = prefs.getString(KEY_POS, null)
                ?.let { runCatching { SubtitlePosition.valueOf(it) }.getOrNull() }
                ?: DEFAULT.position
            return SubtitleStylePrefs(size, color, bg, pos)
        }
    }
}

private fun applySubtitleStyle(playerView: PlayerView, prefs: SubtitleStylePrefs) {
    val subView = playerView.subtitleView ?: return
    val isCustom = prefs.isCustomized
    subView.setApplyEmbeddedStyles(!isCustom)
    subView.setApplyEmbeddedFontSizes(!isCustom)
    subView.setStyle(
        CaptionStyleCompat(
            prefs.textColor.argb,
            prefs.background.bgArgb,
            android.graphics.Color.TRANSPARENT,
            prefs.background.edgeType,
            android.graphics.Color.BLACK,
            null,
        ),
    )
    subView.setFractionalTextSize(prefs.textSize.fraction)
    subView.setBottomPaddingFraction(prefs.position.bottomPaddingFraction)
}

@Composable
private fun SubtitleStylePill(
    label: String,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val p = LocalTPotPalette.current
    val interactionSource = remember { MutableInteractionSource() }
    val focused by interactionSource.collectIsFocusedAsState()
    val pressed by interactionSource.collectIsPressedAsState()
    val scale by animateFloatAsState(
        targetValue = when {
            pressed -> TvTokens.PressScale
            focused -> TvTokens.FocusScale
            else -> 1f
        },
        animationSpec = spring(stiffness = Spring.StiffnessMediumLow),
        label = "subStylePillScale",
    )
    val bg by animateColorAsState(
        targetValue = when {
            focused -> p.accentBright
            selected -> p.accentDim
            else -> p.bgSurfaceAlt
        },
        label = "subStylePillBg",
    )
    val fg by animateColorAsState(
        targetValue = when {
            focused -> p.onAccent
            selected -> p.accentBright
            else -> p.textSecondary
        },
        label = "subStylePillFg",
    )
    val borderColor = when {
        focused -> p.accentBright
        selected -> p.accentBright.copy(alpha = 0.65f)
        else -> p.borderSubtle.copy(alpha = 0.7f)
    }
    val shape = RoundedCornerShape(TvTokens.ButtonRadius)
    Box(
        contentAlignment = Alignment.Center,
        modifier = modifier
            .zIndex(if (focused) 1f else 0f)
            .scale(scale)
            .clip(shape)
            .background(bg)
            .border(TvTokens.BorderThin, borderColor, shape)
            .clickable(
                interactionSource = interactionSource,
                indication = null,
                onClick = onClick,
            )
            .padding(horizontal = 14.dp, vertical = 8.dp),
    ) {
        Text(
            text = label,
            color = fg,
            fontSize = 13.sp,
            fontWeight = if (selected || focused) FontWeight.Bold else FontWeight.Medium,
            maxLines = 1,
        )
    }
}

@Composable
private fun SubtitlePickerDialog(
    options: List<TrackOption>,
    style: SubtitleStylePrefs,
    onStyleChange: (SubtitleStylePrefs) -> Unit,
    onSelect: (TrackOption) -> Unit,
    onDisable: () -> Unit,
    onDismiss: () -> Unit,
) {
    val p = LocalTPotPalette.current
    var showStyleTab by remember { mutableStateOf(false) }
    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        val first = remember { FocusRequester() }
        val slide = remember { Animatable(1f) }
        LaunchedEffect(Unit) {
            requestFocusWithRetry(first)
            slide.animateTo(0f, tween(200))
        }
        BoxWithConstraints(
            modifier = Modifier
                .fillMaxSize()
                .background(Color.Black.copy(alpha = 0.40f)),
        ) {
            val panelWidth = (maxWidth * 0.50f)
                .coerceAtLeast(420.dp.coerceAtMost(maxWidth))
                .coerceAtMost(640.dp.coerceAtMost(maxWidth))
            Column(
                modifier = Modifier
                    .align(Alignment.CenterEnd)
                    .width(panelWidth)
                    .fillMaxHeight()
                    .graphicsLayer { translationX = size.width * slide.value }
                    .clip(RoundedCornerShape(topStart = 20.dp, bottomStart = 20.dp))
                    .background(p.bgSurface)
                    .border(
                        width = 1.dp,
                        color = p.borderSubtle.copy(alpha = 0.8f),
                        shape = RoundedCornerShape(topStart = 20.dp, bottomStart = 20.dp),
                    )
                    .verticalScroll(rememberScrollState())
                    .padding(24.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Text(
                    text = "Subtitles",
                    color = p.textPrimary,
                    fontSize = 20.sp,
                    fontWeight = FontWeight.Bold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    SubtitleStylePill(
                        label = "Tracks",
                        selected = !showStyleTab,
                        onClick = { showStyleTab = false },
                        modifier = Modifier.weight(1f).focusRequester(first),
                    )
                    SubtitleStylePill(
                        label = "Style",
                        selected = showStyleTab,
                        onClick = { showStyleTab = true },
                        modifier = Modifier.weight(1f),
                    )
                }
                Spacer(Modifier.height(2.dp))
                if (!showStyleTab) {
                    TrackPickerRow(
                        label = "Off",
                        badges = emptyList(),
                        selected = options.none { it.selected },
                        onClick = onDisable,
                    )
                    options.forEach { opt ->
                        TrackPickerRow(
                            label = opt.label,
                            badges = opt.badges,
                            selected = opt.selected,
                            onClick = { onSelect(opt) },
                        )
                    }
                } else {
                    val previewBg = Color(style.background.bgArgb)
                    val previewShadow = if (style.background == SubtitleBackground.SHADOW) {
                        Shadow(color = Color.Black, offset = Offset(2f, 2f), blurRadius = 4f)
                    } else {
                        null
                    }
                    Box(
                        contentAlignment = Alignment.Center,
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(12.dp))
                            .background(p.bgSurfaceAlt)
                            .border(1.dp, p.borderSubtle.copy(alpha = 0.5f), RoundedCornerShape(12.dp))
                            .padding(horizontal = 16.dp, vertical = 18.dp),
                    ) {
                        Text(
                            text = "Sample subtitle preview",
                            textAlign = TextAlign.Center,
                            style = TextStyle(
                                color = Color(style.textColor.argb),
                                fontSize = style.textSize.previewSp.sp,
                                fontWeight = FontWeight.SemiBold,
                                shadow = previewShadow,
                            ),
                            modifier = Modifier
                                .clip(RoundedCornerShape(4.dp))
                                .background(previewBg)
                                .padding(horizontal = 8.dp, vertical = 3.dp),
                        )
                    }

                    Text("Size", color = p.textSecondary, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        SubtitleTextSize.entries.forEach { opt ->
                            SubtitleStylePill(
                                label = opt.label,
                                selected = style.textSize == opt,
                                onClick = { onStyleChange(style.copy(textSize = opt)) },
                                modifier = Modifier.weight(1f),
                            )
                        }
                    }

                    Text("Color", color = p.textSecondary, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        SubtitleTextColor.entries.forEach { opt ->
                            SubtitleStylePill(
                                label = opt.label,
                                selected = style.textColor == opt,
                                onClick = { onStyleChange(style.copy(textColor = opt)) },
                                modifier = Modifier.weight(1f),
                            )
                        }
                    }

                    Text("Background", color = p.textSecondary, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        SubtitleBackground.entries.forEach { opt ->
                            SubtitleStylePill(
                                label = opt.label,
                                selected = style.background == opt,
                                onClick = { onStyleChange(style.copy(background = opt)) },
                                modifier = Modifier.weight(1f),
                            )
                        }
                    }

                    Text("Position", color = p.textSecondary, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        SubtitlePosition.entries.forEach { opt ->
                            SubtitleStylePill(
                                label = opt.label,
                                selected = style.position == opt,
                                onClick = { onStyleChange(style.copy(position = opt)) },
                                modifier = Modifier.weight(1f),
                            )
                        }
                    }

                    Spacer(Modifier.height(2.dp))
                    TvSecondaryButton(
                        label = "Reset to Default",
                        onClick = { onStyleChange(SubtitleStylePrefs.DEFAULT) },
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
                Spacer(Modifier.height(4.dp))
                TvSecondaryButton("Back", onDismiss, Modifier.fillMaxWidth())
            }
        }
    }
}

@Composable
private fun TrackPickerDialog(
    title: String,
    options: List<TrackOption>,
    onSelect: (TrackOption) -> Unit,
    onDisable: (() -> Unit)?,
    onDismiss: () -> Unit,
    resetLabel: String = "Off",
) {
    val p = LocalTPotPalette.current
    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        val first = remember { FocusRequester() }
        val slide = remember { Animatable(1f) }
        LaunchedEffect(Unit) {
            requestFocusWithRetry(first)
            slide.animateTo(0f, tween(200))
        }
        BoxWithConstraints(
            modifier = Modifier
                .fillMaxSize()
                .background(Color.Black.copy(alpha = 0.40f)),
        ) {
            val panelWidth = (maxWidth * 0.50f)
                .coerceAtLeast(420.dp.coerceAtMost(maxWidth))
                .coerceAtMost(640.dp.coerceAtMost(maxWidth))
            Column(
                modifier = Modifier
                    .align(Alignment.CenterEnd)
                    .width(panelWidth)
                    .fillMaxHeight()
                    .graphicsLayer { translationX = size.width * slide.value }
                    .clip(RoundedCornerShape(topStart = 20.dp, bottomStart = 20.dp))
                    .background(p.bgSurface)
                    .border(
                        width = 1.dp,
                        color = p.borderSubtle.copy(alpha = 0.8f),
                        shape = RoundedCornerShape(topStart = 20.dp, bottomStart = 20.dp),
                    )
                    .verticalScroll(rememberScrollState())
                    .padding(24.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Text(
                    text = title,
                    color = p.textPrimary,
                    fontSize = 20.sp,
                    fontWeight = FontWeight.Bold,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
                Spacer(Modifier.height(2.dp))
                if (onDisable != null) {
                    TrackPickerRow(
                        label = resetLabel,
                        badges = emptyList(),
                        selected = options.none { it.selected },
                        onClick = onDisable,
                        modifier = Modifier.focusRequester(first),
                    )
                }
                if (options.isEmpty() && onDisable == null) {
                    TvSecondaryButton("No tracks available", onDismiss, Modifier.fillMaxWidth().focusRequester(first))
                }
                options.forEachIndexed { i, opt ->
                    val rowModifier = if (i == 0 && onDisable == null) {
                        Modifier.focusRequester(first)
                    } else {
                        Modifier
                    }
                    TrackPickerRow(
                        label = opt.label,
                        badges = opt.badges,
                        selected = opt.selected,
                        onClick = { onSelect(opt) },
                        modifier = rowModifier,
                    )
                }
                Spacer(Modifier.height(4.dp))
                TvSecondaryButton("Back", onDismiss, Modifier.fillMaxWidth())
            }
        }
    }
}

private val SAFE_MIME_REGEX = Regex("""^[a-z0-9.+-]+/[a-z0-9.+-]+$""")

private fun sanitizeMimeForTelemetry(rawMime: String?): String? {
    val clean = rawMime?.substringBefore(';')?.trim()?.lowercase(Locale.ROOT).orEmpty()
    if (clean.isEmpty() || clean.length > 64) return null
    return clean.takeIf { SAFE_MIME_REGEX.matches(it) }
}

private fun resolutionBucket(height: Int, rawErrorLower: String): String {
    return when {
        height >= 2000 -> "4k"
        height >= 1000 -> "1080p"
        height >= 700 -> "720p"
        height > 0 -> "sd"
        "3840, 2160" in rawErrorLower || "3840x2160" in rawErrorLower || "2160p" in rawErrorLower -> "4k"
        "1920, 1080" in rawErrorLower || "1920x1080" in rawErrorLower || "1080p" in rawErrorLower -> "1080p"
        "1280, 720" in rawErrorLower || "1280x720" in rawErrorLower || "720p" in rawErrorLower -> "720p"
        else -> "unknown"
    }
}

private fun buildSanitizedPlaybackMeta(
    tracks: Tracks,
    fallbackMime: String?,
    error: PlaybackException?,
    decoderFallbackEnabled: Boolean,
): Map<String, Any?> {
    val rawError = if (error != null) {
        buildString {
            append(error.message.orEmpty())
            val causeMsg = error.cause?.message
            if (!causeMsg.isNullOrBlank()) {
                append(' ')
                append(causeMsg)
            }
        }
    } else {
        ""
    }
    val lower = rawError.lowercase(Locale.ROOT)
    val selectedVideoFormat = tracks.groups
        .firstOrNull { it.type == C.TRACK_TYPE_VIDEO && it.isSelected }
        ?.let { group ->
            (0 until group.length)
                .firstOrNull { group.isTrackSelected(it) }
                ?.let { group.getTrackFormat(it) }
        }
    val safeMime = sanitizeMimeForTelemetry(selectedVideoFormat?.sampleMimeType)
        ?: sanitizeMimeForTelemetry(fallbackMime)
    val codecsLower = selectedVideoFormat?.codecs?.lowercase(Locale.ROOT).orEmpty()
    val isHevc = safeMime == "video/hevc" ||
        "hvc1" in codecsLower ||
        "hev1" in codecsLower ||
        "video/hevc" in lower ||
        "hevc" in lower ||
        "hvc1" in lower ||
        "hev1" in lower

    return buildMap {
        if (error != null) {
            put("error_code", error.errorCode)
        }
        put("decoder_fallback", decoderFallbackEnabled)
        if (safeMime != null) {
            put("mime", safeMime)
        }
        put("is_hevc", isHevc)
        put("resolution", resolutionBucket(selectedVideoFormat?.height ?: 0, lower))
    }
}

private fun formatPlaybackError(error: PlaybackException): String {
    return when (error.errorCode) {
        PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_FAILED,
        PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_TIMEOUT ->
            "Network error while loading the video. Check your connection and try again."
        PlaybackException.ERROR_CODE_IO_BAD_HTTP_STATUS ->
            "The stream server returned an error. Try retrying or opening in VLC."
        PlaybackException.ERROR_CODE_IO_FILE_NOT_FOUND ->
            "Video stream not found."
        PlaybackException.ERROR_CODE_IO_READ_POSITION_OUT_OF_RANGE ->
            "Seek position out of range. Try retrying from the current position."
        PlaybackException.ERROR_CODE_DECODER_INIT_FAILED,
        PlaybackException.ERROR_CODE_DECODING_FAILED,
        PlaybackException.ERROR_CODE_DECODING_FORMAT_UNSUPPORTED,
        PlaybackException.ERROR_CODE_DECODING_FORMAT_EXCEEDS_CAPABILITIES ->
            "This device cannot decode the video format. Try opening in VLC."
        else -> error.localizedMessage?.takeIf { it.isNotBlank() }
            ?: "Playback failed (${error.errorCodeName})"
    }
}

private fun formatPlayerMs(ms: Long): String {
    val totalSec = (ms / 1000L).coerceAtLeast(0L)
    val h = totalSec / 3600L
    val m = (totalSec % 3600L) / 60L
    val s = totalSec % 60L
    return if (h > 0) String.format(Locale.US, "%d:%02d:%02d", h, m, s) else String.format(Locale.US, "%02d:%02d", m, s)
}

@Composable
private fun YouTubeTimelineSeekBar(
    currentPosMs: Long,
    bufferedPosMs: Long,
    durationMs: Long,
    isScrubbing: Boolean,
    baselinePosMs: Long,
    accentColor: Color,
    focusRequester: FocusRequester,
    upFocus: FocusRequester,
    downFocus: FocusRequester,
    onTogglePlayPause: () -> Unit,
    onScrubStart: (Long) -> Unit,
    onScrubMove: (Long) -> Unit,
    onScrubCommit: (Long) -> Unit,
    onScrubCancel: () -> Unit,
) {
    val safeDuration = durationMs.coerceAtLeast(1L)
    val fraction = (currentPosMs.toFloat() / safeDuration.toFloat()).coerceIn(0f, 1f)
    val bufferedFraction = (bufferedPosMs.toFloat() / safeDuration.toFloat()).coerceIn(0f, 1f)
    val interactionSource = remember { MutableInteractionSource() }
    val focused by interactionSource.collectIsFocusedAsState()
    val density = LocalDensity.current

    val trackHeight by animateDpAsState(if (focused || isScrubbing) 8.dp else 5.dp, label = "ytTrackH")
    val thumbSize by animateDpAsState(if (focused || isScrubbing) 18.dp else 12.dp, label = "ytThumb")
    val focusScale by animateFloatAsState(if (focused || isScrubbing) 1.015f else 1f, label = "ytSeekScale")
    var barWidthPx by remember { mutableIntStateOf(1) }

    fun xToMs(x: Float): Long {
        val w = barWidthPx.coerceAtLeast(1).toFloat()
        val f = (x / w).coerceIn(0f, 1f)
        return (f * safeDuration).toLong()
    }

    Column(modifier = Modifier.fillMaxWidth()) {
        BoxWithConstraints(modifier = Modifier.fillMaxWidth().height(28.dp)) {
            if (focused || isScrubbing) {
                val deltaMs = currentPosMs - baselinePosMs
                val deltaText = when {
                    !isScrubbing || kotlin.math.abs(deltaMs) < 1_000L -> ""
                    deltaMs > 0L -> " (+${formatPlayerMs(deltaMs)})"
                    else -> " (-${formatPlayerMs(-deltaMs)})"
                }
                val maxW = constraints.maxWidth
                val thumbCenterPx = (fraction * maxW).toInt()
                val pillHalfPx = with(density) { 48.dp.roundToPx() }
                val clampedX = (thumbCenterPx - pillHalfPx).coerceIn(0, (maxW - pillHalfPx * 2).coerceAtLeast(0))
                Box(
                    modifier = Modifier
                        .offset { IntOffset(clampedX, 0) }
                        .clip(RoundedCornerShape(6.dp))
                        .background(Color.Black.copy(alpha = 0.88f))
                        .border(1.dp, accentColor.copy(alpha = 0.7f), RoundedCornerShape(6.dp))
                        .padding(horizontal = 8.dp, vertical = 3.dp),
                ) {
                    Text(
                        text = "${formatPlayerMs(currentPosMs)}$deltaText",
                        color = Color.White,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Bold,
                        fontFamily = FontFamily.Monospace,
                        maxLines = 1,
                    )
                }
            }
        }

        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(34.dp)
                .zIndex(if (focused || isScrubbing) 1f else 0f)
                .scale(focusScale)
                .clip(RoundedCornerShape(10.dp))
                .background(if (focused || isScrubbing) accentColor.copy(alpha = 0.18f) else Color.Transparent)
                .border(
                    width = if (focused || isScrubbing) 2.5.dp else 0.dp,
                    color = if (focused || isScrubbing) accentColor else Color.Transparent,
                    shape = RoundedCornerShape(10.dp),
                )
                .padding(horizontal = 10.dp)
                .focusRequester(focusRequester)
                .focusProperties {
                    up = upFocus
                    down = downFocus
                    left = focusRequester
                    right = focusRequester
                }
                .onFocusChanged { state ->
                    if (!state.isFocused && isScrubbing) {
                        onScrubCancel()
                    }
                }
                .pointerHoverIcon(PointerIcon.Hand)
                .onSizeChanged { barWidthPx = it.width.coerceAtLeast(1) }
                .pointerInput(safeDuration) {
                    detectTapGestures(
                        onTap = { offset ->
                            onScrubCommit(xToMs(offset.x))
                        },
                    )
                }
                .pointerInput(safeDuration) {
                    var lastDragMs = currentPosMs
                    detectHorizontalDragGestures(
                        onDragStart = { offset ->
                            lastDragMs = xToMs(offset.x)
                            onScrubStart(lastDragMs)
                        },
                        onHorizontalDrag = { change, _ ->
                            change.consume()
                            lastDragMs = xToMs(change.position.x)
                            onScrubMove(lastDragMs)
                        },
                        onDragEnd = {
                            onScrubCommit(lastDragMs)
                        },
                        onDragCancel = {
                            onScrubCancel()
                        },
                    )
                }
                .onPreviewKeyEvent { ev ->
                    if (ev.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                    val stepMs = if (ev.nativeKeyEvent.repeatCount > 2) 30_000L else 10_000L
                    when (ev.nativeKeyEvent.keyCode) {
                        KeyEvent.KEYCODE_DPAD_LEFT -> {
                            val next = (currentPosMs - stepMs).coerceAtLeast(0L)
                            onScrubMove(next)
                            true
                        }
                        KeyEvent.KEYCODE_DPAD_RIGHT -> {
                            val next = (currentPosMs + stepMs).coerceAtMost(safeDuration)
                            onScrubMove(next)
                            true
                        }
                        KeyEvent.KEYCODE_DPAD_CENTER,
                        KeyEvent.KEYCODE_ENTER,
                        KeyEvent.KEYCODE_NUMPAD_ENTER -> {
                            if (isScrubbing) {
                                onScrubCommit(currentPosMs)
                                true
                            } else {
                                onTogglePlayPause()
                                true
                            }
                        }
                        else -> false
                    }
                }
                .focusable(interactionSource = interactionSource),
            contentAlignment = Alignment.CenterStart,
        ) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(trackHeight)
                    .clip(RoundedCornerShape(999.dp))
                    .background(Color.White.copy(alpha = 0.24f)),
            ) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth(bufferedFraction)
                        .fillMaxHeight()
                        .background(Color.White.copy(alpha = 0.42f)),
                )
                Box(
                    modifier = Modifier
                        .fillMaxWidth(fraction)
                        .fillMaxHeight()
                        .background(accentColor),
                )
            }

            val thumbPx = with(density) { thumbSize.roundToPx() }
            val thumbOffsetX = ((fraction * barWidthPx) - thumbPx / 2f).toInt()
                .coerceIn(0, (barWidthPx - thumbPx).coerceAtLeast(0))
            Box(
                modifier = Modifier
                    .offset { IntOffset(thumbOffsetX, 0) }
                    .size(thumbSize)
                    .shadow(if (focused || isScrubbing) 10.dp else 2.dp, CircleShape)
                    .clip(CircleShape)
                    .background(if (focused || isScrubbing) Color.White else accentColor)
                    .border(
                        width = if (focused || isScrubbing) 2.5.dp else 1.5.dp,
                        color = if (focused || isScrubbing) accentColor else Color.White,
                        shape = CircleShape,
                    ),
            )
        }
    }
}
