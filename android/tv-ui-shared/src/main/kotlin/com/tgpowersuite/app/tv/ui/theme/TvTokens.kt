package com.tgpowersuite.app.tv.ui.theme

import androidx.compose.ui.unit.dp

/**
 * Centralized 10-foot TV layout & interaction tokens (shared by Android TV & Desktop Live Preview).
 * Edit these values to customize spacing, card geometry, and D-pad focus feel.
 */
object TvTokens {
    val HeaderHeight = 60.dp
    val ScreenPadding = 24.dp
    val CardGap = 16.dp
    val SectionGap = 18.dp
    val MinButtonHeight = 40.dp
    val CardMinWidth = 220.dp

    val CardRadius = 14.dp
    val CardRadiusSmall = 8.dp
    val ButtonRadius = 10.dp
    val ButtonRadiusSmall = 8.dp
    val PillRadius = 22.dp
    val SortPillRadius = 18.dp
    val BadgeRadius = 6.dp
    val DrawerRadius = 20.dp

    const val DockWidthFraction = 0.25f
    const val GridWidthFraction = 0.75f

    val AvatarSizeSmall = 28.dp
    val AvatarSizeMedium = 36.dp

    val BorderThin = 1.dp
    val FocusRingWidth = 2.5.dp
    val FocusRingWidthFilled = 2.5.dp
    val FocusInnerRingWidth = 2.dp
    val FocusElevation = 10.dp
    const val FocusScale = 1.03f
    const val PressScale = 0.96f
    const val CardFocusScale = 1.045f
}
