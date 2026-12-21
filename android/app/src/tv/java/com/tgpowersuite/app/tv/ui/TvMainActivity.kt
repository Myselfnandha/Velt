package com.tgpowersuite.app.tv.ui

import android.app.Activity
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.core.view.WindowCompat
import androidx.lifecycle.lifecycleScope
import com.tgpowersuite.app.TgPowerApp
import com.tgpowersuite.app.core.CoreMessage
import com.tgpowersuite.app.core.TelemetryClient
import com.tgpowersuite.app.service.ExternalPlayerLauncher
import com.tgpowersuite.app.service.PlaybackContext
import com.tgpowersuite.app.service.StreamingForegroundService
import com.tgpowersuite.app.ui.GateState
import com.tgpowersuite.app.ui.MainSessionViewModel
import kotlinx.coroutines.launch

class TvMainActivity : ComponentActivity() {

    private val sessionVm: MainSessionViewModel by viewModels()
    private var pendingVlcContext: PlaybackContext? = null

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
                useFixedCanvas = true,
                applySystemBarInsets = false,
                onLaunchExternalVlc = { msg, streamUrl, resumeMs ->
                    launchExternalVlc(msg, streamUrl, resumeMs)
                },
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
        pendingVlcContext = pbCtx
        ExternalPlayerLauncher.launchForResult(
            context = this,
            launcher = vlcLauncher,
            streamUrl = streamUrl,
            playback = pbCtx,
            mimeType = msg.media?.mimeType,
            resumePositionMs = resumePositionMs,
            targetPackage = "org.videolan.vlc",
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

    companion object {
        private const val KEY_VLC_CHAT_ID = "pending_vlc_chat_id"
        private const val KEY_VLC_MESSAGE_ID = "pending_vlc_message_id"
        private const val KEY_VLC_TITLE = "pending_vlc_title"
        private const val KEY_VLC_FILENAME = "pending_vlc_filename"
        private const val KEY_VLC_DURATION_MS = "pending_vlc_duration_ms"
    }
}
