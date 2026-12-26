package com.tgpowersuite.app.tv.player

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.Gravity
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.ViewGroup
import android.widget.FrameLayout
import com.tgpowersuite.app.data.CredentialStore
import dev.jdtech.mpv.MPVLib
import org.json.JSONArray
import java.util.Locale

/**
 * Primary TV video engine backed by prebuilt `dev.jdtech.mpv:libmpv:0.5.1`.
 * Passes `X-Core-Token` (localhost RustCoreBridge) or `Authorization: Bearer` headers via mpv.
 * Fails gracefully if the native library cannot load so MpvNovaPlayerActivity can fall back.
 */
class LibMpvEngine(
    private val context: Context
) : PlayerEngine, SurfaceHolder.Callback, MPVLib.EventObserver {

    override val engineName: String = CredentialStore.TV_ENGINE_LIBMPV
    override val engineBadge: String = "mpv"
    override var listener: PlayerEngineListener? = null

    private val mainHandler = Handler(Looper.getMainLooper())
    private var container: FrameLayout? = null
    private var surfaceView: SurfaceView? = null
    private var isInitialized = false
    private var isReleased = false
    private var isSurfaceReady = false
    private var isPaused = false
    private var currentState: PlaybackState = PlaybackState.IDLE
    private var pendingLoad: PendingLoad? = null
    private var currentDecoderMode: DecoderMode = DecoderMode.HW_PLUS
    private var currentSpeed: Float = 1.0f
    private var currentAspect: AspectRatioMode = AspectRatioMode.ORIGINAL
    private var currentSubSizeSp: Int = CredentialStore.DEFAULT_TV_SUBTITLE_SIZE_SP
    private var currentSubColorHex: String = "#F1FAF6"
    private var currentSubBgHex: String = "#80081012"

    private var lastPosMs: Long = 0L
    private var lastDurationMs: Long = 0L
    private var firstFrameReported = false

    private val audioManager: AudioManager? =
        context.applicationContext.getSystemService(Context.AUDIO_SERVICE) as? AudioManager
    private var audioFocusRequest: AudioFocusRequest? = null
    private var hasAudioFocus = false
    private var pausedByAudioFocus = false
    private var isDucked = false
    private var savedVolume: Double? = null

    private val audioFocusListener = AudioManager.OnAudioFocusChangeListener { focusChange ->
        mainHandler.post {
            if (isReleased) return@post
            when (focusChange) {
                AudioManager.AUDIOFOCUS_LOSS -> {
                    hasAudioFocus = false
                    pausedByAudioFocus = false
                    if (!isPaused) {
                        pauseInternal()
                    }
                }
                AudioManager.AUDIOFOCUS_LOSS_TRANSIENT -> {
                    if (!isPaused) {
                        pausedByAudioFocus = true
                        pauseInternal()
                    }
                }
                AudioManager.AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK -> {
                    if (!isDucked && isInitialized) {
                        val currentVol = runCatching { MPVLib.getPropertyDouble("volume") ?: 100.0 }
                            .getOrDefault(100.0)
                        savedVolume = currentVol
                        isDucked = true
                        runCatching { MPVLib.setPropertyDouble("volume", (currentVol * DUCK_FACTOR).coerceAtLeast(10.0)) }
                    }
                }
                AudioManager.AUDIOFOCUS_GAIN -> {
                    hasAudioFocus = true
                    if (isDucked && isInitialized) {
                        val restore = savedVolume ?: 100.0
                        isDucked = false
                        savedVolume = null
                        runCatching { MPVLib.setPropertyDouble("volume", restore) }
                    }
                    if (pausedByAudioFocus) {
                        pausedByAudioFocus = false
                        playInternal()
                    }
                }
            }
        }
    }

    private data class PendingLoad(
        val url: String,
        val authToken: String?,
        val startPositionMs: Long
    )

    private val positionPoller = object : Runnable {
        override fun run() {
            if (!isReleased && isInitialized) {
                runCatching {
                    val posSec = MPVLib.getPropertyDouble("time-pos") ?: 0.0
                    val durSec = MPVLib.getPropertyDouble("duration") ?: 0.0
                    if (posSec >= 0.0) lastPosMs = (posSec * 1000.0).toLong()
                    if (durSec > 0.0) lastDurationMs = (durSec * 1000.0).toLong()
                    listener?.onPositionChanged(lastPosMs, lastDurationMs)
                }
                if (!isPaused) {
                    mainHandler.postDelayed(this, 500L)
                }
            }
        }
    }

    private fun emitState(state: PlaybackState) {
        currentState = state
        listener?.onStateChanged(state)
    }

    override fun attach(container: FrameLayout) {
        this.container = container
        container.removeAllViews()

        if (!initializeMpv()) {
            emitState(PlaybackState.ERROR)
            listener?.onError("libmpv failed to initialize on this device", fatal = true)
            return
        }

        val sv = SurfaceView(context).apply {
            keepScreenOn = true
            layoutParams = FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT,
                Gravity.CENTER
            )
            holder.addCallback(this@LibMpvEngine)
        }
        surfaceView = sv
        container.addView(sv)
    }

    private fun initializeMpv(): Boolean {
        if (isInitialized) return true
        return try {
            val appCtx = context.applicationContext
            MPVLib.create(appCtx)

            val configDir = appCtx.filesDir.absolutePath
            MPVLib.setOptionString("config", "yes")
            MPVLib.setOptionString("config-dir", configDir)
            MPVLib.setOptionString("vo", "gpu")
            MPVLib.setOptionString("gpu-context", "android")
            MPVLib.setOptionString("opengl-es", "yes")
            MPVLib.setOptionString("hwdec", mapHwdec(currentDecoderMode))
            MPVLib.setOptionString("hwdec-codecs", "h264,hevc,mpeg4,mpeg2video,vp8,vp9,av1")
            MPVLib.setOptionString("ao", "audiotrack,opensles")
            MPVLib.setOptionString("keep-open", "yes")
            MPVLib.setOptionString("force-window", "no")
            MPVLib.setOptionString("idle", "yes")
            MPVLib.setOptionString("tls-verify", "yes")
            MPVLib.setOptionString("cache", "yes")
            MPVLib.setOptionString("demuxer-max-bytes", "64MiB")
            MPVLib.setOptionString("demuxer-max-back-bytes", "32MiB")

            applySubtitleOptions()

            MPVLib.init()
            MPVLib.addObserver(this)
            MPVLib.observeProperty("pause", MPVLib.MPV_FORMAT_FLAG)
            MPVLib.observeProperty("paused-for-cache", MPVLib.MPV_FORMAT_FLAG)
            MPVLib.observeProperty("eof-reached", MPVLib.MPV_FORMAT_FLAG)
            MPVLib.observeProperty("video-params/w", MPVLib.MPV_FORMAT_INT64)
            MPVLib.observeProperty("video-params/h", MPVLib.MPV_FORMAT_INT64)
            MPVLib.observeProperty("track-list/count", MPVLib.MPV_FORMAT_INT64)

            isInitialized = true
            true
        } catch (t: Throwable) {
            Log.e(TAG, "libmpv initialization failed: ${t.message}", t)
            isInitialized = false
            false
        }
    }

    private fun applySubtitleOptions() {
        runCatching {
            val mpvFontSize = (currentSubSizeSp * 2.2f).toInt().coerceIn(28, 110)
            MPVLib.setOptionString("sub-font-size", mpvFontSize.toString())
            MPVLib.setOptionString("sub-color", currentSubColorHex)
            MPVLib.setOptionString("sub-back-color", currentSubBgHex)
            MPVLib.setOptionString("sub-border-size", "2")
        }
    }

    override fun load(url: String, authToken: String?, startPositionMs: Long) {
        if (!isInitialized) {
            pendingLoad = PendingLoad(url, authToken, startPositionMs)
            return
        }
        if (!isSurfaceReady) {
            pendingLoad = PendingLoad(url, authToken, startPositionMs)
            emitState(PlaybackState.BUFFERING)
            return
        }

        pendingLoad = null
        emitState(PlaybackState.BUFFERING)

        runCatching {
            val headers = StreamAuthHeaders.buildHeaderMap(url, authToken)
            if (headers.isNotEmpty()) {
                val fieldValue = headers.entries.joinToString(",") { "${it.key}: ${it.value}" }
                MPVLib.setPropertyString("http-header-fields", fieldValue)
            } else {
                MPVLib.setPropertyString("http-header-fields", "")
            }

            if (startPositionMs > 1_000L) {
                val sec = startPositionMs / 1000.0
                MPVLib.setOptionString("start", String.format(Locale.US, "%.3f", sec))
            } else {
                MPVLib.setOptionString("start", "none")
            }

            firstFrameReported = false
            MPVLib.setPropertyDouble("speed", currentSpeed.toDouble())
            applyAspectRatioProperty(currentAspect)
            requestAudioFocus()
            MPVLib.command(arrayOf("loadfile", url, "replace"))
            MPVLib.setPropertyBoolean("pause", false)
            isPaused = false
            pausedByAudioFocus = false
            startPoller()
        }.onFailure { t ->
            Log.e(TAG, "Failed to load URL in libmpv: ${t.message}", t)
            emitState(PlaybackState.ERROR)
            listener?.onError(t.message ?: "libmpv load failed", fatal = true)
        }
    }

    override fun surfaceCreated(holder: SurfaceHolder) {
        if (!isInitialized || isReleased) return
        runCatching {
            MPVLib.attachSurface(holder.surface)
            MPVLib.setPropertyString("force-window", "yes")
            MPVLib.setPropertyString("vo", "gpu")
            isSurfaceReady = true
            pendingLoad?.let { load(it.url, it.authToken, it.startPositionMs) }
        }.onFailure { t ->
            Log.e(TAG, "attachSurface failed: ${t.message}", t)
            listener?.onError("libmpv surface error: ${t.message}", fatal = true)
        }
    }

    override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {
        if (!isInitialized || isReleased) return
        if (width > 0 && height > 0) {
            runCatching {
                MPVLib.setPropertyString("android-surface-size", "${width}x$height")
            }
        }
    }

    override fun surfaceDestroyed(holder: SurfaceHolder) {
        isSurfaceReady = false
        if (!isInitialized || isReleased) return
        runCatching {
            MPVLib.setPropertyString("vo", "null")
            MPVLib.setPropertyString("force-window", "no")
            MPVLib.detachSurface()
        }
    }

    override fun play() {
        if (!isInitialized) return
        pausedByAudioFocus = false
        requestAudioFocus()
        playInternal()
    }

    private fun playInternal() {
        if (!isInitialized) return
        runCatching { MPVLib.setPropertyBoolean("pause", false) }
        isPaused = false
        startPoller()
    }

    override fun pause() {
        if (!isInitialized) return
        pausedByAudioFocus = false
        abandonAudioFocus()
        pauseInternal()
    }

    private fun pauseInternal() {
        if (!isInitialized) return
        runCatching { MPVLib.setPropertyBoolean("pause", true) }
        isPaused = true
        stopPoller()
    }

    @Suppress("DEPRECATION")
    private fun requestAudioFocus() {
        val am = audioManager ?: return
        if (hasAudioFocus) return
        val result = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val req = audioFocusRequest ?: AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_MOVIE)
                        .build()
                )
                .setWillPauseWhenDucked(false)
                .setOnAudioFocusChangeListener(audioFocusListener, mainHandler)
                .build()
                .also { audioFocusRequest = it }
            am.requestAudioFocus(req)
        } else {
            am.requestAudioFocus(audioFocusListener, AudioManager.STREAM_MUSIC, AudioManager.AUDIOFOCUS_GAIN)
        }
        hasAudioFocus = result == AudioManager.AUDIOFOCUS_REQUEST_GRANTED
    }

    @Suppress("DEPRECATION")
    private fun abandonAudioFocus() {
        val am = audioManager ?: return
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            audioFocusRequest?.let { runCatching { am.abandonAudioFocusRequest(it) } }
        } else {
            runCatching { am.abandonAudioFocus(audioFocusListener) }
        }
        hasAudioFocus = false
    }

    override fun togglePlayPause() {
        if (isPaused) play() else pause()
    }

    override fun isPlaying(): Boolean = isInitialized && !isPaused

    override fun seekTo(positionMs: Long) {
        if (!isInitialized) return
        val clamped = positionMs.coerceAtLeast(0L)
        val sec = clamped / 1000.0
        val secStr = String.format(Locale.US, "%.3f", sec)
        runCatching { MPVLib.command(arrayOf("seek", secStr, "absolute")) }
        Log.d(TAG, "seekTo: posMs=$clamped -> sec=$secStr")
        lastPosMs = clamped
        listener?.onPositionChanged(lastPosMs, lastDurationMs)
    }

    override fun seekBy(deltaMs: Long) {
        if (!isInitialized) return
        val sec = deltaMs / 1000.0
        val secStr = String.format(Locale.US, "%.3f", sec)
        runCatching { MPVLib.command(arrayOf("seek", secStr, "relative")) }
        Log.d(TAG, "seekBy: deltaMs=$deltaMs -> sec=$secStr")
        lastPosMs = (lastPosMs + deltaMs).coerceIn(0L, if (lastDurationMs > 0L) lastDurationMs else Long.MAX_VALUE)
        listener?.onPositionChanged(lastPosMs, lastDurationMs)
    }

    override fun getCurrentPositionMs(): Long = lastPosMs

    override fun getDurationMs(): Long = lastDurationMs

    override fun getAudioTracks(): List<TrackInfo> = parseTracks("audio", includeOff = false)

    override fun selectAudioTrack(id: String) {
        if (!isInitialized) return
        runCatching { MPVLib.setPropertyString("aid", id) }
        listener?.onTracksChanged()
    }

    override fun getSubtitleTracks(): List<TrackInfo> = parseTracks("sub", includeOff = true)

    override fun selectSubtitleTrack(id: String) {
        if (!isInitialized) return
        runCatching { MPVLib.setPropertyString("sid", id) }
        listener?.onTracksChanged()
    }

    private fun parseTracks(type: String, includeOff: Boolean): List<TrackInfo> {
        if (!isInitialized) return emptyList()
        val result = mutableListOf<TrackInfo>()
        var anySelected = false
        runCatching {
            val raw = MPVLib.getPropertyString("track-list") ?: "[]"
            val arr = JSONArray(raw)
            for (i in 0 until arr.length()) {
                val obj = arr.optJSONObject(i) ?: continue
                if (obj.optString("type") != type) continue
                val id = obj.optInt("id", -1)
                if (id < 0) continue
                val selected = obj.optBoolean("selected", false)
                if (selected) anySelected = true
                val title = obj.optString("title", "").trim()
                val lang = obj.optString("lang", "").trim()
                val codec = obj.optString("codec", "").trim().uppercase()
                val label = buildString {
                    if (title.isNotEmpty()) append(title)
                    if (lang.isNotEmpty()) {
                        if (isNotEmpty()) append(" · ")
                        append(lang.uppercase())
                    }
                    if (isEmpty()) {
                        append(if (type == "audio") "Audio #$id" else "Subtitle #$id")
                    }
                }
                result.add(TrackInfo(id = id.toString(), label = label, detail = codec, isSelected = selected))
            }
        }
        if (includeOff) {
            result.add(0, TrackInfo(id = "no", label = "Disabled", isSelected = !anySelected))
        }
        return result
    }

    override fun setDecoderMode(mode: DecoderMode) {
        currentDecoderMode = mode
        if (!isInitialized) return
        runCatching { MPVLib.setPropertyString("hwdec", mapHwdec(mode)) }
    }

    override fun setPlaybackSpeed(speed: Float) {
        currentSpeed = speed.coerceIn(0.25f, 3.0f)
        if (!isInitialized) return
        runCatching { MPVLib.setPropertyDouble("speed", currentSpeed.toDouble()) }
    }

    override fun setAspectRatio(mode: AspectRatioMode) {
        currentAspect = mode
        if (!isInitialized) return
        applyAspectRatioProperty(mode)
    }

    private fun applyAspectRatioProperty(mode: AspectRatioMode) {
        runCatching {
            when (mode) {
                AspectRatioMode.FIT -> {
                    MPVLib.setPropertyString("keepaspect", "yes")
                    MPVLib.setPropertyDouble("panscan", 0.0)
                    MPVLib.setPropertyString("video-aspect-override", "no")
                }
                AspectRatioMode.FILL -> {
                    MPVLib.setPropertyString("keepaspect", "yes")
                    MPVLib.setPropertyDouble("panscan", 1.0)
                    MPVLib.setPropertyString("video-aspect-override", "no")
                }
                AspectRatioMode.RATIO_16_9 -> {
                    MPVLib.setPropertyString("keepaspect", "yes")
                    MPVLib.setPropertyDouble("panscan", 0.0)
                    MPVLib.setPropertyString("video-aspect-override", "16:9")
                }
                AspectRatioMode.RATIO_4_3 -> {
                    MPVLib.setPropertyString("keepaspect", "yes")
                    MPVLib.setPropertyDouble("panscan", 0.0)
                    MPVLib.setPropertyString("video-aspect-override", "4:3")
                }
                AspectRatioMode.ORIGINAL -> {
                    MPVLib.setPropertyString("keepaspect", "no")
                    MPVLib.setPropertyDouble("panscan", 0.0)
                    MPVLib.setPropertyString("video-aspect-override", "no")
                }
            }
        }
    }

    override fun setSubtitleStyle(sizeSp: Int, textColorHex: String, bgColorHex: String) {
        currentSubSizeSp = sizeSp.coerceIn(14, 48)
        currentSubColorHex = textColorHex
        currentSubBgHex = bgColorHex
        if (!isInitialized) return
        runCatching {
            val mpvFontSize = (currentSubSizeSp * 2.2f).toInt().coerceIn(28, 110)
            MPVLib.setPropertyInt("sub-font-size", mpvFontSize)
            MPVLib.setPropertyString("sub-color", currentSubColorHex)
            MPVLib.setPropertyString("sub-back-color", currentSubBgHex)
        }
    }

    private fun mapHwdec(mode: DecoderMode): String = when (mode) {
        DecoderMode.HW -> "mediacodec-copy"
        DecoderMode.HW_PLUS -> if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) "mediacodec" else "mediacodec-copy"
        DecoderMode.SW -> "no"
    }

    override fun eventProperty(property: String) {}

    override fun eventProperty(property: String, value: Long) {
        // mpv callbacks arrive off the main thread
        mainHandler.post {
            if (isReleased) return@post
            when (property) {
                "video-params/w", "video-params/h" -> {
                    val w = runCatching { MPVLib.getPropertyInt("video-params/w") ?: 0 }.getOrDefault(0)
                    val h = runCatching { MPVLib.getPropertyInt("video-params/h") ?: 0 }.getOrDefault(0)
                    if (w > 0 && h > 0) listener?.onVideoSizeChanged(w, h)
                }
                "track-list/count" -> listener?.onTracksChanged()
            }
        }
    }

    override fun eventProperty(property: String, value: Double) {}

    override fun eventProperty(property: String, value: Boolean) {
        mainHandler.post {
            if (isReleased) return@post
            when (property) {
                "pause" -> {
                    isPaused = value
                    if (value) stopPoller() else startPoller()
                    if (currentState != PlaybackState.BUFFERING &&
                        currentState != PlaybackState.ERROR &&
                        currentState != PlaybackState.ENDED
                    ) {
                        emitState(PlaybackState.READY)
                    }
                }
                "paused-for-cache" -> {
                    emitState(if (value) PlaybackState.BUFFERING else PlaybackState.READY)
                }
                "eof-reached" -> {
                    if (value) {
                        isPaused = true
                        pausedByAudioFocus = false
                        abandonAudioFocus()
                        stopPoller()
                        emitState(PlaybackState.ENDED)
                    }
                }
            }
        }
    }

    override fun eventProperty(property: String, value: String) {}

    override fun event(eventId: Int) {
        mainHandler.post {
            if (isReleased) return@post
            when (eventId) {
                MPVLib.MPV_EVENT_FILE_LOADED -> {
                    emitState(PlaybackState.READY)
                    listener?.onTracksChanged()
                }
                MPVLib.MPV_EVENT_PLAYBACK_RESTART -> {
                    emitState(PlaybackState.READY)
                    listener?.onTracksChanged()
                    if (!firstFrameReported) {
                        firstFrameReported = true
                        listener?.onFirstFrameRendered()
                    }
                }
                MPVLib.MPV_EVENT_END_FILE -> {
                    if (lastDurationMs > 0L && lastPosMs >= (lastDurationMs - 2000L)) {
                        emitState(PlaybackState.ENDED)
                    }
                }
            }
        }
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
        pendingLoad = null
        stopPoller()
        mainHandler.removeCallbacksAndMessages(null)
        abandonAudioFocus()
        audioFocusRequest = null
        if (isDucked && isInitialized) {
            savedVolume?.let { restore ->
                runCatching { MPVLib.setPropertyDouble("volume", restore) }
            }
            isDucked = false
            savedVolume = null
        }
        surfaceView?.holder?.removeCallback(this)
        if (isInitialized) {
            runCatching { MPVLib.removeObserver(this) }
            runCatching { MPVLib.setPropertyString("vo", "null") }
            runCatching { MPVLib.command(arrayOf("stop")) }
            runCatching { MPVLib.detachSurface() }
            runCatching { MPVLib.destroy() }
            isInitialized = false
            Log.i(TAG, "libmpv released cleanly")
        }
        surfaceView = null
        container?.removeAllViews()
        container = null
    }

    companion object {
        private const val TAG = "LibMpvEngine"
        private const val DUCK_FACTOR = 0.25
    }
}
