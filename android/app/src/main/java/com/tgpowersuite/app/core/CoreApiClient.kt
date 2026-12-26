package com.tgpowersuite.app.core

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.nio.charset.StandardCharsets

class CoreApiException(
    val statusCode: Int,
    override val message: String,
    val errorCode: String? = null,
) : IOException("Core API error ($statusCode): $message")

data class CoreHealth(
    val status: String,
    val port: Int,
    val activeAccounts: Int,
    val ramCacheBytes: Long,
    val diskCacheBytes: Long,
    val diskCacheMaxMb: Int,
    val throughputMbs: Double,
    val apiConfigured: Boolean = false,
)

data class CoreTelemetry(
    val uptimeSecs: Long = 0L,
    val chunksServed: Long = 0L,
    val bytesDelivered: Long = 0L,
    val bytesDeliveredMb: Double = 0.0,
    val avgLatencyMs: Double = 0.0,
    val lastLatencyMs: Long = 0L,
    val timeouts: Long = 0L,
    val retries: Long = 0L,
    val errors: Long = 0L,
    val runnerDrops: Long = 0L,
    val dcDisconnects: Long = 0L,
    val floodWaits: Long = 0L,
    val ramCacheHits: Long = 0L,
    val diskCacheHits: Long = 0L,
    val cacheMisses: Long = 0L,
    val activeStreams: Int = 0,
)

data class CoreAccount(
    val slot: Int,
    val connected: Boolean,
    val authorized: Boolean,
    val userId: Long,
    val name: String,
    val username: String?,
    val phone: String?,
    val isPremium: Boolean,
    val hasSavedSession: Boolean = false,
)

data class RestoreAccountResponse(
    val success: Boolean,
    val authorized: Boolean,
    val slot: Int,
    val userId: Long = 0L,
    val name: String = "",
    val username: String? = null,
    val phone: String? = null,
    val isPremium: Boolean = false,
    val message: String? = null,
)

data class SendCodeResponse(
    val loginTokenId: String,
)

data class AuthSignInResponse(
    val status: String,
    val hint: String? = null,
    val userId: Long = 0L,
    val name: String = "",
    val username: String? = null,
    val phone: String? = null,
    val isPremium: Boolean = false,
) {
    val isAuthorized: Boolean get() = status == "authorized"
    val isPasswordRequired: Boolean get() = status == "password_required"
}

data class QrLoginResponse(
    val status: String,
    val loginTokenId: String? = null,
    val url: String? = null,
    val expires: Int = 0,
    val hint: String? = null,
    val userId: Long = 0L,
    val name: String = "",
    val username: String? = null,
    val phone: String? = null,
    val isPremium: Boolean = false,
) {
    val isPending: Boolean get() = status == "pending"
    val isAuthorized: Boolean get() = status == "authorized"
    val isTwoFactorRequired: Boolean get() = status == "2fa_required"
    val isExpired: Boolean get() = status == "expired"
}

data class CoreDialog(
    val chatId: Long,
    val title: String,
    val username: String?,
    val kind: String,
    val unreadCount: Int,
    val isForum: Boolean = false,
    val photoId: String? = null,
)

data class CoreForumTopic(
    val id: Int,
    val title: String,
    val iconColor: Int? = null,
    val iconEmojiId: Long? = null,
    val unreadCount: Int = 0,
    val lastDateSec: Long = 0L,
    val closed: Boolean = false,
    val pinned: Boolean = false,
)

data class CoreMedia(
    val kind: String,
    val filename: String,
    val mimeType: String,
    val sizeBytes: Long,
    val durationSecs: Int,
    val width: Int,
    val height: Int,
    val dcId: Int,
    val docId: Long,
    val accessHash: Long,
    val fileRefB64: String,
    val hasThumb: Boolean,
)

data class CoreMessage(
    val messageId: Long,
    val chatId: Long,
    val date: Long,
    val senderName: String,
    val text: String,
    val links: List<String>,
    val media: CoreMedia?,
)

data class SendMessageResponse(
    val success: Boolean,
    val messageId: Long,
)

data class CoreStreamUrl(
    val url: String,
    val sizeBytes: Long,
    val mimeType: String,
)

data class CoreTask(
    val taskId: String,
    val kind: String,
    val status: String,
    val progressBytes: Long,
    val totalBytes: Long,
    val speedBps: Long,
    val error: String?,
) {
    val progressPercent: Int
        get() = if (totalBytes > 0L) ((progressBytes * 100L) / totalBytes).toInt().coerceIn(0, 100) else 0

    val isTerminal: Boolean
        get() = status.lowercase() in TERMINAL_STATUSES

    val isSuccess: Boolean
        get() = status.lowercase() in SUCCESS_STATUSES

    private companion object {
        val TERMINAL_STATUSES = setOf("completed", "done", "succeeded", "failed", "error", "cancelled", "canceled")
        val SUCCESS_STATUSES = setOf("completed", "done", "succeeded")
    }
}

data class BackendLibraryItem(
    val chatId: Long,
    val chatTitle: String,
    val messageId: Long,
    val documentId: String?,
    val filename: String,
    val title: String,
    val sizeBytes: Long,
    val durationSecs: Int,
    val width: Int,
    val height: Int,
    val resolution: String?,
    val isSeries: Boolean,
    val seriesName: String?,
    val season: Int?,
    val episode: Int?,
    val hasThumb: Boolean,
    val thumbUrl: String?,
    val streamUrl: String?,
    val mimeType: String,
    val dateEpochSecs: Long,
    val sourceCount: Int = 1,
) {
    fun toCoreMessage(): CoreMessage = CoreMessage(
        messageId = messageId,
        chatId = chatId,
        date = dateEpochSecs,
        senderName = chatTitle,
        text = title,
        links = emptyList(),
        media = CoreMedia(
            kind = if (mimeType.startsWith("video/", ignoreCase = true) || durationSecs > 0) "video" else "document",
            filename = filename.ifBlank { title.ifBlank { "media_$messageId" } },
            mimeType = mimeType.ifBlank { "video/mp4" },
            sizeBytes = sizeBytes,
            durationSecs = durationSecs,
            width = width,
            height = height,
            dcId = 0,
            docId = documentId?.toLongOrNull() ?: 0L,
            accessHash = 0L,
            fileRefB64 = "",
            hasThumb = hasThumb,
        ),
    )
}

data class BackendLibraryResponse(
    val apiVersion: String,
    val scope: String,
    val category: String,
    val total: Int,
    val items: List<BackendLibraryItem>,
)

data class BackendHealthResult(
    val reachable: Boolean,
    val status: String,
    val latencyMs: Long,
    val error: String? = null,
)

/**
 * Lightweight stdlib HttpURLConnection + org.json client for the local Rust Core HTTP server.
 */
class CoreApiClient(
    val port: Int,
    val authToken: String,
) {
    private val baseUrl = "http://127.0.0.1:$port"

    suspend fun getHealth(): CoreHealth = withContext(Dispatchers.IO) {
        val json = requestJson("GET", "/v1/health")
        CoreHealth(
            status = json.optSafeString("status", "unknown"),
            port = json.optSafeInt("port", port),
            activeAccounts = json.optSafeInt("active_accounts", 0),
            ramCacheBytes = json.optSafeLong("ram_cache_bytes", 0L),
            diskCacheBytes = json.optSafeLong("disk_cache_bytes", 0L),
            diskCacheMaxMb = json.optSafeInt("disk_cache_max_mb", 512),
            throughputMbs = json.optSafeDouble("throughput_mbs", 0.0),
            apiConfigured = json.optBoolean("api_configured", false),
        )
    }

    suspend fun getTelemetry(): CoreTelemetry = withContext(Dispatchers.IO) {
        val json = requestJson("GET", "/v1/telemetry")
        CoreTelemetry(
            uptimeSecs = json.optSafeLong("uptime_secs", 0L),
            chunksServed = json.optSafeLong("chunks_served", 0L),
            bytesDelivered = json.optSafeLong("bytes_delivered", 0L),
            bytesDeliveredMb = json.optSafeDouble("bytes_delivered_mb", 0.0),
            avgLatencyMs = json.optSafeDouble("avg_latency_ms", 0.0),
            lastLatencyMs = json.optSafeLong("last_latency_ms", 0L),
            timeouts = json.optSafeLong("timeouts", 0L),
            retries = json.optSafeLong("retries", 0L),
            errors = json.optSafeLong("errors", 0L),
            runnerDrops = json.optSafeLong("runner_drops", 0L),
            dcDisconnects = json.optSafeLong("dc_disconnects", 0L),
            floodWaits = json.optSafeLong("flood_waits", 0L),
            ramCacheHits = json.optSafeLong("ram_cache_hits", 0L),
            diskCacheHits = json.optSafeLong("disk_cache_hits", 0L),
            cacheMisses = json.optSafeLong("cache_misses", 0L),
            activeStreams = json.optSafeInt("active_streams", 0),
        )
    }

    suspend fun setApiConfig(apiId: Int, apiHash: String) = withContext(Dispatchers.IO) {
        val body = JSONObject()
            .put("api_id", apiId)
            .put("api_hash", apiHash)
        requestJson("POST", "/v1/config/api", body)
        Unit
    }

    suspend fun getAccounts(): List<CoreAccount> = withContext(Dispatchers.IO) {
        val json = requestJson("GET", "/v1/accounts")
        val arr = json.optJSONArray("accounts") ?: JSONArray()
        List(arr.length()) { idx -> parseAccount(arr.getJSONObject(idx)) }
    }

    suspend fun restoreAccount(slot: Int): RestoreAccountResponse = withContext(Dispatchers.IO) {
        val body = JSONObject().put("slot", slot)
        val json = requestJson("POST", "/v1/accounts/restore", body, readTimeoutMs = 45_000)
        RestoreAccountResponse(
            success = json.optBoolean("success", true),
            authorized = json.optBoolean("authorized", false),
            slot = json.optSafeInt("slot", slot),
            userId = json.optSafeLong("user_id", 0L),
            name = json.optSafeString("name", ""),
            username = json.optNullableString("username"),
            phone = json.optNullableString("phone"),
            isPremium = json.optBoolean("is_premium", false),
            message = json.optNullableString("message") ?: json.optNullableString("status"),
        )
    }

    suspend fun sendAuthCode(slot: Int, phone: String): SendCodeResponse = withContext(Dispatchers.IO) {
        val body = JSONObject()
            .put("slot", slot)
            .put("phone", phone.trim())
        val json = requestJson("POST", "/v1/auth/send-code", body, readTimeoutMs = 45_000)
        SendCodeResponse(loginTokenId = json.getString("login_token_id"))
    }

    suspend fun signIn(
        slot: Int,
        phone: String,
        code: String,
        loginTokenId: String,
    ): AuthSignInResponse = withContext(Dispatchers.IO) {
        val body = JSONObject()
            .put("slot", slot)
            .put("phone", phone.trim())
            .put("code", code.trim())
            .put("login_token_id", loginTokenId)
        val json = requestJson("POST", "/v1/auth/sign-in", body, readTimeoutMs = 45_000)
        parseSignInResponse(json)
    }

    suspend fun verifyTwoFactor(
        slot: Int,
        password: String,
        loginTokenId: String,
    ): AuthSignInResponse = withContext(Dispatchers.IO) {
        val body = JSONObject()
            .put("slot", slot)
            .put("password", password)
            .put("login_token_id", loginTokenId)
        val json = requestJson("POST", "/v1/auth/2fa", body, readTimeoutMs = 45_000)
        parseSignInResponse(json)
    }

    suspend fun startQrLogin(slot: Int): QrLoginResponse = withContext(Dispatchers.IO) {
        val body = JSONObject().put("slot", slot)
        val json = requestJson("POST", "/v1/auth/qr/start", body, readTimeoutMs = 45_000)
        parseQrLoginResponse(json)
    }

    suspend fun pollQrLogin(slot: Int, loginTokenId: String): QrLoginResponse =
        withContext(Dispatchers.IO) {
            val body = JSONObject()
                .put("slot", slot)
                .put("login_token_id", loginTokenId)
            val json = requestJson("POST", "/v1/auth/qr/poll", body, readTimeoutMs = 45_000)
            parseQrLoginResponse(json)
        }

    suspend fun logout(slot: Int): Boolean = withContext(Dispatchers.IO) {
        val body = JSONObject().put("slot", slot)
        val json = requestJson("POST", "/v1/auth/logout", body)
        json.optBoolean("success", true)
    }

    suspend fun getDialogs(limit: Int = 100, query: String? = null): List<CoreDialog> =
        withContext(Dispatchers.IO) {
            val sb = StringBuilder("/v1/dialogs?limit=").append(limit)
            if (!query.isNullOrBlank()) {
                sb.append("&query=").append(encodeQuery(query.trim()))
            }
            val json = requestJson("GET", sb.toString(), readTimeoutMs = 45_000)
            val arr = json.optJSONArray("dialogs") ?: JSONArray()
            List(arr.length()) { idx ->
                val obj = arr.getJSONObject(idx)
                CoreDialog(
                    chatId = obj.getLong("chat_id"),
                    title = obj.optSafeString("title", "Unknown"),
                    username = obj.optNullableString("username"),
                    kind = obj.optSafeString("kind", "chat"),
                    unreadCount = obj.optSafeInt("unread_count", 0),
                    isForum = obj.optBoolean("is_forum", false),
                    photoId = obj.optNullableString("photo_id"),
                )
            }
        }

    suspend fun getForumTopics(chatId: Long, limit: Int = 100): List<CoreForumTopic> =
        withContext(Dispatchers.IO) {
            val json = requestJson("GET", "/v1/dialogs/$chatId/topics?limit=$limit", readTimeoutMs = 45_000)
            val arr = json.optJSONArray("topics") ?: JSONArray()
            List(arr.length()) { idx ->
                val obj = arr.getJSONObject(idx)
                CoreForumTopic(
                    id = obj.optSafeInt("id", 0),
                    title = obj.optSafeString("title", "Topic"),
                    iconColor = if (!obj.has("icon_color") || obj.isNull("icon_color")) null else obj.optInt("icon_color"),
                    iconEmojiId = if (!obj.has("icon_emoji_id") || obj.isNull("icon_emoji_id")) null else obj.optLong("icon_emoji_id"),
                    unreadCount = obj.optSafeInt("unread_count", 0),
                    lastDateSec = obj.optSafeLong("last_date", 0L),
                    closed = obj.optBoolean("closed", false),
                    pinned = obj.optBoolean("pinned", false),
                )
            }
        }

    suspend fun getMessages(
        chatId: Long,
        limit: Int = 40,
        offsetId: Long = 0L,
        filter: String = "all",
        query: String? = null,
        topicId: Int? = null,
    ): List<CoreMessage> = withContext(Dispatchers.IO) {
        val sb = StringBuilder("/v1/chats/")
            .append(chatId)
            .append("/messages?limit=")
            .append(limit)
            .append("&offset_id=")
            .append(offsetId)
            .append("&filter=")
            .append(encodeQuery(filter))
        if (!query.isNullOrBlank()) {
            sb.append("&q=").append(encodeQuery(query.trim()))
        }
        if (topicId != null && topicId > 0) {
            sb.append("&topic_id=").append(topicId)
        }
        val json = requestJson("GET", sb.toString(), readTimeoutMs = 45_000)
        val arr = json.optJSONArray("messages") ?: JSONArray()
        List(arr.length()) { idx -> parseMessage(arr.getJSONObject(idx), chatId) }
    }

    suspend fun sendMessage(
        chatId: Long,
        text: String,
        replyTo: Long? = null,
    ): SendMessageResponse = withContext(Dispatchers.IO) {
        val body = JSONObject().put("text", text)
        if (replyTo != null && replyTo > 0L) {
            body.put("reply_to", replyTo)
        }
        val json = requestJson("POST", "/v1/chats/$chatId/send", body)
        SendMessageResponse(
            success = json.optBoolean("success", true),
            messageId = json.optSafeLong("message_id", 0L),
        )
    }

    /** Returns thumbnail JPEG bytes or null if the message has no thumbnail (404). */
    suspend fun fetchThumbnailBytes(chatId: Long, messageId: Long): ByteArray? =
        withContext(Dispatchers.IO) {
            val conn = openConnection("GET", "/v1/thumb/$chatId/$messageId", readTimeoutMs = 15_000)
            try {
                val code = conn.responseCode
                if (code == HttpURLConnection.HTTP_NOT_FOUND) return@withContext null
                if (code !in 200..299) {
                    val (errCode, errMsg) = readErrorPair(conn)
                    throw CoreApiException(code, errMsg, errCode)
                }
                conn.inputStream.use { it.readBytes() }
            } finally {
                conn.disconnect()
            }
        }

    /** Returns chat profile photo JPEG bytes or null if unavailable (404). */
    suspend fun fetchChatPhotoBytes(
        chatId: Long,
        photoId: String? = null,
        refresh: Boolean = false,
    ): ByteArray? =
        withContext(Dispatchers.IO) {
            val path = buildChatPhotoPath(chatId = chatId, photoId = photoId, refresh = refresh)
            val conn = openConnection("GET", path, readTimeoutMs = 15_000)
            try {
                val code = conn.responseCode
                if (code == HttpURLConnection.HTTP_NOT_FOUND) return@withContext null
                if (code !in 200..299) {
                    val (errCode, errMsg) = readErrorPair(conn)
                    throw CoreApiException(code, errMsg, errCode)
                }
                conn.inputStream.use { it.readBytes() }
            } finally {
                conn.disconnect()
            }
        }

    suspend fun getStreamUrl(
        chatId: Long,
        messageId: Long,
        filename: String? = null,
    ): CoreStreamUrl = withContext(Dispatchers.IO) {
        val body = JSONObject()
            .put("chat_id", chatId)
            .put("message_id", messageId)
        if (!filename.isNullOrBlank()) {
            body.put("filename", filename)
        }
        val json = requestJson("POST", "/v1/stream/url", body)
        CoreStreamUrl(
            url = json.getString("url"),
            sizeBytes = json.optSafeLong("size_bytes", 0L),
            mimeType = json.optSafeString("mime_type", "application/octet-stream"),
        )
    }

    suspend fun startUpload(
        chatId: Long,
        filePath: String,
        filename: String,
        mimeType: String,
        caption: String = "",
    ): String = withContext(Dispatchers.IO) {
        val body = JSONObject()
            .put("chat_id", chatId)
            .put("file_path", filePath)
            .put("filename", filename)
            .put("mime_type", mimeType)
            .put("caption", caption)
        val json = requestJson("POST", "/v1/upload/start", body)
        json.getString("task_id")
    }

    suspend fun getTasks(): List<CoreTask> = withContext(Dispatchers.IO) {
        val json = requestJson("GET", "/v1/tasks")
        val arr = json.optJSONArray("tasks") ?: JSONArray()
        List(arr.length()) { idx -> parseTask(arr.getJSONObject(idx)) }
    }

    suspend fun getTask(taskId: String): CoreTask = withContext(Dispatchers.IO) {
        val json = requestJson("GET", "/v1/tasks/${encodeQuery(taskId)}")
        parseTask(json)
    }

    suspend fun setCacheMaxMb(maxMb: Int) = withContext(Dispatchers.IO) {
        val body = JSONObject().put("max_mb", maxMb)
        requestJson("POST", "/v1/cache/config", body)
        Unit
    }

    suspend fun clearCache(): Long = withContext(Dispatchers.IO) {
        val json = requestJson("POST", "/v1/cache/clear", JSONObject())
        json.optSafeLong("freed_bytes", 0L)
    }

    suspend fun fetchLibraryFromBackend(
        lanUrl: String,
        token: String,
        scope: String = "all",
        category: String = "all",
        limit: Int = 500,
        offset: Int = 0,
    ): BackendLibraryResponse = Companion.fetchLibraryFromBackend(
        lanUrl = lanUrl,
        token = token,
        scope = scope,
        category = category,
        limit = limit,
        offset = offset,
    )

    suspend fun checkBackendReachability(
        lanUrl: String,
        token: String,
    ): BackendHealthResult = Companion.checkBackendReachability(lanUrl, token)

    private fun requestJson(
        method: String,
        path: String,
        body: JSONObject? = null,
        readTimeoutMs: Int = 30_000,
    ): JSONObject {
        val conn = openConnection(method, path, readTimeoutMs)
        try {
            if (body != null) {
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                val payload = body.toString().toByteArray(StandardCharsets.UTF_8)
                conn.setFixedLengthStreamingMode(payload.size)
                conn.outputStream.use { it.write(payload) }
            }
            val code = conn.responseCode
            val raw = readResponseText(conn, code in 200..299)
            if (code !in 200..299) {
                val (errCode, errMsg) = extractErrorPair(raw)
                throw CoreApiException(code, errMsg, errCode)
            }
            return if (raw.isBlank()) JSONObject() else JSONObject(raw)
        } finally {
            conn.disconnect()
        }
    }

    private fun openConnection(method: String, path: String, readTimeoutMs: Int): HttpURLConnection {
        val conn = (URL("$baseUrl$path").openConnection() as HttpURLConnection)
        conn.requestMethod = method
        conn.connectTimeout = 10_000
        conn.readTimeout = readTimeoutMs
        conn.useCaches = false
        conn.setRequestProperty("X-Core-Token", authToken)
        conn.setRequestProperty("Accept", "application/json")
        return conn
    }

    private fun readResponseText(conn: HttpURLConnection, isSuccess: Boolean): String {
        val stream = if (isSuccess) conn.inputStream else (conn.errorStream ?: conn.inputStream)
        return stream?.bufferedReader(StandardCharsets.UTF_8)?.use { it.readText() }.orEmpty()
    }

    private fun readErrorPair(conn: HttpURLConnection): Pair<String?, String> {
        val raw = runCatching { readResponseText(conn, isSuccess = false) }.getOrDefault("")
        return extractErrorPair(raw)
    }

    internal fun extractErrorPair(raw: String): Pair<String?, String> {
        if (raw.isBlank()) return null to "Empty error response"
        return runCatching {
            val obj = JSONObject(raw)
            val errCode = obj.optNullableString("error")
            val message = obj.optNullableString("message")
                ?: obj.optNullableString("detail")
                ?: errCode
                ?: raw
            errCode to message
        }.getOrDefault(null to raw)
    }

    internal fun parseAccount(obj: JSONObject): CoreAccount = CoreAccount(
        slot = obj.optSafeInt("slot", 0),
        connected = obj.optBoolean("connected", false),
        authorized = obj.optBoolean("authorized", false),
        userId = obj.optSafeLong("user_id", 0L),
        name = obj.optSafeString("name", ""),
        username = obj.optNullableString("username"),
        phone = obj.optNullableString("phone"),
        isPremium = obj.optBoolean("is_premium", false),
        hasSavedSession = obj.optBoolean("has_saved_session", false),
    )

    internal fun parseSignInResponse(obj: JSONObject): AuthSignInResponse = AuthSignInResponse(
        status = obj.optSafeString("status", ""),
        hint = obj.optNullableString("hint"),
        userId = obj.optSafeLong("user_id", 0L),
        name = obj.optSafeString("name", ""),
        username = obj.optNullableString("username"),
        phone = obj.optNullableString("phone"),
        isPremium = obj.optBoolean("is_premium", false),
    )

    internal fun parseQrLoginResponse(obj: JSONObject): QrLoginResponse = QrLoginResponse(
        status = obj.optSafeString("status", ""),
        loginTokenId = obj.optNullableString("login_token_id"),
        url = obj.optNullableString("url"),
        expires = obj.optSafeInt("expires", 0),
        hint = obj.optNullableString("hint"),
        userId = obj.optSafeLong("user_id", 0L),
        name = obj.optSafeString("name", ""),
        username = obj.optNullableString("username"),
        phone = obj.optNullableString("phone"),
        isPremium = obj.optBoolean("is_premium", false),
    )

    internal fun parseMessage(obj: JSONObject, fallbackChatId: Long): CoreMessage {
        val linksArr = obj.optJSONArray("links")
        val links = if (linksArr != null) {
            List(linksArr.length()) { i -> linksArr.optString(i, "") }
                .filter { it.isNotEmpty() && it != "null" }
        } else {
            emptyList()
        }
        val mediaObj = if (obj.has("media") && !obj.isNull("media")) obj.optJSONObject("media") else null
        val media = mediaObj?.let { m ->
            val msgId = obj.getLong("message_id")
            val fallbackName = "media_$msgId"
            CoreMedia(
                kind = m.optSafeString("kind", "document"),
                filename = m.optSafeString("filename", fallbackName).ifBlank { fallbackName },
                mimeType = m.optSafeString("mime_type", "application/octet-stream"),
                sizeBytes = m.optSafeLong("size_bytes", 0L),
                durationSecs = m.optSafeDouble("duration_secs", 0.0).toInt(),
                width = m.optSafeInt("width", 0),
                height = m.optSafeInt("height", 0),
                dcId = m.optSafeInt("dc_id", 0),
                docId = m.optSafeLong("doc_id", 0L),
                accessHash = m.optSafeLong("access_hash", 0L),
                fileRefB64 = m.optSafeString("file_ref_b64", ""),
                hasThumb = m.optBoolean("has_thumb", false),
            )
        }
        return CoreMessage(
            messageId = obj.getLong("message_id"),
            chatId = obj.optSafeLong("chat_id", fallbackChatId),
            date = obj.optSafeLong("date", 0L),
            senderName = obj.optSafeString("sender_name", ""),
            text = obj.optSafeString("text", ""),
            links = links,
            media = media,
        )
    }

    internal fun parseTask(obj: JSONObject): CoreTask = CoreTask(
        taskId = obj.optSafeString("task_id", ""),
        kind = obj.optSafeString("kind", "upload"),
        status = obj.optSafeString("status", "pending"),
        progressBytes = obj.optSafeLong("progress_bytes", 0L),
        totalBytes = obj.optSafeLong("total_bytes", 0L),
        speedBps = obj.optSafeLong("speed_bps", 0L),
        error = obj.optNullableString("error"),
    )

    private fun encodeQuery(value: String): String =
        URLEncoder.encode(value, StandardCharsets.UTF_8.name())

    internal fun JSONObject.optSafeString(key: String, fallback: String): String =
        if (!has(key) || isNull(key)) fallback else optString(key, fallback)

    internal fun JSONObject.optSafeLong(key: String, fallback: Long): Long =
        if (!has(key) || isNull(key)) fallback else optLong(key, fallback)

    internal fun JSONObject.optSafeInt(key: String, fallback: Int): Int =
        if (!has(key) || isNull(key)) fallback else optInt(key, fallback)

    internal fun JSONObject.optSafeDouble(key: String, fallback: Double): Double =
        if (!has(key) || isNull(key)) fallback else optDouble(key, fallback)

    companion object {
        internal fun buildChatPhotoPath(
            chatId: Long,
            photoId: String? = null,
            refresh: Boolean = false,
        ): String {
            val params = mutableListOf<String>()
            val cleanPhotoId = photoId?.trim().orEmpty()
            if (cleanPhotoId.isNotEmpty()) {
                params.add("v=${URLEncoder.encode(cleanPhotoId, StandardCharsets.UTF_8.name())}")
            }
            if (refresh) {
                params.add("refresh=true")
            }
            return if (params.isEmpty()) {
                "/v1/chat_photo/$chatId"
            } else {
                "/v1/chat_photo/$chatId?${params.joinToString("&")}"
            }
        }

        internal fun normalizeLanBaseUrl(rawUrl: String): String {
            val trimmed = rawUrl.trim().trimEnd('/')
            if (trimmed.isEmpty()) return ""
            return if (trimmed.startsWith("http://", ignoreCase = true) ||
                trimmed.startsWith("https://", ignoreCase = true)
            ) {
                trimmed
            } else {
                "http://$trimmed"
            }
        }

        suspend fun checkBackendReachability(
            lanUrl: String,
            token: String,
        ): BackendHealthResult = withContext(Dispatchers.IO) {
            val base = normalizeLanBaseUrl(lanUrl)
            if (base.isEmpty()) {
                return@withContext BackendHealthResult(
                    reachable = false,
                    status = "unconfigured",
                    latencyMs = 0L,
                    error = "LAN URL is empty",
                )
            }
            if (com.tgpowersuite.app.data.CredentialStore.isCleartextLanUrl(base)) {
                return@withContext BackendHealthResult(
                    reachable = false,
                    status = "cleartext_blocked",
                    latencyMs = 0L,
                    error = "Cleartext HTTP LAN URLs are blocked by network security policy. Use https:// instead.",
                )
            }
            val startNs = System.nanoTime()
            val conn = (URL("$base/api/system/health").openConnection() as HttpURLConnection)
            try {
                conn.requestMethod = "GET"
                conn.connectTimeout = 5_000
                conn.readTimeout = 5_000
                conn.useCaches = false
                conn.setRequestProperty("Accept", "application/json")
                val cleanToken = token.trim()
                if (cleanToken.isNotEmpty()) {
                    conn.setRequestProperty("Authorization", "Bearer $cleanToken")
                }
                val code = conn.responseCode
                val latencyMs = ((System.nanoTime() - startNs) / 1_000_000L).coerceAtLeast(0L)
                val stream = if (code in 200..299) conn.inputStream else (conn.errorStream ?: conn.inputStream)
                val raw = stream?.bufferedReader(StandardCharsets.UTF_8)?.use { it.readText() }.orEmpty()
                if (code !in 200..299) {
                    val errMsg = runCatching {
                        val obj = JSONObject(raw)
                        obj.optString("detail").ifBlank { obj.optString("message").ifBlank { raw } }
                    }.getOrDefault(raw.ifBlank { "HTTP $code" })
                    return@withContext BackendHealthResult(
                        reachable = false,
                        status = "error",
                        latencyMs = latencyMs,
                        error = "HTTP $code: $errMsg",
                    )
                }
                val status = runCatching {
                    JSONObject(raw).optString("status", "ok").ifBlank { "ok" }
                }.getOrDefault("ok")
                BackendHealthResult(
                    reachable = true,
                    status = status,
                    latencyMs = latencyMs,
                )
            } catch (e: Exception) {
                val latencyMs = ((System.nanoTime() - startNs) / 1_000_000L).coerceAtLeast(0L)
                BackendHealthResult(
                    reachable = false,
                    status = "unreachable",
                    latencyMs = latencyMs,
                    error = e.message ?: e.javaClass.simpleName,
                )
            } finally {
                conn.disconnect()
            }
        }

        suspend fun fetchLibraryFromBackend(
            lanUrl: String,
            token: String,
            scope: String = "all",
            category: String = "all",
            limit: Int = 500,
            offset: Int = 0,
        ): BackendLibraryResponse = withContext(Dispatchers.IO) {
            val base = normalizeLanBaseUrl(lanUrl)
            require(base.isNotEmpty()) { "Backend LAN URL is not configured" }

            val query = buildString {
                append("?scope=").append(URLEncoder.encode(scope, StandardCharsets.UTF_8.name()))
                append("&category=").append(URLEncoder.encode(category, StandardCharsets.UTF_8.name()))
                append("&limit=").append(limit.coerceIn(1, 2000))
                append("&offset=").append(offset.coerceAtLeast(0))
            }
            val conn = (URL("$base/api/library$query").openConnection() as HttpURLConnection)
            try {
                conn.requestMethod = "GET"
                conn.connectTimeout = 8_000
                conn.readTimeout = 20_000
                conn.useCaches = false
                conn.setRequestProperty("Accept", "application/json")
                val cleanToken = token.trim()
                if (cleanToken.isNotEmpty()) {
                    conn.setRequestProperty("Authorization", "Bearer $cleanToken")
                }
                val code = conn.responseCode
                val stream = if (code in 200..299) conn.inputStream else (conn.errorStream ?: conn.inputStream)
                val raw = stream?.bufferedReader(StandardCharsets.UTF_8)?.use { it.readText() }.orEmpty()
                if (code !in 200..299) {
                    val errMsg = runCatching {
                        val obj = JSONObject(raw)
                        obj.optString("detail").ifBlank { obj.optString("message").ifBlank { raw } }
                    }.getOrDefault(raw.ifBlank { "HTTP $code" })
                    throw CoreApiException(code, errMsg)
                }

                val root = if (raw.isBlank()) JSONObject() else JSONObject(raw)
                val arr = root.optJSONArray("items")
                    ?: root.optJSONArray("videos")
                    ?: root.optJSONArray("library")
                    ?: JSONArray()
                val items = ArrayList<BackendLibraryItem>(arr.length())
                for (i in 0 until arr.length()) {
                    val obj = arr.optJSONObject(i) ?: continue
                    items.add(parseBackendLibraryItem(obj))
                }
                BackendLibraryResponse(
                    apiVersion = root.optString("api_version", "1.0"),
                    scope = root.optString("scope", scope),
                    category = root.optString("category", category),
                    total = root.optInt("total", items.size),
                    items = items,
                )
            } finally {
                conn.disconnect()
            }
        }

        internal fun parseBackendLibraryItem(obj: JSONObject): BackendLibraryItem {
            val chatId = when (val rawChat = obj.opt("chat_id")) {
                is Number -> rawChat.toLong()
                is String -> rawChat.toLongOrNull() ?: 0L
                else -> 0L
            }
            val messageId = obj.optLong("message_id", 0L)
            val filename = obj.optString("filename", "").ifBlank {
                obj.optString("title", "media_$messageId")
            }
            val title = obj.optString("title", "").ifBlank { filename }
            val sizeBytes = when {
                obj.has("size_bytes") && !obj.isNull("size_bytes") -> obj.optLong("size_bytes", 0L)
                obj.has("file_size") && !obj.isNull("file_size") -> obj.optLong("file_size", 0L)
                else -> obj.optLong("size", 0L)
            }
            val durationSecs = when {
                obj.has("duration_secs") && !obj.isNull("duration_secs") -> obj.optInt("duration_secs", 0)
                else -> obj.optDouble("duration", 0.0).toInt()
            }
            val dateEpoch = when (val rawDate = obj.opt("date")) {
                is Number -> rawDate.toLong()
                is String -> rawDate.toLongOrNull() ?: 0L
                else -> obj.optLong("date_epoch", 0L)
            }
            fun optNullInt(k: String): Int? =
                if (!obj.has(k) || obj.isNull(k)) null else obj.optInt(k)

            return BackendLibraryItem(
                chatId = chatId,
                chatTitle = obj.optString("chat_title", "").ifBlank { "Chat $chatId" },
                messageId = messageId,
                documentId = obj.optNullableString("document_id"),
                filename = filename,
                title = title,
                sizeBytes = sizeBytes,
                durationSecs = durationSecs,
                width = obj.optInt("width", 0),
                height = obj.optInt("height", 0),
                resolution = obj.optNullableString("resolution"),
                isSeries = obj.optBoolean("is_series", false),
                seriesName = obj.optNullableString("series_name"),
                season = optNullInt("season"),
                episode = optNullInt("episode"),
                hasThumb = obj.optBoolean("has_thumb", false),
                thumbUrl = obj.optNullableString("thumb_url"),
                streamUrl = obj.optNullableString("stream_url"),
                mimeType = obj.optString("mime_type", "video/mp4").ifBlank { "video/mp4" },
                dateEpochSecs = dateEpoch,
                sourceCount = obj.optInt("source_count", 1).coerceAtLeast(1),
            )
        }
    }
}

internal fun JSONObject.optNullableString(key: String): String? =
    if (!has(key) || isNull(key)) null else optString(key).takeIf { it.isNotEmpty() }
