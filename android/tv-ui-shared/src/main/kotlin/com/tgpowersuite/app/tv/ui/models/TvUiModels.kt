package com.tgpowersuite.app.tv.ui.models

import java.util.Locale

data class TvDialogItem(
    val chatId: Long,
    val title: String,
    val username: String? = null,
    val kind: String = "channel",
    val unreadCount: Int = 0,
)

data class TvEpisodeInfo(
    val showTitle: String,
    val season: Int,
    val episode: Int,
)

data class TvMediaItem(
    val chatId: Long,
    val messageId: Long,
    val title: String,
    val filename: String,
    val sizeBytes: Long,
    val durationSecs: Int,
    val height: Int,
    val dateEpoch: Long,
    val episodeInfo: TvEpisodeInfo? = null,
    val hasThumb: Boolean = true,
)

data class TvContinueItem(
    val chatId: Long,
    val messageId: Long,
    val title: String,
    val positionMs: Long,
    val durationMs: Long,
)

data class TvChatMsgItem(
    val messageId: Long,
    val text: String,
    val mediaBadge: String? = null,
    val outgoing: Boolean = false,
)

data class TvWatchlistItem(
    val id: Long,
    val pattern: String,
    val chatTitle: String,
    val enabled: Boolean,
    val lastSeason: Int,
    val lastEpisode: Int,
)

data class TvDetectionItem(
    val id: Long,
    val title: String,
    val filename: String,
    val sizeBytes: Long,
    val watched: Boolean,
)

data class TvTransferItem(
    val id: String,
    val filename: String,
    val kind: String,
    val progressPercent: Int,
    val progressBytes: Long,
    val totalBytes: Long,
)

data class TvHistoryItem(
    val id: Long,
    val filename: String,
    val kind: String,
    val sizeBytes: Long,
    val status: String,
)

object TvFormatters {
    fun formatBytes(bytes: Long): String {
        if (bytes <= 0L) return "0 B"
        val units = arrayOf("B", "KB", "MB", "GB", "TB")
        var v = bytes.toDouble()
        var idx = 0
        while (v >= 1024.0 && idx < units.lastIndex) {
            v /= 1024.0
            idx++
        }
        return if (idx == 0) "$bytes B" else String.format(Locale.US, "%.2f %s", v, units[idx])
    }

    fun formatDurationSecs(seconds: Int): String {
        if (seconds <= 0) return ""
        val h = seconds / 3600
        val m = (seconds % 3600) / 60
        val s = seconds % 60
        return if (h > 0) String.format(Locale.US, "%d:%02d:%02d", h, m, s)
        else String.format(Locale.US, "%02d:%02d", m, s)
    }
}
