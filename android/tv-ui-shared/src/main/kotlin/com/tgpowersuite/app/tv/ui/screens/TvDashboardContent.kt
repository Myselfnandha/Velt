package com.tgpowersuite.app.tv.ui.screens

import com.tgpowersuite.app.tv.ui.components.TvSidePanel
import androidx.compose.foundation.background
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Delete
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Radio
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.tgpowersuite.app.tv.ui.components.TvBadge
import com.tgpowersuite.app.tv.ui.components.TvConfirmButton
import com.tgpowersuite.app.tv.ui.components.TvDpadTextField
import com.tgpowersuite.app.tv.ui.components.TvFocusPill
import com.tgpowersuite.app.tv.ui.components.TvPrimaryButton
import com.tgpowersuite.app.tv.ui.components.TvSecondaryButton
import com.tgpowersuite.app.tv.ui.components.TvSurfaceCard
import com.tgpowersuite.app.tv.ui.components.requestFocusWithRetry
import com.tgpowersuite.app.tv.ui.models.TvDetectionItem
import com.tgpowersuite.app.tv.ui.models.TvFormatters
import com.tgpowersuite.app.tv.ui.models.TvWatchlistItem
import com.tgpowersuite.app.tv.ui.theme.LocalTPotPalette
import com.tgpowersuite.app.tv.ui.theme.TvTokens

enum class TvDashboardSubTab(val label: String) {
    SNIFFER("Sniffer"),
}

@Composable
fun TvDashboardContent(
    rules: List<TvWatchlistItem>,
    detections: List<TvDetectionItem>,
    onScanSniffer: () -> Unit,
    onAddRule: (String) -> Unit,
    onToggleRule: (TvWatchlistItem) -> Unit,
    onDeleteRule: (TvWatchlistItem) -> Unit,
) {
    val p = LocalTPotPalette.current
    var subTab by remember { mutableStateOf(TvDashboardSubTab.SNIFFER) }

    Column(modifier = Modifier.fillMaxSize().background(p.bgRoot)) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .background(p.bgSurface.copy(alpha = 0.85f))
                .padding(horizontal = TvTokens.ScreenPadding, vertical = 10.dp)
                .focusGroup(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            TvFocusPill(label = TvDashboardSubTab.SNIFFER.label, icon = Icons.Rounded.Radio, selected = subTab == TvDashboardSubTab.SNIFFER, onClick = { subTab = TvDashboardSubTab.SNIFFER })
        }
        Box(modifier = Modifier.fillMaxWidth().height(1.dp).background(p.borderSubtle.copy(alpha = 0.7f)))

        Box(modifier = Modifier.weight(1f).fillMaxWidth().padding(TvTokens.ScreenPadding)) {
            when (subTab) {
                TvDashboardSubTab.SNIFFER -> SnifferTabContent(rules, detections, onScanSniffer, onAddRule, onToggleRule, onDeleteRule)
            }
        }
    }
}

@Composable
private fun SnifferTabContent(
    rules: List<TvWatchlistItem>,
    detections: List<TvDetectionItem>,
    onScanSniffer: () -> Unit,
    onAddRule: (String) -> Unit,
    onToggleRule: (TvWatchlistItem) -> Unit,
    onDeleteRule: (TvWatchlistItem) -> Unit,
) {
    val p = LocalTPotPalette.current
    var keywordInput by remember { mutableStateOf("") }
    var showTrackDialog by remember { mutableStateOf(false) }
    val scanFocus = remember { FocusRequester() }

    LaunchedEffect(Unit) {
        requestFocusWithRetry(scanFocus)
    }

    LazyColumn(
        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
        modifier = Modifier.fillMaxSize().focusGroup(),
    ) {
        item {
            TvSurfaceCard(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            Text("Scan channels for new episodes", color = p.textPrimary, fontSize = 15.sp, fontWeight = FontWeight.Bold)
                            TvBadge("Listening", p.accentDim, p.accentBright)
                        }
                        TvPrimaryButton(label = "Scan Now", icon = Icons.Rounded.Refresh, onClick = onScanSniffer, modifier = Modifier.focusRequester(scanFocus), compact = true)
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                        TvDpadTextField(value = keywordInput, onValueChange = { keywordInput = it }, label = "Add watched @channel or show keyword", modifier = Modifier.weight(1f))
                        TvPrimaryButton(
                            label = "Add",
                            icon = Icons.Rounded.Add,
                            enabled = keywordInput.trim().isNotEmpty(),
                            onClick = {
                                val kw = keywordInput.trim()
                                if (kw.isNotEmpty()) {
                                    onAddRule(kw)
                                    keywordInput = ""
                                }
                            },
                        )
                    }
                }
            }
        }

        item {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text("Tracked series (${rules.size})", color = p.textPrimary, fontSize = 15.sp, fontWeight = FontWeight.Bold)
                TvPrimaryButton(label = "Track Show", icon = Icons.Rounded.Add, onClick = { showTrackDialog = true }, compact = true)
            }
        }

        items(rules, key = { "rule_${it.id}" }) { rule ->
            var panelOpen by remember { mutableStateOf(false) }
            if (panelOpen) TvSidePanel(rule.pattern, { panelOpen = false }) { first ->
                    TvSecondaryButton(label = if (rule.enabled) "Pause" else "Resume", icon = if (rule.enabled) Icons.Rounded.Pause else Icons.Rounded.PlayArrow, onClick = { panelOpen = false; onToggleRule(rule) }, modifier = first, compact = true)
                    TvConfirmButton(label = "Delete", prompt = "Stop tracking ${rule.pattern} and delete this rule?", icon = Icons.Rounded.Delete, onClick = { panelOpen = false; onDeleteRule(rule) }, compact = true, accentColor = p.danger)
            }
            TvSurfaceCard(modifier = Modifier.fillMaxWidth(), onClick = { panelOpen = true }) {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                            Text(rule.pattern, color = p.textPrimary, fontSize = 14.sp, fontWeight = FontWeight.Bold)
                            TvBadge("S%02dE%02d+".format(rule.lastSeason, rule.lastEpisode), p.accentDim, p.accentBright)
                            TvBadge(if (rule.enabled) "Active" else "Paused", if (rule.enabled) p.accent else p.bgSurfaceAlt, if (rule.enabled) p.onAccent else p.textSecondary)
                        }
                        Text("${rule.chatTitle} · Last watched: S%02dE%02d".format(rule.lastSeason, rule.lastEpisode), color = p.textSecondary, fontSize = 12.sp, fontFamily = FontFamily.Monospace)
                    }
                    Text("Options ›", color = p.accentBright)
                }
            }
        }

        item { Text("Detected Episodes (${detections.size})", color = p.textPrimary, fontSize = 15.sp, fontWeight = FontWeight.Bold) }

        items(detections, key = { "det_${it.id}" }) { det ->
            var panelOpen by remember { mutableStateOf(false) }
            if (panelOpen) TvSidePanel(det.title.ifBlank { "Detected episode" }, { panelOpen = false }, showBack = false) { first ->
                    Text("${det.filename} · ${TvFormatters.formatBytes(det.sizeBytes)}", color = p.textSecondary, fontSize = 16.sp)
                    TvPrimaryButton("Done", { panelOpen = false }, first)
            }
            TvSurfaceCard(modifier = Modifier.fillMaxWidth(), onClick = { panelOpen = true }) {
                Row(modifier = Modifier.fillMaxWidth().padding(12.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    TvBadge(det.title.ifBlank { "#${det.id}" }, p.accentDim, p.accentBright)
                    Column(modifier = Modifier.weight(1f)) {
                        Text(det.filename, color = p.textPrimary, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text(TvFormatters.formatBytes(det.sizeBytes), color = p.textMuted, fontSize = 11.sp, fontFamily = FontFamily.Monospace)
                    }
                    TvBadge(if (det.watched) "Watched" else "New", if (det.watched) p.bgSurfaceAlt else p.accent, if (det.watched) p.textSecondary else p.onAccent)
                }
            }
        }
    }

    if (showTrackDialog) {
        var showName by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = { showTrackDialog = false },
            containerColor = p.bgSurface,
            titleContentColor = p.textPrimary,
            title = { Text("Track New Series", fontWeight = FontWeight.Bold) },
            text = { TvDpadTextField(value = showName, onValueChange = { showName = it }, label = "Show Keyword") },
            confirmButton = {
                TvPrimaryButton(
                    label = "Save Rule",
                    enabled = showName.trim().isNotEmpty(),
                    onClick = {
                        val kw = showName.trim()
                        if (kw.isNotEmpty()) {
                            onAddRule(kw)
                            showTrackDialog = false
                        }
                    },
                    compact = true,
                )
            },
            dismissButton = { TvSecondaryButton(label = "Cancel", onClick = { showTrackDialog = false }, compact = true) },
        )
    }
}
