package com.tgpowersuite.app.tv.player

import android.content.Context
import android.graphics.Color
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.util.TypedValue
import android.view.Gravity
import android.view.ViewGroup
import android.widget.FrameLayout
import androidx.annotation.OptIn
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.PlaybackParameters
import androidx.media3.common.Player
import androidx.media3.common.TrackSelectionOverride
import androidx.media3.common.Tracks
import androidx.media3.common.VideoSize
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.session.MediaSession
import androidx.media3.ui.AspectRatioFrameLayout
import androidx.media3.ui.CaptionStyleCompat
import androidx.media3.ui.PlayerView
import com.tgpowersuite.app.data.CredentialStore

/**
 * In-app playback engine powered by AndroidX Media3 ExoPlayer.
 * Automatically passes X-Core-Token (for localhost RustCoreBridge) or Authorization Bearer headers.
 */
@OptIn(UnstableApi::class)
class ExoPlayerEngine(
    private val context: Context
) : PlayerEngine {

    override val engineName: String = CredentialStore.TV_ENGINE_EXOPLAYER
    override val engineBadge: String = "Exo"
    override var listener: PlayerEngineListener? = null

    private val mainHandler = Handler(Looper.getMainLooper())
    private var container: FrameLayout? = null
    private var playerView: PlayerView? = null
    private var exoPlayer: ExoPlayer? = null
    private var mediaSession: MediaSession? = null
    private var currentTracks: Tracks = Tracks.EMPTY
    private var pendingStartPosMs: Long = 0L
    private var currentDecoderMode: DecoderMode = DecoderMode.HW_PLUS
    private var currentSpeed: Float = 1.0f
    private var currentAspect: AspectRatioMode = AspectRatioMode.ORIGINAL
    private var lastUrl: String = ""
    private var lastToken: String? = null
    private var isReleased = false

    private val positionPoller = object : Runnable {
        override fun run() {
            val p = exoPlayer
            if (!isReleased && p != null) {
                val pos = p.currentPosition.coerceAtLeast(0L)
                val dur = p.duration.takeIf { it != C.TIME_UNSET && it > 0L } ?: 0L
                val buf = p.bufferedPosition.coerceAtLeast(0L)
                listener?.onPositionChanged(pos, dur, buf)
                if (p.isPlaying) {
                    mainHandler.postDelayed(this, 500L)
                }
            }
        }
    }

    override fun attach(container: FrameLayout) {
        this.container = container
        container.removeAllViews()
        val pv = PlayerView(context).apply {
            useController = false
            keepScreenOn = true
            layoutParams = FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT,
                Gravity.CENTER
            )
            resizeMode = mapResizeMode(currentAspect)
        }
        playerView = pv
        container.addView(pv)
        buildPlayer(lastUrl, lastToken)
    }

    private fun buildPlayer(url: String, authToken: String?) {
        playerView?.player = null
        mediaSession?.release()
        mediaSession = null
        exoPlayer?.release()
        exoPlayer = null

        val renderersFactory = DefaultRenderersFactory(context).apply {
            setExtensionRendererMode(
                if (currentDecoderMode == DecoderMode.SW) {
                    DefaultRenderersFactory.EXTENSION_RENDERER_MODE_OFF
                } else {
                    DefaultRenderersFactory.EXTENSION_RENDERER_MODE_ON
                }
            )
            setEnableDecoderFallback(true)
        }

        val httpFactory = DefaultHttpDataSource.Factory()
            .setAllowCrossProtocolRedirects(false)
            .setConnectTimeoutMs(15_000)
            .setReadTimeoutMs(30_000)
            .setUserAgent("tpotg-android-tv/1.0")

        val headers = StreamAuthHeaders.buildHeaderMap(url, authToken)
        if (headers.isNotEmpty()) {
            httpFactory.setDefaultRequestProperties(headers)
        }

        val mediaSourceFactory = DefaultMediaSourceFactory(httpFactory)
        val audioAttributes = AudioAttributes.Builder()
            .setUsage(C.USAGE_MEDIA)
            .setContentType(C.AUDIO_CONTENT_TYPE_MOVIE)
            .build()

        val player = ExoPlayer.Builder(context, renderersFactory)
            .setAudioAttributes(audioAttributes,  true)
            .setMediaSourceFactory(mediaSourceFactory)
            .build()

        player.addListener(object : Player.Listener {
            override fun onPlaybackStateChanged(playbackState: Int) {
                val mapped = when (playbackState) {
                    Player.STATE_IDLE -> PlaybackState.IDLE
                    Player.STATE_BUFFERING -> PlaybackState.BUFFERING
                    Player.STATE_READY -> PlaybackState.READY
                    Player.STATE_ENDED -> PlaybackState.ENDED
                    else -> PlaybackState.IDLE
                }
                listener?.onStateChanged(mapped)
                if (playbackState == Player.STATE_READY) {
                    startPoller()
                }
            }

            override fun onIsPlayingChanged(isPlaying: Boolean) {
                if (isPlaying) startPoller() else stopPoller()
                val pos = player.currentPosition.coerceAtLeast(0L)
                val dur = player.duration.takeIf { it != C.TIME_UNSET && it > 0L } ?: 0L
                listener?.onPositionChanged(pos, dur, player.bufferedPosition.coerceAtLeast(0L))
            }

            override fun onVideoSizeChanged(videoSize: VideoSize) {
                if (videoSize.width > 0 && videoSize.height > 0) {
                    listener?.onVideoSizeChanged(videoSize.width, videoSize.height)
                }
            }

            override fun onRenderedFirstFrame() {
                listener?.onFirstFrameRendered()
            }

            override fun onTracksChanged(tracks: Tracks) {
                currentTracks = tracks
                listener?.onTracksChanged()
            }

            override fun onPlayerError(error: PlaybackException) {
                Log.e(TAG, "ExoPlayer error: ${error.errorCodeName} ${error.message}", error)
                listener?.onStateChanged(PlaybackState.ERROR)
                listener?.onError(error.localizedMessage ?: error.errorCodeName, fatal = true)
            }
        })

        player.playbackParameters = PlaybackParameters(currentSpeed)
        exoPlayer = player
        mediaSession = runCatching {
            MediaSession.Builder(context, player)
                .setId("ExoPlayerEngine-${System.identityHashCode(player)}")
                .build()
        }.getOrNull()
        playerView?.player = player
    }

    override fun load(url: String, authToken: String?, startPositionMs: Long) {
        lastUrl = url
        lastToken = authToken
        pendingStartPosMs = startPositionMs.coerceAtLeast(0L)

        buildPlayer(url, authToken)

        val player = exoPlayer ?: return
        val mediaItem = MediaItem.fromUri(url)
        player.setMediaItem(mediaItem)
        if (pendingStartPosMs > 0L) {
            player.seekTo(pendingStartPosMs)
        }
        player.playWhenReady = true
        player.prepare()
        listener?.onStateChanged(PlaybackState.BUFFERING)
    }

    override fun play() {
        exoPlayer?.play()
    }

    override fun pause() {
        exoPlayer?.pause()
    }

    override fun togglePlayPause() {
        val p = exoPlayer ?: return
        if (p.isPlaying) p.pause() else p.play()
    }

    override fun isPlaying(): Boolean = exoPlayer?.isPlaying == true

    override fun seekTo(positionMs: Long) {
        val p = exoPlayer ?: return
        val dur = p.duration.takeIf { it != C.TIME_UNSET && it > 0L } ?: Long.MAX_VALUE
        p.seekTo(positionMs.coerceIn(0L, dur))
        listener?.onPositionChanged(
            p.currentPosition.coerceAtLeast(0L),
            p.duration.takeIf { it != C.TIME_UNSET && it > 0L } ?: 0L,
            p.bufferedPosition.coerceAtLeast(0L)
        )
    }

    override fun seekBy(deltaMs: Long) {
        seekTo(getCurrentPositionMs() + deltaMs)
    }

    override fun getCurrentPositionMs(): Long = exoPlayer?.currentPosition?.coerceAtLeast(0L) ?: 0L

    override fun getDurationMs(): Long =
        exoPlayer?.duration?.takeIf { it != C.TIME_UNSET && it > 0L } ?: 0L

    override fun getAudioTracks(): List<TrackInfo> = extractTracks(C.TRACK_TYPE_AUDIO, includeOff = false)

    override fun selectAudioTrack(id: String) {
        selectTrackById(C.TRACK_TYPE_AUDIO, id)
    }

    override fun getSubtitleTracks(): List<TrackInfo> = extractTracks(C.TRACK_TYPE_TEXT, includeOff = true)

    override fun selectSubtitleTrack(id: String) {
        val p = exoPlayer ?: return
        if (id == "no") {
            p.trackSelectionParameters = p.trackSelectionParameters.buildUpon()
                .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true)
                .build()
            return
        }
        p.trackSelectionParameters = p.trackSelectionParameters.buildUpon()
            .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false)
            .build()
        selectTrackById(C.TRACK_TYPE_TEXT, id)
    }

    private fun extractTracks(trackType: Int, includeOff: Boolean): List<TrackInfo> {
        val result = mutableListOf<TrackInfo>()
        var anySelected = false
        for ((gIdx, group) in currentTracks.groups.withIndex()) {
            if (group.type != trackType) continue
            for (tIdx in 0 until group.length) {
                val format = group.getTrackFormat(tIdx)
                val selected = group.isTrackSelected(tIdx)
                if (selected) anySelected = true
                val label = buildString {
                    format.label?.takeIf { it.isNotBlank() }?.let { append(it) }
                    format.language?.takeIf { it.isNotBlank() }?.let {
                        if (isNotEmpty()) append(" · ")
                        append(it.uppercase())
                    }
                    if (isEmpty()) {
                        append(if (trackType == C.TRACK_TYPE_AUDIO) "Audio ${result.size + 1}" else "Subtitle ${result.size + 1}")
                    }
                }
                val detail = format.sampleMimeType?.substringAfter('/')?.uppercase().orEmpty()
                result.add(
                    TrackInfo(
                        id = "$gIdx:$tIdx",
                        label = label,
                        detail = detail,
                        isSelected = selected
                    )
                )
            }
        }
        if (includeOff) {
            result.add(0, TrackInfo(id = "no", label = "Disabled", isSelected = !anySelected))
        }
        return result
    }

    private fun selectTrackById(trackType: Int, id: String) {
        val p = exoPlayer ?: return
        val parts = id.split(":")
        if (parts.size != 2) return
        val gIdx = parts[0].toIntOrNull() ?: return
        val tIdx = parts[1].toIntOrNull() ?: return
        val group = currentTracks.groups.getOrNull(gIdx) ?: return
        if (group.type != trackType) return
        p.trackSelectionParameters = p.trackSelectionParameters.buildUpon()
            .setOverrideForType(TrackSelectionOverride(group.mediaTrackGroup, listOf(tIdx)))
            .build()
    }

    override fun setDecoderMode(mode: DecoderMode) {
        currentDecoderMode = mode
        val curPos = getCurrentPositionMs()
        if (lastUrl.isNotBlank() && exoPlayer != null) {
            load(lastUrl, lastToken, curPos)
        }
    }

    override fun setPlaybackSpeed(speed: Float) {
        currentSpeed = speed.coerceIn(0.25f, 3.0f)
        exoPlayer?.playbackParameters = PlaybackParameters(currentSpeed)
    }

    override fun setAspectRatio(mode: AspectRatioMode) {
        currentAspect = mode
        playerView?.resizeMode = mapResizeMode(mode)
    }

    override fun setSubtitleStyle(sizeSp: Int, textColorHex: String, bgColorHex: String) {
        val sv = playerView?.subtitleView ?: return
        val textColor = runCatching { Color.parseColor(textColorHex) }.getOrDefault(Color.WHITE)
        val bgColor = runCatching { Color.parseColor(bgColorHex) }.getOrDefault(Color.parseColor("#80081012"))
        val style = CaptionStyleCompat(
            textColor,
            bgColor,
            Color.TRANSPARENT,
            CaptionStyleCompat.EDGE_TYPE_DROP_SHADOW,
            Color.BLACK,
            null
        )
        sv.setStyle(style)
        sv.setFixedTextSize(TypedValue.COMPLEX_UNIT_SP, sizeSp.coerceIn(14, 48).toFloat())
    }

    private fun mapResizeMode(mode: AspectRatioMode): Int = when (mode) {
        AspectRatioMode.FIT -> AspectRatioFrameLayout.RESIZE_MODE_FIT
        AspectRatioMode.FILL -> AspectRatioFrameLayout.RESIZE_MODE_ZOOM
        AspectRatioMode.RATIO_16_9 -> AspectRatioFrameLayout.RESIZE_MODE_FIXED_WIDTH
        AspectRatioMode.RATIO_4_3 -> AspectRatioFrameLayout.RESIZE_MODE_FIT
        AspectRatioMode.ORIGINAL -> AspectRatioFrameLayout.RESIZE_MODE_FILL
    }

    private fun startPoller() {
        mainHandler.removeCallbacks(positionPoller)
        mainHandler.post(positionPoller)
    }

    private fun stopPoller() {
        mainHandler.removeCallbacks(positionPoller)
    }

    override fun release() {
        if (isReleased) return
        isReleased = true
        listener = null
        stopPoller()
        mainHandler.removeCallbacksAndMessages(null)
        currentTracks = Tracks.EMPTY
        playerView?.player = null
        mediaSession?.release()
        mediaSession = null
        exoPlayer?.release()
        exoPlayer = null
        playerView = null
        container?.removeAllViews()
        container = null
        Log.i(TAG, "ExoPlayer released cleanly")
    }

    companion object {
        private const val TAG = "ExoPlayerEngine"
    }
}
