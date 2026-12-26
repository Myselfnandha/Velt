package com.tgpowersuite.app.tv.player

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import android.view.KeyEvent
import android.view.View
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.SeekBar
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import com.tgpowersuite.app.R
import com.tgpowersuite.app.data.CredentialStore
import com.tgpowersuite.app.service.ExternalPlayerLauncher
import com.tgpowersuite.app.service.StreamingForegroundService
import org.json.JSONObject

/**
 * Cyber Emerald mpvNova-inspired TV video player activity for `com.tgpowersuite.app`.
 * Supports primary libmpv engine, bidirectional automatic ExoPlayer ↔ libmpv fallback,
 * external mpvNova launching, resume position persistence, and ActivityResult reporting.
 */
class MpvNovaPlayerActivity : AppCompatActivity(), PlayerEngineListener {

    private lateinit var credentialStore: CredentialStore
    private lateinit var resumePrefs: SharedPreferences

    private lateinit var videoContainer: FrameLayout
    private lateinit var loadingContainer: LinearLayout
    private lateinit var loadingText: TextView
    private lateinit var errorContainer: LinearLayout
    private lateinit var errorMessage: TextView
    private lateinit var toastBadge: TextView

    private lateinit var controlsRoot: View
    private lateinit var topBar: View
    private lateinit var bottomBar: View
    private lateinit var playerTitle: TextView
    private lateinit var btnBack: TextView
    private lateinit var seekbarFocusFrame: View
    private lateinit var seekHint: TextView
    private lateinit var tvPosition: TextView
    private lateinit var tvDuration: TextView
    private lateinit var seekBar: SeekBar
    private lateinit var btnRew10: TextView
    private lateinit var btnPlayPause: TextView
    private lateinit var btnFwd10: TextView
    private lateinit var btnAudioTracks: TextView
    private lateinit var btnSubTracks: TextView
    private lateinit var btnDecoder: TextView
    private lateinit var btnSpeed: TextView
    private lateinit var btnAspect: TextView
    private lateinit var btnSubStyle: TextView
    private lateinit var btnEngineSwitch: TextView
    private lateinit var btnExternal: TextView

    private var engine: PlayerEngine? = null
    private var mediaUrl: String = ""
    private var mediaTitle: String = ""
    private var mediaId: String = ""
    private var authToken: String? = null
    private var startPosMs: Long = 0L
    private var currentPosMs: Long = 0L
    private var currentDurationMs: Long = 0L

    private var currentDecoder: DecoderMode = DecoderMode.HW_PLUS
    private var currentAspect: AspectRatioMode = AspectRatioMode.ORIGINAL
    private var currentSpeed: Float = 1.0f
    private var currentSubSizeSp: Int = CredentialStore.DEFAULT_TV_SUBTITLE_SIZE_SP
    private var currentSubColorHex: String = "#F1FAF6"
    private var currentSubBgHex: String = "#80081012"

    private var controlsVisible = true
    private var isSeekBarTracking = false
    private var hasAttemptedFallback = false
    private var activeDialog: PickerDialog? = null
    private val seekAccumulator = SeekAccumulator(debounceMs = SEEK_DEBOUNCE_MS)
    private var seekRepeatSeen = false
    private var engineStartElapsedMs: Long = 0L
    private var firstFrameLogged = false

    private val handler = Handler(Looper.getMainLooper())
    private val hideControlsRunnable = Runnable { hideControls() }
    private val hideToastRunnable = Runnable { toastBadge.visibility = View.GONE }
    private val flushSeekRunnable = Runnable { flushPendingSeek() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_mpv_nova_player)
        enterFullscreen()

        credentialStore = CredentialStore(this)
        resumePrefs = getSharedPreferences(RESUME_PREFS_NAME, Context.MODE_PRIVATE)
        bindViews()

        mediaUrl = intent.getStringExtra(EXTRA_MEDIA_URL).orEmpty().trim()
        mediaTitle = intent.getStringExtra(EXTRA_MEDIA_TITLE).orEmpty().trim()
        val rawMediaId = intent.getStringExtra(EXTRA_MEDIA_ID).orEmpty().trim()
        mediaId = if (rawMediaId.isNotEmpty()) rawMediaId else stripUrlQuery(mediaUrl)
        authToken = intent.getStringExtra(EXTRA_AUTH_TOKEN)?.takeIf { it.isNotBlank() }

        val explicitStart = intent.getLongExtra(EXTRA_START_POS_MS, 0L).coerceAtLeast(0L)
        startPosMs = if (explicitStart > 0L) explicitStart else getSavedResumePositionMs(mediaId)

        currentDecoder = DecoderMode.fromPref(credentialStore.tvDecoderMode)
        currentSubSizeSp = credentialStore.tvSubtitleSizeSp
        currentAspect = AspectRatioMode.fromPref(resumePrefs.getString(KEY_ASPECT_RATIO, "original"))
        currentSpeed = resumePrefs.getFloat(KEY_PLAYBACK_SPEED, 1.0f).coerceIn(0.5f, 2.0f)
        currentSubColorHex = resumePrefs.getString(KEY_SUB_COLOR, "#F1FAF6") ?: "#F1FAF6"
        currentSubBgHex = resumePrefs.getString(KEY_SUB_BG, "#80081012") ?: "#80081012"

        playerTitle.text = mediaTitle.ifBlank { "Playing" }
        updateControlLabels()

        if (mediaUrl.isBlank()) {
            showError("No media stream URL provided.")
            return
        }

        val requestedEngine = intent.getStringExtra(EXTRA_FORCE_ENGINE)
            ?.takeIf { it.isNotBlank() }
            ?.let { CredentialStore.normalizeTvPlayerEngine(it) }
            ?: credentialStore.tvPlayerEngine

        if (requestedEngine == CredentialStore.TV_ENGINE_EXTERNAL) {
            if (launchExternalPlayer()) {
                finishWithResult()
                return
            }
            showToast("No external player found — opening in-app")
        }

        setupListeners()
        startEngine(
            engineType = if (requestedEngine == CredentialStore.TV_ENGINE_EXTERNAL) {
                CredentialStore.TV_ENGINE_LIBMPV
            } else {
                requestedEngine
            },
            resumePosMs = startPosMs
        )
        showControls(focusPlayPause = true)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        activeDialog?.dismiss()
        activeDialog = null
        saveResumePosition()
        val newUrl = intent.getStringExtra(EXTRA_MEDIA_URL).orEmpty().trim()
        if (newUrl.isBlank()) {
            showError("No media stream URL provided.")
            return
        }
        val newTitle = intent.getStringExtra(EXTRA_MEDIA_TITLE).orEmpty().trim()
        val rawMediaId = intent.getStringExtra(EXTRA_MEDIA_ID).orEmpty().trim()
        val newMediaId = if (rawMediaId.isNotEmpty()) rawMediaId else stripUrlQuery(newUrl)
        val newToken = intent.getStringExtra(EXTRA_AUTH_TOKEN)?.takeIf { it.isNotBlank() }
        val explicitStart = intent.getLongExtra(EXTRA_START_POS_MS, 0L).coerceAtLeast(0L)
        val requestedEngine = intent.getStringExtra(EXTRA_FORCE_ENGINE)
            ?.takeIf { it.isNotBlank() }
            ?.let { CredentialStore.normalizeTvPlayerEngine(it) }
            ?: credentialStore.tvPlayerEngine

        mediaUrl = newUrl
        mediaTitle = newTitle
        mediaId = newMediaId
        authToken = newToken
        startPosMs = if (explicitStart > 0L) explicitStart else getSavedResumePositionMs(mediaId)
        currentPosMs = startPosMs
        currentDurationMs = 0L
        isSeekBarTracking = false
        hasAttemptedFallback = false
        playerTitle.text = mediaTitle.ifBlank { "Playing" }
        seekBar.progress = 0
        seekBar.secondaryProgress = 0
        tvPosition.text = StreamAuthHeaders.formatDurationMs(startPosMs)
        tvDuration.text = StreamAuthHeaders.formatDurationMs(0L)
        errorContainer.visibility = View.GONE
        Log.i(TAG, "onNewIntent mediaId=$newMediaId engine=$requestedEngine startPosMs=$startPosMs")

        if (requestedEngine == CredentialStore.TV_ENGINE_EXTERNAL) {
            if (launchExternalPlayer()) {
                finishWithResult()
                return
            }
            showToast("No external player found — opening in-app")
        }

        startEngine(
            engineType = if (requestedEngine == CredentialStore.TV_ENGINE_EXTERNAL) {
                CredentialStore.TV_ENGINE_LIBMPV
            } else {
                requestedEngine
            },
            resumePosMs = startPosMs
        )
        showControls(focusPlayPause = true)
    }

    private fun bindViews() {
        videoContainer = findViewById(R.id.video_container)
        loadingContainer = findViewById(R.id.loading_container)
        loadingText = findViewById(R.id.loading_text)
        errorContainer = findViewById(R.id.error_container)
        errorMessage = findViewById(R.id.error_message)
        toastBadge = findViewById(R.id.toast_badge)

        controlsRoot = findViewById(R.id.controls_overlay)
        topBar = controlsRoot.findViewById(R.id.top_bar)
        bottomBar = controlsRoot.findViewById(R.id.bottom_bar)
        playerTitle = controlsRoot.findViewById(R.id.player_title)
        btnBack = controlsRoot.findViewById(R.id.btn_back)
        seekbarFocusFrame = controlsRoot.findViewById(R.id.seekbar_focus_frame)
        seekHint = controlsRoot.findViewById(R.id.seek_hint)
        tvPosition = controlsRoot.findViewById(R.id.tv_position)
        tvDuration = controlsRoot.findViewById(R.id.tv_duration)
        seekBar = controlsRoot.findViewById(R.id.player_seekbar)
        btnRew10 = controlsRoot.findViewById(R.id.btn_rew_10)
        btnPlayPause = controlsRoot.findViewById(R.id.btn_play_pause)
        btnFwd10 = controlsRoot.findViewById(R.id.btn_fwd_10)
        btnAudioTracks = controlsRoot.findViewById(R.id.btn_audio_tracks)
        btnSubTracks = controlsRoot.findViewById(R.id.btn_sub_tracks)
        btnDecoder = controlsRoot.findViewById(R.id.btn_decoder)
        btnSpeed = controlsRoot.findViewById(R.id.btn_speed)
        btnAspect = controlsRoot.findViewById(R.id.btn_aspect)
        btnSubStyle = controlsRoot.findViewById(R.id.btn_sub_style)
        btnEngineSwitch = controlsRoot.findViewById(R.id.btn_engine_switch)
        btnExternal = controlsRoot.findViewById(R.id.btn_external)
    }

    private fun setupListeners() {
        btnBack.setOnClickListener {
            finishWithResult()
        }

        btnRew10.setOnClickListener {
            performSeekBy(-SEEK_STEP_SHORT_MS)
        }

        btnFwd10.setOnClickListener {
            performSeekBy(SEEK_STEP_SHORT_MS)
        }

        btnPlayPause.setOnClickListener {
            engine?.togglePlayPause()
            updatePlayPauseLabel()
            resetAutoHide()
        }

        listOf(
            btnBack, btnRew10, btnPlayPause, btnFwd10,
            btnAudioTracks, btnSubTracks, btnDecoder, btnSpeed,
            btnAspect, btnSubStyle, btnEngineSwitch, btnExternal
        ).forEach { pill ->
            pill.setOnFocusChangeListener { v, hasFocus ->
                val targetScale = if (hasFocus) 1.04f else 1.0f
                v.translationZ = if (hasFocus) 4f else 0f
                v.animate().scaleX(targetScale).scaleY(targetScale).setDuration(120L).start()
            }
        }

        seekBar.setOnFocusChangeListener { _, hasFocus ->
            val active = hasFocus || isSeekBarTracking
            seekbarFocusFrame.isActivated = active
            seekHint.visibility = if (active) View.VISIBLE else View.INVISIBLE
            if (hasFocus) resetAutoHide()
        }

        btnAudioTracks.setOnClickListener { showAudioPicker() }
        btnSubTracks.setOnClickListener { showSubtitlePicker() }
        btnDecoder.setOnClickListener { showDecoderPicker() }
        btnSpeed.setOnClickListener { showSpeedPicker() }
        btnAspect.setOnClickListener { showAspectPicker() }
        btnSubStyle.setOnClickListener { showSubtitleStyleMenu() }
        btnEngineSwitch.setOnClickListener { toggleEngineManually() }
        btnExternal.setOnClickListener {
            saveResumePosition()
            engine?.pause()
            if (!launchExternalPlayer()) {
                showToast("No external video player installed")
            }
        }

        findViewById<TextView>(R.id.btn_error_retry).setOnClickListener {
            errorContainer.visibility = View.GONE
            hasAttemptedFallback = false
            val target = engine?.engineName ?: credentialStore.tvPlayerEngine
            startEngine(target, currentPosMs.coerceAtLeast(startPosMs))
        }

        findViewById<TextView>(R.id.btn_error_switch_engine).setOnClickListener {
            errorContainer.visibility = View.GONE
            toggleEngineManually()
        }

        findViewById<TextView>(R.id.btn_error_external).setOnClickListener {
            saveResumePosition()
            engine?.pause()
            if (!launchExternalPlayer()) {
                showToast("No external video player installed")
            }
        }

        seekBar.setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(sb: SeekBar?, progress: Int, fromUser: Boolean) {
                if (fromUser && currentDurationMs > 0L) {
                    val target = (currentDurationMs * progress) / 1000L
                    tvPosition.text = StreamAuthHeaders.formatDurationMs(target)
                }
            }

            override fun onStartTrackingTouch(sb: SeekBar?) {
                isSeekBarTracking = true
                seekbarFocusFrame.isActivated = true
                seekHint.visibility = View.VISIBLE
                handler.removeCallbacks(hideControlsRunnable)
            }

            override fun onStopTrackingTouch(sb: SeekBar?) {
                isSeekBarTracking = false
                val active = seekBar.hasFocus()
                seekbarFocusFrame.isActivated = active
                seekHint.visibility = if (active) View.VISIBLE else View.INVISIBLE
                if (sb != null && currentDurationMs > 0L) {
                    val target = (currentDurationMs * sb.progress) / 1000L
                    engine?.seekTo(target)
                }
                resetAutoHide()
            }
        })

        seekBar.setOnKeyListener { _, keyCode, event ->
            when (keyCode) {
                KeyEvent.KEYCODE_DPAD_LEFT, KeyEvent.KEYCODE_DPAD_RIGHT -> {
                    if (event.action == KeyEvent.ACTION_DOWN) {
                        if (event.repeatCount > 0) seekRepeatSeen = true
                        val stepMs = if (event.repeatCount > 0) SEEK_STEP_LONG_MS else SEEK_STEP_SHORT_MS
                        performSeekBy(if (keyCode == KeyEvent.KEYCODE_DPAD_LEFT) -stepMs else stepMs)
                        true
                    } else if (event.action == KeyEvent.ACTION_UP) {
                        if (seekRepeatSeen) {
                            seekRepeatSeen = false
                            flushPendingSeek()
                        }
                        true
                    } else {
                        false
                    }
                }
                else -> false
            }
        }
    }

    private fun toggleEngineManually() {
        hasAttemptedFallback = false
        val next = if (engine?.engineName == CredentialStore.TV_ENGINE_LIBMPV) {
            CredentialStore.TV_ENGINE_EXOPLAYER
        } else {
            CredentialStore.TV_ENGINE_LIBMPV
        }
        startEngine(next, currentPosMs.coerceAtLeast(startPosMs))
        showToast("Switched to ${if (next == CredentialStore.TV_ENGINE_LIBMPV) "mpv" else "ExoPlayer"}")
    }

    private fun startEngine(engineType: String, resumePosMs: Long) {
        releaseEngine()
        loadingContainer.visibility = View.VISIBLE
        loadingText.text = if (engineType == CredentialStore.TV_ENGINE_LIBMPV) {
            "Starting libmpv…"
        } else {
            "Starting ExoPlayer…"
        }
        errorContainer.visibility = View.GONE

        val newEngine: PlayerEngine = if (engineType == CredentialStore.TV_ENGINE_LIBMPV) {
            LibMpvEngine(this)
        } else {
            ExoPlayerEngine(this)
        }

        engine = newEngine
        newEngine.listener = this
        newEngine.setDecoderMode(currentDecoder)
        newEngine.setPlaybackSpeed(currentSpeed)
        newEngine.setAspectRatio(currentAspect)
        newEngine.setSubtitleStyle(currentSubSizeSp, currentSubColorHex, currentSubBgHex)

        btnEngineSwitch.text = if (engineType == CredentialStore.TV_ENGINE_LIBMPV) "Use Exo" else "Use mpv"
        engineStartElapsedMs = SystemClock.elapsedRealtime()
        firstFrameLogged = false
        Log.i("PlaybackBench", "T1_ENGINE_START engine=$engineType resumePosMs=$resumePosMs t=$engineStartElapsedMs")
        newEngine.attach(videoContainer)
        if (engine === newEngine && errorContainer.visibility != View.VISIBLE) {
            newEngine.load(mediaUrl, authToken, resumePosMs)
        }
    }

    private fun releaseEngine() {
        handler.removeCallbacks(flushSeekRunnable)
        seekAccumulator.cancel()
        seekRepeatSeen = false
        engine?.listener = null
        engine?.release()
        engine = null
    }

    override fun onStateChanged(state: PlaybackState) {
        when (state) {
            PlaybackState.IDLE -> Unit
            PlaybackState.BUFFERING -> {
                if (errorContainer.visibility != View.VISIBLE) {
                    loadingContainer.visibility = View.VISIBLE
                }
            }
            PlaybackState.READY -> {
                loadingContainer.visibility = View.GONE
                errorContainer.visibility = View.GONE
                updatePlayPauseLabel()
                resetAutoHide()
            }
            PlaybackState.ENDED -> {
                loadingContainer.visibility = View.GONE
                clearSavedResumePosition(mediaId)
                updatePlayPauseLabel()
                showControls(focusPlayPause = true)
                showToast("Playback finished")
            }
            PlaybackState.ERROR -> {
                loadingContainer.visibility = View.GONE
            }
        }
    }

    override fun onPositionChanged(positionMs: Long, durationMs: Long, bufferedMs: Long) {
        currentPosMs = positionMs
        if (durationMs > 0L) currentDurationMs = durationMs

        if (!isSeekBarTracking && !seekAccumulator.hasPending()) {
            tvPosition.text = StreamAuthHeaders.formatDurationMs(positionMs)
            tvDuration.text = StreamAuthHeaders.formatDurationMs(currentDurationMs)
            if (currentDurationMs > 0L) {
                val progress = ((positionMs * 1000L) / currentDurationMs).toInt().coerceIn(0, 1000)
                val secProgress = ((bufferedMs * 1000L) / currentDurationMs).toInt().coerceIn(0, 1000)
                seekBar.progress = progress
                seekBar.secondaryProgress = secProgress
            }
        }
    }

    override fun onVideoSizeChanged(width: Int, height: Int) {
    }

    override fun onFirstFrameRendered() {
        if (!firstFrameLogged) {
            firstFrameLogged = true
            val now = SystemClock.elapsedRealtime()
            val dt = if (engineStartElapsedMs > 0L) now - engineStartElapsedMs else -1L
            Log.i("PlaybackBench", "T7_FIRST_FRAME engine=${engine?.engineName} dtSinceStartMs=$dt t=$now")
        }
    }

    override fun onTracksChanged() {
        val audioCount = engine?.getAudioTracks()?.size ?: 0
        val subCount = engine?.getSubtitleTracks()?.count { it.id != "no" } ?: 0
        btnAudioTracks.text = if (audioCount > 1) "Audio ($audioCount)" else "Audio"
        btnSubTracks.text = if (subCount > 0) "Subs ($subCount)" else "Subtitles"
    }

    override fun onError(message: String, fatal: Boolean) {
        Log.e(TAG, "Player error (engine=${engine?.engineName}, fatal=$fatal): $message")
        if (fatal && !hasAttemptedFallback) {
            // try the other engine once before showing a hard error
            hasAttemptedFallback = true
            val current = engine?.engineName
            val fallback = if (current == CredentialStore.TV_ENGINE_LIBMPV) {
                CredentialStore.TV_ENGINE_EXOPLAYER
            } else {
                CredentialStore.TV_ENGINE_LIBMPV
            }
            val fallbackLabel = if (fallback == CredentialStore.TV_ENGINE_LIBMPV) "libmpv" else "ExoPlayer"
            showToast("Switching to $fallbackLabel…")
            startEngine(fallback, currentPosMs.coerceAtLeast(startPosMs))
            return
        }
        if (fatal) {
            showError(message)
        } else {
            showToast(message)
        }
    }

    private fun showError(message: String) {
        loadingContainer.visibility = View.GONE
        errorMessage.text = message
        errorContainer.visibility = View.VISIBLE
        findViewById<TextView>(R.id.btn_error_retry).requestFocus()
    }

    private fun updatePlayPauseLabel() {
        btnPlayPause.text = if (engine?.isPlaying() == true) "Pause" else "Play"
    }

    private fun updateControlLabels() {
        btnDecoder.text = currentDecoder.label
        btnSpeed.text = formatSpeed(currentSpeed)
        btnAspect.text = currentAspect.label
    }

    private fun formatSpeed(speed: Float): String =
        if (speed == speed.toInt().toFloat()) "${speed.toInt()}.0x" else "${speed}x"

    private fun performSeekBy(deltaMs: Long) {
        val e = engine ?: return
        val basePos = currentPosMs.coerceAtLeast(e.getCurrentPositionMs())
        val dur = currentDurationMs.takeIf { it > 0L } ?: e.getDurationMs()
        val target = seekAccumulator.addSeek(basePos, dur, deltaMs)
        currentPosMs = target
        tvPosition.text = StreamAuthHeaders.formatDurationMs(target)
        if (dur > 0L) {
            seekBar.progress = ((target * 1000L) / dur).toInt().coerceIn(0, 1000)
        }
        val totalDelta = seekAccumulator.pendingDeltaMs()
        val sign = if (totalDelta >= 0L) "+" else "-"
        val secs = kotlin.math.abs(totalDelta) / 1000L
        showToast("$sign${secs}s  ·  ${StreamAuthHeaders.formatDurationMs(target)}")
        handler.removeCallbacks(flushSeekRunnable)
        handler.postDelayed(flushSeekRunnable, SEEK_DEBOUNCE_MS)
        resetAutoHide()
    }

    private fun flushPendingSeek() {
        handler.removeCallbacks(flushSeekRunnable)
        val deltaMs = seekAccumulator.pendingDeltaMs()
        val target = seekAccumulator.flush() ?: return
        Log.i("PlaybackBench", "SEEK_FLUSH engine=${engine?.engineName} deltaMs=$deltaMs targetMs=$target t=${SystemClock.elapsedRealtime()}")
        currentPosMs = target
        engine?.seekTo(target)
    }

    private fun stripUrlQuery(raw: String): String {
        val trimmed = raw.trim()
        return trimmed.substringBefore('?').substringBefore('#')
    }

    private fun showAudioPicker() {
        val choices = engine?.getAudioTracks().orEmpty()
            .map { PickerChoice(it.id, it.label, it.detail, it.isSelected) }
        showDialog(
            PickerDialog(
                context = this,
                titleText = "Audio Track",
                subtitleText = "Select playback audio stream",
                choices = choices,
                onChoiceSelected = { picked ->
                    engine?.selectAudioTrack(picked.id)
                    showToast("Audio: ${picked.label}")
                },
                onUserInteraction = { resetAutoHide() }
            )
        )
    }

    private fun showSubtitlePicker() {
        val choices = engine?.getSubtitleTracks().orEmpty()
            .map { PickerChoice(it.id, it.label, it.detail, it.isSelected) }
        showDialog(
            PickerDialog(
                context = this,
                titleText = "Subtitles",
                subtitleText = "Select subtitle track or disable",
                choices = choices,
                onChoiceSelected = { picked ->
                    engine?.selectSubtitleTrack(picked.id)
                    showToast("Subtitles: ${picked.label}")
                },
                onUserInteraction = { resetAutoHide() }
            )
        )
    }

    private fun showDecoderPicker() {
        val choices = DecoderMode.values().map {
            PickerChoice(it.prefValue, it.label, it.detail, it == currentDecoder)
        }
        showDialog(
            PickerDialog(
                context = this,
                titleText = "Hardware Decoder",
                subtitleText = "HW+ is fastest; SW maximizes compatibility",
                choices = choices,
                onChoiceSelected = { picked ->
                    currentDecoder = DecoderMode.fromPref(picked.id)
                    credentialStore.tvDecoderMode = currentDecoder.prefValue
                    engine?.setDecoderMode(currentDecoder)
                    updateControlLabels()
                    showToast("Decoder: ${currentDecoder.label}")
                },
                onUserInteraction = { resetAutoHide() }
            )
        )
    }

    private fun showSpeedPicker() {
        val speeds = listOf(0.5f, 0.75f, 1.0f, 1.25f, 1.5f, 1.75f, 2.0f)
        val choices = speeds.map { s ->
            PickerChoice(
                id = s.toString(),
                label = formatSpeed(s),
                detail = if (s == 1.0f) "Normal" else "",
                isSelected = kotlin.math.abs(s - currentSpeed) < 0.01f
            )
        }
        showDialog(
            PickerDialog(
                context = this,
                titleText = "Playback Speed",
                choices = choices,
                onChoiceSelected = { picked ->
                    val speed = picked.id.toFloatOrNull() ?: 1.0f
                    currentSpeed = speed
                    resumePrefs.edit().putFloat(KEY_PLAYBACK_SPEED, speed).apply()
                    engine?.setPlaybackSpeed(speed)
                    updateControlLabels()
                    showToast("Speed: ${formatSpeed(speed)}")
                },
                onUserInteraction = { resetAutoHide() }
            )
        )
    }

    private fun showAspectPicker() {
        val choices = AspectRatioMode.values().map {
            PickerChoice(it.prefValue, it.label, it.detail, it == currentAspect)
        }
        showDialog(
            PickerDialog(
                context = this,
                titleText = "Aspect Ratio",
                choices = choices,
                onChoiceSelected = { picked ->
                    currentAspect = AspectRatioMode.fromPref(picked.id)
                    resumePrefs.edit().putString(KEY_ASPECT_RATIO, currentAspect.prefValue).apply()
                    engine?.setAspectRatio(currentAspect)
                    updateControlLabels()
                    showToast("Aspect: ${currentAspect.label}")
                },
                onUserInteraction = { resetAutoHide() }
            )
        )
    }

    private fun showSubtitleStyleMenu() {
        val choices = listOf(
            PickerChoice("size", "Text Size", "$currentSubSizeSp sp"),
            PickerChoice("color", "Text Color", currentSubColorHex),
            PickerChoice("bg", "Background", currentSubBgHex)
        )
        showDialog(
            PickerDialog(
                context = this,
                titleText = "Subtitle Style",
                choices = choices,
                onChoiceSelected = { picked ->
                    when (picked.id) {
                        "size" -> showSubtitleSizePicker()
                        "color" -> showSubtitleColorPicker()
                        "bg" -> showSubtitleBgPicker()
                    }
                },
                onUserInteraction = { resetAutoHide() }
            )
        )
    }

    private fun showSubtitleSizePicker() {
        val sizes = listOf(16, 20, 24, 28, 32, 38, 44)
        val choices = sizes.map {
            PickerChoice(it.toString(), "$it sp", isSelected = currentSubSizeSp == it)
        }
        showDialog(
            PickerDialog(
                context = this,
                titleText = "Subtitle Size",
                choices = choices,
                onChoiceSelected = { picked ->
                    val size = picked.id.toIntOrNull() ?: CredentialStore.DEFAULT_TV_SUBTITLE_SIZE_SP
                    currentSubSizeSp = size
                    credentialStore.tvSubtitleSizeSp = size
                    engine?.setSubtitleStyle(currentSubSizeSp, currentSubColorHex, currentSubBgHex)
                    showToast("Subtitle size: $size sp")
                },
                onUserInteraction = { resetAutoHide() }
            )
        )
    }

    private fun showSubtitleColorPicker() {
        val colors = listOf(
            "#F1FAF6" to "Ice White",
            "#FFE600" to "Yellow",
            "#65EBD4" to "Cyber Emerald",
            "#FFFFFF" to "Pure White"
        )
        val choices = colors.map { (hex, label) ->
            PickerChoice(hex, label, hex, isSelected = currentSubColorHex.equals(hex, ignoreCase = true))
        }
        showDialog(
            PickerDialog(
                context = this,
                titleText = "Subtitle Color",
                choices = choices,
                onChoiceSelected = { picked ->
                    currentSubColorHex = picked.id
                    resumePrefs.edit().putString(KEY_SUB_COLOR, picked.id).apply()
                    engine?.setSubtitleStyle(currentSubSizeSp, currentSubColorHex, currentSubBgHex)
                    showToast("Subtitle color: ${picked.label}")
                },
                onUserInteraction = { resetAutoHide() }
            )
        )
    }

    private fun showSubtitleBgPicker() {
        val bgs = listOf(
            "#00000000" to "Transparent",
            "#80081012" to "Semi-Transparent",
            "#CC081012" to "Dark",
            "#FF081012" to "Solid"
        )
        val choices = bgs.map { (hex, label) ->
            PickerChoice(hex, label, isSelected = currentSubBgHex.equals(hex, ignoreCase = true))
        }
        showDialog(
            PickerDialog(
                context = this,
                titleText = "Subtitle Background",
                choices = choices,
                onChoiceSelected = { picked ->
                    currentSubBgHex = picked.id
                    resumePrefs.edit().putString(KEY_SUB_BG, picked.id).apply()
                    engine?.setSubtitleStyle(currentSubSizeSp, currentSubColorHex, currentSubBgHex)
                    showToast("Subtitle bg: ${picked.label}")
                },
                onUserInteraction = { resetAutoHide() }
            )
        )
    }

    private fun showDialog(dialog: PickerDialog) {
        activeDialog?.dismiss()
        activeDialog = dialog
        handler.removeCallbacks(hideControlsRunnable)
        dialog.setOnDismissListener {
            if (activeDialog === dialog) activeDialog = null
            resetAutoHide()
        }
        dialog.show()
    }

    private fun launchExternalPlayer(): Boolean {
        val isLocalCore = StreamAuthHeaders.isLocalCoreUrl(mediaUrl)
        val headers = StreamAuthHeaders.buildHeaderMap(mediaUrl, if (isLocalCore) authToken else null)
        val pkg = ExternalPlayerLauncher.findPreferredMpvPackage(this)
            ?: credentialStore.preferredPlayerPackage
        val intent = ExternalPlayerLauncher.buildPlayIntent(
            context = this,
            streamUrl = mediaUrl,
            title = mediaTitle,
            filename = mediaTitle.ifBlank { "video.mp4" },
            resumePositionMs = currentPosMs.coerceAtLeast(startPosMs),
            targetPackage = pkg,
            headers = headers
        )
        return runCatching {
            StreamingForegroundService.startStreamingSession(
                context = this,
                title = mediaTitle,
                filename = mediaTitle.ifBlank { "video.mp4" },
            )
            startActivity(intent)
            true
        }.getOrElse {
            StreamingForegroundService.stopStreamingSession(this)
            false
        }
    }

    private fun showControls(focusPlayPause: Boolean = false) {
        controlsVisible = true
        topBar.animate().cancel()
        bottomBar.animate().cancel()
        topBar.alpha = 1f
        bottomBar.alpha = 1f
        topBar.visibility = View.VISIBLE
        bottomBar.visibility = View.VISIBLE
        updatePlayPauseLabel()
        if (focusPlayPause) {
            btnPlayPause.post { btnPlayPause.requestFocus() }
        }
        resetAutoHide()
    }

    private fun hideControls() {
        if (isSeekBarTracking || activeDialog != null || engine?.isPlaying() != true) return
        controlsVisible = false
        topBar.animate().alpha(0f).setDuration(180L).withEndAction {
            if (!controlsVisible) topBar.visibility = View.GONE
        }.start()
        bottomBar.animate().alpha(0f).setDuration(180L).withEndAction {
            if (!controlsVisible) bottomBar.visibility = View.GONE
        }.start()
    }

    private fun resetAutoHide() {
        handler.removeCallbacks(hideControlsRunnable)
        if (controlsVisible && !isSeekBarTracking && activeDialog == null && engine?.isPlaying() == true) {
            handler.postDelayed(hideControlsRunnable, AUTO_HIDE_DELAY_MS)
        }
    }

    private fun showToast(text: String) {
        handler.removeCallbacks(hideToastRunnable)
        toastBadge.text = text
        toastBadge.visibility = View.VISIBLE
        handler.postDelayed(hideToastRunnable, 1800L)
    }

    private fun getSavedResumePositionMs(id: String): Long {
        if (id.isBlank()) return 0L
        val raw = resumePrefs.getString(KEY_RESUME_MAP, null) ?: return 0L
        return runCatching { JSONObject(raw).optLong(id, 0L).coerceAtLeast(0L) }.getOrDefault(0L)
    }

    private fun clearSavedResumePosition(id: String) {
        if (id.isBlank()) return
        val raw = resumePrefs.getString(KEY_RESUME_MAP, null) ?: return
        runCatching {
            val obj = JSONObject(raw)
            obj.remove(id)
            resumePrefs.edit().putString(KEY_RESUME_MAP, obj.toString()).apply()
        }
    }

    private fun saveResumePosition() {
        val key = mediaId.trim().let { if (it.startsWith("http://") || it.startsWith("https://")) stripUrlQuery(it) else it }
        if (key.isBlank()) return
        val pos = engine?.getCurrentPositionMs() ?: currentPosMs
        val dur = engine?.getDurationMs() ?: currentDurationMs
        val raw = resumePrefs.getString(KEY_RESUME_MAP, null)
        val obj = if (raw != null) runCatching { JSONObject(raw) }.getOrDefault(JSONObject()) else JSONObject()
        val shouldClear = pos < 2_000L || (dur > 10_000L && pos >= (dur * 0.95).toLong())
        obj.remove(key)
        if (!shouldClear) {
            obj.put(key, pos)
            while (obj.length() > MAX_RESUME_ENTRIES) {
                val iter = obj.keys()
                if (iter.hasNext()) {
                    obj.remove(iter.next())
                } else {
                    break
                }
            }
        }
        resumePrefs.edit().putString(KEY_RESUME_MAP, obj.toString()).apply()
    }

    private fun finishWithResult() {
        val pos = (engine?.getCurrentPositionMs() ?: currentPosMs).coerceAtLeast(0L)
        val dur = (engine?.getDurationMs() ?: currentDurationMs).coerceAtLeast(0L)
        saveResumePosition()
        setResult(
            Activity.RESULT_OK,
            Intent().apply {
                putExtra(EXTRA_MEDIA_ID, mediaId)
                putExtra(EXTRA_FINAL_POS_MS, pos)
                putExtra(EXTRA_DURATION_MS, dur)
            }
        )
        finish()
    }

    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        if (event.action == KeyEvent.ACTION_UP) {
            when (event.keyCode) {
                KeyEvent.KEYCODE_DPAD_LEFT,
                KeyEvent.KEYCODE_DPAD_RIGHT,
                KeyEvent.KEYCODE_MEDIA_FAST_FORWARD,
                KeyEvent.KEYCODE_MEDIA_REWIND -> {
                    if (seekRepeatSeen) {
                        seekRepeatSeen = false
                        flushPendingSeek()
                    }
                }
            }
        }
        if (event.action == KeyEvent.ACTION_DOWN) {
            when (event.keyCode) {
                KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE -> {
                    if (event.repeatCount > 0) return true
                    flushPendingSeek()
                    engine?.togglePlayPause()
                    updatePlayPauseLabel()
                    showControls()
                    return true
                }
                KeyEvent.KEYCODE_MEDIA_PLAY -> {
                    if (event.repeatCount > 0) return true
                    flushPendingSeek()
                    engine?.play()
                    updatePlayPauseLabel()
                    showControls()
                    return true
                }
                KeyEvent.KEYCODE_MEDIA_PAUSE -> {
                    if (event.repeatCount > 0) return true
                    flushPendingSeek()
                    engine?.pause()
                    updatePlayPauseLabel()
                    showControls()
                    return true
                }
                KeyEvent.KEYCODE_MEDIA_FAST_FORWARD -> {
                    if (event.repeatCount > 0) seekRepeatSeen = true
                    val step = if (event.repeatCount > 0) SEEK_STEP_LONG_MS else SEEK_STEP_SHORT_MS
                    performSeekBy(step)
                    showControls()
                    return true
                }
                KeyEvent.KEYCODE_MEDIA_REWIND -> {
                    if (event.repeatCount > 0) seekRepeatSeen = true
                    val step = if (event.repeatCount > 0) SEEK_STEP_LONG_MS else SEEK_STEP_SHORT_MS
                    performSeekBy(-step)
                    showControls()
                    return true
                }
                KeyEvent.KEYCODE_MEDIA_STOP -> {
                    finishWithResult()
                    return true
                }
                KeyEvent.KEYCODE_BACK -> {
                    if (activeDialog != null) {
                        activeDialog?.dismiss()
                        return true
                    }
                    if (isSeekBarTracking) {
                        isSeekBarTracking = false
                        seekAccumulator.cancel()
                        handler.removeCallbacks(flushSeekRunnable)
                        resetAutoHide()
                        return true
                    }
                    if (controlsVisible && errorContainer.visibility != View.VISIBLE && engine?.isPlaying() == true) {
                        hideControls()
                        return true
                    }
                    finishWithResult()
                    return true
                }
                KeyEvent.KEYCODE_DPAD_CENTER,
                KeyEvent.KEYCODE_ENTER -> {
                    if (!controlsVisible && errorContainer.visibility != View.VISIBLE) {
                        if (event.repeatCount > 0) return true
                        flushPendingSeek()
                        engine?.togglePlayPause()
                        updatePlayPauseLabel()
                        showControls(focusPlayPause = true)
                        return true
                    }
                }
                KeyEvent.KEYCODE_DPAD_LEFT -> {
                    if (!controlsVisible && errorContainer.visibility != View.VISIBLE) {
                        if (event.repeatCount > 0) seekRepeatSeen = true
                        val step = if (event.repeatCount > 0) SEEK_STEP_LONG_MS else SEEK_STEP_SHORT_MS
                        performSeekBy(-step)
                        return true
                    }
                }
                KeyEvent.KEYCODE_DPAD_RIGHT -> {
                    if (!controlsVisible && errorContainer.visibility != View.VISIBLE) {
                        if (event.repeatCount > 0) seekRepeatSeen = true
                        val step = if (event.repeatCount > 0) SEEK_STEP_LONG_MS else SEEK_STEP_SHORT_MS
                        performSeekBy(step)
                        return true
                    }
                }
                KeyEvent.KEYCODE_DPAD_UP,
                KeyEvent.KEYCODE_DPAD_DOWN -> {
                    if (!controlsVisible && errorContainer.visibility != View.VISIBLE) {
                        showControls(focusPlayPause = true)
                        return true
                    }
                }
            }
            if (controlsVisible) resetAutoHide()
        }
        return super.dispatchKeyEvent(event)
    }

    override fun onPause() {
        super.onPause()
        flushPendingSeek()
        saveResumePosition()
        engine?.pause()
    }

    override fun onStop() {
        super.onStop()
        saveResumePosition()
    }

    override fun onDestroy() {
        handler.removeCallbacksAndMessages(null)
        activeDialog?.dismiss()
        activeDialog = null
        saveResumePosition()
        releaseEngine()
        super.onDestroy()
    }

    private fun enterFullscreen() {
        WindowCompat.setDecorFitsSystemWindows(window, false)
        val controller = WindowInsetsControllerCompat(window, window.decorView)
        controller.hide(WindowInsetsCompat.Type.systemBars())
        controller.systemBarsBehavior =
            WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
    }

    companion object {
        private const val TAG = "MpvNovaPlayerActivity"
        private const val RESUME_PREFS_NAME = "mpv_nova_resume_prefs"
        private const val KEY_RESUME_MAP = "resume_positions_json"
        private const val KEY_ASPECT_RATIO = "aspect_ratio"
        private const val KEY_PLAYBACK_SPEED = "playback_speed"
        private const val KEY_SUB_COLOR = "subtitle_color"
        private const val KEY_SUB_BG = "subtitle_bg"

        private const val AUTO_HIDE_DELAY_MS = 2200L
        private const val SEEK_STEP_SHORT_MS = 10_000L
        private const val SEEK_STEP_LONG_MS = 30_000L
        private const val SEEK_DEBOUNCE_MS = 260L
        private const val MAX_RESUME_ENTRIES = 100

        const val EXTRA_MEDIA_URL = "MEDIA_URL"
        const val EXTRA_MEDIA_TITLE = "MEDIA_TITLE"
        const val EXTRA_MEDIA_ID = "MEDIA_ID"
        const val EXTRA_START_POS_MS = "START_POS_MS"
        const val EXTRA_AUTH_TOKEN = "AUTH_TOKEN"
        const val EXTRA_FORCE_ENGINE = "FORCE_ENGINE"

        const val EXTRA_FINAL_POS_MS = "FINAL_POS_MS"
        const val EXTRA_DURATION_MS = "DURATION_MS"

        fun createIntent(
            context: Context,
            mediaUrl: String,
            title: String = "",
            mediaId: String = "",
            startPosMs: Long = 0L,
            authToken: String? = null,
            forceEngine: String? = null
        ): Intent = Intent(context, MpvNovaPlayerActivity::class.java).apply {
            putExtra(EXTRA_MEDIA_URL, mediaUrl)
            putExtra(EXTRA_MEDIA_TITLE, title)
            putExtra(EXTRA_MEDIA_ID, mediaId)
            putExtra(EXTRA_START_POS_MS, startPosMs)
            authToken?.let { putExtra(EXTRA_AUTH_TOKEN, it) }
            forceEngine?.let { putExtra(EXTRA_FORCE_ENGINE, it) }
        }
    }
}
