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
import com.tgpowersuite.app.tv.ui.theme.TPotThemeMode
import com.tgpowersuite.app.ui.MainSessionViewModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
fun TvSettingsScreen(
    currentTheme: TPotThemeMode,
    onSelectTheme: (TPotThemeMode) -> Unit,
    sessionVm: MainSessionViewModel,
    autoTimeTheme: Boolean = true,
    dayTheme: TPotThemeMode = TPotThemeMode.LIGHT,
    nightTheme: TPotThemeMode = TPotThemeMode.CYBER_EMERALD,
    onToggleAutoTimeTheme: (Boolean) -> Unit = {},
    onSelectDayTheme: (TPotThemeMode) -> Unit = {},
    onSelectNightTheme: (TPotThemeMode) -> Unit = {},
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val creds = TgPowerApp.instance.credentialStore
    val tvPrefs = remember { context.getSharedPreferences("tv_ui_prefs", Context.MODE_PRIVATE) }
    var useVlc by remember { mutableStateOf(creds.preferredPlayerPackage != null) }
    var diagStatus by remember { mutableStateOf("Ready") }
    var autoUpdateEnabled by remember { mutableStateOf(AppUpdater.isAutoCheckEnabled(context)) }
    var minorUpdatesEnabled by remember { mutableStateOf(AppUpdater.isMinorUpdatesEnabled(context)) }
    var betaUpdatesEnabled by remember { mutableStateOf(AppUpdater.isBetaUpdatesEnabled(context)) }
    var telemetryEnabled by remember { mutableStateOf(TelemetryClient.isEnabled(context)) }
    var updateStatusText by remember { mutableStateOf("Tap Check for updates") }
    var pendingRelease by remember { mutableStateOf<AppUpdater.ReleaseInfo?>(null) }
    var updateDownloadPct by remember { mutableStateOf<Int?>(null) }
    var updateCheckJob by remember { mutableStateOf<Job?>(null) }

    fun triggerUpdateCheck() {
        updateCheckJob?.cancel()
        updateCheckJob = scope.launch {
            updateStatusText = "Checking GitHub Releases..."
            when (val res = AppUpdater.checkForUpdates(context)) {
                is AppUpdater.UpdateCheckResult.UpdateAvailable -> {
                    pendingRelease = res.release
                    updateStatusText = "Update ${res.release.tagName} available"
                }
                is AppUpdater.UpdateCheckResult.UpToDate -> {
                    pendingRelease = null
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
        initialSaveCompleted = tvPrefs.getBoolean("save_completed", false),
        onAudioLangChange = { tvPrefs.edit().putString("audio_lang", it).apply() },
        onSubtitleLangChange = { tvPrefs.edit().putString("subtitle_lang", it).apply() },
        onMultiAccountChange = { tvPrefs.edit().putBoolean("multi_account", it).apply() },
        onSaveCompletedChange = { tvPrefs.edit().putBoolean("save_completed", it).apply() },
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
            AppUpdater.setAutoCheckEnabled(context, enabled)
        },
        onToggleMinorUpdates = { enabled ->
            minorUpdatesEnabled = enabled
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
            TelemetryClient.setEnabled(context, enabled)
        },
        onCheckForUpdates = { triggerUpdateCheck() },
        onDownloadAndInstallUpdate = {
            val rel = pendingRelease ?: return@TvSettingsContent
            scope.launch {
                updateDownloadPct = 0
                val result = AppUpdater.downloadApk(context, rel) { pct ->
                    updateDownloadPct = pct
                }
                updateDownloadPct = null
                result.onSuccess { file ->
                    when (val launched = AppUpdater.installApk(context, file)) {
                        AppUpdater.InstallLaunchResult.Launched -> {
                            updateStatusText = "Installer launched for ${rel.tagName}"
                        }
                        AppUpdater.InstallLaunchResult.NeedsUnknownSourcesPermission -> {
                            updateStatusText = "Allow 'Install unknown apps' in Android Settings, then retry"
                        }
                        is AppUpdater.InstallLaunchResult.Error -> {
                            updateStatusText = launched.message
                        }
                    }
                }.onFailure { err ->
                    updateStatusText = err.message ?: "Download failed"
                }
            }
        },
        onSelectPlayer = { vlc ->
            useVlc = vlc
            creds.preferredPlayerPackage = if (vlc) "org.videolan.vlc" else null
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
                val cleared = withContext(Dispatchers.IO) {
                    runCatching {
                        val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrNull()
                        if (api != null) {
                            api.clearCache()
                            true
                        } else {
                            false
                        }
                    }.getOrDefault(false)
                }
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
        onRunHealthCheck = {
            scope.launch {
                diagStatus = "Checking..."
                val health = withContext(Dispatchers.IO) {
                    runCatching {
                        TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrThrow().getHealth()
                    }.getOrNull()
                }
                diagStatus = if (health != null) "Healthy · Active accounts: ${health.activeAccounts}" else "Core unreachable"
            }
        },
    )
}
