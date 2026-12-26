package com.tgpowersuite.app.data

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import com.tgpowersuite.app.core.CoreAccount
import org.json.JSONObject
import java.io.File
import java.security.GeneralSecurityException
import java.security.SecureRandom

data class AccountMetadata(
    val slot: Int,
    val userId: Long,
    val name: String,
    val username: String?,
    val phone: String?,
    val isPremium: Boolean,
    val authorized: Boolean,
)

/**
 * Hardware-backed EncryptedSharedPreferences store for user-supplied Telegram API credentials,
 * authorized account slot metadata, and runtime streaming/sniffer settings.
 */
class CredentialStore(context: Context) {

    private val appContext = context.applicationContext
    private val prefs: SharedPreferences by lazy { openEncryptedPrefs() }

    var apiId: Int
        get() = prefs.getInt(KEY_API_ID, 0)
        private set(value) {
            prefs.edit().putInt(KEY_API_ID, value).apply()
        }

    var apiHash: String
        get() = prefs.getString(KEY_API_HASH, "").orEmpty()
        private set(value) {
            prefs.edit().putString(KEY_API_HASH, value).apply()
        }

    var activeSlot: Int
        get() = prefs.getInt(KEY_ACTIVE_SLOT, 0).coerceIn(0, MAX_SLOT)
        set(value) {
            prefs.edit().putInt(KEY_ACTIVE_SLOT, value.coerceIn(0, MAX_SLOT)).apply()
        }

    var diskCacheCapMb: Int
        get() = prefs.getInt(KEY_CACHE_CAP_MB, DEFAULT_CACHE_CAP_MB).coerceIn(32, 8192)
        set(value) {
            prefs.edit().putInt(KEY_CACHE_CAP_MB, value.coerceIn(32, 8192)).apply()
        }

    var snifferPollingEnabled: Boolean
        get() = prefs.getBoolean(KEY_SNIFFER_ENABLED, false)
        set(value) {
            prefs.edit().putBoolean(KEY_SNIFFER_ENABLED, value).apply()
        }

    var snifferIntervalMins: Int
        get() = prefs.getInt(KEY_SNIFFER_INTERVAL_MINS, DEFAULT_SNIFFER_INTERVAL_MINS)
            .coerceIn(15, 720)
        set(value) {
            prefs.edit().putInt(KEY_SNIFFER_INTERVAL_MINS, value.coerceIn(15, 720)).apply()
        }

    var preferredPlayerPackage: String?
        get() = prefs.getString(KEY_PREFERRED_PLAYER, null)?.takeIf { it.isNotBlank() }
        set(value) {
            prefs.edit().apply {
                if (value.isNullOrBlank()) remove(KEY_PREFERRED_PLAYER)
                else putString(KEY_PREFERRED_PLAYER, value)
            }.apply()
        }

    var tvPlayerEngine: String
        get() = normalizeTvPlayerEngine(prefs.getString(KEY_TV_PLAYER_ENGINE, TV_ENGINE_LIBMPV))
        set(value) {
            prefs.edit().putString(KEY_TV_PLAYER_ENGINE, normalizeTvPlayerEngine(value)).apply()
        }

    var tvDecoderMode: String
        get() = normalizeTvDecoderMode(prefs.getString(KEY_TV_DECODER_MODE, TV_DECODER_HW_PLUS))
        set(value) {
            prefs.edit().putString(KEY_TV_DECODER_MODE, normalizeTvDecoderMode(value)).apply()
        }

    var tvSubtitleSizeSp: Int
        get() = prefs.getInt(KEY_TV_SUBTITLE_SIZE_SP, DEFAULT_TV_SUBTITLE_SIZE_SP).coerceIn(14, 48)
        set(value) {
            prefs.edit().putInt(KEY_TV_SUBTITLE_SIZE_SP, value.coerceIn(14, 48)).apply()
        }

    var suiteTheme: String
        get() = normalizeThemeKey(prefs.getString(KEY_SUITE_THEME, DEFAULT_SUITE_THEME))
        set(value) {
            prefs.edit().putString(KEY_SUITE_THEME, normalizeThemeKey(value)).apply()
        }

    var autoUpdateEnabled: Boolean
        get() = prefs.getBoolean(KEY_AUTO_UPDATE_ENABLED, true)
        set(value) {
            prefs.edit().putBoolean(KEY_AUTO_UPDATE_ENABLED, value).apply()
        }

    var minorUpdatesEnabled: Boolean
        get() = prefs.getBoolean(KEY_MINOR_UPDATES_ENABLED, false)
        set(value) {
            prefs.edit().putBoolean(KEY_MINOR_UPDATES_ENABLED, value).apply()
        }

    var telemetryEnabled: Boolean
        get() = prefs.getBoolean(KEY_TELEMETRY_ENABLED, true)
        set(value) {
            prefs.edit().putBoolean(KEY_TELEMETRY_ENABLED, value).apply()
        }

    var gridSortOrder: String
        get() = normalizeGridSortOrder(prefs.getString(KEY_GRID_SORT_ORDER, DEFAULT_GRID_SORT_ORDER))
        set(value) {
            prefs.edit().putString(KEY_GRID_SORT_ORDER, normalizeGridSortOrder(value)).apply()
        }

    var backendLanUrl: String
        get() = prefs.getString(KEY_BACKEND_LAN_URL, "").orEmpty()
        set(value) {
            val normalized = normalizeLanUrl(value)
            prefs.edit().apply {
                if (normalized.isEmpty()) remove(KEY_BACKEND_LAN_URL)
                else putString(KEY_BACKEND_LAN_URL, normalized)
            }.apply()
        }

    var backendAuthToken: String
        get() = prefs.getString(KEY_BACKEND_AUTH_TOKEN, "").orEmpty()
        set(value) {
            val clean = value.trim()
            prefs.edit().apply {
                if (clean.isEmpty()) remove(KEY_BACKEND_AUTH_TOKEN)
                else putString(KEY_BACKEND_AUTH_TOKEN, clean)
            }.apply()
        }

    fun hasBackendLanConfig(): Boolean = backendLanUrl.isNotBlank()

    fun clearBackendLanConfig() {
        prefs.edit()
            .remove(KEY_BACKEND_LAN_URL)
            .remove(KEY_BACKEND_AUTH_TOKEN)
            .apply()
    }

    fun hasApiCredentials(): Boolean = apiId > 0 && apiHash.isNotBlank()

    fun setApiCredentials(apiId: Int, apiHash: String) {
        require(apiId > 0) { "api_id must be a positive integer" }
        val cleanHash = apiHash.trim()
        require(cleanHash.isNotEmpty()) { "api_hash cannot be empty" }
        prefs.edit()
            .putInt(KEY_API_ID, apiId)
            .putString(KEY_API_HASH, cleanHash)
            .apply()
    }

    fun clearApiCredentials() {
        prefs.edit()
            .remove(KEY_API_ID)
            .remove(KEY_API_HASH)
            .apply()
    }

    fun saveAccountMetadata(account: CoreAccount) {
        val meta = AccountMetadata(
            slot = account.slot,
            userId = account.userId,
            name = account.name,
            username = account.username,
            phone = account.phone,
            isPremium = account.isPremium,
            authorized = account.authorized,
        )
        saveAccountMetadata(meta)
    }

    fun saveAccountMetadata(meta: AccountMetadata) {
        val json = JSONObject()
            .put("slot", meta.slot)
            .put("user_id", meta.userId)
            .put("name", meta.name)
            .put("username", meta.username ?: JSONObject.NULL)
            .put("phone", meta.phone ?: JSONObject.NULL)
            .put("is_premium", meta.isPremium)
            .put("authorized", meta.authorized)
        prefs.edit().putString("$KEY_ACCOUNT_PREFIX${meta.slot}", json.toString()).apply()
    }

    fun getAccountMetadata(slot: Int): AccountMetadata? {
        val raw = prefs.getString("$KEY_ACCOUNT_PREFIX$slot", null) ?: return null
        return runCatching {
            val obj = JSONObject(raw)
            AccountMetadata(
                slot = obj.optInt("slot", slot),
                userId = obj.optLong("user_id", 0L),
                name = obj.optString("name", ""),
                username = obj.optString("username").takeIf { it.isNotEmpty() && !obj.isNull("username") },
                phone = obj.optString("phone").takeIf { it.isNotEmpty() && !obj.isNull("phone") },
                isPremium = obj.optBoolean("is_premium", false),
                authorized = obj.optBoolean("authorized", false),
            )
        }.getOrNull()
    }

    fun clearAccountMetadata(slot: Int) {
        prefs.edit().remove("$KEY_ACCOUNT_PREFIX$slot").apply()
    }

    fun getAllAccountMetadata(): List<AccountMetadata> =
        (0..MAX_SLOT).mapNotNull { getAccountMetadata(it) }

    fun getSavedAuthorizedSlots(): List<Int> =
        (0..MAX_SLOT).filter { getAccountMetadata(it)?.authorized == true }

    /**
     * Returns the persistent 256-bit AES-GCM session encryption key (64 lowercase hex chars),
     * generating and storing it in the Android Keystore-backed [EncryptedSharedPreferences] on
     * first access and reusing it across app restarts.
     */
    fun getOrCreateSessionKeyHex(): String = synchronized(SESSION_KEY_LOCK) {
        val existing = prefs.getString(KEY_SESSION_AEAD_KEY_HEX, null)
        if (existing != null && isValidSessionKeyHex(existing)) {
            return existing.lowercase()
        }
        val keyBytes = ByteArray(SESSION_KEY_BYTES)
        secureRandom.nextBytes(keyBytes)
        val keyHex = bytesToHex(keyBytes)
        keyBytes.fill(0)
        val committed = prefs.edit().putString(KEY_SESSION_AEAD_KEY_HEX, keyHex).commit()
        check(committed) { "Failed to persist session encryption key" }
        keyHex
    }

    private fun openEncryptedPrefs(): SharedPreferences {
        return try {
            createEncryptedPrefs()
        } catch (_: GeneralSecurityException) {
            // keystore got wiped or invalidated, so clear unusable session files too
            appContext.deleteSharedPreferences(PREFS_FILE)
            cleanupOrphanedSessionFiles()
            createEncryptedPrefs()
        }
    }

    private fun cleanupOrphanedSessionFiles() {
        val coreDir = File(appContext.filesDir, "tg_core")
        listOf(File(coreDir, "sessions"), coreDir).forEach { dir ->
            dir.listFiles { file ->
                file.isFile && file.name.startsWith("slot_") && file.name.endsWith(".json")
            }?.forEach { it.delete() }
        }
    }

    private fun createEncryptedPrefs(): SharedPreferences {
        val masterKey = MasterKey.Builder(appContext)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build()
        return EncryptedSharedPreferences.create(
            appContext,
            PREFS_FILE,
            masterKey,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
        )
    }

    companion object {
        const val MAX_SLOT = 3
        const val DEFAULT_CACHE_CAP_MB = 512
        const val DEFAULT_SNIFFER_INTERVAL_MINS = 30
        const val SESSION_KEY_BYTES = 32
        const val SESSION_KEY_HEX_LEN = SESSION_KEY_BYTES * 2

        const val THEME_ONYX_DARK = "onyx_dark"
        const val THEME_MIDNIGHT_EMERALD = "midnight_emerald"
        const val THEME_CYBER_EMERALD = "cyber_emerald"
        const val THEME_CRIMSON_NEON = "crimson_neon"
        const val THEME_MIDNIGHT_OBSIDIAN = "midnight_obsidian"
        const val THEME_PURE_AMOLED = "pure_amoled"
        const val THEME_CLEAN_DAYLIGHT = "clean_daylight"
        const val DEFAULT_SUITE_THEME = THEME_MIDNIGHT_EMERALD

        const val DEFAULT_GRID_SORT_ORDER = "NEWEST"

        const val TV_ENGINE_LIBMPV = "libmpv"
        const val TV_ENGINE_EXOPLAYER = "exoplayer"
        const val TV_ENGINE_EXTERNAL = "external"

        const val TV_DECODER_HW_PLUS = "HW+"
        const val TV_DECODER_HW = "HW"
        const val TV_DECODER_SW = "SW"

        const val DEFAULT_TV_SUBTITLE_SIZE_SP = 24

        private const val PREFS_FILE = "tg_power_suite_secure_prefs"
        private const val KEY_API_ID = "tg_api_id"
        private const val KEY_API_HASH = "tg_api_hash"
        private const val KEY_ACTIVE_SLOT = "active_slot"
        private const val KEY_CACHE_CAP_MB = "disk_cache_cap_mb"
        private const val KEY_SNIFFER_ENABLED = "sniffer_polling_enabled"
        private const val KEY_SNIFFER_INTERVAL_MINS = "sniffer_interval_mins"
        private const val KEY_PREFERRED_PLAYER = "preferred_player_package"
        private const val KEY_TV_PLAYER_ENGINE = "tv_player_engine"
        private const val KEY_TV_DECODER_MODE = "tv_decoder_mode"
        private const val KEY_TV_SUBTITLE_SIZE_SP = "tv_subtitle_size_sp"
        private const val KEY_SUITE_THEME = "suite_theme"
        private const val KEY_AUTO_UPDATE_ENABLED = "auto_update_enabled"
        private const val KEY_MINOR_UPDATES_ENABLED = "minor_updates_enabled"
        private const val KEY_TELEMETRY_ENABLED = "telemetry_enabled"
        private const val KEY_GRID_SORT_ORDER = "grid_sort_order"
        private const val KEY_BACKEND_LAN_URL = "backend_lan_url"
        private const val KEY_BACKEND_AUTH_TOKEN = "backend_auth_token"
        private const val KEY_ACCOUNT_PREFIX = "account_meta_"
        private const val KEY_SESSION_AEAD_KEY_HEX = "session_aead_key_hex"

        private val SESSION_KEY_LOCK = Any()
        private val HEX_CHARS = "0123456789abcdef".toCharArray()
        private val secureRandom: SecureRandom by lazy { SecureRandom() }

        /** Encodes [bytes] as lowercase hexadecimal characters. */
        fun bytesToHex(bytes: ByteArray): String {
            val chars = CharArray(bytes.size * 2)
            for (i in bytes.indices) {
                val v = bytes[i].toInt() and 0xFF
                chars[i * 2] = HEX_CHARS[v ushr 4]
                chars[i * 2 + 1] = HEX_CHARS[v and 0x0F]
            }
            return String(chars)
        }

        /** Returns true when [value] is an exact 64-character hexadecimal string (256-bit key). */
        fun isValidSessionKeyHex(value: String): Boolean {
            if (value.length != SESSION_KEY_HEX_LEN) return false
            return value.all { ch ->
                ch in '0'..'9' || ch in 'a'..'f' || ch in 'A'..'F'
            }
        }

        fun normalizeThemeKey(raw: String?): String = when (raw?.trim()?.lowercase()) {
            THEME_MIDNIGHT_EMERALD, THEME_CYBER_EMERALD, "teal_library" -> THEME_MIDNIGHT_EMERALD
            THEME_ONYX_DARK, THEME_CRIMSON_NEON, THEME_MIDNIGHT_OBSIDIAN,
            THEME_PURE_AMOLED, THEME_CLEAN_DAYLIGHT, "pure_black", "dark", "light" -> THEME_ONYX_DARK
            else -> DEFAULT_SUITE_THEME
        }

        fun normalizeGridSortOrder(raw: String?): String = when (raw?.trim()?.uppercase()) {
            "NEWEST", "OLDEST", "LARGEST", "SMALLEST", "NAME" -> raw.trim().uppercase()
            else -> DEFAULT_GRID_SORT_ORDER
        }

        fun normalizeTvPlayerEngine(raw: String?): String = when (raw?.trim()?.lowercase()) {
            TV_ENGINE_LIBMPV -> TV_ENGINE_LIBMPV
            TV_ENGINE_EXOPLAYER -> TV_ENGINE_EXOPLAYER
            TV_ENGINE_EXTERNAL -> TV_ENGINE_EXTERNAL
            else -> TV_ENGINE_LIBMPV
        }

        fun normalizeTvDecoderMode(raw: String?): String = when (raw?.trim()?.uppercase()) {
            TV_DECODER_HW_PLUS -> TV_DECODER_HW_PLUS
            TV_DECODER_HW -> TV_DECODER_HW
            TV_DECODER_SW -> TV_DECODER_SW
            else -> TV_DECODER_HW_PLUS
        }

        fun normalizeLanUrl(raw: String?): String {
            val trimmed = raw?.trim().orEmpty().trimEnd('/')
            if (trimmed.isEmpty()) return ""
            return if (trimmed.startsWith("http://", ignoreCase = true) ||
                trimmed.startsWith("https://", ignoreCase = true)
            ) {
                trimmed
            } else {
                "http://$trimmed"
            }
        }

        /**
         * Returns true when a configured LAN sync URL uses cleartext `http://`.
         * Under release `network_security_config` (`cleartextTrafficPermitted="false"`),
         * non-loopback `http://` URLs are blocked; callers should warn the user to use HTTPS.
         */
        fun isCleartextLanUrl(raw: String?): Boolean {
            val normalized = normalizeLanUrl(raw)
            if (normalized.isEmpty()) return false
            val parsed = runCatching { java.net.URI(normalized) }.getOrNull() ?: return false
            val scheme = parsed.scheme?.lowercase(java.util.Locale.ROOT) ?: return false
            if (scheme != "http") return false
            val host = parsed.host?.lowercase(java.util.Locale.ROOT) ?: return false
            return host != "127.0.0.1" && host != "localhost"
        }
    }
}
