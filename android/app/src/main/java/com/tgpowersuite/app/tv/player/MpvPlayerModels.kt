package com.tgpowersuite.app.tv.player

import android.widget.FrameLayout
import com.tgpowersuite.app.data.CredentialStore
import java.net.URI
import java.util.Locale

data class TrackInfo(
    val id: String,
    val label: String,
    val detail: String = "",
    val isSelected: Boolean = false
)

data class PickerChoice(
    val id: String,
    val label: String,
    val detail: String = "",
    val isSelected: Boolean = false
)

enum class PlaybackState {
    IDLE,
    BUFFERING,
    READY,
    ENDED,
    ERROR
}

enum class DecoderMode(val prefValue: String, val label: String, val detail: String) {
    HW(CredentialStore.TV_DECODER_HW, "HW", "Hardware copy-back (stable)"),
    HW_PLUS(CredentialStore.TV_DECODER_HW_PLUS, "HW+", "Direct MediaCodec (fastest)"),
    SW(CredentialStore.TV_DECODER_SW, "SW", "Software decode (max compatibility)");

    companion object {
        fun fromPref(raw: String?): DecoderMode = when (CredentialStore.normalizeTvDecoderMode(raw)) {
            CredentialStore.TV_DECODER_HW -> HW
            CredentialStore.TV_DECODER_SW -> SW
            else -> HW_PLUS
        }
    }
}

enum class AspectRatioMode(val prefValue: String, val label: String, val detail: String) {
    FIT("fit", "Fit", "Preserve aspect ratio"),
    FILL("fill", "Fill", "Zoom to fill screen"),
    RATIO_16_9("16:9", "16:9", "Force widescreen 16:9"),
    RATIO_4_3("4:3", "4:3", "Force classic 4:3"),
    ORIGINAL("original", "Original", "Stretch / native frame");

    companion object {
        fun fromPref(raw: String?): AspectRatioMode = when (raw?.trim()?.lowercase()) {
            "fit" -> FIT
            "fill" -> FILL
            "16:9" -> RATIO_16_9
            "4:3" -> RATIO_4_3
            "original" -> ORIGINAL
            else -> ORIGINAL
        }
    }
}

interface PlayerEngineListener {
    fun onStateChanged(state: PlaybackState)
    fun onPositionChanged(positionMs: Long, durationMs: Long, bufferedMs: Long = 0L)
    fun onVideoSizeChanged(width: Int, height: Int)
    fun onTracksChanged()
    fun onError(message: String, fatal: Boolean)
    fun onFirstFrameRendered() {}
}

interface PlayerEngine {
    val engineName: String
    val engineBadge: String
    var listener: PlayerEngineListener?

    fun attach(container: FrameLayout)
    fun load(url: String, authToken: String?, startPositionMs: Long)
    fun play()
    fun pause()
    fun togglePlayPause()
    fun isPlaying(): Boolean
    fun seekTo(positionMs: Long)
    fun seekBy(deltaMs: Long)
    fun getCurrentPositionMs(): Long
    fun getDurationMs(): Long
    fun getAudioTracks(): List<TrackInfo>
    fun selectAudioTrack(id: String)
    fun getSubtitleTracks(): List<TrackInfo>
    fun selectSubtitleTrack(id: String)
    fun setDecoderMode(mode: DecoderMode)
    fun setPlaybackSpeed(speed: Float)
    fun setAspectRatio(mode: AspectRatioMode)
    fun setSubtitleStyle(sizeSp: Int, textColorHex: String, bgColorHex: String)
    fun release()
}

internal object StreamAuthHeaders {
    fun isLocalCoreUrl(url: String): Boolean {
        val parsed = runCatching { URI(url.trim()) }.getOrNull() ?: return false
        val scheme = parsed.scheme?.lowercase(Locale.ROOT) ?: return false
        if (scheme != "http" && scheme != "https") return false
        val host = parsed.host?.lowercase(Locale.ROOT) ?: return false
        return host == "127.0.0.1" || host == "localhost"
    }

    fun buildHeaderMap(url: String, authToken: String?): Map<String, String> {
        val token = authToken?.trim().orEmpty()
        if (token.isEmpty()) return emptyMap()
        return if (isLocalCoreUrl(url)) {
            mapOf("X-Core-Token" to token)
        } else {
            mapOf("Authorization" to "Bearer $token")
        }
    }

    fun formatDurationMs(ms: Long): String {
        val totalSeconds = (ms.coerceAtLeast(0L) / 1000L)
        val hours = totalSeconds / 3600L
        val minutes = (totalSeconds % 3600L) / 60L
        val seconds = totalSeconds % 60L
        return if (hours > 0L) {
            String.format(Locale.US, "%d:%02d:%02d", hours, minutes, seconds)
        } else {
            String.format(Locale.US, "%02d:%02d", minutes, seconds)
        }
    }
}

/**
 * Pure-Kotlin debounced D-pad seek accumulator (zero Android dependencies).
 * Accumulates repeat presses in the same direction, cancels obsolete targets on
 * direction reversal, clamps to [0, durationMs] when duration > 0, and exposes
 * [flush] for committing the final target on debounce expiry, key release, or play.
 */
class SeekAccumulator(
    val debounceMs: Long = 260L
) {
    private var basePositionMs: Long = 0L
    private var pendingDeltaMs: Long = 0L
    private var pendingTargetMs: Long? = null
    private var lastDirection: Int = 0
    private var lastInputTimeMs: Long = 0L

    fun hasPending(): Boolean = pendingTargetMs != null

    fun pendingTargetOrNull(): Long? = pendingTargetMs

    fun pendingDeltaMs(): Long = pendingDeltaMs

    fun addSeek(
        currentPosMs: Long,
        durationMs: Long,
        deltaMs: Long,
        nowMs: Long = System.nanoTime() / 1_000_000L
    ): Long {
        val dir = when {
            deltaMs > 0L -> 1
            deltaMs < 0L -> -1
            else -> 0
        }
        val safeCurrent = currentPosMs.coerceAtLeast(0L)
        if (dir == 0) {
            return clampPosition(pendingTargetMs ?: safeCurrent, durationMs)
        }

        if (pendingTargetMs != null && dir == lastDirection) {
            pendingDeltaMs += deltaMs
        } else {
            // direction flipped or fresh seek, so drop the stale target
            basePositionMs = safeCurrent
            pendingDeltaMs = deltaMs
        }

        val clamped = clampPosition(basePositionMs + pendingDeltaMs, durationMs)
        pendingDeltaMs = clamped - basePositionMs
        pendingTargetMs = clamped
        lastDirection = dir
        lastInputTimeMs = nowMs
        return clamped
    }

    fun shouldFlush(nowMs: Long = System.nanoTime() / 1_000_000L): Boolean {
        return pendingTargetMs != null && (nowMs - lastInputTimeMs) >= debounceMs
    }

    fun flush(): Long? {
        val target = pendingTargetMs
        cancel()
        return target
    }

    fun cancel() {
        basePositionMs = 0L
        pendingDeltaMs = 0L
        pendingTargetMs = null
        lastDirection = 0
        lastInputTimeMs = 0L
    }

    private fun clampPosition(posMs: Long, durationMs: Long): Long {
        return if (durationMs > 0L) posMs.coerceIn(0L, durationMs) else posMs.coerceAtLeast(0L)
    }
}
