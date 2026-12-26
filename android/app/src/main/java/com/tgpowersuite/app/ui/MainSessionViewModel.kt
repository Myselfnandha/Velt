package com.tgpowersuite.app.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.tgpowersuite.app.TgPowerApp
import com.tgpowersuite.app.core.CoreAccount
import com.tgpowersuite.app.core.CoreDialog
import com.tgpowersuite.app.core.CoreHealth
import com.tgpowersuite.app.data.AccountMetadata
import com.tgpowersuite.app.service.PlaybackResult
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

sealed class GateState {
    data object Checking : GateState()
    data object NeedsApiCreds : GateState()
    data object StartingCore : GateState()
    data object NeedsSlot0Login : GateState()
    data class Error(val message: String) : GateState()
    data object Ready : GateState()
}

data class PlaybackSavedEvent(
    val title: String,
    val result: PlaybackResult,
)

class MainSessionViewModel(application: Application) : AndroidViewModel(application) {

    private val app: TgPowerApp = application as TgPowerApp

    private val _gateState = MutableStateFlow<GateState>(GateState.Checking)
    val gateState: StateFlow<GateState> = _gateState.asStateFlow()

    private val _accounts = MutableStateFlow<List<CoreAccount>>(emptyList())
    val accounts: StateFlow<List<CoreAccount>> = _accounts.asStateFlow()

    private val _dialogs = MutableStateFlow<List<CoreDialog>>(emptyList())
    val dialogs: StateFlow<List<CoreDialog>> = _dialogs.asStateFlow()

    private val _dialogsLoading = MutableStateFlow(false)
    val dialogsLoading: StateFlow<Boolean> = _dialogsLoading.asStateFlow()

    private val _health = MutableStateFlow<CoreHealth?>(null)
    val health: StateFlow<CoreHealth?> = _health.asStateFlow()

    private val _playbackSaved = MutableSharedFlow<PlaybackSavedEvent>(extraBufferCapacity = 4)
    val playbackSaved: SharedFlow<PlaybackSavedEvent> = _playbackSaved.asSharedFlow()

    private val _watchlistTick = MutableStateFlow(0)
    val watchlistTick: StateFlow<Int> = _watchlistTick.asStateFlow()

    fun evaluateStartupGate() {
        viewModelScope.launch {
            val creds = app.credentialStore
            if (!creds.hasApiCredentials()) {
                _gateState.value = GateState.NeedsApiCreds
                return@launch
            }

            _gateState.value = GateState.StartingCore
            val apiResult = app.ensureCoreReady(restoreSavedSlots = true)
            val api = apiResult.getOrElse { err ->
                _gateState.value = GateState.Error(err.message ?: "Failed to initialize MTProto core")
                return@launch
            }

            val accountsList = runCatching { api.getAccounts() }.getOrElse { err ->
                _gateState.value = GateState.Error(err.message ?: "Failed to query account slots")
                return@launch
            }
            _accounts.value = accountsList
            syncAccountMetadata(accountsList)

            val slot0Authorized = accountsList.firstOrNull { it.slot == 0 }?.authorized == true
            if (!slot0Authorized) {
                _gateState.value = GateState.NeedsSlot0Login
                return@launch
            }

            _gateState.value = GateState.Ready
            refreshHealthInternal()
            refreshDialogsInternal()
        }
    }

    fun onApiCredentialsSaved() {
        app.markApiCredentialsUpdated()
        evaluateStartupGate()
    }

    fun onApiCredentialsCleared() {
        app.credentialStore.clearApiCredentials()
        app.markApiCredentialsUpdated()
        _dialogs.value = emptyList()
        _accounts.value = emptyList()
        _gateState.value = GateState.NeedsApiCreds
    }

    fun onSlot0Authorized(meta: AccountMetadata) {
        app.credentialStore.saveAccountMetadata(meta)
        viewModelScope.launch {
            _gateState.value = GateState.Ready
            refreshAccountsAndHealthInternal()
            refreshDialogsInternal()
        }
    }

    fun refreshAccountsAndHealth() {
        viewModelScope.launch {
            refreshAccountsAndHealthInternal()
        }
    }

    fun refreshDialogs(force: Boolean = false) {
        if (!force && _dialogs.value.isNotEmpty()) return
        viewModelScope.launch {
            refreshDialogsInternal()
        }
    }

    fun notifyPlaybackSaved(event: PlaybackSavedEvent) {
        _playbackSaved.tryEmit(event)
    }

    fun notifyWatchlistChanged() {
        _watchlistTick.value++
    }

    private suspend fun refreshAccountsAndHealthInternal() {
        val api = app.ensureCoreReady(restoreSavedSlots = false).getOrNull() ?: return
        runCatching { api.getAccounts() }.onSuccess { list ->
            _accounts.value = list
            syncAccountMetadata(list)
            val slot0Ok = list.firstOrNull { it.slot == 0 }?.authorized == true
            if (!slot0Ok && app.credentialStore.hasApiCredentials()) {
                _gateState.value = GateState.NeedsSlot0Login
            }
        }
        refreshHealthInternal()
    }

    private suspend fun refreshHealthInternal() {
        val api = app.ensureCoreReady(restoreSavedSlots = false).getOrNull() ?: return
        runCatching { api.getHealth() }.onSuccess { h ->
            _health.value = h
        }
    }

    private suspend fun refreshDialogsInternal() {
        if (_dialogsLoading.value) return
        _dialogsLoading.value = true
        try {
            val api = app.ensureCoreReady(restoreSavedSlots = false).getOrNull() ?: return
            val rawDialogs = runCatching { api.getDialogs(limit = 200) }.getOrNull() ?: return
            val selfUserId = _accounts.value.firstOrNull { it.slot == 0 && it.authorized }?.userId
                ?: app.credentialStore.getAccountMetadata(0)?.userId
                ?: 0L
            _dialogs.value = mergeWithSavedMessages(rawDialogs, selfUserId)
        } finally {
            _dialogsLoading.value = false
        }
    }

    private fun syncAccountMetadata(list: List<CoreAccount>) {
        val creds = app.credentialStore
        for (acc in list) {
            if (acc.authorized) {
                creds.saveAccountMetadata(acc)
            } else if (!acc.hasSavedSession) {
                creds.clearAccountMetadata(acc.slot)
            }
        }
    }

    companion object {
        const val KIND_SAVED_MESSAGES = "saved"

        fun mergeWithSavedMessages(
            rawDialogs: List<CoreDialog>,
            selfUserId: Long,
        ): List<CoreDialog> {
            if (selfUserId <= 0L) return rawDialogs
            val existingSelf = rawDialogs.firstOrNull { it.chatId == selfUserId }
            val savedDialog = CoreDialog(
                chatId = selfUserId,
                title = "Saved Messages",
                username = existingSelf?.username,
                kind = KIND_SAVED_MESSAGES,
                unreadCount = existingSelf?.unreadCount ?: 0,
                isForum = existingSelf?.isForum ?: false,
                photoId = existingSelf?.photoId,
            )
            val rest = rawDialogs.filterNot { it.chatId == selfUserId }
            return listOf(savedDialog) + rest
        }
    }
}
