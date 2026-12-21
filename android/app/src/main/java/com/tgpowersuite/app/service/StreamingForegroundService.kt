package com.tgpowersuite.app.service

import android.Manifest
import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.Build
import android.os.IBinder
import android.provider.OpenableColumns
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.tgpowersuite.app.R
import com.tgpowersuite.app.TgPowerApp
import com.tgpowersuite.app.data.LocalDbHelper
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap

data class ActiveTransferItem(
    val id: String,
    val kind: String,
    val filename: String,
    val progressBytes: Long,
    val totalBytes: Long,
    val speedBps: Long,
) {
    val progressPercent: Int
        get() = if (totalBytes > 0L) ((progressBytes * 100L) / totalBytes).toInt().coerceIn(0, 100) else 0
}

data class StreamingServiceState(
    val isRunning: Boolean = false,
    val isStreamingPlayback: Boolean = false,
    val streamTitle: String? = null,
    val activeTransfers: List<ActiveTransferItem> = emptyList(),
)

/**
 * Foreground service keeping the embedded Rust HTTP Range proxy alive during external media
 * playback and executing background download/upload jobs with live progress notifications.
 */
class StreamingForegroundService : Service() {

    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val activeJobs = ConcurrentHashMap<String, Job>()
    private val transferItems = ConcurrentHashMap<String, ActiveTransferItem>()

    @Volatile
    private var streamingActive: Boolean = false

    @Volatile
    private var streamTitle: String? = null

    @Volatile
    private var lastNotificationUpdateMs: Long = 0L

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val action = intent?.action

        if (action == ACTION_STOP) {
            stopAllAndShutdown()
            return START_NOT_STICKY
        }

        // Always enter foreground synchronously to satisfy Android O+ startForeground contract.
        promoteToForeground(buildStatusNotification(), incomingAction = action)

        when (action) {
            ACTION_START_STREAM -> {
                streamingActive = true
                streamTitle = intent.getStringExtra(EXTRA_TITLE)
                    ?.takeIf { it.isNotBlank() }
                    ?: intent.getStringExtra(EXTRA_FILENAME)
                publishState()
                refreshForegroundNotification(force = true)
                serviceScope.launch {
                    runCatching { TgPowerApp.instance.ensureCoreReady() }
                }
            }

            ACTION_STOP_STREAM -> {
                streamingActive = false
                streamTitle = null
                publishState()
                maybeStopOrRefresh()
            }

            ACTION_ENQUEUE_DOWNLOAD -> {
                val rawChatId = intent.getLongExtra(EXTRA_CHAT_ID, 0L)
                val chatId = if (rawChatId != 0L) {
                    rawChatId
                } else {
                    TgPowerApp.instance.credentialStore.getAccountMetadata(0)?.userId?.takeIf { it > 0L } ?: 0L
                }
                val messageId = intent.getLongExtra(EXTRA_MESSAGE_ID, 0L)
                val filename = intent.getStringExtra(EXTRA_FILENAME).orEmpty().ifBlank { "media_$messageId" }
                val mimeType = intent.getStringExtra(EXTRA_MIME_TYPE).orEmpty().ifBlank { "application/octet-stream" }
                val sizeBytes = intent.getLongExtra(EXTRA_SIZE_BYTES, 0L)
                if (chatId != 0L && messageId != 0L) {
                    launchDownload(chatId, messageId, filename, mimeType, sizeBytes)
                } else {
                    maybeStopOrRefresh()
                }
            }

            ACTION_ENQUEUE_UPLOAD -> {
                val rawChatId = intent.getLongExtra(EXTRA_CHAT_ID, 0L)
                val chatId = if (rawChatId != 0L) {
                    rawChatId
                } else {
                    TgPowerApp.instance.credentialStore.getAccountMetadata(0)?.userId?.takeIf { it > 0L } ?: 0L
                }
                val source = intent.getStringExtra(EXTRA_SOURCE_URI_OR_PATH).orEmpty()
                val filename = intent.getStringExtra(EXTRA_FILENAME).orEmpty()
                val mimeType = intent.getStringExtra(EXTRA_MIME_TYPE).orEmpty().ifBlank { "application/octet-stream" }
                val caption = intent.getStringExtra(EXTRA_CAPTION).orEmpty()
                if (chatId != 0L && source.isNotBlank()) {
                    launchUpload(chatId, source, filename, mimeType, caption)
                } else {
                    maybeStopOrRefresh()
                }
            }
        }

        return START_NOT_STICKY
    }

    override fun onDestroy() {
        activeJobs.values.forEach { it.cancel() }
        activeJobs.clear()
        transferItems.clear()
        streamingActive = false
        streamTitle = null
        _state.value = StreamingServiceState()
        serviceScope.cancel()
        super.onDestroy()
    }

    private fun launchDownload(
        chatId: Long,
        messageId: Long,
        filename: String,
        mimeType: String,
        sizeBytes: Long,
    ) {
        val jobKey = "dl_${chatId}_${messageId}_${UUID.randomUUID()}"
        transferItems[jobKey] = ActiveTransferItem(
            id = jobKey,
            kind = LocalDbHelper.KIND_DOWNLOAD,
            filename = filename,
            progressBytes = 0L,
            totalBytes = sizeBytes,
            speedBps = 0L,
        )
        publishState()
        refreshForegroundNotification(force = true)

        val job = serviceScope.launch {
            val app = TgPowerApp.instance
            try {
                val api = app.ensureCoreReady().getOrThrow()
                val streamInfo = api.getStreamUrl(chatId, messageId, filename)
                val totalExpected = if (sizeBytes > 0L) sizeBytes else streamInfo.sizeBytes
                MediaDownloadManager.downloadToDownloads(
                    context = app,
                    db = app.localDb,
                    streamUrl = streamInfo.url,
                    chatId = chatId,
                    messageId = messageId,
                    filename = filename,
                    mimeType = streamInfo.mimeType.ifBlank { mimeType },
                    expectedSizeBytes = totalExpected,
                ) { progress ->
                    transferItems[jobKey] = ActiveTransferItem(
                        id = jobKey,
                        kind = LocalDbHelper.KIND_DOWNLOAD,
                        filename = filename,
                        progressBytes = progress.bytesDownloaded,
                        totalBytes = progress.totalBytes,
                        speedBps = progress.speedBps,
                    )
                    publishState()
                    refreshForegroundNotification(force = false)
                }
                postResultNotification(
                    title = getString(R.string.notif_download_complete, filename),
                    body = "Saved to Downloads/TGPowerSuite",
                )
            } catch (_: CancellationException) {
                // Cancellation already persisted by MediaDownloadManager.
            } catch (t: Throwable) {
                postResultNotification(
                    title = getString(R.string.notif_download_failed, filename),
                    body = t.message ?: "Transfer error",
                )
            } finally {
                activeJobs.remove(jobKey)
                transferItems.remove(jobKey)
                publishState()
                maybeStopOrRefresh()
            }
        }
        activeJobs[jobKey] = job
    }

    private fun launchUpload(
        chatId: Long,
        sourceUriOrPath: String,
        providedFilename: String,
        mimeType: String,
        caption: String,
    ) {
        val jobKey = "ul_${chatId}_${UUID.randomUUID()}"
        val resolvedName = providedFilename.ifBlank { resolveFilename(sourceUriOrPath) }

        transferItems[jobKey] = ActiveTransferItem(
            id = jobKey,
            kind = LocalDbHelper.KIND_UPLOAD,
            filename = resolvedName,
            progressBytes = 0L,
            totalBytes = 0L,
            speedBps = 0L,
        )
        publishState()
        refreshForegroundNotification(force = true)

        val job = serviceScope.launch {
            val app = TgPowerApp.instance
            var stagedTempFile: File? = null
            var historyId = -1L
            try {
                val (localFile, cleanupNeeded) = resolveToLocalFile(sourceUriOrPath, resolvedName)
                if (cleanupNeeded) stagedTempFile = localFile
                val fileSize = localFile.length()

                historyId = app.localDb.insertTransfer(
                    kind = LocalDbHelper.KIND_UPLOAD,
                    chatId = chatId,
                    messageId = 0L,
                    filename = resolvedName,
                    sizeBytes = fileSize,
                    status = LocalDbHelper.STATUS_RUNNING,
                    uriOrPath = sourceUriOrPath,
                )

                val api = app.ensureCoreReady().getOrThrow()
                val taskId = api.startUpload(
                    chatId = chatId,
                    filePath = localFile.absolutePath,
                    filename = resolvedName,
                    mimeType = mimeType,
                    caption = caption,
                )

                while (true) {
                    val task = api.getTask(taskId)
                    transferItems[jobKey] = ActiveTransferItem(
                        id = jobKey,
                        kind = LocalDbHelper.KIND_UPLOAD,
                        filename = resolvedName,
                        progressBytes = task.progressBytes,
                        totalBytes = if (task.totalBytes > 0L) task.totalBytes else fileSize,
                        speedBps = task.speedBps,
                    )
                    publishState()
                    refreshForegroundNotification(force = false)

                    if (task.isTerminal) {
                        if (task.isSuccess) {
                            app.localDb.updateTransferStatus(
                                id = historyId,
                                status = LocalDbHelper.STATUS_COMPLETED,
                                sizeBytes = fileSize,
                            )
                            postResultNotification(
                                title = getString(R.string.notif_upload_complete, resolvedName),
                                body = "Uploaded to chat $chatId",
                            )
                        } else {
                            app.localDb.updateTransferStatus(historyId, LocalDbHelper.STATUS_FAILED)
                            postResultNotification(
                                title = "Upload failed: $resolvedName",
                                body = task.error ?: "Task ended with status ${task.status}",
                            )
                        }
                        break
                    }
                    delay(500L)
                }
            } catch (ce: CancellationException) {
                app.localDb.updateTransferStatus(historyId, LocalDbHelper.STATUS_CANCELLED)
                throw ce
            } catch (t: Throwable) {
                app.localDb.updateTransferStatus(historyId, LocalDbHelper.STATUS_FAILED)
                postResultNotification(
                    title = "Upload failed: $resolvedName",
                    body = t.message ?: "Upload error",
                )
            } finally {
                stagedTempFile?.delete()
                activeJobs.remove(jobKey)
                transferItems.remove(jobKey)
                publishState()
                maybeStopOrRefresh()
            }
        }
        activeJobs[jobKey] = job
    }

    private suspend fun resolveToLocalFile(source: String, filename: String): Pair<File, Boolean> =
        withContext(Dispatchers.IO) {
            if (!source.startsWith("content://") && !source.startsWith("file://")) {
                return@withContext File(source) to false
            }
            val uri = Uri.parse(source)
            if (uri.scheme == "file" && !uri.path.isNullOrBlank()) {
                return@withContext File(uri.path!!) to false
            }
            val stagingDir = File(cacheDir, "upload_staging").apply { mkdirs() }
            val safeName = MediaDownloadManager.sanitizeFilename(filename)
            val dest = File(stagingDir, "${System.currentTimeMillis()}_$safeName")
            contentResolver.openInputStream(uri)?.use { input ->
                FileOutputStream(dest).use { output ->
                    input.copyTo(output, bufferSize = 256 * 1024)
                }
            } ?: throw IllegalStateException("Cannot read shared URI: $source")
            dest to true
        }

    private fun resolveFilename(source: String): String {
        if (source.startsWith("content://")) {
            val uri = Uri.parse(source)
            contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                if (c.moveToFirst()) {
                    val idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    if (idx >= 0) {
                        val name = c.getString(idx)
                        if (!name.isNullOrBlank()) return name
                    }
                }
            }
        }
        return source.substringAfterLast('/').ifBlank { "upload_${System.currentTimeMillis()}" }
    }

    private fun maybeStopOrRefresh() {
        if (!streamingActive && transferItems.isEmpty()) {
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
        } else {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                promoteToForeground(buildStatusNotification())
            } else {
                refreshForegroundNotification(force = true)
            }
        }
    }

    private fun stopAllAndShutdown() {
        streamingActive = false
        streamTitle = null
        activeJobs.values.forEach { it.cancel() }
        activeJobs.clear()
        transferItems.clear()
        publishState()
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun publishState() {
        _state.update {
            StreamingServiceState(
                isRunning = streamingActive || transferItems.isNotEmpty(),
                isStreamingPlayback = streamingActive,
                streamTitle = streamTitle,
                activeTransfers = transferItems.values.toList(),
            )
        }
    }

    private fun activeForegroundServiceType(incomingAction: String? = null): Int {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) return 0
        val hasMedia = streamingActive || incomingAction == ACTION_START_STREAM
        val hasDataSync = transferItems.isNotEmpty() ||
            incomingAction == ACTION_ENQUEUE_DOWNLOAD ||
            incomingAction == ACTION_ENQUEUE_UPLOAD
        var flags = 0
        if (hasDataSync) flags = flags or ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
        if (hasMedia) flags = flags or ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK
        if (flags == 0) flags = ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
        return flags
    }

    private fun promoteToForeground(notification: Notification, incomingAction: String? = null) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NOTIFICATION_ID_MAIN,
                notification,
                activeForegroundServiceType(incomingAction),
            )
        } else {
            startForeground(NOTIFICATION_ID_MAIN, notification)
        }
    }

    private fun refreshForegroundNotification(force: Boolean) {
        val now = System.currentTimeMillis()
        if (!force && now - lastNotificationUpdateMs < 500L) return
        lastNotificationUpdateMs = now
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.notify(NOTIFICATION_ID_MAIN, buildStatusNotification())
    }

    private fun buildStatusNotification(): Notification {
        val stopIntent = Intent(this, StreamingForegroundService::class.java).apply {
            action = ACTION_STOP
        }
        val stopPendingIntent = PendingIntent.getService(
            this,
            1001,
            stopIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val launchIntent = packageManager.getLaunchIntentForPackage(packageName)
            ?: packageManager.getLeanbackLaunchIntentForPackage(packageName)
        val contentPendingIntent = launchIntent?.let {
            PendingIntent.getActivity(
                this,
                1002,
                it,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
        }

        val activeList = transferItems.values.toList()
        val primaryTransfer = activeList.firstOrNull()

        val builder = NotificationCompat.Builder(this, TgPowerApp.CHANNEL_STREAMING)
            .setSmallIcon(R.drawable.ic_notification_bolt)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setSilent(true)
            .addAction(0, getString(R.string.notif_action_stop), stopPendingIntent)

        if (contentPendingIntent != null) {
            builder.setContentIntent(contentPendingIntent)
        }

        if (primaryTransfer != null) {
            val title = if (primaryTransfer.kind == LocalDbHelper.KIND_UPLOAD) {
                getString(R.string.notif_upload_title, primaryTransfer.filename)
            } else {
                getString(R.string.notif_download_title, primaryTransfer.filename)
            }
            val speedText = formatSpeed(primaryTransfer.speedBps)
            val extraCount = if (activeList.size > 1) " (+${activeList.size - 1} more)" else ""
            val body = if (primaryTransfer.totalBytes > 0L) {
                "${primaryTransfer.progressPercent}% • $speedText$extraCount"
            } else {
                "$speedText$extraCount"
            }
            builder.setContentTitle(title)
                .setContentText(body)
                .setProgress(100, primaryTransfer.progressPercent, primaryTransfer.totalBytes <= 0L)
        } else {
            val title = streamTitle?.let { "Streaming: $it" } ?: getString(R.string.notif_stream_title)
            builder.setContentTitle(title)
                .setContentText(getString(R.string.notif_stream_body))
        }

        return builder.build()
    }

    private fun postResultNotification(title: String, body: String) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            return
        }
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val launchIntent = packageManager.getLaunchIntentForPackage(packageName)
            ?: packageManager.getLeanbackLaunchIntentForPackage(packageName)
        val contentPending = launchIntent?.let {
            PendingIntent.getActivity(
                this,
                1003,
                it,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
        }
        val notif = NotificationCompat.Builder(this, TgPowerApp.CHANNEL_TRANSFERS)
            .setSmallIcon(R.drawable.ic_notification_bolt)
            .setContentTitle(title)
            .setContentText(body)
            .setAutoCancel(true)
            .apply { if (contentPending != null) setContentIntent(contentPending) }
            .build()
        nm.notify((System.currentTimeMillis() and 0x7FFF).toInt() + 2000, notif)
    }

    private fun formatSpeed(bps: Long): String {
        if (bps <= 0L) return "Connecting…"
        val mb = bps / (1024.0 * 1024.0)
        return if (mb >= 1.0) {
            String.format("%.1f MB/s", mb)
        } else {
            String.format("%d KB/s", (bps / 1024L).coerceAtLeast(1L))
        }
    }

    companion object {
        const val ACTION_START_STREAM = "com.tgpowersuite.app.action.START_STREAM"
        const val ACTION_STOP_STREAM = "com.tgpowersuite.app.action.STOP_STREAM"
        const val ACTION_ENQUEUE_DOWNLOAD = "com.tgpowersuite.app.action.ENQUEUE_DOWNLOAD"
        const val ACTION_ENQUEUE_UPLOAD = "com.tgpowersuite.app.action.ENQUEUE_UPLOAD"
        const val ACTION_STOP = "com.tgpowersuite.app.action.STOP_SERVICE"

        const val EXTRA_CHAT_ID = "extra_chat_id"
        const val EXTRA_MESSAGE_ID = "extra_message_id"
        const val EXTRA_TITLE = "extra_title"
        const val EXTRA_FILENAME = "extra_filename"
        const val EXTRA_MIME_TYPE = "extra_mime_type"
        const val EXTRA_SIZE_BYTES = "extra_size_bytes"
        const val EXTRA_SOURCE_URI_OR_PATH = "extra_source_uri_or_path"
        const val EXTRA_CAPTION = "extra_caption"

        private const val NOTIFICATION_ID_MAIN = 101

        private val _state = MutableStateFlow(StreamingServiceState())
        val state: StateFlow<StreamingServiceState> = _state.asStateFlow()

        fun startStreamingSession(context: Context, title: String, filename: String) {
            val intent = Intent(context, StreamingForegroundService::class.java).apply {
                action = ACTION_START_STREAM
                putExtra(EXTRA_TITLE, title)
                putExtra(EXTRA_FILENAME, filename)
            }
            ContextCompat.startForegroundService(context, intent)
        }

        fun stopStreamingSession(context: Context) {
            val intent = Intent(context, StreamingForegroundService::class.java).apply {
                action = ACTION_STOP_STREAM
            }
            runCatching { context.startService(intent) }
        }

        fun enqueueDownload(
            context: Context,
            chatId: Long,
            messageId: Long,
            filename: String,
            mimeType: String,
            sizeBytes: Long = 0L,
        ) {
            val intent = Intent(context, StreamingForegroundService::class.java).apply {
                action = ACTION_ENQUEUE_DOWNLOAD
                putExtra(EXTRA_CHAT_ID, chatId)
                putExtra(EXTRA_MESSAGE_ID, messageId)
                putExtra(EXTRA_FILENAME, filename)
                putExtra(EXTRA_MIME_TYPE, mimeType)
                putExtra(EXTRA_SIZE_BYTES, sizeBytes)
            }
            ContextCompat.startForegroundService(context, intent)
        }

        fun enqueueUpload(
            context: Context,
            chatId: Long,
            sourceUriOrPath: String,
            filename: String = "",
            mimeType: String = "application/octet-stream",
            caption: String = "",
        ) {
            val intent = Intent(context, StreamingForegroundService::class.java).apply {
                action = ACTION_ENQUEUE_UPLOAD
                putExtra(EXTRA_CHAT_ID, chatId)
                putExtra(EXTRA_SOURCE_URI_OR_PATH, sourceUriOrPath)
                putExtra(EXTRA_FILENAME, filename)
                putExtra(EXTRA_MIME_TYPE, mimeType)
                putExtra(EXTRA_CAPTION, caption)
            }
            ContextCompat.startForegroundService(context, intent)
        }

        fun stopService(context: Context) {
            val intent = Intent(context, StreamingForegroundService::class.java).apply {
                action = ACTION_STOP
            }
            runCatching { context.startService(intent) }
        }
    }
}
