package com.tgpowersuite.app.core

import android.content.Context
import com.tgpowersuite.app.BuildConfig
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.nio.charset.StandardCharsets
import java.util.UUID

/**
 * Lightweight, opt-out anonymized telemetry client.
 *
 * Sends only coarse operational metrics (random install UUID, event name,
 * app version, flavor, player type, duration, error code, and sanitized metadata).
 * Never sends user IDs, phone numbers, chat IDs, filenames, or auth tokens.
 */
object TelemetryClient {

    const val TELEMETRY_ENDPOINT =
        "https://tpotg-telemetry.nandhaalagesan.workers.dev/v1/events"

    private const val PREFS_NAME = "tpot_telemetry_prefs"
    private const val KEY_TELEMETRY_ENABLED = "telemetry_enabled"
    private const val KEY_INSTALL_ID = "install_id"
    private const val CONNECT_TIMEOUT_MS = 4_000
    private const val READ_TIMEOUT_MS = 4_000

    private val BLOCKED_META_KEYS = setOf(
        "user_id",
        "userid",
        "phone",
        "phone_number",
        "chat_id",
        "chatid",
        "filename",
        "file_name",
        "path",
        "token",
        "session",
        "url",
        "stream_url",
        "streamurl",
        "title",
    )

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    fun isEnabled(context: Context): Boolean {
        return context.applicationContext
            .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .getBoolean(KEY_TELEMETRY_ENABLED, true)
    }

    fun setEnabled(context: Context, enabled: Boolean) {
        context.applicationContext
            .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .edit()
            .putBoolean(KEY_TELEMETRY_ENABLED, enabled)
            .apply()
    }

    fun getOrCreateInstallId(context: Context): String {
        val prefs = context.applicationContext
            .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        val existing = prefs.getString(KEY_INSTALL_ID, null)?.takeIf { it.isNotBlank() }
        if (existing != null) return existing

        val generated = UUID.randomUUID().toString()
        prefs.edit().putString(KEY_INSTALL_ID, generated).apply()
        return generated
    }

    fun track(
        context: Context,
        event: String,
        player: String? = null,
        durationMs: Long? = null,
        errorCode: String? = null,
        meta: Map<String, Any?> = emptyMap(),
    ) {
        val trimmedEvent = event.trim()
        if (trimmedEvent.isEmpty()) return

        val appContext = context.applicationContext
        if (!isEnabled(appContext)) return

        scope.launch {
            runCatching {
                val installId = getOrCreateInstallId(appContext)
                val payload = buildPayload(
                    installId = installId,
                    event = trimmedEvent,
                    player = player,
                    durationMs = durationMs,
                    errorCode = errorCode,
                    meta = meta,
                )
                postJson(payload.toString())
            }
        }
    }

    internal fun buildPayload(
        installId: String,
        event: String,
        player: String?,
        durationMs: Long?,
        errorCode: String?,
        meta: Map<String, Any?>,
    ): JSONObject {
        val root = JSONObject().apply {
            put("install_id", installId)
            put("event", event)
            put("app_version", BuildConfig.VERSION_NAME)
            put("flavor", BuildConfig.FLAVOR)
            if (!player.isNullOrBlank()) put("player", player.trim())
            if (durationMs != null) put("duration_ms", durationMs)
            if (!errorCode.isNullOrBlank()) put("error_code", errorCode.trim())
        }

        if (meta.isNotEmpty()) {
            val metaJson = JSONObject()
            for ((rawKey, value) in meta) {
                val key = rawKey.trim()
                if (key.isEmpty() || key.lowercase() in BLOCKED_META_KEYS || value == null) {
                    continue
                }
                when (value) {
                    is Boolean, is Number, is String -> metaJson.put(key, value)
                    else -> metaJson.put(key, value.toString())
                }
            }
            if (metaJson.length() > 0) {
                root.put("meta", metaJson)
            }
        }

        return root
    }

    private fun postJson(body: String) {
        var connection: HttpURLConnection? = null
        try {
            connection = (URL(TELEMETRY_ENDPOINT).openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = CONNECT_TIMEOUT_MS
                readTimeout = READ_TIMEOUT_MS
                doOutput = true
                useCaches = false
                setRequestProperty("Content-Type", "application/json; charset=utf-8")
            }

            OutputStreamWriter(connection.outputStream, StandardCharsets.UTF_8).use { writer ->
                writer.write(body)
                writer.flush()
            }

            // touch responseCode to flush the request even though we ignore the body
            connection.responseCode
        } finally {
            connection?.disconnect()
        }
    }
}
