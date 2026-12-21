package com.tgpowersuite.app.tv.ui.components

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.combinedClickable
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.Send
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.Movie
import androidx.compose.material.icons.rounded.Person
import androidx.compose.material.icons.rounded.Radar
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.ripple
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.draw.scale
import androidx.compose.ui.focus.FocusDirection
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.zIndex
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Density
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.input.pointer.PointerIcon
import androidx.compose.ui.input.pointer.pointerHoverIcon
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.tgpowersuite.app.tv.ui.theme.LocalTPotPalette
import com.tgpowersuite.app.tv.ui.theme.TvTokens

enum class TvNavTab(val label: String, val icon: ImageVector) {
    CINEMA("Cinema", Icons.Rounded.Movie),
    DASHBOARD("Dashboard", Icons.Rounded.Radar),
    SETTINGS("Settings", Icons.Rounded.Settings),
}

@Composable
private fun TvGlassInteractiveButton(
    label: String,
    filled: Boolean,
    onClick: () -> Unit,
    cornerRadius: Dp,
    modifier: Modifier = Modifier,
    icon: ImageVector? = null,
    contentDescription: String? = null,
    enabled: Boolean = true,
    loading: Boolean = false,
    compact: Boolean = false,
    badgeCount: Int = 0,
    failedCount: Int = 0,
    accentColor: Color? = null,
    unfilledGlassAlpha: Float = 0.72f,
) {
    val p = LocalTPotPalette.current
    val haptic = LocalHapticFeedback.current
    val interactionSource = remember { MutableInteractionSource() }
    val focused by interactionSource.collectIsFocusedAsState()
    val pressed by interactionSource.collectIsPressedAsState()
    val isInteractive = enabled && !loading
    val scale by animateFloatAsState(
        targetValue = when {
            !enabled -> 1f
            pressed && !loading -> TvTokens.PressScale
            focused -> TvTokens.FocusScale
            else -> 1f
        },
        animationSpec = spring(
            dampingRatio = Spring.DampingRatioNoBouncy,
            stiffness = Spring.StiffnessMediumLow,
        ),
        label = "tvBtnScale",
    )
    val activeAccent = accentColor ?: p.accent

    val targetBg = when {
        filled && pressed && isInteractive -> activeAccent.copy(alpha = 0.85f)
        filled && focused && enabled -> activeAccent
        filled -> activeAccent.copy(alpha = 0.92f)
        pressed && isInteractive -> p.bgSurfaceAlt.copy(alpha = 0.96f)
        focused && enabled -> activeAccent.copy(alpha = if (p.isDark) 0.24f else 0.16f)
            .compositeOver(p.bgSurface.copy(alpha = 1f))
        else -> p.bgSurface.copy(alpha = if (p.isDark) unfilledGlassAlpha else 0.95f)
    }
    val bg by animateColorAsState(targetBg, label = "tvBtnBg")

    val borderColor = when {
        focused && enabled && filled -> if (p.isDark) Color.White else p.textPrimary
        focused && enabled -> p.accentBright
        filled -> activeAccent.copy(alpha = 0.92f)
        accentColor != null -> accentColor.copy(alpha = 0.55f)
        else -> p.borderSubtle.copy(alpha = 0.85f)
    }
    val borderWidth = when {
        focused && enabled -> 3.dp
        else -> TvTokens.BorderThin
    }
    val contentColor = when {
        filled -> p.onAccent
        accentColor != null -> accentColor
        else -> p.textPrimary
    }
    val isIconOnly = label.isBlank() && (icon != null || loading)
    val shape = RoundedCornerShape(cornerRadius)
    val minHeight = if (compact) 34.dp else TvTokens.MinButtonHeight
    val hPad = when {
        isIconOnly && compact -> 8.dp
        isIconOnly -> 11.dp
        compact -> 9.dp
        else -> 14.dp
    }
    val vPad = if (compact) 6.dp else 8.dp

    Surface(
        modifier = modifier
            .defaultMinSize(minHeight = minHeight)
            .zIndex(if (focused && enabled) 1f else 0f)
            .scale(scale)
            .alpha(if (enabled) 1f else 0.48f)
            .clip(shape)
            .then(if (isInteractive) Modifier.pointerHoverIcon(PointerIcon.Hand) else Modifier)
            .clickable(
                enabled = enabled,
                interactionSource = interactionSource,
                indication = ripple(color = if (filled) p.onAccent else p.accentBright),
                onClick = {
                    if (!loading) {
                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                        onClick()
                    }
                },
            ),
        shape = shape,
        color = bg,
        shadowElevation = 0.dp,
        tonalElevation = 0.dp,
        border = BorderStroke(
            width = borderWidth,
            color = borderColor,
        ),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = hPad, vertical = vPad),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(
                space = when {
                    isIconOnly -> 0.dp
                    compact -> 4.dp
                    else -> 6.dp
                },
                alignment = Alignment.CenterHorizontally,
            ),
        ) {
            if (loading) {
                CircularProgressIndicator(
                    modifier = Modifier.size(if (compact) 14.dp else 16.dp),
                    strokeWidth = 2.dp,
                    color = contentColor,
                )
            } else if (icon != null) {
                Icon(
                    imageVector = icon,
                    contentDescription = contentDescription ?: label.ifBlank { null },
                    tint = contentColor,
                    modifier = Modifier.size(if (compact) 15.dp else 16.dp),
                )
            }
            if (label.isNotBlank()) {
                Text(
                    text = label,
                    color = contentColor,
                    fontSize = if (compact) 12.sp else 13.sp,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            if (badgeCount > 0) {
                Box(
                    modifier = Modifier
                        .clip(CircleShape)
                        .background(if (filled) p.onAccent.copy(alpha = 0.2f) else p.accentDim)
                        .padding(horizontal = 6.dp, vertical = 1.dp),
                ) {
                    Text(
                        text = badgeCount.toString(),
                        color = if (filled) p.onAccent else p.accentBright,
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold,
                    )
                }
            }
            if (failedCount > 0) {
                Box(
                    modifier = Modifier
                        .size(7.dp)
                        .clip(CircleShape)
                        .background(p.danger),
                )
            }
        }
    }
}

@Composable
fun TvFocusPill(
    label: String,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    icon: ImageVector? = null,
    contentDescription: String? = null,
    badgeCount: Int = 0,
    failedCount: Int = 0,
    accentColor: Color? = null,
    enabled: Boolean = true,
    loading: Boolean = false,
) = TvGlassInteractiveButton(
    label = label,
    filled = selected,
    onClick = onClick,
    cornerRadius = TvTokens.PillRadius,
    modifier = modifier,
    icon = icon,
    contentDescription = contentDescription,
    enabled = enabled,
    loading = loading,
    compact = false,
    badgeCount = badgeCount,
    failedCount = failedCount,
    accentColor = accentColor,
    unfilledGlassAlpha = 0.85f,
)

@Composable
fun TvActionButton(
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    icon: ImageVector? = null,
    contentDescription: String? = null,
    primary: Boolean = false,
    enabled: Boolean = true,
    loading: Boolean = false,
    compact: Boolean = false,
    accentColor: Color? = null,
) = TvGlassInteractiveButton(
    label = label,
    filled = primary,
    onClick = onClick,
    cornerRadius = if (compact) TvTokens.ButtonRadiusSmall else TvTokens.ButtonRadius,
    modifier = modifier,
    icon = icon,
    contentDescription = contentDescription,
    enabled = enabled,
    loading = loading,
    compact = compact,
    accentColor = accentColor,
    unfilledGlassAlpha = 0.72f,
)

@Composable
fun TvPrimaryButton(
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    icon: ImageVector? = null,
    enabled: Boolean = true,
    loading: Boolean = false,
    compact: Boolean = false,
    accentColor: Color? = null,
) = TvActionButton(
    label = label,
    onClick = onClick,
    modifier = modifier,
    icon = icon,
    primary = true,
    enabled = enabled,
    loading = loading,
    compact = compact,
    accentColor = accentColor,
)

@Composable
fun TvSecondaryButton(
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    icon: ImageVector? = null,
    enabled: Boolean = true,
    loading: Boolean = false,
    compact: Boolean = false,
    accentColor: Color? = null,
) = TvActionButton(
    label = label,
    onClick = onClick,
    modifier = modifier,
    icon = icon,
    primary = false,
    enabled = enabled,
    loading = loading,
    compact = compact,
    accentColor = accentColor,
)

@Composable
fun TvIconButton(
    icon: ImageVector,
    contentDescription: String?,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    primary: Boolean = false,
    enabled: Boolean = true,
    loading: Boolean = false,
    compact: Boolean = false,
    accentColor: Color? = null,
) = TvActionButton(
    label = "",
    onClick = onClick,
    modifier = modifier,
    icon = icon,
    contentDescription = contentDescription,
    primary = primary,
    enabled = enabled,
    loading = loading,
    compact = compact,
    accentColor = accentColor,
)

@OptIn(androidx.compose.foundation.ExperimentalFoundationApi::class)
@Composable
fun TvSurfaceCard(
    modifier: Modifier = Modifier,
    onClick: (() -> Unit)? = null,
    selected: Boolean = false,
    cornerRadius: Dp = TvTokens.CardRadius,
    quickPlay: (() -> Unit)? = null,
    content: @Composable BoxScope.() -> Unit,
) {
    val p = LocalTPotPalette.current
    val interactionSource = remember { MutableInteractionSource() }
    val focused by interactionSource.collectIsFocusedAsState()
    val pressed by interactionSource.collectIsPressedAsState()
    val scale by animateFloatAsState(
        when {
            onClick == null -> 1f
            pressed -> TvTokens.PressScale
            focused -> TvTokens.FocusScale
            else -> 1f
        },
        label = "cardScale",
    )

    val borderColor = when {
        focused && onClick != null -> p.accentBright
        selected -> p.accent
        else -> p.borderSubtle.copy(alpha = 0.75f)
    }
    val borderWidth = when {
        focused && onClick != null -> TvTokens.FocusRingWidthFilled
        selected -> 1.5.dp
        else -> TvTokens.BorderThin
    }
    val cardBg = when {
        focused && onClick != null -> p.accent.copy(alpha = if (p.isDark) 0.20f else 0.12f)
        selected -> p.accentDim.copy(alpha = if (pressed && onClick != null) 0.45f else 0.55f)
        pressed && onClick != null -> p.bgSurfaceAlt.copy(alpha = 0.88f)
        else -> p.bgSurface.copy(alpha = 0.80f)
    }

    Box(
        modifier = modifier
            .then(if (onClick != null) Modifier.zIndex(if (focused) 1f else 0f).scale(scale) else Modifier)
            .clip(RoundedCornerShape(cornerRadius))
            .then(
                if (onClick != null) {
                    Modifier.combinedClickable(
                        interactionSource = interactionSource,
                        indication = null,
                        onLongClickLabel = if (quickPlay != null) "Quick play" else null,
                        onLongClick = quickPlay,
                        onClick = onClick,
                    )
                } else {
                    Modifier
                },
            )
            .background(cardBg)
            .border(
                borderWidth,
                borderColor,
                RoundedCornerShape(cornerRadius),
            ),
        content = content,
    )
}

@Composable
fun TvBadge(
    text: String,
    bgColor: Color,
    textColor: Color,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(6.dp))
            .background(bgColor)
            .padding(horizontal = 7.dp, vertical = 2.dp),
    ) {
        Text(
            text = text,
            color = textColor,
            fontSize = 10.sp,
            fontWeight = FontWeight.Bold,
            fontFamily = FontFamily.Monospace,
            maxLines = 1,
        )
    }
}

@Composable
fun TvDpadTextField(
    value: String,
    onValueChange: (String) -> Unit,
    label: String,
    modifier: Modifier = Modifier,
    placeholder: String = "",
    keyboardOptions: KeyboardOptions = KeyboardOptions.Default,
    keyboardActions: KeyboardActions = KeyboardActions.Default,
    visualTransformation: VisualTransformation = VisualTransformation.None,
    singleLine: Boolean = true,
) {
    val p = LocalTPotPalette.current
    val focusManager = LocalFocusManager.current
    val keyboard = LocalSoftwareKeyboardController.current

    OutlinedTextField(
        value = value,
        onValueChange = onValueChange,
        label = { Text(label, fontSize = 12.sp) },
        placeholder = if (placeholder.isNotEmpty()) {
            { Text(placeholder, color = p.textMuted, fontSize = 13.sp) }
        } else null,
        singleLine = singleLine,
        visualTransformation = visualTransformation,
        keyboardOptions = keyboardOptions,
        keyboardActions = keyboardActions,
        colors = OutlinedTextFieldDefaults.colors(
            focusedBorderColor = p.accentBright,
            unfocusedBorderColor = p.borderSubtle,
            focusedContainerColor = p.bgSurfaceAlt,
            unfocusedContainerColor = p.bgSurfaceAlt,
            focusedTextColor = p.textPrimary,
            unfocusedTextColor = p.textPrimary,
            focusedLabelColor = p.accent,
            unfocusedLabelColor = p.textSecondary,
            cursorColor = p.accentBright,
        ),
        shape = RoundedCornerShape(TvTokens.CardRadiusSmall),
        modifier = modifier
            .fillMaxWidth()
            .onPreviewKeyEvent { ev ->
                if (ev.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                when (ev.key) {
                    Key.DirectionDown -> {
                        focusManager.moveFocus(FocusDirection.Down)
                        true
                    }
                    Key.DirectionUp -> {
                        focusManager.moveFocus(FocusDirection.Up)
                        true
                    }
                    Key.DirectionCenter, Key.Enter -> {
                        keyboard?.show()
                        false
                    }
                    else -> false
                }
            },
    )
}

@Composable
fun TvBrandLogo(
    size: Dp = 34.dp,
    titleSizeSp: Int = 17,
    subtitle: String? = null,
    onClick: (() -> Unit)? = null,
) {
    val p = LocalTPotPalette.current
    val interactionSource = remember { MutableInteractionSource() }
    val focused by interactionSource.collectIsFocusedAsState()
    val pressed by interactionSource.collectIsPressedAsState()
    val scale by animateFloatAsState(
        when {
            onClick == null -> 1f
            pressed -> TvTokens.PressScale
            focused -> TvTokens.FocusScale
            else -> 1f
        },
        label = "brandScale",
    )
    val mod = if (onClick != null) {
        Modifier
            .zIndex(if (focused) 1f else 0f)
            .scale(scale)
            .clip(RoundedCornerShape(12.dp))
            .clickable(interactionSource = interactionSource, indication = null, onClick = onClick)
            .then(
                if (focused) Modifier.border(TvTokens.FocusRingWidth, p.accentBright, RoundedCornerShape(12.dp))
                else Modifier,
            )
            .padding(horizontal = 4.dp, vertical = 2.dp)
    } else Modifier

    Row(modifier = mod, verticalAlignment = Alignment.CenterVertically) {
        Box(
            modifier = Modifier
                .size(size)
                .clip(RoundedCornerShape(12.dp))
                .background(
                    Brush.linearGradient(
                        colors = listOf(Color(0xFF0EA5E9), Color(0xFF10B981)),
                    ),
                ),
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                imageVector = Icons.AutoMirrored.Rounded.Send,
                contentDescription = "TPot.G",
                tint = Color.White,
                modifier = Modifier.size(size * 0.52f).rotate(-12f),
            )
        }
        Spacer(Modifier.width(10.dp))
        Column {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("TPot.G", color = p.textPrimary, fontSize = titleSizeSp.sp, fontWeight = FontWeight.Bold)
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(6.dp))
                        .background(p.accent.copy(alpha = 0.12f))
                        .border(1.dp, p.accent.copy(alpha = 0.40f), RoundedCornerShape(6.dp))
                        .padding(horizontal = 6.dp, vertical = 1.dp),
                ) {
                    Text("PRO", color = p.accent, fontSize = 10.sp, fontWeight = FontWeight.Bold, fontFamily = FontFamily.Monospace)
                }
            }
            if (!subtitle.isNullOrBlank()) {
                Text(subtitle, color = p.accent, fontSize = 11.sp, fontFamily = FontFamily.Monospace)
            }
        }
    }
}

@OptIn(ExperimentalComposeUiApi::class)
@Composable
fun TvTopHeader(
    activeTab: TvNavTab,
    onSelectTab: (TvNavTab) -> Unit,
    userLabel: String,
    userStatus: String,
    modifier: Modifier = Modifier,
    updateBadgeLabel: String? = null,
    onClickUpdateBadge: (() -> Unit)? = null,
) {
    val p = LocalTPotPalette.current
    val tabRequesters = remember { List(TvNavTab.entries.size) { FocusRequester() } }
    LaunchedEffect(Unit) {
        androidx.compose.runtime.withFrameNanos { }
        runCatching { tabRequesters[activeTab.ordinal].requestFocus() }
    }
    val updateFocus = remember { FocusRequester() }
    val hasUpdate = updateBadgeLabel != null && onClickUpdateBadge != null

    BoxWithConstraints(modifier = modifier.fillMaxWidth().background(p.bgSurface.copy(alpha = 0.88f))) {
        val isCompact = maxWidth < 990.dp
        Column(modifier = Modifier.fillMaxWidth().focusGroup()) {
            if (isCompact) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 12.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    TvBrandLogo(size = 28.dp, titleSizeSp = 15)

                    Spacer(Modifier.weight(1f))

                    if (hasUpdate) {
                        TvPrimaryButton(
                            label = updateBadgeLabel!!,
                            icon = Icons.Rounded.Download,
                            compact = true,
                            onClick = onClickUpdateBadge!!,
                            modifier = Modifier
                                .focusRequester(updateFocus)
                                .focusProperties {
                                    left = FocusRequester.Cancel
                                    right = FocusRequester.Cancel
                                    up = FocusRequester.Cancel
                                    down = tabRequesters.last()
                                },
                        )
                    }

                    Row(
                        modifier = Modifier
                            .widthIn(max = 150.dp)
                            .clip(RoundedCornerShape(999.dp))
                            .background(p.bgRoot.copy(alpha = 0.72f))
                            .border(1.dp, p.borderSubtle.copy(alpha = 0.85f), RoundedCornerShape(999.dp))
                            .padding(start = 4.dp, end = 10.dp, top = 4.dp, bottom = 4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Box(
                            modifier = Modifier
                                .size(22.dp)
                                .clip(CircleShape)
                                .background(p.accentDim)
                                .border(1.dp, p.accent.copy(alpha = 0.5f), CircleShape),
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                imageVector = Icons.Rounded.Person,
                                contentDescription = "Telegram Account",
                                tint = p.accentBright,
                                modifier = Modifier.size(13.dp),
                            )
                        }
                        Text(
                            text = userLabel,
                            color = p.textPrimary,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.SemiBold,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }

                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(start = 12.dp, end = 12.dp, bottom = 8.dp)
                        .clip(RoundedCornerShape(20.dp))
                        .background(p.bgRoot.copy(alpha = 0.72f))
                        .border(1.dp, p.borderSubtle.copy(alpha = 0.8f), RoundedCornerShape(20.dp))
                        .padding(horizontal = 4.dp, vertical = 4.dp)
                        .focusGroup(),
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    TvNavTab.entries.forEachIndexed { idx, tab ->
                        TvFocusPill(
                            label = tab.label,
                            icon = tab.icon,
                            selected = activeTab == tab,
                            onClick = { onSelectTab(tab) },
                            modifier = Modifier
                                .weight(1f)
                                .focusRequester(tabRequesters[idx])
                                .focusProperties {
                                    left = if (idx > 0) tabRequesters[idx - 1] else FocusRequester.Cancel
                                    right = if (idx < TvNavTab.entries.lastIndex) tabRequesters[idx + 1] else FocusRequester.Cancel
                                    up = if (hasUpdate) updateFocus else FocusRequester.Cancel
                                    down = FocusRequester.Default
                                },
                        )
                    }
                }
            } else {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(TvTokens.HeaderHeight)
                        .padding(horizontal = TvTokens.ScreenPadding),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    TvBrandLogo()

                    Spacer(Modifier.weight(1f))

                    Row(
                        modifier = Modifier
                            .clip(RoundedCornerShape(24.dp))
                            .background(p.bgRoot.copy(alpha = 0.72f))
                            .border(1.dp, p.borderSubtle.copy(alpha = 0.8f), RoundedCornerShape(24.dp))
                            .padding(horizontal = 5.dp, vertical = 4.dp)
                            .focusGroup(),
                        horizontalArrangement = Arrangement.spacedBy(4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        TvNavTab.entries.forEachIndexed { idx, tab ->
                            TvFocusPill(
                                label = tab.label,
                                icon = tab.icon,
                                selected = activeTab == tab,
                                onClick = { onSelectTab(tab) },
                                modifier = Modifier
                                    .focusRequester(tabRequesters[idx])
                                    .focusProperties {
                                        left = if (idx > 0) tabRequesters[idx - 1] else FocusRequester.Cancel
                                        right = when {
                                            idx < TvNavTab.entries.lastIndex -> tabRequesters[idx + 1]
                                            hasUpdate -> updateFocus
                                            else -> FocusRequester.Cancel
                                        }
                                        up = FocusRequester.Cancel
                                        down = FocusRequester.Default
                                    },
                            )
                        }
                    }

                    Spacer(Modifier.weight(1f))

                    if (hasUpdate) {
                        TvPrimaryButton(
                            label = updateBadgeLabel!!,
                            icon = Icons.Rounded.Download,
                            compact = true,
                            onClick = onClickUpdateBadge!!,
                            modifier = Modifier
                                .focusRequester(updateFocus)
                                .focusProperties {
                                    left = tabRequesters.last()
                                    right = FocusRequester.Cancel
                                    up = FocusRequester.Cancel
                                    down = FocusRequester.Default
                                },
                        )
                    }

                    // Telegram Account Badge (profile icon + username badge, non-status-button)
                    Row(
                        modifier = Modifier
                            .widthIn(max = 200.dp)
                            .clip(RoundedCornerShape(999.dp))
                            .background(p.bgRoot.copy(alpha = 0.72f))
                            .border(1.dp, p.borderSubtle.copy(alpha = 0.85f), RoundedCornerShape(999.dp))
                            .padding(start = 6.dp, end = 12.dp, top = 5.dp, bottom = 5.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Box(
                            modifier = Modifier
                                .size(26.dp)
                                .clip(CircleShape)
                                .background(p.accentDim)
                                .border(1.dp, p.accent.copy(alpha = 0.5f), CircleShape),
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                imageVector = Icons.Rounded.Person,
                                contentDescription = "Telegram Account",
                                tint = p.accentBright,
                                modifier = Modifier.size(15.dp),
                            )
                        }
                        Text(
                            text = userLabel,
                            color = p.textPrimary,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.SemiBold,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }
            Box(modifier = Modifier.fillMaxWidth().height(1.dp).background(p.borderSubtle.copy(alpha = 0.65f)))
        }
    }
}

@Composable
fun TvThumbBox(
    bitmap: ImageBitmap?,
    modifier: Modifier = Modifier,
) {
    val p = LocalTPotPalette.current
    Box(
        modifier = modifier.background(p.bgSurfaceAlt),
        contentAlignment = Alignment.Center,
    ) {
        if (bitmap != null) {
            Image(
                bitmap = bitmap,
                contentDescription = null,
                contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize(),
            )
        } else {
            Icon(
                imageVector = Icons.Rounded.Movie,
                contentDescription = null,
                tint = p.textMuted.copy(alpha = 0.45f),
                modifier = Modifier.size(32.dp),
            )
        }
    }
}

@Composable
fun TvUpdatePromptDialog(
    versionTag: String,
    releaseNotes: String,
    downloadPercent: Int?,
    errorMessage: String?,
    onDownloadAndInstall: () -> Unit,
    onDismiss: () -> Unit,
) {
    val p = LocalTPotPalette.current
    val downloadFocus = remember { FocusRequester() }
    LaunchedEffect(downloadPercent) {
        if (downloadPercent == null) {
            runCatching { downloadFocus.requestFocus() }
        }
    }
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color.Black.copy(alpha = 0.68f))
            .clickable(enabled = downloadPercent == null, onClick = onDismiss),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            modifier = Modifier
                .width(520.dp)
                .heightIn(max = 540.dp)
                .clip(RoundedCornerShape(12.dp))
                .background(p.bgSurface)
                .border(1.dp, p.accent.copy(alpha = 0.55f), RoundedCornerShape(12.dp))
                .clickable(enabled = false) {}
                .padding(22.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Box(
                    modifier = Modifier.size(34.dp).clip(CircleShape).background(p.accentDim),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(Icons.Rounded.Download, contentDescription = null, tint = p.accentBright, modifier = Modifier.size(18.dp))
                }
                Column {
                    Text("App Update Available", color = p.textPrimary, fontSize = 16.sp, fontWeight = FontWeight.Bold)
                    Text("Release $versionTag", color = p.accentBright, fontSize = 12.sp, fontFamily = FontFamily.Monospace)
                }
            }
            if (releaseNotes.isNotBlank()) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .weight(1f, fill = false)
                        .heightIn(max = 260.dp)
                        .clip(RoundedCornerShape(8.dp))
                        .background(p.bgRoot.copy(alpha = 0.8f))
                        .border(1.dp, p.borderSubtle, RoundedCornerShape(8.dp))
                        .verticalScroll(rememberScrollState())
                        .padding(12.dp),
                ) {
                    Text(
                        text = releaseNotes.take(1200),
                        color = p.textSecondary,
                        fontSize = 11.sp,
                        fontFamily = FontFamily.Monospace,
                    )
                }
            }
            if (!errorMessage.isNullOrBlank()) {
                Text(errorMessage, color = p.danger, fontSize = 11.sp)
            }
            if (downloadPercent != null) {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    androidx.compose.material3.LinearProgressIndicator(
                        progress = { (downloadPercent / 100f).coerceIn(0f, 1f) },
                        modifier = Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(999.dp)),
                        color = p.accent,
                        trackColor = p.bgSurfaceAlt,
                    )
                    Text("Downloading APK... $downloadPercent%", color = p.accentBright, fontSize = 11.sp, fontFamily = FontFamily.Monospace)
                }
            } else {
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp, Alignment.End)) {
                    TvSecondaryButton(label = "Later", onClick = onDismiss)
                    TvPrimaryButton(
                        label = "Download & Install",
                        icon = Icons.Rounded.Download,
                        onClick = onDownloadAndInstall,
                        modifier = Modifier.focusRequester(downloadFocus),
                    )
                }
            }
        }
    }
}

/**
 * Dedicated full-screen MTProto Booting splash shown after login while the Rust engine initializes.
 */
@Composable
fun TvMtprotoBootingScreen(
    statusText: String = "Booting MTProto Engine...",
) {
    val p = LocalTPotPalette.current
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(p.bgRoot)
            .background(
                Brush.verticalGradient(
                    colors = listOf(p.ambientGlow, p.ambientGlowSecondary, Color.Transparent),
                ),
            ),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(18.dp),
            modifier = Modifier
                .clip(RoundedCornerShape(12.dp))
                .background(p.bgSurface.copy(alpha = 0.86f))
                .border(1.dp, p.borderSubtle, RoundedCornerShape(12.dp))
                .padding(horizontal = 42.dp, vertical = 32.dp),
        ) {
            TvBrandLogo()
            Text(
                text = statusText,
                color = p.textSecondary,
                fontSize = 13.sp,
                fontFamily = FontFamily.Monospace,
            )
            androidx.compose.material3.LinearProgressIndicator(
                modifier = Modifier.width(240.dp).height(4.dp).clip(RoundedCornerShape(999.dp)),
                color = p.accent,
                trackColor = p.bgSurfaceAlt,
            )
        }
    }
}

/**
 * Adaptive 720p-scaled fluid canvas: computes proportional 1280x720 base scale (1.5x on 1080p TVs)
 * and fills the full container edge-to-edge without letterboxing.
 */
@Composable
fun TvFixedCanvas(
    designWidth: Float = 1440f,
    designHeight: Float = 810f,
    overscanPadding: Dp = 0.dp,
    modifier: Modifier = Modifier.fillMaxSize(),
    content: @Composable () -> Unit,
) {
    val p = LocalTPotPalette.current
    val baseDensity = LocalDensity.current
    BoxWithConstraints(
        modifier = modifier
            .background(p.bgRoot)
            .background(
                Brush.verticalGradient(
                    colors = listOf(p.ambientGlow, p.ambientGlowSecondary, Color.Transparent),
                ),
            ),
    ) {
        val widthPx = maxWidth.value * baseDensity.density
        val heightPx = maxHeight.value * baseDensity.density
        val scale = minOf(widthPx / designWidth, heightPx / designHeight).coerceAtLeast(0.25f)
        CompositionLocalProvider(
            LocalDensity provides Density(density = scale, fontScale = baseDensity.fontScale),
        ) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(overscanPadding),
            ) {
                content()
            }
        }
    }
}
@Composable
fun TvConfirmButton(
    label: String,
    prompt: String,
    onClick: () -> Unit,
    icon: ImageVector? = null,
    compact: Boolean = true,
    accentColor: Color? = null,
) {
    val confirming = remember(label, prompt) { androidx.compose.runtime.mutableStateOf(false) }
    TvSecondaryButton(label, { confirming.value = true }, icon = icon, compact = compact, accentColor = accentColor)
    if (confirming.value) {
        val cancel = remember { FocusRequester() }
        val p = LocalTPotPalette.current
        androidx.compose.ui.window.Dialog(onDismissRequest = { confirming.value = false }) {
            LaunchedEffect(Unit) {
                androidx.compose.runtime.withFrameNanos { }
                runCatching { cancel.requestFocus() }
            }
            Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(p.bgSurfaceAlt)
                .verticalScroll(rememberScrollState()).padding(24.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                Text(prompt, color = p.textPrimary, fontWeight = FontWeight.Bold, fontSize = 18.sp)
                TvPrimaryButton("Cancel", { confirming.value = false }, Modifier.fillMaxWidth().focusRequester(cancel))
                TvSecondaryButton(label, {
                    if (confirming.value) {
                        confirming.value = false
                        onClick()
                    }
                }, Modifier.fillMaxWidth(), accentColor = p.danger)
            }
        }
    }
}

@Composable
fun TvSidePanel(title: String, dismiss: () -> Unit, showBack: Boolean = true, actions: @Composable (Modifier) -> Unit) {
    val p = LocalTPotPalette.current
    androidx.compose.ui.window.Dialog(
        onDismissRequest = dismiss,
        properties = androidx.compose.ui.window.DialogProperties(usePlatformDefaultWidth = false)
    ) {
        val first = remember { FocusRequester() }
        val slide = remember { androidx.compose.animation.core.Animatable(1f) }
        LaunchedEffect(Unit) {
            androidx.compose.runtime.withFrameNanos { }
            first.requestFocus()
            slide.animateTo(0f, androidx.compose.animation.core.tween(200))
        }
        BoxWithConstraints(Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.28f))) {
            Column(Modifier.align(Alignment.CenterEnd).width((maxWidth * .30f).coerceAtLeast(300.dp).coerceAtMost(maxWidth))
                .fillMaxHeight().graphicsLayer { translationX = size.width * slide.value }
                .clip(RoundedCornerShape(topStart = 20.dp, bottomStart = 20.dp))
                .background(p.bgSurface).verticalScroll(rememberScrollState()).padding(22.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(title, color = p.textPrimary, fontSize = 20.sp, fontWeight = FontWeight.Bold, maxLines = 3, overflow = TextOverflow.Ellipsis)
                actions(Modifier.fillMaxWidth().focusRequester(first))
                if (showBack) TvSecondaryButton("Back", dismiss, Modifier.fillMaxWidth())
            }
        }
    }
}

@Composable
fun TvChoice(title: String, current: String, choices: List<String>, select: (String) -> Unit) {
    val panelOpen = remember { androidx.compose.runtime.mutableStateOf(false) }
    val origin = remember { FocusRequester() }
    val close = { panelOpen.value = false }
    TvSecondaryButton(current, { panelOpen.value = true }, Modifier.focusRequester(origin), compact = true)
    if (panelOpen.value) {
        TvSidePanel(title, close) { first ->
            choices.forEachIndexed { index, value ->
                TvActionButton(label = value, primary = current == value,
                    modifier = if (index == 0) first else Modifier.fillMaxWidth(),
                    onClick = { close(); select(value) })
            }
        }
    }
}
