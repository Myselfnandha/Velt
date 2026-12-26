package com.tgpowersuite.app.service

import android.Manifest
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.tgpowersuite.app.R
import com.tgpowersuite.app.TgPowerApp
import com.tgpowersuite.app.core.CoreMessage
import kotlinx.coroutines.CancellationException
import java.util.concurrent.TimeUnit

/**
 * Periodic WorkManager worker that polls enabled `watchlist_rules` against Rust Core messages,
 * records new matches into `sniffer_detections`, and dispatches Android notifications.
 */
class SnifferWatchlistWorker(
    appContext: Context,
    workerParams: WorkerParameters,
) : CoroutineWorker(appContext, workerParams) {

    override suspend fun doWork(): Result {
        val app = applicationContext as? TgPowerApp ?: return Result.success()
        val creds = app.credentialStore
        val db = app.localDb

        if (!creds.hasApiCredentials()) return Result.success()

        val rules = db.getWatchlistRules(enabledOnly = true)
        if (rules.isEmpty()) return Result.success()

        val api = app.ensureCoreReady(restoreSavedSlots = true).getOrElse {
            return Result.retry()
        }

        val authorized = runCatching { api.getAccounts().any { it.authorized } }
            .onFailure { if (it is CancellationException) throw it }
            .getOrDefault(false)
        if (!authorized) return Result.success()

        var totalNewDetections = 0
        var latestChatTitle = ""
        var latestMatchedName = ""

        for (rule in rules) {
            val targetChats = if (rule.chatId == 0L) {
                runCatching { api.getDialogs(limit = 30) }
                    .onFailure { if (it is CancellationException) throw it }
                    .getOrNull().orEmpty()
                    .map { it.chatId to it.title }
            } else {
                listOf(rule.chatId to rule.chatTitle)
            }

            var maxSeenId = rule.lastSeenMsgId
            for ((chatId, chatTitle) in targetChats) {
                val messages = runCatching {
                    api.getMessages(
                        chatId = chatId,
                        limit = 30,
                        offsetId = 0L,
                        filter = "all",
                    )
                }.onFailure { if (it is CancellationException) throw it }
                    .getOrNull() ?: continue

                for (msg in messages) {
                    if (msg.messageId > maxSeenId) {
                        maxSeenId = msg.messageId
                    }
                    if (msg.messageId <= rule.lastSeenMsgId) continue
                    if (!matchesPattern(rule.pattern, msg)) continue

                    val media = msg.media
                    val filename = media?.filename ?: ""
                    val title = filename.ifBlank {
                        msg.text.lineSequence().firstOrNull()?.take(80).orEmpty()
                            .ifBlank { "Message #${msg.messageId}" }
                    }

                    val insertedRowId = db.insertDetectionIfNew(
                        ruleId = rule.id,
                        chatId = chatId,
                        messageId = msg.messageId,
                        title = title,
                        filename = filename,
                        sizeBytes = media?.sizeBytes ?: 0L,
                    )
                    if (insertedRowId != -1L) {
                        totalNewDetections++
                        latestChatTitle = chatTitle
                        latestMatchedName = title
                    }
                }
            }

            if (maxSeenId > rule.lastSeenMsgId) {
                db.updateWatchlistLastSeen(rule.id, maxSeenId)
            }
        }

        if (totalNewDetections > 0) {
            postDetectionNotification(totalNewDetections, latestChatTitle, latestMatchedName)
        }

        return Result.success()
    }

    private fun postDetectionNotification(count: Int, chatTitle: String, latestTitle: String) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(
                applicationContext,
                Manifest.permission.POST_NOTIFICATIONS,
            ) != PackageManager.PERMISSION_GRANTED
        ) {
            return
        }

        val nm = applicationContext.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val launchIntent = applicationContext.packageManager
            .getLaunchIntentForPackage(applicationContext.packageName)
            ?: applicationContext.packageManager
                .getLeanbackLaunchIntentForPackage(applicationContext.packageName)
        val contentPending = launchIntent?.let {
            PendingIntent.getActivity(
                applicationContext,
                3001,
                it,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
        }

        val title = if (count == 1) {
            applicationContext.getString(R.string.notif_sniffer_match_title, chatTitle)
        } else {
            "$count new watchlist matches"
        }
        val body = if (count == 1) {
            latestTitle
        } else {
            "Latest in $chatTitle: $latestTitle"
        }

        val notif = NotificationCompat.Builder(applicationContext, TgPowerApp.CHANNEL_SNIFFER)
            .setSmallIcon(R.drawable.ic_notification_bolt)
            .setContentTitle(title)
            .setContentText(body)
            .setAutoCancel(true)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .apply { if (contentPending != null) setContentIntent(contentPending) }
            .build()

        nm.notify(NOTIFICATION_ID_SNIFFER, notif)
    }

    companion object {
        private const val PERIODIC_WORK_NAME = "tg_sniffer_watchlist_periodic"
        private const val IMMEDIATE_WORK_NAME = "tg_sniffer_watchlist_once"
        private const val NOTIFICATION_ID_SNIFFER = 301

        fun schedulePeriodic(context: Context, intervalMins: Int) {
            val minutes = intervalMins.coerceIn(15, 720).toLong()
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val request = PeriodicWorkRequestBuilder<SnifferWatchlistWorker>(minutes, TimeUnit.MINUTES)
                .setConstraints(constraints)
                .build()
            WorkManager.getInstance(context.applicationContext).enqueueUniquePeriodicWork(
                PERIODIC_WORK_NAME,
                ExistingPeriodicWorkPolicy.UPDATE,
                request,
            )
        }

        fun cancel(context: Context) {
            WorkManager.getInstance(context.applicationContext)
                .cancelUniqueWork(PERIODIC_WORK_NAME)
        }

        fun runNow(context: Context) {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val request = OneTimeWorkRequestBuilder<SnifferWatchlistWorker>()
                .setConstraints(constraints)
                .build()
            WorkManager.getInstance(context.applicationContext).enqueueUniqueWork(
                IMMEDIATE_WORK_NAME,
                ExistingWorkPolicy.REPLACE,
                request,
            )
        }

        internal fun matchesPattern(pattern: String, msg: CoreMessage): Boolean {
            val trimmed = pattern.trim()
            if (trimmed.isEmpty() || trimmed == "*") {
                return msg.media != null
            }

            val haystack = buildString {
                append(msg.text)
                if (msg.media != null) {
                    append('\n')
                    append(msg.media.filename)
                }
            }

            if (trimmed.startsWith("regex:", ignoreCase = true)) {
                val expr = trimmed.substringAfter(':').trim()
                if (expr.isEmpty()) return false
                return runCatching {
                    Regex(expr, RegexOption.IGNORE_CASE).containsMatchIn(haystack)
                }.getOrDefault(false)
            }

            val terms = trimmed.split(',', '|')
                .map { it.trim() }
                .filter { it.isNotEmpty() }
            return terms.any { term -> haystack.contains(term, ignoreCase = true) }
        }
    }
}
