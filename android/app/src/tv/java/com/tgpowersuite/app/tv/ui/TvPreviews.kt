package com.tgpowersuite.app.tv.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import com.tgpowersuite.app.tv.ui.components.TvBadge
import com.tgpowersuite.app.tv.ui.components.TvFocusPill
import com.tgpowersuite.app.tv.ui.components.TvNavTab
import com.tgpowersuite.app.tv.ui.components.TvPrimaryButton
import com.tgpowersuite.app.tv.ui.components.TvSecondaryButton
import com.tgpowersuite.app.tv.ui.components.TvSurfaceCard
import com.tgpowersuite.app.tv.ui.components.TvTopHeader
import com.tgpowersuite.app.tv.ui.theme.LocalTPotPalette
import com.tgpowersuite.app.tv.ui.theme.TPotTheme
import com.tgpowersuite.app.tv.ui.theme.TPotThemeMode
import com.tgpowersuite.app.tv.ui.theme.TvTokens

@Preview(name = "TV Shell · Cyber Emerald", device = "id:tv_1080p", showBackground = true)
@Composable
fun PreviewTvShellCyberEmerald() {
    TPotTheme(mode = TPotThemeMode.CYBER_EMERALD) {
        PreviewShellContent(TPotThemeMode.CYBER_EMERALD)
    }
}

@Preview(name = "TV Shell · Crimson Neon", device = "id:tv_1080p", showBackground = true)
@Composable
fun PreviewTvShellCrimsonNeon() {
    TPotTheme(mode = TPotThemeMode.CRIMSON_NEON) {
        PreviewShellContent(TPotThemeMode.CRIMSON_NEON)
    }
}

@Preview(name = "TV Shell · Dark", device = "id:tv_1080p", showBackground = true)
@Composable
fun PreviewTvShellDark() {
    TPotTheme(mode = TPotThemeMode.DARK) {
        PreviewShellContent(TPotThemeMode.DARK)
    }
}

@Preview(name = "TV Shell · Light", device = "id:tv_1080p", showBackground = true)
@Composable
fun PreviewTvShellLight() {
    TPotTheme(mode = TPotThemeMode.LIGHT) {
        PreviewShellContent(TPotThemeMode.LIGHT)
    }
}

@Composable
private fun PreviewShellContent(mode: TPotThemeMode) {
    val p = LocalTPotPalette.current
    Column(modifier = Modifier.fillMaxSize().background(p.bgRoot)) {
        TvTopHeader(
            activeTab = TvNavTab.CINEMA,
            onSelectTab = {},
            userLabel = "@nandha",
            userStatus = "4K Cinema Vault",
        )
        Column(
            modifier = Modifier.fillMaxSize().padding(TvTokens.ScreenPadding),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            TvSurfaceCard(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        TvBadge("THEME", p.accentDim, p.accentBright)
                        TvBadge(mode.displayName, p.accent, p.onAccent)
                    }
                    Text("Edit TPotTheme.kt or TvTokens.kt to see live changes here.", color = p.textSecondary)
                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        TvPrimaryButton(label = "Play", icon = Icons.Rounded.PlayArrow, onClick = {})
                        TvSecondaryButton(label = "Refresh", icon = Icons.Rounded.Refresh, onClick = {})
                        TvFocusPill(label = "All Videos", selected = true, onClick = {})
                        TvFocusPill(label = "Movies", selected = false, onClick = {})
                    }
                }
            }
        }
    }
}
