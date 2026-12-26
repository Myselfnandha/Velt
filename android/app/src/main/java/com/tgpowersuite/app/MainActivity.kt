package com.tgpowersuite.app

import android.Manifest
import android.app.Activity
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.core.content.ContextCompat
import androidx.core.view.WindowCompat
import androidx.lifecycle.lifecycleScope
import com.tgpowersuite.app.core.CoreMessage
import com.tgpowersuite.app.core.RustCoreBridge
import com.tgpowersuite.app.core.TelemetryClient
import com.tgpowersuite.app.service.ExternalPlayerLauncher
import com.tgpowersuite.app.service.PlaybackContext
import com.tgpowersuite.app.service.StreamingForegroundService
import com.tgpowersuite.app.tv.player.StreamAuthHeaders
import com.tgpowersuite.app.tv.ui.TvAppShell
import com.tgpowersuite.app.ui.GateState
import com.tgpowersuite.app.ui.MainSessionViewModel
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {

    private val sessionVm: MainSessionViewModel by viewModels()
    private var pendingVlcContext: PlaybackContext? = null
    private var askedNotificationPermission = false

    private val notificationPermLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { _ ->
        // notifications just degrade quietly if denied
    }

    private val vlcLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult(),
    ) { result ->
        val ctx = pendingVlcContext
        pendingVlcContext = null
        StreamingForegroundService.stopStreamingSession(this)
        if (ctx != null && result.resultCode != Activity.RESULT_CANCELED) {
            lifecycleScope.launch {
                ExternalPlayerLauncher.extractAndSavePlaybackResult(
                    db = TgPowerApp.instance.localDb,
                    data = result.data,
                    playback = ctx,
                )
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) {
            TelemetryClient.track(this, "app_open")
        }
        if (savedInstanceState != null && savedInstanceState.containsKey(KEY_VLC_MESSAGE_ID)) {
            pendingVlcContext = PlaybackContext(
                chatId = savedInstanceState.getLong(KEY_VLC_CHAT_ID),
                messageId = savedInstanceState.getLong(KEY_VLC_MESSAGE_ID),
                title = savedInstanceState.getString(KEY_VLC_TITLE, ""),
                filename = savedInstanceState.getString(KEY_VLC_FILENAME, ""),
                knownDurationMs = savedInstanceState.getLong(KEY_VLC_DURATION_MS, 0L),
            )
        }
        WindowCompat.setDecorFitsSystemWindows(window, false)
        if (sessionVm.gateState.value !is GateState.Ready) {
            sessionVm.evaluateStartupGate()
        }

        setContent {
            TvAppShell(
                sessionVm = sessionVm,
                useFixedCanvas = false,
                applySystemBarInsets = true,
                onLaunchExternalVlc = { msg, streamUrl, resumeMs ->
                    launchExternalVlc(msg, streamUrl, resumeMs)
                },
                onSessionReady = { requestNotificationPermissionIfNeeded() },
            )
        }
    }

    private fun launchExternalVlc(msg: CoreMessage, streamUrl: String, resumePositionMs: Long) {
        val title = msg.media?.filename?.takeIf { it.isNotBlank() }
            ?: msg.text.ifBlank { "Video #${msg.messageId}" }
        val pbCtx = PlaybackContext(
            chatId = msg.chatId,
            messageId = msg.messageId,
            title = title,
            filename = msg.media?.filename ?: "video_${msg.messageId}.mp4",
            knownDurationMs = (msg.media?.durationSecs ?: 0) * 1000L,
        )
        val targetPackage = ExternalPlayerLauncher.getInstalledPlayers(this).firstOrNull()?.packageName
        val isLocalCore = StreamAuthHeaders.isLocalCoreUrl(streamUrl)
        val authToken = if (isLocalCore) RustCoreBridge.authToken else null
        val headers = StreamAuthHeaders.buildHeaderMap(streamUrl, authToken)
        val streamToken = if (isLocalCore) {
            RustCoreBridge.mintStreamToken(msg.chatId, msg.messageId)
        } else {
            null
        }
        pendingVlcContext = pbCtx
        ExternalPlayerLauncher.launchForResult(
            context = this,
            launcher = vlcLauncher,
            streamUrl = streamUrl,
            playback = pbCtx,
            mimeType = msg.media?.mimeType,
            resumePositionMs = resumePositionMs,
            targetPackage = targetPackage,
            headers = headers,
            streamToken = streamToken,
        )
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        pendingVlcContext?.let { ctx ->
            outState.putLong(KEY_VLC_CHAT_ID, ctx.chatId)
            outState.putLong(KEY_VLC_MESSAGE_ID, ctx.messageId)
            outState.putString(KEY_VLC_TITLE, ctx.title)
            outState.putString(KEY_VLC_FILENAME, ctx.filename)
            outState.putLong(KEY_VLC_DURATION_MS, ctx.knownDurationMs)
        }
    }

    private fun requestNotificationPermissionIfNeeded() {
        if (askedNotificationPermission) return
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val granted = ContextCompat.checkSelfPermission(
                this,
                Manifest.permission.POST_NOTIFICATIONS,
            ) == PackageManager.PERMISSION_GRANTED
            if (!granted) {
                askedNotificationPermission = true
                notificationPermLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        }
    }

    companion object {
        private const val KEY_VLC_CHAT_ID = "pending_vlc_chat_id"
        private const val KEY_VLC_MESSAGE_ID = "pending_vlc_message_id"
        private const val KEY_VLC_TITLE = "pending_vlc_title"
        private const val KEY_VLC_FILENAME = "pending_vlc_filename"
        private const val KEY_VLC_DURATION_MS = "pending_vlc_duration_ms"
    }
}
