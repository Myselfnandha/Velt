package com.tgpowersuite.app.tv.ui.models

import java.util.Locale

enum class TvNavDestination(val label: String) {
    CINEMA("Cinema"),
    SETTINGS("Settings"),
}

enum class TvChatCategory(val label: String) {
    ALL("All"),
    CHANNELS("Channels"),
    GROUPS("Groups"),
    SUPERGROUPS("Supergroups"),
    PRIVATE("Private"),
    BOTS("Bots"),
}

enum class TvGridSort(val label: String) {
    NEWEST("Newest"),
    OLDEST("Oldest"),
    LARGEST("Largest"),
    SMALLEST("Smallest"),
    NAME("Name"),
}

data class TvAccountBadge(
    val name: String,
    val avatarUrl: String? = null,
    val avatarBytes: ByteArray? = null,
    val isConnected: Boolean = true,
) {
    override fun equals(other: Any?): Boolean {
        if (this === other) return true
        if (other !is TvAccountBadge) return false
        return name == other.name &&
            avatarUrl == other.avatarUrl &&
            avatarBytes.contentEquals(other.avatarBytes) &&
            isConnected == other.isConnected
    }

    override fun hashCode(): Int {
        var result = name.hashCode()
        result = 31 * result + (avatarUrl?.hashCode() ?: 0)
        result = 31 * result + (avatarBytes?.contentHashCode() ?: 0)
        result = 31 * result + isConnected.hashCode()
        return result
    }
}

data class TvUpdateState(
    val autoUpdateEnabled: Boolean = true,
    val minorUpdatesEnabled: Boolean = false,
    val telemetryEnabled: Boolean = true,
    val currentVersion: String = "",
    val availableVersion: String? = null,
    val isChecking: Boolean = false,
    val isDownloading: Boolean = false,
    val downloadProgress: Int? = null,
    val downloadedApkPath: String? = null,
    val statusMessage: String? = null,
) {
    val hasUpdateAvailable: Boolean get() = !availableVersion.isNullOrBlank()
    val isReadyToInstall: Boolean get() = !downloadedApkPath.isNullOrBlank()
    val shouldShowBadge: Boolean get() = hasUpdateAvailable || isReadyToInstall
}

data class TvDialogItem(
    val chatId: Long,
    val title: String,
    val username: String? = null,
    val kind: String = "channel",
    val unreadCount: Int = 0,
    val isForum: Boolean = false,
    val isSupergroup: Boolean = kind.equals("supergroup", ignoreCase = true) || isForum,
    val avatarUrl: String? = null,
    val avatarBytes: ByteArray? = null,
) {
    val hasUnread: Boolean get() = unreadCount > 0

    val category: TvChatCategory
        get() = when (kind.trim().lowercase(Locale.US)) {
            "channel" -> TvChatCategory.CHANNELS
            "group" -> TvChatCategory.GROUPS
            "supergroup" -> TvChatCategory.SUPERGROUPS
            "bot" -> TvChatCategory.BOTS
            "private", "user", "saved_messages", "saved" -> TvChatCategory.PRIVATE
            else -> if (isSupergroup) TvChatCategory.SUPERGROUPS else TvChatCategory.GROUPS
        }

    fun matchesCategory(selected: TvChatCategory): Boolean =
        selected == TvChatCategory.ALL || category == selected

    override fun equals(other: Any?): Boolean {
        if (this === other) return true
        if (other !is TvDialogItem) return false
        return chatId == other.chatId &&
            title == other.title &&
            username == other.username &&
            kind == other.kind &&
            unreadCount == other.unreadCount &&
            isForum == other.isForum &&
            isSupergroup == other.isSupergroup &&
            avatarUrl == other.avatarUrl &&
            avatarBytes.contentEquals(other.avatarBytes)
    }

    override fun hashCode(): Int {
        var result = chatId.hashCode()
        result = 31 * result + title.hashCode()
        result = 31 * result + (username?.hashCode() ?: 0)
        result = 31 * result + kind.hashCode()
        result = 31 * result + unreadCount
        result = 31 * result + isForum.hashCode()
        result = 31 * result + isSupergroup.hashCode()
        result = 31 * result + (avatarUrl?.hashCode() ?: 0)
        result = 31 * result + (avatarBytes?.contentHashCode() ?: 0)
        return result
    }
}

data class TvForumTopicItem(
    val id: Int,
    val title: String,
    val iconColor: Int? = null,
    val unreadCount: Int = 0,
    val lastDateSec: Long = 0L,
    val closed: Boolean = false,
    val pinned: Boolean = false,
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
