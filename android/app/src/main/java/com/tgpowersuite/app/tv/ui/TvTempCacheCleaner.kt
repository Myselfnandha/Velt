package com.tgpowersuite.app.tv.ui

import android.content.Context
import com.tgpowersuite.app.TgPowerApp
import com.tgpowersuite.app.core.RustCoreBridge
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Safely clears reclaimable TV temporary video preview chunks, stream cache files,
 * and orphaned staging files.
 *
 * Never deletes Telegram sessions/auth (`filesDir/tg_core`), Room/SQLite databases,
 * SharedPreferences, or downloaded APK updates (`cacheDir/updates`).
 */
object TvTempCacheCleaner {
    private const val STREAM_CACHE_DIR = "tg_stream_cache"
    private const val UPLOAD_STAGING_DIR = "upload_staging"
    private const val UPLOAD_STAGING_MAX_AGE_MS = 60L * 60L * 1000L

    /**
     * Clears the Rust core stream cache (if available), removes temporary preview/stream
     * chunk files under `cacheDir/tg_stream_cache`, and sweeps orphaned staging files
     * under `cacheDir/upload_staging`.
     *
     * @param ensureCore if true, ensures the core HTTP API is ready before invoking
     *   `POST /v1/cache/clear`; otherwise clears via [RustCoreBridge.clearCache] only
     *   when the engine is already running.
     * @return true if the core cache clear call succeeded (when [ensureCore] is true),
     *   or if either core cache or temp cache directories were cleared (when false).
     */
    suspend fun clearTemporaryCache(
        context: Context,
        ensureCore: Boolean = false,
        sweepAllStaging: Boolean = false,
    ): Boolean = withContext(Dispatchers.IO) {
        val coreCleared = if (ensureCore) {
            runCatching {
                val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrNull()
                if (api != null) {
                    api.clearCache()
                    true
                } else {
                    false
                }
            }.getOrDefault(false)
        } else {
            runCatching {
                if (RustCoreBridge.isRunning) {
                    RustCoreBridge.clearCache()
                    true
                } else {
                    false
                }
            }.getOrDefault(false)
        }

        val dirsCleared = clearTemporaryCacheDirs(
            cacheDir = context.applicationContext.cacheDir,
            sweepAllStaging = sweepAllStaging,
        )
        if (ensureCore) coreCleared else (coreCleared || dirsCleared)
    }

    /**
     * Synchronous filesystem-only cleanup of temporary stream cache and orphaned staging
     * files. Safe to invoke on a background thread during `onDestroy` when finishing.
     */
    fun clearTemporaryCacheDirs(
        cacheDir: File,
        sweepAllStaging: Boolean = false,
    ): Boolean {
        var anyCleared = false
        runCatching {
            val streamCacheDir = File(cacheDir, STREAM_CACHE_DIR)
            if (streamCacheDir.exists() && streamCacheDir.isDirectory) {
                streamCacheDir.listFiles()?.forEach { child ->
                    val deleted = if (child.isDirectory) child.deleteRecursively() else child.delete()
                    if (deleted) anyCleared = true
                }
            }
        }
        runCatching {
            val stagingDir = File(cacheDir, UPLOAD_STAGING_DIR)
            if (stagingDir.exists() && stagingDir.isDirectory) {
                val cutoffMs = System.currentTimeMillis() - UPLOAD_STAGING_MAX_AGE_MS
                stagingDir.listFiles()?.forEach { file ->
                    if (sweepAllStaging || file.lastModified() < cutoffMs) {
                        val deleted = if (file.isDirectory) file.deleteRecursively() else file.delete()
                        if (deleted) anyCleared = true
                    }
                }
            }
        }
        return anyCleared
    }
}
