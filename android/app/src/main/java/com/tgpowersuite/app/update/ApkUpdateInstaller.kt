package com.tgpowersuite.app.update

import android.content.Context
import com.tgpowersuite.app.core.AppUpdater
import java.io.File

/**
 * Coordinates APK update checks, auto-download when enabled, cached APK discovery,
 * and launching Android's package installer via FileProvider with graceful handling
 * of `canRequestPackageInstalls()`.
 */
object ApkUpdateInstaller {

    private const val UPDATES_DIR = "updates"

    data class ReadyUpdate(
        val release: AppUpdater.ReleaseInfo,
        val apkFile: File,
    )

    sealed class InstallResult {
        data object Launched : InstallResult()
        data object NeedsUnknownSourcesPermission : InstallResult()
        data class Error(val message: String) : InstallResult()
    }

    /**
     * Checks for an eligible update. If [autoDownload] is true and an update is found,
     * downloads and verifies the APK immediately so the startup prompt can launch
     * installation with a single click.
     */
    suspend fun checkAndMaybeDownload(
        context: Context,
        autoDownload: Boolean,
        onProgress: ((Int) -> Unit)? = null,
    ): Pair<AppUpdater.UpdateCheckResult, ReadyUpdate?> {
        val checkResult = AppUpdater.checkForUpdates(context)
        if (checkResult !is AppUpdater.UpdateCheckResult.UpdateAvailable) {
            return checkResult to null
        }

        val cached = findCachedApk(context, checkResult.release)
        if (!autoDownload) {
            return checkResult to cached?.let { ReadyUpdate(checkResult.release, it) }
        }

        val downloadResult = AppUpdater.downloadApk(context, checkResult.release, onProgress)
        val ready = downloadResult.getOrNull()?.let { ReadyUpdate(checkResult.release, it) }
        return checkResult to ready
    }

    /**
     * Returns the cached APK file for [release] inside `cacheDir/updates` if present
     * and matching the expected asset size.
     */
    fun findCachedApk(context: Context, release: AppUpdater.ReleaseInfo): File? {
        val updatesDir = File(context.cacheDir, UPDATES_DIR)
        if (!updatesDir.isDirectory) return null
        val safeName = File(release.assetName).name.ifBlank { "update-${release.versionName}.apk" }
        val file = File(updatesDir, safeName)
        if (!file.exists() || !file.isFile || file.length() <= 0L) return null
        if (release.assetSizeBytes > 0L && file.length() != release.assetSizeBytes) return null
        return file
    }

    /**
     * Launches Android's APK installer via `ACTION_VIEW` with a `FileProvider` URI and
     * `application/vnd.android.package-archive`, or redirects to unknown-sources settings
     * if `canRequestPackageInstalls()` is false.
     */
    fun launchInstaller(context: Context, apkFile: File): InstallResult {
        return when (val res = AppUpdater.installApk(context, apkFile)) {
            AppUpdater.InstallLaunchResult.Launched -> InstallResult.Launched
            AppUpdater.InstallLaunchResult.NeedsUnknownSourcesPermission ->
                InstallResult.NeedsUnknownSourcesPermission
            is AppUpdater.InstallLaunchResult.Error -> InstallResult.Error(res.message)
        }
    }
}
