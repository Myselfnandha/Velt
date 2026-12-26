package com.tgpowersuite.app.service

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import androidx.activity.result.ActivityResultLauncher
import com.tgpowersuite.app.R
import com.tgpowersuite.app.data.LocalDbHelper
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.util.Locale

enum class PlayerKind {
    MPV_NOVA,
    MPV_JDTECH,
    MPV,
    JUST_PLAYER,
    VLC,
    MX_FREE,
    MX_PRO,
    SYSTEM_CHOOSER,
}

data class InstalledPlayer(
    val kind: PlayerKind,
    val packageName: String?,
    val displayName: String,
)

data class PlaybackContext(
    val chatId: Long,
    val messageId: Long,
    val title: String,
    val filename: String,
    val knownDurationMs: Long = 0L,
)

data class PlaybackResult(
    val positionMs: Long,
    val durationMs: Long,
    val completed: Boolean,
)

/**
 * Launches external players (VLC, MX Player Free/Pro, or Android chooser) against the local
 * Rust HTTP Byte-Range proxy and persists returned playback resume positions into [LocalDbHelper].
 */
object ExternalPlayerLauncher {

    const val PKG_MPV_NOVA = "com.mpvnova"
    const val PKG_MPV_JDTECH = "dev.jdtech.mpv"
    const val PKG_MPV = "is.xyz.mpv"
    const val PKG_JUST_PLAYER = "com.brouken.player"
    const val PKG_VLC = "org.videolan.vlc"
    const val PKG_MX_FREE = "com.mxtech.videoplayer.ad"
    const val PKG_MX_PRO = "com.mxtech.videoplayer.pro"

    private const val COMPLETION_THRESHOLD_PERCENT = 90L
    private const val MIN_RESUME_SAVE_MS = 3_000L

    private val EXTENSION_MIME_MAP = mapOf(
        "mkv" to "video/x-matroska",
        "mp4" to "video/mp4",
        "m4v" to "video/mp4",
        "mov" to "video/quicktime",
        "avi" to "video/x-msvideo",
        "webm" to "video/webm",
        "ts" to "video/mp2t",
        "m2ts" to "video/mp2t",
        "flv" to "video/x-flv",
        "3gp" to "video/3gpp",
        "mp3" to "audio/mpeg",
        "m4a" to "audio/mp4",
        "aac" to "audio/aac",
        "flac" to "audio/flac",
        "ogg" to "audio/ogg",
        "opus" to "audio/ogg",
        "wav" to "audio/wav",
    )

    fun getInstalledPlayers(context: Context): List<InstalledPlayer> {
        val pm = context.packageManager
        val list = mutableListOf<InstalledPlayer>()
        if (isPackageInstalled(pm, PKG_MPV_NOVA)) {
            list += InstalledPlayer(PlayerKind.MPV_NOVA, PKG_MPV_NOVA, "mpvNova")
        }
        if (isPackageInstalled(pm, PKG_MPV_JDTECH)) {
            list += InstalledPlayer(PlayerKind.MPV_JDTECH, PKG_MPV_JDTECH, "mpv (jdtech)")
        }
        if (isPackageInstalled(pm, PKG_MPV)) {
            list += InstalledPlayer(PlayerKind.MPV, PKG_MPV, "mpv-android")
        }
        if (isPackageInstalled(pm, PKG_JUST_PLAYER)) {
            list += InstalledPlayer(PlayerKind.JUST_PLAYER, PKG_JUST_PLAYER, "Just Player")
        }
        if (isPackageInstalled(pm, PKG_VLC)) {
            list += InstalledPlayer(PlayerKind.VLC, PKG_VLC, "VLC for Android")
        }
        if (isPackageInstalled(pm, PKG_MX_PRO)) {
            list += InstalledPlayer(PlayerKind.MX_PRO, PKG_MX_PRO, "MX Player Pro")
        }
        if (isPackageInstalled(pm, PKG_MX_FREE)) {
            list += InstalledPlayer(PlayerKind.MX_FREE, PKG_MX_FREE, "MX Player")
        }
        list += InstalledPlayer(PlayerKind.SYSTEM_CHOOSER, null, "System Chooser")
        return list
    }

    /** Returns the highest-priority installed mpv-family package, or null if none installed. */
    fun findPreferredMpvPackage(context: Context): String? {
        val pm = context.packageManager
        return listOf(PKG_MPV_NOVA, PKG_MPV_JDTECH, PKG_MPV, PKG_JUST_PLAYER)
            .firstOrNull { isPackageInstalled(pm, it) }
    }

    fun resolveMimeType(filename: String, declaredMimeType: String?): String {
        val cleaned = declaredMimeType?.trim().orEmpty()
        if (cleaned.isNotEmpty() && cleaned != "application/octet-stream") {
            return cleaned
        }
        val ext = filename.substringAfterLast('.', "").lowercase(Locale.ROOT)
        return EXTENSION_MIME_MAP[ext] ?: "video/*"
    }

    /**
     * Appends a short-lived single-stream query token (`?st=<token>`) to a local core stream URL,
     * replacing any process-wide path stream token with `st` so neither the master `X-Core-Token`
     * nor the process-wide path token is leaked to non-allowlisted or native players.
     */
    fun appendStreamToken(streamUrl: String, streamToken: String?): String {
        val token = streamToken?.trim().orEmpty()
        if (token.isEmpty()) return streamUrl
        val uri = Uri.parse(streamUrl)
        val scheme = uri.scheme?.lowercase(Locale.ROOT)
        val host = uri.host?.lowercase(Locale.ROOT)
        if ((scheme != "http" && scheme != "https") || (host != "127.0.0.1" && host != "localhost")) {
            return streamUrl
        }
        val segments = uri.pathSegments
        val builder = uri.buildUpon()
        if (segments.size >= 5 && segments[0] == "stream") {
            builder.path("")
            segments.forEachIndexed { index, segment ->
                builder.appendPath(if (index == 1) "st" else segment)
            }
        }
        if (uri.getQueryParameter("st").isNullOrEmpty()) {
            builder.appendQueryParameter("st", token)
        }
        return builder.build().toString()
    }

    /**
     * Builds an ACTION_VIEW Intent with player-specific resume/result extras, or wraps it in
     * a system chooser when [targetPackage] is null.
     */
    fun buildPlayIntent(
        context: Context,
        streamUrl: String,
        title: String,
        filename: String,
        mimeType: String? = null,
        resumePositionMs: Long = 0L,
        targetPackage: String? = null,
        chooserTitle: String? = null,
        headers: Map<String, String> = emptyMap(),
        streamToken: String? = null,
    ): Intent {
        val effectivePkg = targetPackage?.takeIf {
            it.isNotBlank() && isPackageInstalled(context.packageManager, it)
        }
        val allowedPackages = setOf(
            PKG_MPV_NOVA, PKG_MPV_JDTECH, PKG_MPV, PKG_JUST_PLAYER,
            PKG_VLC, PKG_MX_FREE, PKG_MX_PRO,
        )
        // don't leak local core auth token to arbitrary chooser apps
        val effectiveHeaders = if (effectivePkg != null && effectivePkg in allowedPackages) {
            headers
        } else {
            headers.filterKeys { !it.equals("X-Core-Token", ignoreCase = true) }
        }
        val effectiveStreamUrl = appendStreamToken(streamUrl, streamToken)

        val resolvedMime = resolveMimeType(filename, mimeType)
        val base = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(Uri.parse(effectiveStreamUrl), resolvedMime)
            putExtra("title", title)
            addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP)
            if (effectiveHeaders.isNotEmpty()) {
                val headerArray = effectiveHeaders.entries.flatMap { (k, v) -> listOf(k, v) }.toTypedArray()
                val headerLines = effectiveHeaders.entries.joinToString("\r\n") { (k, v) -> "$k: $v" }
                putExtra("headers", headerArray)
                putExtra("http-header-fields", headerLines)
            }
        }

        return when (effectivePkg) {
            PKG_MPV_NOVA, PKG_MPV_JDTECH, PKG_MPV, PKG_JUST_PLAYER -> {
                base.setPackage(effectivePkg)
                base.putExtra("return_result", true)
                if (resumePositionMs > 0L) {
                    base.putExtra(
                        "position",
                        resumePositionMs.coerceAtMost(Int.MAX_VALUE.toLong()).toInt(),
                    )
                    base.putExtra("position_ms", resumePositionMs)
                }
                base
            }

            PKG_VLC -> {
                base.setPackage(PKG_VLC)
                base.putExtra("from_start", resumePositionMs <= 0L)
                if (resumePositionMs > 0L) {
                    base.putExtra("position", resumePositionMs)
                }
                base
            }

            PKG_MX_FREE, PKG_MX_PRO -> {
                base.setPackage(effectivePkg)
                base.putExtra("return_result", true)
                if (resumePositionMs > 0L) {
                    base.putExtra(
                        "position",
                        resumePositionMs.coerceAtMost(Int.MAX_VALUE.toLong()).toInt(),
                    )
                }
                base
            }

            else -> {
                base.putExtra("return_result", true)
                if (resumePositionMs > 0L) {
                    base.putExtra("position", resumePositionMs)
                }
                Intent.createChooser(
                    base,
                    chooserTitle ?: context.getString(R.string.chooser_watch_with),
                )
            }
        }
    }

    /**
     * Starts [StreamingForegroundService] to keep the local HTTP proxy alive and launches
     * the external player via [launcher]. Falls back to system chooser if targeted app fails.
     */
    fun launchForResult(
        context: Context,
        launcher: ActivityResultLauncher<Intent>,
        streamUrl: String,
        playback: PlaybackContext,
        mimeType: String? = null,
        resumePositionMs: Long = 0L,
        targetPackage: String? = null,
        headers: Map<String, String> = emptyMap(),
        streamToken: String? = null,
    ): Result<Unit> {
        StreamingForegroundService.startStreamingSession(
            context = context,
            title = playback.title,
            filename = playback.filename,
        )

        val primaryIntent = buildPlayIntent(
            context = context,
            streamUrl = streamUrl,
            title = playback.title,
            filename = playback.filename,
            mimeType = mimeType,
            resumePositionMs = resumePositionMs,
            targetPackage = targetPackage,
            headers = headers,
            streamToken = streamToken,
        )

        return try {
            launcher.launch(primaryIntent)
            Result.success(Unit)
        } catch (_: ActivityNotFoundException) {
            if (targetPackage != null) {
                val fallback = buildPlayIntent(
                    context = context,
                    streamUrl = streamUrl,
                    title = playback.title,
                    filename = playback.filename,
                    mimeType = mimeType,
                    resumePositionMs = resumePositionMs,
                    targetPackage = null,
                    headers = headers,
                    streamToken = streamToken,
                )
                try {
                    launcher.launch(fallback)
                    Result.success(Unit)
                } catch (e: ActivityNotFoundException) {
                    StreamingForegroundService.stopStreamingSession(context)
                    Result.failure(e)
                }
            } else {
                StreamingForegroundService.stopStreamingSession(context)
                Result.failure(IllegalStateException(context.getString(R.string.error_no_player_found)))
            }
        }
    }

    /**
     * Parses VLC (`extra_position` / `extra_duration`) and MX Player (`position` / `duration` / `end_by`)
     * activity results and updates `continue_watching` + `sniffer_detections` in [LocalDbHelper].
     */
    suspend fun extractAndSavePlaybackResult(
        db: LocalDbHelper,
        data: Intent?,
        playback: PlaybackContext,
    ): PlaybackResult? = withContext(Dispatchers.IO) {
        val extras = data?.extras ?: return@withContext null
        val positionMs = extras.getFlexibleLong("extra_position", "position", "position_ms") ?: return@withContext null
        val reportedDurationMs = extras.getFlexibleLong("extra_duration", "duration", "duration_ms") ?: 0L
        val durationMs = if (reportedDurationMs > 0L) reportedDurationMs else playback.knownDurationMs
        val endBy = extras.getString("end_by").orEmpty()

        val completed = endBy == "playback_completion" ||
            (durationMs > 0L && positionMs >= (durationMs * COMPLETION_THRESHOLD_PERCENT) / 100L)

        if (completed) {
            db.deleteContinueWatching(playback.chatId, playback.messageId)
            db.markPlaybackCompleted(
                chatId = playback.chatId,
                messageId = playback.messageId,
                title = playback.title,
                filename = playback.filename,
            )
        } else if (positionMs >= MIN_RESUME_SAVE_MS) {
            db.upsertContinueWatching(
                chatId = playback.chatId,
                messageId = playback.messageId,
                title = playback.title,
                filename = playback.filename,
                positionMs = positionMs,
                durationMs = durationMs,
            )
            db.markMessageWatched(playback.chatId, playback.messageId)
        }

        PlaybackResult(
            positionMs = positionMs,
            durationMs = durationMs,
            completed = completed,
        )
    }

    private fun isPackageInstalled(pm: PackageManager, packageName: String): Boolean {
        return try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                pm.getPackageInfo(packageName, PackageManager.PackageInfoFlags.of(0))
            } else {
                @Suppress("DEPRECATION")
                pm.getPackageInfo(packageName, 0)
            }
            true
        } catch (_: PackageManager.NameNotFoundException) {
            false
        }
    }

    @Suppress("DEPRECATION")
    private fun Bundle.getFlexibleLong(vararg keys: String): Long? {
        for (key in keys) {
            if (!containsKey(key)) continue
            when (val raw = get(key)) {
                is Long -> if (raw >= 0L) return raw
                is Int -> if (raw >= 0) return raw.toLong()
                is Double -> if (raw >= 0.0) return raw.toLong()
            }
        }
        return null
    }
}
