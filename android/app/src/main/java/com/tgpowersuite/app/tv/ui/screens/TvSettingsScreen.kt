package com.tgpowersuite.app.tv.ui.screens

import android.content.Context
import android.widget.Toast
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import com.tgpowersuite.app.TgPowerApp
import com.tgpowersuite.app.core.AppUpdater
import com.tgpowersuite.app.core.TelemetryClient
import com.tgpowersuite.app.tv.ui.TvTempCacheCleaner
import com.tgpowersuite.app.tv.ui.models.TvUpdateState
import com.tgpowersuite.app.tv.ui.theme.TPotThemeMode
import com.tgpowersuite.app.ui.MainSessionViewModel
import com.tgpowersuite.app.update.ApkUpdateInstaller
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
fun TvSettingsScreen(
    currentTheme: TPotThemeMode,
    onSelectTheme: (TPotThemeMode) -> Unit,
    sessionVm: MainSessionViewModel,
    autoTimeTheme: Boolean = false,
    dayTheme: TPotThemeMode = TPotThemeMode.ONYX_DARK,
    nightTheme: TPotThemeMode = TPotThemeMode.MIDNIGHT_EMERALD,
    onToggleAutoTimeTheme: (Boolean) -> Unit = {},
    onSelectDayTheme: (TPotThemeMode) -> Unit = {},
    onSelectNightTheme: (TPotThemeMode) -> Unit = {},
    onRegisterDownFromHeader: ((() -> Boolean)?) -> Unit = {},
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val creds = TgPowerApp.instance.credentialStore
    val tvPrefs = remember { context.getSharedPreferences("tv_ui_prefs", Context.MODE_PRIVATE) }
    var useVlc by remember { mutableStateOf(creds.preferredPlayerPackage != null) }
    var playerEngine by remember { mutableStateOf(creds.tvPlayerEngine) }
    var lastBuiltInPlayerEngine by remember {
        mutableStateOf(
            when (val cur = creds.tvPlayerEngine) {
                com.tgpowersuite.app.data.CredentialStore.TV_ENGINE_EXOPLAYER,
                com.tgpowersuite.app.data.CredentialStore.TV_ENGINE_LIBMPV -> cur
                else -> tvPrefs.getString(
                    "last_built_in_player_engine",
                    com.tgpowersuite.app.data.CredentialStore.TV_ENGINE_EXOPLAYER,
                )?.takeIf {
                    it == com.tgpowersuite.app.data.CredentialStore.TV_ENGINE_EXOPLAYER ||
                        it == com.tgpowersuite.app.data.CredentialStore.TV_ENGINE_LIBMPV
                } ?: com.tgpowersuite.app.data.CredentialStore.TV_ENGINE_EXOPLAYER
            },
        )
    }
    var decoderMode by remember { mutableStateOf(creds.tvDecoderMode) }
    var subtitleSizeSp by remember { mutableStateOf(creds.tvSubtitleSizeSp) }
    var diagStatus by remember { mutableStateOf("Ready") }
    var telemetryMetrics by remember { mutableStateOf<List<Pair<String, String>>>(emptyList()) }

    fun refreshDiagnostics() {
        scope.launch {
            diagStatus = "Checking..."
            val (health, telemetry) = withContext(Dispatchers.IO) {
                val api = runCatching {
                    TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrThrow()
                }.getOrNull()
                val h = api?.let { runCatching { it.getHealth() }.getOrNull() }
                val t = api?.let { runCatching { it.getTelemetry() }.getOrNull() }
                h to t
            }
            diagStatus = if (health != null) "Healthy · Active accounts: ${health.activeAccounts}" else "Core unreachable"
            telemetryMetrics = if (telemetry != null) {
                val totalCacheHits = telemetry.ramCacheHits + telemetry.diskCacheHits
                listOf(
                    "Chunks served" to "${telemetry.chunksServed} (${"%.1f".format(telemetry.bytesDeliveredMb)} MB)",
                    "Avg latency" to "${"%.1f".format(telemetry.avgLatencyMs)} ms (last ${telemetry.lastLatencyMs} ms)",
                    "Timeouts / Retries" to "${telemetry.timeouts} / ${telemetry.retries}",
                    "Cache hits (RAM / Disk)" to "$totalCacheHits (${telemetry.ramCacheHits} / ${telemetry.diskCacheHits})",
                    "Active streams / Runner drops" to "${telemetry.activeStreams} / ${telemetry.runnerDrops}",
                )
            } else {
                emptyList()
            }
        }
    }
    var autoUpdateEnabled by remember {
        mutableStateOf(creds.autoUpdateEnabled && AppUpdater.isAutoCheckEnabled(context))
    }
    var minorUpdatesEnabled by remember {
        mutableStateOf(creds.minorUpdatesEnabled || AppUpdater.isMinorUpdatesEnabled(context))
    }
    var betaUpdatesEnabled by remember { mutableStateOf(AppUpdater.isBetaUpdatesEnabled(context)) }
    var telemetryEnabled by remember {
        mutableStateOf(creds.telemetryEnabled && TelemetryClient.isEnabled(context))
    }
    var updateStatusText by remember { mutableStateOf("Tap Check for updates") }
    var pendingRelease by remember { mutableStateOf<AppUpdater.ReleaseInfo?>(null) }
    var readyUpdate by remember { mutableStateOf<ApkUpdateInstaller.ReadyUpdate?>(null) }
    var isCheckingUpdate by remember { mutableStateOf(false) }
    var updateDownloadPct by remember { mutableStateOf<Int?>(null) }
    var updateCheckJob by remember { mutableStateOf<Job?>(null) }

    fun launchReadyInstaller(target: ApkUpdateInstaller.ReadyUpdate) {
        when (val launched = ApkUpdateInstaller.launchInstaller(context, target.apkFile)) {
            ApkUpdateInstaller.InstallResult.Launched -> {
                updateStatusText = "Installer launched for ${target.release.tagName}"
            }
            ApkUpdateInstaller.InstallResult.NeedsUnknownSourcesPermission -> {
                updateStatusText = "Allow 'Install unknown apps' in Android Settings, then retry"
            }
            is ApkUpdateInstaller.InstallResult.Error -> {
                updateStatusText = launched.message
            }
        }
    }

    fun triggerUpdateCheck() {
        updateCheckJob?.cancel()
        updateCheckJob = scope.launch {
            isCheckingUpdate = true
            updateStatusText = "Checking GitHub Releases..."
            val (res, autoReady) = ApkUpdateInstaller.checkAndMaybeDownload(
                context = context,
                autoDownload = autoUpdateEnabled,
                onProgress = { pct -> updateDownloadPct = pct },
            )
            updateDownloadPct = null
            isCheckingUpdate = false
            when (res) {
                is AppUpdater.UpdateCheckResult.UpdateAvailable -> {
                    pendingRelease = res.release
                    readyUpdate = autoReady
                    updateStatusText = if (autoReady != null) {
                        "Update ${res.release.tagName} ready to install"
                    } else {
                        "Update ${res.release.tagName} available"
                    }
                }
                is AppUpdater.UpdateCheckResult.UpToDate -> {
                    pendingRelease = null
                    readyUpdate = null
                    updateStatusText = "Up to date (latest ${res.latestTag ?: res.currentVersion})"
                }
                is AppUpdater.UpdateCheckResult.Error -> {
                    updateStatusText = res.message
                }
            }
        }
    }
    val slot0 = creds.getAccountMetadata(0)
    val accountSummary = if (slot0 != null) {
        "${slot0.name} (${slot0.username?.let { "@$it" } ?: slot0.phone ?: "Authorized"})"
    } else {
        "Not signed in"
    }

    TvSettingsContent(
        currentTheme = currentTheme,
        useVlcPlayer = useVlc,
        accountSummary = accountSummary,
        initialLanUrl = creds.backendLanUrl,
        initialLanToken = creds.backendAuthToken,
        diagStatus = diagStatus,
        onSelectTheme = onSelectTheme,
        autoTimeTheme = autoTimeTheme,
        dayTheme = dayTheme,
        nightTheme = nightTheme,
        onToggleAutoTimeTheme = onToggleAutoTimeTheme,
        onSelectDayTheme = onSelectDayTheme,
        onSelectNightTheme = onSelectNightTheme,
        initialAudioLang = tvPrefs.getString("audio_lang", "Tamil -> English -> Regional -> File's default") ?: "Tamil -> English -> Regional -> File's default",
        initialSubtitleLang = tvPrefs.getString("subtitle_lang", "English -> Tamil -> Hindi -> Any (Default)") ?: "English -> Tamil -> Hindi -> Any (Default)",
        initialMultiAccount = tvPrefs.getBoolean("multi_account", true),
        onAudioLangChange = { tvPrefs.edit().putString("audio_lang", it).apply() },
        onSubtitleLangChange = { tvPrefs.edit().putString("subtitle_lang", it).apply() },
        onMultiAccountChange = { tvPrefs.edit().putBoolean("multi_account", it).apply() },
        appVersion = AppUpdater.currentVersionName(),
        autoUpdateEnabled = autoUpdateEnabled,
        minorUpdatesEnabled = minorUpdatesEnabled,
        betaUpdatesEnabled = betaUpdatesEnabled,
        updateStatusText = updateStatusText,
        availableUpdateTag = pendingRelease?.tagName,
        availableUpdateNotes = pendingRelease?.releaseNotes,
        updateDownloadPercent = updateDownloadPct,
        onToggleAutoUpdate = { enabled ->
            autoUpdateEnabled = enabled
            creds.autoUpdateEnabled = enabled
            AppUpdater.setAutoCheckEnabled(context, enabled)
        },
        onToggleMinorUpdates = { enabled ->
            minorUpdatesEnabled = enabled
            creds.minorUpdatesEnabled = enabled
            AppUpdater.setMinorUpdatesEnabled(context, enabled)
            triggerUpdateCheck()
        },
        onToggleBetaUpdates = { enabled ->
            betaUpdatesEnabled = enabled
            AppUpdater.setBetaUpdatesEnabled(context, enabled)
            triggerUpdateCheck()
        },
        telemetryEnabled = telemetryEnabled,
        onToggleTelemetry = { enabled ->
            telemetryEnabled = enabled
            creds.telemetryEnabled = enabled
            TelemetryClient.setEnabled(context, enabled)
        },
        onCheckForUpdates = { triggerUpdateCheck() },
        onDownloadAndInstallUpdate = {
            val cachedReady = readyUpdate
            if (cachedReady != null && cachedReady.apkFile.exists()) {
                launchReadyInstaller(cachedReady)
                return@TvSettingsContent
            }
            val rel = pendingRelease ?: return@TvSettingsContent
            scope.launch {
                updateDownloadPct = 0
                val result = AppUpdater.downloadApk(context, rel) { pct ->
                    updateDownloadPct = pct
                }
                updateDownloadPct = null
                result.onSuccess { file ->
                    val ready = ApkUpdateInstaller.ReadyUpdate(rel, file)
                    readyUpdate = ready
                    launchReadyInstaller(ready)
                }.onFailure { err ->
                    updateStatusText = err.message ?: "Download failed"
                }
            }
        },
        updateState = TvUpdateState(
            autoUpdateEnabled = autoUpdateEnabled,
            minorUpdatesEnabled = minorUpdatesEnabled,
            telemetryEnabled = telemetryEnabled,
            currentVersion = AppUpdater.currentVersionName(),
            availableVersion = pendingRelease?.tagName,
            isChecking = isCheckingUpdate,
            isDownloading = updateDownloadPct != null,
            downloadProgress = updateDownloadPct,
            downloadedApkPath = readyUpdate?.apkFile?.absolutePath,
            statusMessage = updateStatusText,
        ),
        updateReadyToInstall = readyUpdate?.apkFile?.exists() == true,
        onInstallUpdate = {
            val target = readyUpdate
            if (target != null && target.apkFile.exists()) {
                launchReadyInstaller(target)
            }
        },
        onSelectPlayer = { vlc ->
            useVlc = vlc
            creds.preferredPlayerPackage = if (vlc) "org.videolan.vlc" else null
        },
        playerEngine = playerEngine,
        initialBuiltInPlayerEngine = lastBuiltInPlayerEngine,
        decoderMode = decoderMode,
        subtitleSizeSp = subtitleSizeSp,
        onSelectPlayerEngine = { engine ->
            playerEngine = engine
            creds.tvPlayerEngine = engine
            val isExt = engine == com.tgpowersuite.app.data.CredentialStore.TV_ENGINE_EXTERNAL
            if (!isExt && (engine == com.tgpowersuite.app.data.CredentialStore.TV_ENGINE_EXOPLAYER ||
                    engine == com.tgpowersuite.app.data.CredentialStore.TV_ENGINE_LIBMPV)
            ) {
                lastBuiltInPlayerEngine = engine
                tvPrefs.edit().putString("last_built_in_player_engine", engine).apply()
            }
            useVlc = isExt
            creds.preferredPlayerPackage = if (isExt) {
                com.tgpowersuite.app.service.ExternalPlayerLauncher.findPreferredMpvPackage(context)
                    ?: "org.videolan.vlc"
            } else null
        },
        onSelectBuiltInPlayerEngine = { engine ->
            lastBuiltInPlayerEngine = engine
            tvPrefs.edit().putString("last_built_in_player_engine", engine).apply()
            val isExt = useVlc || playerEngine == com.tgpowersuite.app.data.CredentialStore.TV_ENGINE_EXTERNAL
            if (!isExt) {
                playerEngine = engine
                creds.tvPlayerEngine = engine
            }
        },
        onToggleExternalPlayer = { enabled ->
            if (enabled) {
                if (playerEngine == com.tgpowersuite.app.data.CredentialStore.TV_ENGINE_EXOPLAYER ||
                    playerEngine == com.tgpowersuite.app.data.CredentialStore.TV_ENGINE_LIBMPV
                ) {
                    lastBuiltInPlayerEngine = playerEngine
                    tvPrefs.edit().putString("last_built_in_player_engine", playerEngine).apply()
                }
                playerEngine = com.tgpowersuite.app.data.CredentialStore.TV_ENGINE_EXTERNAL
                creds.tvPlayerEngine = com.tgpowersuite.app.data.CredentialStore.TV_ENGINE_EXTERNAL
                useVlc = true
                creds.preferredPlayerPackage =
                    com.tgpowersuite.app.service.ExternalPlayerLauncher.findPreferredMpvPackage(context)
                        ?: "org.videolan.vlc"
            } else {
                val restoreEngine = lastBuiltInPlayerEngine
                playerEngine = restoreEngine
                creds.tvPlayerEngine = restoreEngine
                useVlc = false
                creds.preferredPlayerPackage = null
            }
        },
        onSelectDecoderMode = { mode ->
            decoderMode = mode
            creds.tvDecoderMode = mode
        },
        onSelectSubtitleSize = { size ->
            subtitleSizeSp = size
            creds.tvSubtitleSizeSp = size
        },
        onLogout = {
            val secondaryLoggedIn = (1..com.tgpowersuite.app.data.CredentialStore.MAX_SLOT).any { slot ->
                creds.getAccountMetadata(slot)?.authorized == true
            }
            if (secondaryLoggedIn) {
                Toast.makeText(
                    context,
                    "Slot 0 is the primary account. Sign out slots 1–3 before logging out slot 0.",
                    Toast.LENGTH_LONG,
                ).show()
            } else {
                scope.launch {
                    withContext(Dispatchers.IO) {
                        runCatching {
                            TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrNull()?.logout(0)
                        }
                        creds.clearAccountMetadata(0)
                    }
                    sessionVm.evaluateStartupGate()
                }
            }
        },
        onClearCache = {
            scope.launch {
                val cleared = TvTempCacheCleaner.clearTemporaryCache(
                    context = context,
                    ensureCore = true,
                )
                Toast.makeText(
                    context,
                    if (cleared) "Stream cache cleared" else "Core unavailable; cache not cleared",
                    Toast.LENGTH_SHORT,
                ).show()
            }
        },
        onSaveLanConfig = { url, token ->
            creds.backendLanUrl = url
            creds.backendAuthToken = token
            Toast.makeText(context, "LAN backend saved", Toast.LENGTH_SHORT).show()
        },
        onRunHealthCheck = { refreshDiagnostics() },
        onEnterSystem = { refreshDiagnostics() },
        telemetryMetrics = telemetryMetrics,
        onRegisterDownFromHeader = onRegisterDownFromHeader,
    )
}
