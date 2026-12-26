package com.tgpowersuite.app.core

import android.content.Context
import com.tgpowersuite.app.TgPowerApp
import com.tgpowersuite.app.data.CredentialStore
import java.io.File
import java.security.SecureRandom

/**
 * JNI bridge and singleton lifecycle owner for the embedded Rust MTProto HTTP proxy (`libtg_core.so`).
 */
object RustCoreBridge {

    private const val LIBRARY_NAME = "tg_core"
    private const val TOKEN_BYTES = 32

    private val lock = Any()
    private val secureRandom = SecureRandom()

    @Volatile
    var isLibraryLoaded: Boolean = false
        private set

    @Volatile
    var loadError: String? = null
        private set

    @Volatile
    var isRunning: Boolean = false
        private set

    @Volatile
    var boundPort: Int = 0
        private set

    @Volatile
    var authToken: String = ""
        private set

    init {
        try {
            System.loadLibrary(LIBRARY_NAME)
            isLibraryLoaded = true
        } catch (t: UnsatisfiedLinkError) {
            isLibraryLoaded = false
            loadError = t.message ?: "Failed to load native library $LIBRARY_NAME"
        }
    }

    @JvmStatic
    external fun nativeStartServer(
        filesDir: String,
        cacheDir: String,
        cacheMaxMb: Int,
        authToken: String,
        sessionKeyHex: String,
    ): Int

    @JvmStatic
    external fun nativeStopServer()

    @JvmStatic
    external fun nativeSetCacheMaxMb(cacheMaxMb: Int)

    @JvmStatic
    external fun nativeClearCache(): Long

    @JvmStatic
    external fun nativeMintStreamToken(chatId: Long, messageId: Long): String

    @JvmStatic
    external fun nativeGetLastError(): String

    /**
     * Mints a short-lived, single-stream query token (`?st=<token>`) scoped to
     * ([chatId], [messageId]) for external players that ignore custom HTTP headers.
     * Returns null if the native server is not running or the bundled `.so` predates this method.
     */
    fun mintStreamToken(chatId: Long, messageId: Long): String? {
        if (!isLibraryLoaded || !isRunning) return null
        return runCatching { nativeMintStreamToken(chatId, messageId) }
            .getOrNull()
            ?.takeIf { it.isNotBlank() }
    }

    /**
     * Starts the embedded Rust HTTP/MTProto engine if not already running.
     * Returns the bound localhost TCP port (> 0) on success.
     */
    fun ensureStarted(
        context: Context,
        cacheMaxMb: Int = 512,
        sessionKeyHex: String? = null,
    ): Result<Int> = synchronized(lock) {
        if (isRunning && boundPort > 0) {
            return Result.success(boundPort)
        }
        if (!isLibraryLoaded) {
            return Result.failure(IllegalStateException(loadError ?: "Native core library not loaded"))
        }

        val appContext = context.applicationContext
        val coreFilesDir = File(appContext.filesDir, "tg_core").apply { mkdirs() }.absolutePath
        val coreCacheDir = File(appContext.cacheDir, "tg_stream_cache").apply { mkdirs() }.absolutePath
        val token = generateTokenHex()
        val resolvedSessionKey = runCatching {
            sessionKeyHex?.takeIf { it.isNotBlank() }
                ?: CredentialStore(appContext).getOrCreateSessionKeyHex()
        }.getOrElse { err ->
            return Result.failure(
                IllegalStateException("Failed to resolve Keystore session key: ${err.message}", err)
            )
        }
        if (!CredentialStore.isValidSessionKeyHex(resolvedSessionKey)) {
            return Result.failure(
                IllegalArgumentException("Session encryption key must be 64 hex characters")
            )
        }

        val port = try {
            nativeStartServer(
                coreFilesDir,
                coreCacheDir,
                cacheMaxMb.coerceAtLeast(32),
                token,
                resolvedSessionKey.lowercase(),
            )
        } catch (t: Throwable) {
            return Result.failure(IllegalStateException("nativeStartServer failed: ${t.message}", t))
        }

        if (port <= 0) {
            val err = safeGetLastError().ifBlank { "nativeStartServer returned port=$port" }
            return Result.failure(IllegalStateException(err))
        }

        authToken = token
        boundPort = port
        isRunning = true
        Result.success(port)
    }

    /** Stops the embedded Rust server and clears ephemeral auth state. */
    fun stop() = synchronized(lock) {
        if (!isLibraryLoaded || !isRunning) return
        try {
            nativeStopServer()
        } finally {
            isRunning = false
            boundPort = 0
            authToken = ""
            runCatching { TgPowerApp.instance.markApiCredentialsUpdated() }
        }
    }

    /** Updates the LRU disk cache cap in megabytes inside the running Rust engine. */
    fun setCacheMaxMb(cacheMaxMb: Int) {
        if (!isLibraryLoaded || !isRunning) return
        nativeSetCacheMaxMb(cacheMaxMb.coerceAtLeast(32))
    }

    /** Clears the Rust stream disk cache and returns the number of freed bytes. */
    fun clearCache(): Long {
        if (!isLibraryLoaded || !isRunning) return 0L
        return nativeClearCache()
    }

    fun safeGetLastError(): String {
        if (!isLibraryLoaded) return loadError.orEmpty()
        return runCatching { nativeGetLastError() }.getOrElse { it.message.orEmpty() }
    }

    /** Returns an authenticated [CoreApiClient] if the server is running, or null otherwise. */
    fun apiClientOrNull(): CoreApiClient? {
        val port = boundPort
        val token = authToken
        if (!isRunning || port <= 0 || token.isEmpty()) return null
        return CoreApiClient(port = port, authToken = token)
    }

    private fun generateTokenHex(): String {
        val bytes = ByteArray(TOKEN_BYTES)
        secureRandom.nextBytes(bytes)
        return CredentialStore.bytesToHex(bytes).also { bytes.fill(0) }
    }
}
