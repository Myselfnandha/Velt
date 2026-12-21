package com.tgpowersuite.app.service

import android.content.ContentValues
import android.content.Context
import android.media.MediaScannerConnection
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import androidx.annotation.RequiresApi
import com.tgpowersuite.app.data.LocalDbHelper
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.URL

data class DownloadProgress(
    val bytesDownloaded: Long,
    val totalBytes: Long,
    val speedBps: Long,
) {
    val progressPercent: Int
        get() = if (totalBytes > 0L) ((bytesDownloaded * 100L) / totalBytes).toInt().coerceIn(0, 100) else 0
}

data class DownloadResult(
    val transferId: Long,
    val uriOrPath: String,
    val bytesWritten: Long,
)

/**
 * Streams files from the local Rust HTTP proxy straight into `Downloads/TGPowerSuite` via
 * MediaStore.Downloads (API 29+) or public Downloads (API 26-28) and logs history in [LocalDbHelper].
 */
object MediaDownloadManager {

    private const val SUBFOLDER = "TGPowerSuite"
    private const val BUFFER_BYTES = 256 * 1024
    private const val PROGRESS_EMIT_INTERVAL_MS = 350L

    suspend fun downloadToDownloads(
        context: Context,
        db: LocalDbHelper,
        streamUrl: String,
        chatId: Long,
        messageId: Long,
        filename: String,
        mimeType: String,
        expectedSizeBytes: Long = 0L,
        onProgress: ((DownloadProgress) -> Unit)? = null,
    ): DownloadResult = withContext(Dispatchers.IO) {
        val safeName = sanitizeFilename(filename)
        val resolvedMime = ExternalPlayerLauncher.resolveMimeType(safeName, mimeType)
        val transferId = db.insertTransfer(
            kind = LocalDbHelper.KIND_DOWNLOAD,
            chatId = chatId,
            messageId = messageId,
            filename = safeName,
            sizeBytes = expectedSizeBytes,
            status = LocalDbHelper.STATUS_RUNNING,
        )

        val conn = (URL(streamUrl).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 15_000
            readTimeout = 60_000
            useCaches = false
        }

        try {
            val code = conn.responseCode
            if (code !in 200..299) {
                throw IOException("Stream HTTP $code while downloading $safeName")
            }

            val totalBytes = when {
                expectedSizeBytes > 0L -> expectedSizeBytes
                conn.contentLengthLong > 0L -> conn.contentLengthLong
                else -> 0L
            }

            val writtenResult = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                downloadViaMediaStore(
                    context = context,
                    input = conn.inputStream,
                    filename = safeName,
                    mimeType = resolvedMime,
                    totalBytes = totalBytes,
                    onProgress = onProgress,
                )
            } else {
                downloadViaLegacyPublicDir(
                    context = context,
                    input = conn.inputStream,
                    filename = safeName,
                    mimeType = resolvedMime,
                    totalBytes = totalBytes,
                    onProgress = onProgress,
                )
            }

            db.updateTransferStatus(
                id = transferId,
                status = LocalDbHelper.STATUS_COMPLETED,
                sizeBytes = writtenResult.second,
                uriOrPath = writtenResult.first,
            )

            DownloadResult(
                transferId = transferId,
                uriOrPath = writtenResult.first,
                bytesWritten = writtenResult.second,
            )
        } catch (ce: CancellationException) {
            db.updateTransferStatus(transferId, LocalDbHelper.STATUS_CANCELLED)
            throw ce
        } catch (t: Throwable) {
            db.updateTransferStatus(transferId, LocalDbHelper.STATUS_FAILED)
            throw t
        } finally {
            conn.disconnect()
        }
    }

    @RequiresApi(Build.VERSION_CODES.Q)
    private suspend fun downloadViaMediaStore(
        context: Context,
        input: InputStream,
        filename: String,
        mimeType: String,
        totalBytes: Long,
        onProgress: ((DownloadProgress) -> Unit)?,
    ): Pair<String, Long> {
        val resolver = context.contentResolver
        val values = ContentValues().apply {
            put(MediaStore.Downloads.DISPLAY_NAME, filename)
            put(MediaStore.Downloads.MIME_TYPE, mimeType)
            put(MediaStore.Downloads.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/$SUBFOLDER")
            put(MediaStore.Downloads.IS_PENDING, 1)
        }

        val itemUri: Uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
            ?: throw IOException("Failed to create MediaStore download entry for $filename")

        try {
            val bytesWritten = resolver.openOutputStream(itemUri)?.use { output ->
                copyWithProgress(input, output, totalBytes, onProgress)
            } ?: throw IOException("Unable to open output stream for $itemUri")

            val publishValues = ContentValues().apply {
                put(MediaStore.Downloads.IS_PENDING, 0)
            }
            resolver.update(itemUri, publishValues, null, null)
            return itemUri.toString() to bytesWritten
        } catch (t: Throwable) {
            runCatching { resolver.delete(itemUri, null, null) }
            throw t
        }
    }

    @Suppress("DEPRECATION")
    private suspend fun downloadViaLegacyPublicDir(
        context: Context,
        input: InputStream,
        filename: String,
        mimeType: String,
        totalBytes: Long,
        onProgress: ((DownloadProgress) -> Unit)?,
    ): Pair<String, Long> {
        val baseDir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)
        val targetDir = File(baseDir, SUBFOLDER).apply { mkdirs() }
        val finalFile = uniqueFile(targetDir, filename)
        val partFile = File(targetDir, "${finalFile.name}.part")

        try {
            val bytesWritten = FileOutputStream(partFile).use { output ->
                copyWithProgress(input, output, totalBytes, onProgress)
            }
            if (!partFile.renameTo(finalFile)) {
                throw IOException("Failed to finalize downloaded file ${finalFile.absolutePath}")
            }
            MediaScannerConnection.scanFile(
                context,
                arrayOf(finalFile.absolutePath),
                arrayOf(mimeType),
                null,
            )
            return finalFile.absolutePath to bytesWritten
        } catch (t: Throwable) {
            runCatching { partFile.delete() }
            throw t
        }
    }

    private suspend fun copyWithProgress(
        input: InputStream,
        output: OutputStream,
        totalBytes: Long,
        onProgress: ((DownloadProgress) -> Unit)?,
    ): Long {
        val ctx = currentCoroutineContext()
        val buffer = ByteArray(BUFFER_BYTES)
        var totalRead = 0L
        var windowBytes = 0L
        var windowStartMs = System.currentTimeMillis()
        var lastEmitMs = 0L

        while (true) {
            ctx.ensureActive()
            val read = input.read(buffer)
            if (read < 0) break
            if (read == 0) continue

            output.write(buffer, 0, read)
            totalRead += read
            windowBytes += read

            val now = System.currentTimeMillis()
            if (onProgress != null && now - lastEmitMs >= PROGRESS_EMIT_INTERVAL_MS) {
                val elapsedMs = (now - windowStartMs).coerceAtLeast(1L)
                val speedBps = (windowBytes * 1000L) / elapsedMs
                onProgress(DownloadProgress(totalRead, totalBytes, speedBps))
                lastEmitMs = now
                if (elapsedMs >= 2000L) {
                    windowBytes = 0L
                    windowStartMs = now
                }
            }
        }
        output.flush()
        onProgress?.invoke(DownloadProgress(totalRead, totalBytes.coerceAtLeast(totalRead), 0L))
        return totalRead
    }

    private fun uniqueFile(dir: File, filename: String): File {
        var candidate = File(dir, filename)
        if (!candidate.exists()) return candidate
        val dot = filename.lastIndexOf('.')
        val stem = if (dot > 0) filename.substring(0, dot) else filename
        val ext = if (dot > 0) filename.substring(dot) else ""
        var counter = 1
        while (candidate.exists()) {
            candidate = File(dir, "${stem}_($counter)$ext")
            counter++
        }
        return candidate
    }

    fun sanitizeFilename(raw: String): String {
        val cleaned = raw.trim()
            .replace(Regex("[\\\\/:*?\"<>|\\p{Cntrl}]"), "_")
            .trim('.')
        return cleaned.ifBlank { "tg_media_${System.currentTimeMillis()}" }
    }
}
