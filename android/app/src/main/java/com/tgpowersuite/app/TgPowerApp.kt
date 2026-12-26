package com.tgpowersuite.app

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.os.Build
import com.tgpowersuite.app.core.CoreApiClient
import com.tgpowersuite.app.core.RustCoreBridge
import com.tgpowersuite.app.data.CredentialStore
import com.tgpowersuite.app.data.LocalDbHelper
import com.tgpowersuite.app.service.SnifferWatchlistWorker
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

/**
 * Application entry point owning notification channels, credential/DB singletons,
 * and coordinated startup of the local Rust MTProto core.
 */
class TgPowerApp : Application() {

    val credentialStore: CredentialStore by lazy { CredentialStore(this) }
    val localDb: LocalDbHelper by lazy { LocalDbHelper(this) }

    private val appScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val coreInitMutex = Mutex()

    @Volatile
    private var apiConfigured: Boolean = false

    @Volatile
    private var sessionsRestored: Boolean = false

    override fun onCreate() {
        super.onCreate()
        instance = this
        createNotificationChannels()
        appScope.launch {
            runCatching { localDb.markInterruptedTransfersFailed() }
            if (credentialStore.snifferPollingEnabled) {
                SnifferWatchlistWorker.schedulePeriodic(this@TgPowerApp, credentialStore.snifferIntervalMins)
            }
        }
    }

    /**
     * Ensures the Rust server is running, API credentials (if stored) are pushed to `/v1/config/api`,
     * and any previously authorized slots are restored when [restoreSavedSlots] is true.
     */
    suspend fun ensureCoreReady(restoreSavedSlots: Boolean = true): Result<CoreApiClient> =
        withContext(Dispatchers.IO) {
            coreInitMutex.withLock {
                val portResult = runCatching {
                    RustCoreBridge.ensureStarted(
                        this@TgPowerApp,
                        credentialStore.diskCacheCapMb,
                        credentialStore.getOrCreateSessionKeyHex(),
                    )
                }.onFailure { err ->
                    if (err is CancellationException) throw err
                }.getOrElse { err ->
                    return@withLock Result.failure(err)
                }
                if (portResult.isFailure) {
                    return@withLock Result.failure(
                        portResult.exceptionOrNull() ?: IllegalStateException("Rust core failed to start")
                    )
                }

                val client = RustCoreBridge.apiClientOrNull()
                    ?: return@withLock Result.failure(IllegalStateException("Rust core API client unavailable"))

                if (credentialStore.hasApiCredentials()) {
                    if (!apiConfigured) {
                        runCatching {
                            client.setApiConfig(credentialStore.apiId, credentialStore.apiHash)
                            apiConfigured = true
                        }.onFailure { err ->
                            if (err is CancellationException) throw err
                            return@withLock Result.failure(err)
                        }
                    }
                    if (restoreSavedSlots && !sessionsRestored) {
                        val savedSlots = credentialStore.getSavedAuthorizedSlots().toMutableSet()
                        runCatching { client.getAccounts() }
                            .onFailure { if (it is CancellationException) throw it }
                            .getOrNull()?.forEach { acc ->
                                if (acc.hasSavedSession && !acc.authorized) {
                                    savedSlots += acc.slot
                                }
                            }
                        for (slot in savedSlots.sorted()) {
                            runCatching {
                                val restored = client.restoreAccount(slot)
                                if (restored.authorized) {
                                    credentialStore.saveAccountMetadata(
                                        com.tgpowersuite.app.data.AccountMetadata(
                                            slot = restored.slot,
                                            userId = restored.userId,
                                            name = restored.name,
                                            username = restored.username,
                                            phone = restored.phone,
                                            isPremium = restored.isPremium,
                                            authorized = true,
                                        )
                                    )
                                }
                            }.onFailure { err ->
                                if (err is CancellationException) throw err
                            }
                        }
                        sessionsRestored = true
                    }
                }

                Result.success(client)
            }
        }

    fun markApiCredentialsUpdated() {
        apiConfigured = false
        sessionsRestored = false
    }

    private fun createNotificationChannels() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager

        val streamChannel = NotificationChannel(
            CHANNEL_STREAMING,
            getString(R.string.notif_channel_stream_name),
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = getString(R.string.notif_channel_stream_desc)
            setShowBadge(false)
        }

        val transferChannel = NotificationChannel(
            CHANNEL_TRANSFERS,
            getString(R.string.notif_channel_transfers_name),
            NotificationManager.IMPORTANCE_DEFAULT,
        ).apply {
            description = getString(R.string.notif_channel_transfers_desc)
        }

        val snifferChannel = NotificationChannel(
            CHANNEL_SNIFFER,
            getString(R.string.notif_channel_sniffer_name),
            NotificationManager.IMPORTANCE_HIGH,
        ).apply {
            description = getString(R.string.notif_channel_sniffer_desc)
        }

        nm.createNotificationChannels(listOf(streamChannel, transferChannel, snifferChannel))
    }

    companion object {
        const val CHANNEL_STREAMING = "tg_streaming"
        const val CHANNEL_TRANSFERS = "tg_transfers"
        const val CHANNEL_SNIFFER = "tg_sniffer"

        @Volatile
        lateinit var instance: TgPowerApp
            private set
    }
}
