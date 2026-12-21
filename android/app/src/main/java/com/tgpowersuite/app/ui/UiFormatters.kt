package com.tgpowersuite.app.ui

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.OpenableColumns
import android.widget.Toast
import com.tgpowersuite.app.service.ActiveTransferItem
import com.tgpowersuite.app.service.ExternalPlayerLauncher
import com.tgpowersuite.app.service.MediaDownloadManager
import com.tgpowersuite.app.service.PlaybackContext
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

data class StagedUploadFile(
    val file: File,
    val filename: String,
    val mimeType: String,
    val sizeBytes: Long,
)

interface MainPlaybackHost {
    fun launchPlayback(
        playback: PlaybackContext,
        mimeType: String? = null,
        resumePositionMs: Long = 0L,
    )

    fun enqueueDownload(
        chatId: Long,
        messageId: Long,
        filename: String,
        mimeType: String,
        sizeBytes: Long,
    )

    fun openTransfersTab()
    fun openSettingsTab()
}

object UiFormatters {

    const val PREF_SYSTEM_CHOOSER = "__system_chooser__"
    private const val UPLOAD_CACHE_DIR = "uploads"
    private const val STALE_UPLOAD_AGE_MS = 12L * 60L * 60L * 1000L

    fun formatBytes(bytes: Long): String {
        if (bytes <= 0L) return "0 B"
        val units = arrayOf("B", "KB", "MB", "GB", "TB")
        var value = bytes.toDouble()
        var unitIdx = 0
        while (value >= 1024.0 && unitIdx < units.lastIndex) {
            value /= 1024.0
            unitIdx++
        }
        return if (unitIdx == 0) {
            "$bytes B"
        } else {
            String.format(Locale.US, "%.2f %s", value, units[unitIdx])
        }
    }

    fun formatSpeed(bps: Long): String {
        if (bps <= 0L) return "0 KB/s"
        val mb = bps / (1024.0 * 1024.0)
        return if (mb >= 1.0) {
            String.format(Locale.US, "%.1f MB/s", mb)
        } else {
            String.format(Locale.US, "%d KB/s", (bps / 1024L).coerceAtLeast(1L))
        }
    }

    fun formatDurationSecs(seconds: Int): String {
        if (seconds <= 0) return ""
        val h = seconds / 3600
        val m = (seconds % 3600) / 60
        val s = seconds % 60
        return if (h > 0) {
            String.format(Locale.US, "%d:%02d:%02d", h, m, s)
        } else {
            String.format(Locale.US, "%02d:%02d", m, s)
        }
    }

    fun formatDurationMs(ms: Long): String {
        if (ms <= 0L) return "00:00"
        return formatDurationSecs((ms / 1000L).toInt().coerceAtLeast(1))
    }

    fun formatEpochSeconds(epochSecs: Long): String {
        if (epochSecs <= 0L) return ""
        return formatEpochMillis(epochSecs * 1000L)
    }

    fun formatEpochMillis(epochMillis: Long): String {
        if (epochMillis <= 0L) return ""
        val sdf = SimpleDateFormat("MMM d, HH:mm", Locale.getDefault())
        return sdf.format(Date(epochMillis))
    }

    fun initialsFor(title: String): String {
        val parts = title.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }
        if (parts.isEmpty()) return "TG"
        if (parts.size == 1) return parts[0].take(2).uppercase(Locale.getDefault())
        return (parts[0].take(1) + parts[1].take(1)).uppercase(Locale.getDefault())
    }

    /**
     * Resolves stored player preference:
     * - [PREF_SYSTEM_CHOOSER] -> null (triggers Android Intent chooser)
     * - explicit package -> that package if installed, else fallback
     * - null / blank ("Auto") -> best installed player (VLC > MX Pro > MX Free > chooser)
     */
    fun resolvePreferredPlayerPackage(context: Context, savedPref: String?): String? {
        if (savedPref == PREF_SYSTEM_CHOOSER) return null
        val installed = ExternalPlayerLauncher.getInstalledPlayers(context)
        if (!savedPref.isNullOrBlank()) {
            if (installed.any { it.packageName == savedPref }) {
                return savedPref
            }
        }
        return installed.firstOrNull { it.packageName != null }?.packageName
    }

    /**
     * Safely copies a `content://` or `file://` URI into `cacheDir/uploads/` before handing the
     * local file path to [com.tgpowersuite.app.service.StreamingForegroundService.enqueueUpload].
     */
    suspend fun stageContentUriToUploads(
        context: Context,
        uri: Uri,
        index: Int = 0,
    ): Result<StagedUploadFile> = withContext(Dispatchers.IO) {
        runCatching {
            val resolver = context.contentResolver
            var rawName: String? = null
            if (uri.scheme == "content") {
                resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                    if (c.moveToFirst()) {
                        val nameIdx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                        if (nameIdx >= 0) {
                            rawName = c.getString(nameIdx)
                        }
                    }
                }
            }
            if (rawName.isNullOrBlank()) {
                rawName = uri.lastPathSegment?.substringAfterLast('/')
            }
            val safeName = MediaDownloadManager.sanitizeFilename(rawName.orEmpty().ifBlank { "upload_$index" })
            val detectedMime = resolver.getType(uri)
            val resolvedMime = ExternalPlayerLauncher.resolveMimeType(safeName, detectedMime)

            val uploadsDir = File(context.cacheDir, UPLOAD_CACHE_DIR).apply { mkdirs() }
            val dest = File(uploadsDir, "${System.currentTimeMillis()}_${index}_$safeName")

            try {
                resolver.openInputStream(uri)?.use { input ->
                    FileOutputStream(dest).use { output ->
                        input.copyTo(output, bufferSize = 256 * 1024)
                        output.flush()
                    }
                } ?: throw IllegalStateException("Cannot open selected file: $safeName")

                val size = dest.length()
                if (size <= 0L) {
                    dest.delete()
                    throw IllegalStateException("Selected file is empty (0 bytes): $safeName")
                }

                StagedUploadFile(
                    file = dest,
                    filename = safeName,
                    mimeType = resolvedMime,
                    sizeBytes = size,
                )
            } catch (t: Throwable) {
                runCatching { dest.delete() }
                throw t
            }
        }
    }

    fun pruneOldUploadStagingFiles(context: Context, activeTransfers: List<ActiveTransferItem>) {
        if (activeTransfers.any { it.kind == "upload" }) return
        val uploadsDir = File(context.cacheDir, UPLOAD_CACHE_DIR)
        if (!uploadsDir.exists() || !uploadsDir.isDirectory) return
        val cutoff = System.currentTimeMillis() - STALE_UPLOAD_AGE_MS
        uploadsDir.listFiles()?.forEach { f ->
            if (f.isFile && f.lastModified() < cutoff) {
                runCatching { f.delete() }
            }
        }
    }

    fun openExternalUrl(context: Context, rawUrl: String) {
        val trimmed = rawUrl.trim()
        if (trimmed.isEmpty()) return
        val normalized = if (trimmed.startsWith("http://", ignoreCase = true) ||
            trimmed.startsWith("https://", ignoreCase = true)
        ) {
            trimmed
        } else {
            "https://$trimmed"
        }
        val intent = Intent(Intent.ACTION_VIEW, Uri.parse(normalized)).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        try {
            context.startActivity(intent)
        } catch (_: ActivityNotFoundException) {
            Toast.makeText(context, "No browser app found to open link", Toast.LENGTH_SHORT).show()
        }
    }
}
