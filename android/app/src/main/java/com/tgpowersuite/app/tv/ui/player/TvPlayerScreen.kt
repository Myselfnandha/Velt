package com.tgpowersuite.app.tv.ui.player

import com.tgpowersuite.app.tv.ui.components.TvSidePanel
import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import android.net.Uri
import android.os.Bundle
import android.view.KeyEvent
import android.view.ViewGroup
import android.view.WindowManager
import androidx.activity.compose.BackHandler
import androidx.annotation.OptIn
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.focusable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.rounded.Audiotrack
import androidx.compose.material.icons.rounded.FastForward
import androidx.compose.material.icons.rounded.FastRewind
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Speed
import androidx.compose.material.icons.rounded.Subtitles
import androidx.compose.material3.Text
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
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.input.pointer.PointerIcon
import androidx.compose.ui.input.pointer.pointerHoverIcon
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.zIndex
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.PlaybackParameters
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.Tracks
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.SeekParameters
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.extractor.DefaultExtractorsFactory
import androidx.media3.ui.PlayerView
import com.tgpowersuite.app.TgPowerApp
import com.tgpowersuite.app.core.TelemetryClient
import com.tgpowersuite.app.tv.ui.components.TvActionButton
import com.tgpowersuite.app.tv.ui.components.TvPrimaryButton
import com.tgpowersuite.app.tv.ui.components.TvSecondaryButton
import com.tgpowersuite.app.tv.ui.theme.LocalTPotPalette
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.Locale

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

private data class TrackOption(
    val label: String,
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
        p.copy(
            isDark = true,
            bgRoot = Color(0xFF070C10),
            bgSurface = Color(0xFF141D24),
            bgSurfaceAlt = Color(0xFF1D2832),
            borderSubtle = Color(0xFF334155),
            accentBright = if (p.isDark) p.accentBright else Color(0xFF65EBD4),
            accentDim = if (p.isDark) p.accentDim else Color(0xFF0B2E26),
            onAccent = if (p.isDark) p.onAccent else Color(0xFF081012),
            textPrimary = Color(0xFFF8FAFC),
            textSecondary = Color(0xFFCBD5E1),
            textMuted = Color(0xFF94A3B8),
        )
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

    val player = remember(request.streamUrl) {
        val httpFactory = DefaultHttpDataSource.Factory()
            .setAllowCrossProtocolRedirects(true)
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

        ExoPlayer.Builder(context)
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
    var currentPosMs by remember { mutableLongStateOf(request.resumePositionMs) }
    var bufferedPosMs by remember { mutableLongStateOf(0L) }
    var totalDurationMs by remember { mutableLongStateOf((request.durationSec * 1000L).coerceAtLeast(0L)) }
    var isScrubbing by remember { mutableStateOf(false) }
    var scrubTargetMs by remember { mutableLongStateOf(request.resumePositionMs) }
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

    fun snapshotPosAndDur(): Pair<Long, Long> {
        val pos = player.currentPosition.coerceAtLeast(0L)
        val dur = player.duration.takeIf { it > 0 } ?: totalDurationMs
        return pos to dur
    }

    fun persistProgress(pos: Long, dur: Long) {
        if (dur > 0L) {
            CoroutineScope(Dispatchers.IO).launch {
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

    fun saveProgressNow() {
        val (pos, dur) = snapshotPosAndDur()
        persistProgress(pos, dur)
    }

    DisposableEffect(player) {
        val listener = object : Player.Listener {
            override fun onIsPlayingChanged(playing: Boolean) {
                isPlaying = playing
            }

            override fun onTracksChanged(tracks: Tracks) {
                tracksSnapshot = tracks
            }

            override fun onPlayerError(error: PlaybackException) {
                TelemetryClient.track(
                    context = context,
                    event = "player_error",
                    player = "media3",
                    errorCode = error.errorCodeName,
                )
                playbackError = error.localizedMessage ?: "Playback failed (${error.errorCodeName})"
                hudVisible = true
            }
        }
        player.addListener(listener)
        onDispose {
            saveProgressNow()
            player.removeListener(listener)
            player.release()
        }
    }

    val lifecycleOwner = LocalLifecycleOwner.current
    DisposableEffect(lifecycleOwner, player) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_PAUSE || event == Lifecycle.Event.ON_STOP) {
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
            if (!isScrubbing) {
                val pos = player.currentPosition.coerceAtLeast(0L)
                currentPosMs = pos
            }
            bufferedPosMs = player.bufferedPosition.coerceAtLeast(0L)
            val d = player.duration
            if (d > 0L && d != C.TIME_UNSET) totalDurationMs = d
            delay(350L)
        }
    }

    // Periodically persist Continue Watching every 10s (read ExoPlayer on Main, write DB on IO)
    LaunchedEffect(player) {
        while (true) {
            delay(10_000L)
            val (pos, dur) = snapshotPosAndDur()
            withContext(Dispatchers.IO) { persistProgress(pos, dur) }
        }
    }

    // Auto-hide HUD after 5s when playing
    LaunchedEffect(hudVisible, isPlaying, showAudioDialog, showSubtitleDialog, showSpeed, showQuality, hudInteractionTick, isScrubbing) {
        if (hudVisible && isPlaying && !showAudioDialog && !showSubtitleDialog && !showSpeed && !showQuality && !isScrubbing) {
            delay(5_000L)
            hudVisible = false
        }
    }

    // Transfer D-pad focus reliably when HUD visibility or track picker dialogs change
    LaunchedEffect(hudVisible, showAudioDialog, showSubtitleDialog, showSpeed, showQuality) {
        if (!showAudioDialog && !showSubtitleDialog && !showSpeed && !showQuality) {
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
        if (isScrubbing) {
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
                canFocus = !hudVisible && !showAudioDialog && !showSubtitleDialog
            }
            .focusable()
            .onPreviewKeyEvent { ev ->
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
                        if (!hudVisible) {
                            seekBySafe(-10_000L)
                            hudVisible = true
                            true
                        } else false
                    }
                    KeyEvent.KEYCODE_DPAD_RIGHT -> {
                        if (!hudVisible) {
                            seekBySafe(10_000L)
                            hudVisible = true
                            true
                        } else false
                    }
                    KeyEvent.KEYCODE_MEDIA_REWIND -> {
                        seekBySafe(-10_000L)
                        hudVisible = true
                        true
                    }
                    KeyEvent.KEYCODE_MEDIA_FAST_FORWARD -> {
                        seekBySafe(10_000L)
                        hudVisible = true
                        true
                    }
                    KeyEvent.KEYCODE_MEDIA_PLAY -> { player.play(); true }
                    KeyEvent.KEYCODE_MEDIA_PAUSE -> { player.pause(); hudVisible = true; true }
                    KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE, KeyEvent.KEYCODE_SPACE -> {
                        if (ev.nativeKeyEvent.repeatCount > 0) return@onPreviewKeyEvent true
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
            .focusable()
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
                    layoutParams = ViewGroup.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        ViewGroup.LayoutParams.MATCH_PARENT,
                    )
                }
            },
            modifier = Modifier.fillMaxSize(),
        )

        if (playbackError != null) {
            Box(
                modifier = Modifier
                    .align(Alignment.Center)
                    .padding(32.dp)
                    .clip(RoundedCornerShape(12.dp))
                    .background(Color.Black.copy(alpha = 0.85f))
                    .border(1.dp, p.danger.copy(alpha = 0.7f), RoundedCornerShape(12.dp))
                    .padding(horizontal = 20.dp, vertical = 14.dp),
            ) {
                Text(
                    text = playbackError!!,
                    color = Color.White,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.Medium,
                )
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
                // Top Bar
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

                // Bottom YouTube-style Timeline Scrub Bar & Controls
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
                                fontSize = 11.sp,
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
                                    right = speedFocus
                                },
                            compact = true,
                        )
                        if (extractTracks(tracksSnapshot, C.TRACK_TYPE_VIDEO).size > 1) {
                            TvSecondaryButton("Quality", {
                                hudInteractionTick++
                                showQuality = true
                            }, compact = true)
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
            TrackPickerDialog(
                title = "Subtitles",
                options = extractTracks(tracksSnapshot, C.TRACK_TYPE_TEXT),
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

private fun formatAudioMeta(fmt: androidx.media3.common.Format): String? {
    val ch = when (fmt.channelCount) {
        1 -> "Mono"
        2 -> "Stereo"
        6 -> "5.1"
        8 -> "7.1"
        else -> if (fmt.channelCount > 0) "${fmt.channelCount}ch" else null
    }
    val codec = when (fmt.sampleMimeType?.lowercase(Locale.ROOT)) {
        "audio/eac3", "audio/eac3-joc" -> "EAC3"
        "audio/ac3" -> "AC3"
        "audio/mp4a-latm" -> "AAC"
        "audio/vnd.dts", "audio/vnd.dts.hd" -> "DTS"
        "audio/opus" -> "Opus"
        "audio/flac" -> "FLAC"
        "audio/mpeg" -> "MP3"
        else -> fmt.codecs?.substringBefore('.')?.uppercase(Locale.US)?.takeIf { it.isNotBlank() }
    }
    return listOfNotNull(ch, codec).joinToString(" ").takeIf { it.isNotBlank() }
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
            val meta = if (trackType == C.TRACK_TYPE_AUDIO) formatAudioMeta(fmt) else null
            val parts = buildList {
                if (trackType == C.TRACK_TYPE_VIDEO && fmt.height > 0) add("${fmt.height}p")
                if (langName != null) add(langName)
                if (trackTitle != null && !trackTitle.equals(langName, ignoreCase = true)) add(trackTitle)
                if (meta != null) add(meta)
            }
            val label = parts.joinToString(" · ").ifBlank { "Track ${result.size + 1}" }
            result.add(
                TrackOption(
                    label = label,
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
private fun TrackPickerDialog(
    title: String,
    options: List<TrackOption>,
    onSelect: (TrackOption) -> Unit,
    onDisable: (() -> Unit)?,
    onDismiss: () -> Unit,
    resetLabel: String = "Off",
) {
    TvSidePanel(title, onDismiss) { first ->
        if (onDisable != null) TvActionButton(resetLabel, onDisable, first, primary = options.none { it.selected })
        if (options.isEmpty() && onDisable == null) {
            TvSecondaryButton("No tracks available", onDismiss, first)
        }
        options.forEachIndexed { i, opt ->
            TvActionButton(opt.label, { onSelect(opt) },
                if (i == 0 && onDisable == null) first else Modifier.fillMaxWidth(), primary = opt.selected)
        }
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
        // Floating YouTube-style timestamp preview pill when focused or scrubbing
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
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Bold,
                        fontFamily = FontFamily.Monospace,
                        maxLines = 1,
                    )
                }
            }
        }

        // Interactive track + buffered bar + glowing scrubber thumb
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
                        KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_ENTER -> {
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
            // Base track
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(trackHeight)
                    .clip(RoundedCornerShape(999.dp))
                    .background(Color.White.copy(alpha = 0.24f)),
            ) {
                // Buffered track
                Box(
                    modifier = Modifier
                        .fillMaxWidth(bufferedFraction)
                        .fillMaxHeight()
                        .background(Color.White.copy(alpha = 0.42f)),
                )
                // Played / Scrubbed track
                Box(
                    modifier = Modifier
                        .fillMaxWidth(fraction)
                        .fillMaxHeight()
                        .background(accentColor),
                )
            }

            // Thumb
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
