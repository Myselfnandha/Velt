package com.tgpowersuite.app.tv.ui.screens

import android.widget.Toast
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import com.tgpowersuite.app.TgPowerApp
import com.tgpowersuite.app.service.SnifferWatchlistWorker
import com.tgpowersuite.app.tv.ui.models.TvDetectionItem
import com.tgpowersuite.app.tv.ui.models.TvWatchlistItem
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
fun TvDashboardScreen() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()

    var rules by remember { mutableStateOf<List<TvWatchlistItem>>(emptyList()) }
    var detections by remember { mutableStateOf<List<TvDetectionItem>>(emptyList()) }

    fun reloadAll() {
        scope.launch {
            val db = TgPowerApp.instance.localDb
            rules = withContext(Dispatchers.IO) {
                db.getWatchlistRules().map {
                    TvWatchlistItem(it.id, it.pattern, it.chatTitle, it.enabled, it.lastWatchedSeason, it.lastWatchedEpisode)
                }
            }
            detections = withContext(Dispatchers.IO) {
                db.getSnifferDetections(limit = 50).map {
                    TvDetectionItem(it.id, it.title, it.filename, it.sizeBytes, it.watched)
                }
            }
        }
    }

    LaunchedEffect(Unit) { reloadAll() }

    TvDashboardContent(
        rules = rules,
        detections = detections,
        onScanSniffer = {
            SnifferWatchlistWorker.runNow(context)
            Toast.makeText(context, "Sniffer scan queued", Toast.LENGTH_SHORT).show()
        },
        onAddRule = { kw ->
            scope.launch {
                withContext(Dispatchers.IO) {
                    TgPowerApp.instance.localDb.insertWatchlistRule(chatId = 0L, chatTitle = "All Watched Chats", pattern = kw)
                }
                reloadAll()
            }
        },
        onToggleRule = { rule ->
            scope.launch {
                withContext(Dispatchers.IO) {
                    TgPowerApp.instance.localDb.setWatchlistRuleEnabled(rule.id, !rule.enabled)
                }
                reloadAll()
            }
        },
        onDeleteRule = { rule ->
            scope.launch {
                withContext(Dispatchers.IO) {
                    TgPowerApp.instance.localDb.deleteWatchlistRule(rule.id)
                }
                reloadAll()
            }
        },
    )
}
