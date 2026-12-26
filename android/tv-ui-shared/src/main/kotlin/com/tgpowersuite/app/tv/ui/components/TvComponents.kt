package com.tgpowersuite.app.tv.ui.components

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.StartOffset
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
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
import androidx.compose.material.icons.rounded.FilterList
import androidx.compose.material.icons.rounded.Movie
import androidx.compose.material.icons.rounded.Person
import androidx.compose.material.icons.rounded.Refresh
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
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import kotlinx.coroutines.delay
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.draw.scale
import androidx.compose.ui.focus.FocusDirection
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.zIndex
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Density
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.Outline
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.graphics.drawOutline
import androidx.compose.ui.graphics.drawscope.Stroke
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
import com.tgpowersuite.app.tv.ui.models.TvAccountBadge
import com.tgpowersuite.app.tv.ui.models.TvGridSort
import com.tgpowersuite.app.tv.ui.screens.LocalTvBackHandler
import com.tgpowersuite.app.tv.ui.theme.LocalTPotPalette
import com.tgpowersuite.app.tv.ui.theme.TvTokens

enum class TvNavTab(val label: String, val icon: ImageVector) {
    CINEMA("Cinema", Icons.Rounded.Movie),
    SETTINGS("Settings", Icons.Rounded.Settings),
}

suspend fun requestFocusWithRetry(
    requester: FocusRequester,
    attempts: Int = 3,
    delayMs: Long = 60L,
): Boolean {
    repeat(attempts) { attempt ->
        withFrameNanos { }
        if (attempt > 0) delay(delayMs)
        val ok = runCatching {
            val res: Any? = requester.requestFocus()
            res != false
        }.getOrDefault(false)
        if (ok) return true
    }
    return false
}

private fun RoundRect.insetBy(delta: Float): RoundRect {
    val newLeft = left + delta
    val newTop = top + delta
    val newRight = (right - delta).coerceAtLeast(newLeft)
    val newBottom = (bottom - delta).coerceAtLeast(newTop)
    fun CornerRadius.shrink(): CornerRadius = CornerRadius(
        x = (x - delta).coerceAtLeast(0f),
        y = (y - delta).coerceAtLeast(0f),
    )
    return RoundRect(
        left = newLeft,
        top = newTop,
        right = newRight,
        bottom = newBottom,
        topLeftCornerRadius = topLeftCornerRadius.shrink(),
        topRightCornerRadius = topRightCornerRadius.shrink(),
        bottomRightCornerRadius = bottomRightCornerRadius.shrink(),
        bottomLeftCornerRadius = bottomLeftCornerRadius.shrink(),
    )
}

class TvLastFocusHolder {
    var lastRequester: FocusRequester? = null

    fun remember(requester: FocusRequester) {
        lastRequester = requester
    }

    fun clear() {
        lastRequester = null
    }

    fun restore(): Boolean {
        val req = lastRequester ?: return false
        return runCatching {
            val res: Any? = req.requestFocus()
            res != false
        }.getOrDefault(false)
    }
}

val LocalTvLastFocus = compositionLocalOf<TvLastFocusHolder?> { null }

/**
 * Unified Apple TV / Leanback "color sandwich" focus treatment:
 * smooth animated scale, gentle uniform tint sheen, inner high-contrast separator ring,
 * and crisp outer border drawn 100% inset inside node bounds — without altering child text
 * color or clipping inside scrolling containers.
 */
@Composable
fun Modifier.tvFocusCard(
    focused: Boolean,
    shape: Shape,
    pressed: Boolean = false,
    enabled: Boolean = true,
    scaleFactor: Float = TvTokens.FocusScale,
    borderWidth: Dp = TvTokens.FocusRingWidth,
    baseBorderWidth: Dp = 0.dp,
    baseBorderColor: Color = Color.Transparent,
    focusedBorderColor: Color? = null,
    glowTintColor: Color? = null,
    glowAlpha: Float = 0.08f,
    elevation: Dp = TvTokens.FocusElevation,
    zIndexFocused: Float = 2f,
    applyBackgroundTint: Boolean = true,
): Modifier {
    val p = LocalTPotPalette.current
    val isFocused = focused && enabled
    val isPressed = pressed && enabled
    val animSpec = remember {
        spring<Float>(
            dampingRatio = Spring.DampingRatioNoBouncy,
            stiffness = Spring.StiffnessMediumLow,
        )
    }
    val scaleState = animateFloatAsState(
        targetValue = when {
            !enabled -> 1f
            isPressed -> TvTokens.PressScale
            isFocused -> scaleFactor
            else -> 1f
        },
        animationSpec = animSpec,
        label = "tvFocusCardScale",
    )
    val borderWidthSpec = remember {
        spring<Dp>(
            dampingRatio = Spring.DampingRatioNoBouncy,
            stiffness = Spring.StiffnessMediumLow,
        )
    }
    val currentBorderWidthState = animateDpAsState(
        targetValue = if (isFocused) borderWidth else baseBorderWidth,
        animationSpec = borderWidthSpec,
        label = "tvFocusCardBorderW",
    )
    val resolvedFocusedBorder = focusedBorderColor ?: p.accentBright
    val currentBorderColorState = animateColorAsState(
        targetValue = if (isFocused) resolvedFocusedBorder else baseBorderColor,
        label = "tvFocusCardBorderC",
    )
    val resolvedGlowTint = glowTintColor ?: p.accentBright
    val currentGlowAlphaState = animateFloatAsState(
        targetValue = if (isFocused && applyBackgroundTint) glowAlpha else 0f,
        animationSpec = animSpec,
        label = "tvFocusCardGlowA",
    )
    val innerSeparatorColor = if (p.isDark) p.bgRoot else Color.White
    val innerSeparatorWidth = TvTokens.FocusInnerRingWidth

    return this
        .zIndex(if (isFocused) zIndexFocused else 0f)
        .graphicsLayer {
            val s = scaleState.value
            scaleX = s
            scaleY = s
            clip = false
        }
        .drawWithContent {
            drawContent()
            val curGlowAlpha = currentGlowAlphaState.value
            val curBorderWidth = currentBorderWidthState.value
            val curBorderColor = currentBorderColorState.value
            if (curGlowAlpha <= 0f && (curBorderWidth <= 0.dp || curBorderColor.alpha <= 0f)) {
                return@drawWithContent
            }
            val outline = shape.createOutline(size, layoutDirection, this)
            if (curGlowAlpha > 0f) {
                drawOutline(
                    outline = outline,
                    color = resolvedGlowTint.copy(alpha = curGlowAlpha),
                )
            }
            if (curBorderWidth > 0.dp && curBorderColor.alpha > 0f) {
                val outerStrokePx = curBorderWidth.toPx()
                val outerHalf = outerStrokePx / 2f
                fun insetShape(delta: Float): Outline = when (outline) {
                    is Outline.Rounded -> Outline.Rounded(outline.roundRect.insetBy(delta))
                    is Outline.Rectangle -> Outline.Rectangle(
                        Rect(
                            left = outline.rect.left + delta,
                            top = outline.rect.top + delta,
                            right = (outline.rect.right - delta).coerceAtLeast(outline.rect.left + delta),
                            bottom = (outline.rect.bottom - delta).coerceAtLeast(outline.rect.top + delta),
                        ),
                    )
                    is Outline.Generic -> outline
                }
                if (isFocused && innerSeparatorWidth > 0.dp && outline !is Outline.Generic) {
                    val innerStrokePx = innerSeparatorWidth.toPx()
                    val innerInset = outerStrokePx + innerStrokePx / 2f
                    drawOutline(
                        outline = insetShape(innerInset),
                        color = innerSeparatorColor,
                        style = Stroke(width = innerStrokePx),
                    )
                }
                drawOutline(
                    outline = insetShape(outerHalf),
                    color = curBorderColor,
                    style = Stroke(width = outerStrokePx),
                )
            }
        }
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
    val activeAccent = accentColor ?: p.accent

    val targetBg = when {
        filled && pressed && isInteractive -> activeAccent.copy(alpha = 0.85f)
        filled -> activeAccent.copy(alpha = 0.92f)
        pressed && isInteractive -> p.bgSurfaceAlt.copy(alpha = 0.96f)
        else -> p.bgSurface.copy(alpha = if (p.isDark) unfilledGlassAlpha else 0.95f)
    }
    val bg by animateColorAsState(targetBg, label = "tvBtnBg")

    val baseBorderColor = when {
        filled -> activeAccent.copy(alpha = 0.92f)
        accentColor != null -> accentColor.copy(alpha = 0.55f)
        else -> p.borderSubtle.copy(alpha = 0.85f)
    }
    val focusedBorderColor = when {
        filled -> if (p.isDark) Color.White else p.textPrimary
        else -> p.accentBright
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
            .tvFocusCard(
                focused = focused,
                pressed = pressed && !loading,
                enabled = enabled,
                shape = shape,
                scaleFactor = TvTokens.FocusScale,
                borderWidth = if (filled) TvTokens.FocusRingWidthFilled else TvTokens.FocusRingWidth,
                baseBorderWidth = TvTokens.BorderThin,
                baseBorderColor = baseBorderColor,
                focusedBorderColor = focusedBorderColor,
                glowTintColor = if (filled) activeAccent else p.accentBright,
                glowAlpha = if (filled) 0.08f else 0.16f,
            )
            .alpha(if (enabled) 1f else 0.48f)
            .clip(shape)
            .then(if (isInteractive) Modifier.pointerHoverIcon(PointerIcon.Hand) else Modifier)
            .clickable(
                enabled = isInteractive,
                interactionSource = interactionSource,
                indication = ripple(color = if (filled) p.onAccent else p.accentBright),
                onClick = {
                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                    onClick()
                },
            ),
        shape = shape,
        color = bg,
        shadowElevation = 0.dp,
        tonalElevation = 0.dp,
        border = null,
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
    val shape = RoundedCornerShape(cornerRadius)
    val cardBg = when {
        selected -> p.accentDim.copy(alpha = if (pressed && onClick != null) 0.45f else 0.55f)
        pressed && onClick != null -> p.bgSurfaceAlt.copy(alpha = 0.92f)
        else -> p.bgSurface.copy(alpha = 0.88f)
    }

    Box(
        modifier = modifier
            .then(
                if (onClick != null) {
                    Modifier.tvFocusCard(
                        focused = focused,
                        pressed = pressed,
                        shape = shape,
                        scaleFactor = TvTokens.CardFocusScale,
                        baseBorderWidth = if (selected) 1.5.dp else 0.dp,
                        baseBorderColor = if (selected) p.accent else Color.Transparent,
                        glowAlpha = 0.14f,
                    )
                } else {
                    Modifier
                },
            )
            .clip(shape)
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
            .then(
                if (onClick == null && selected) {
                    Modifier.border(1.5.dp, p.accent, shape)
                } else {
                    Modifier
                },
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
    var isEditing by remember { mutableStateOf(false) }

    LocalTvBackHandler.current(isEditing) {
        isEditing = false
        keyboard?.hide()
    }

    LaunchedEffect(isEditing) {
        if (isEditing) {
            withFrameNanos { }
            keyboard?.show()
        }
    }

    OutlinedTextField(
        value = value,
        onValueChange = onValueChange,
        readOnly = !isEditing,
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
            .onFocusChanged { if (!it.hasFocus) isEditing = false }
            .onPreviewKeyEvent { ev ->
                if (ev.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                when (ev.key) {
                    Key.DirectionCenter, Key.Enter, Key.NumPadEnter -> {
                        if (!isEditing) {
                            isEditing = true
                            true
                        } else {
                            false
                        }
                    }
                    Key.Back, Key.Escape -> {
                        if (isEditing) {
                            isEditing = false
                            keyboard?.hide()
                            true
                        } else {
                            false
                        }
                    }
                    Key.DirectionDown -> {
                        isEditing = false
                        keyboard?.hide()
                        focusManager.moveFocus(FocusDirection.Down)
                    }
                    Key.DirectionUp -> {
                        isEditing = false
                        keyboard?.hide()
                        focusManager.moveFocus(FocusDirection.Up)
                    }
                    Key.DirectionLeft -> {
                        if (!isEditing) {
                            focusManager.moveFocus(FocusDirection.Left)
                            true
                        } else {
                            false
                        }
                    }
                    Key.DirectionRight -> {
                        if (!isEditing) {
                            focusManager.moveFocus(FocusDirection.Right)
                            true
                        } else {
                            false
                        }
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
    val mod = if (onClick != null) {
        val brandShape = RoundedCornerShape(12.dp)
        Modifier
            .tvFocusCard(
                focused = focused,
                pressed = pressed,
                shape = brandShape,
                scaleFactor = TvTokens.FocusScale,
                glowAlpha = 0.14f,
            )
            .clip(brandShape)
            .clickable(interactionSource = interactionSource, indication = null, onClick = onClick)
            .padding(horizontal = 4.dp, vertical = 2.dp)
    } else Modifier

    Row(modifier = mod, verticalAlignment = Alignment.CenterVertically) {
        Box(
            modifier = Modifier
                .size(size)
                .clip(RoundedCornerShape(12.dp))
                .background(
                    Brush.linearGradient(
                        colors = listOf(p.accent, p.accentBright),
                    ),
                ),
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                imageVector = Icons.AutoMirrored.Rounded.Send,
                contentDescription = "TPot.G",
                tint = p.onAccent,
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

@Composable
private fun TvHeaderNavTab(
    label: String,
    icon: ImageVector,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    onFocused: (() -> Unit)? = null,
) {
    val p = LocalTPotPalette.current
    val haptic = LocalHapticFeedback.current
    val interactionSource = remember { MutableInteractionSource() }
    val focused by interactionSource.collectIsFocusedAsState()
    val pressed by interactionSource.collectIsPressedAsState()
    LaunchedEffect(focused) {
        if (focused && !selected) {
            onFocused?.invoke()
        }
    }
    val contentColor by animateColorAsState(
        targetValue = when {
            selected -> p.accentBright
            focused -> p.textPrimary
            else -> p.textSecondary
        },
        label = "tvHeaderTabContent",
    )
    val bgColor by animateColorAsState(
        targetValue = when {
            pressed -> p.accentDim.copy(alpha = 0.45f)
            focused -> p.accent.copy(alpha = 0.14f)
            selected -> p.accent.copy(alpha = 0.08f)
            else -> Color.Transparent
        },
        label = "tvHeaderTabBg",
    )
    val underlineWidth by animateDpAsState(
        targetValue = if (selected) 28.dp else 0.dp,
        label = "tvHeaderTabUnderline",
    )
    val shape = RoundedCornerShape(10.dp)
    Box(
        modifier = modifier
            .tvFocusCard(
                focused = focused,
                pressed = pressed,
                shape = shape,
                scaleFactor = 1.03f,
                borderWidth = 2.dp,
                focusedBorderColor = p.accentBright,
                applyBackgroundTint = false,
            )
            .clip(shape)
            .background(bgColor)
            .pointerHoverIcon(PointerIcon.Hand)
            .clickable(
                interactionSource = interactionSource,
                indication = ripple(color = p.accentBright),
                onClick = {
                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                    onClick()
                },
            )
            .padding(horizontal = 16.dp, vertical = 7.dp),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(4.dp, Alignment.CenterVertically),
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(7.dp),
            ) {
                Icon(
                    imageVector = icon,
                    contentDescription = label,
                    tint = contentColor,
                    modifier = Modifier.size(16.dp),
                )
                Text(
                    text = label,
                    color = contentColor,
                    fontSize = 13.sp,
                    fontWeight = if (selected || focused) FontWeight.Bold else FontWeight.SemiBold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            Box(
                modifier = Modifier
                    .width(underlineWidth)
                    .height(2.5.dp)
                    .clip(RoundedCornerShape(999.dp))
                    .background(if (selected) p.accentBright else Color.Transparent),
            )
        }
    }
}

@Composable
fun TvAccountBadgePill(
    account: TvAccountBadge,
    modifier: Modifier = Modifier,
    compact: Boolean = false,
    avatarBitmap: ImageBitmap? = null,
) {
    val p = LocalTPotPalette.current
    val avatarSize = if (compact) TvTokens.AvatarSizeSmall else 32.dp
    val initial = account.name.trim().firstOrNull()?.uppercaseChar()?.toString() ?: ""
    Row(
        modifier = modifier
            .focusProperties { canFocus = false }
            .widthIn(max = if (compact) 160.dp else 210.dp)
            .clip(RoundedCornerShape(999.dp))
            .background(p.bgRoot.copy(alpha = 0.50f))
            .border(1.dp, p.borderSubtle.copy(alpha = 0.28f), RoundedCornerShape(999.dp))
            .padding(start = 4.dp, end = if (compact) 10.dp else 12.dp, top = 4.dp, bottom = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Box(modifier = Modifier.size(avatarSize)) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .clip(CircleShape)
                    .background(p.accentDim)
                    .border(1.dp, p.accent.copy(alpha = 0.55f), CircleShape),
                contentAlignment = Alignment.Center,
            ) {
                when {
                    avatarBitmap != null -> Image(
                        bitmap = avatarBitmap,
                        contentDescription = account.name,
                        contentScale = ContentScale.Crop,
                        modifier = Modifier.fillMaxSize(),
                    )
                    initial.isNotEmpty() -> Text(
                        text = initial,
                        color = p.accentBright,
                        fontSize = if (compact) 12.sp else 13.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    else -> Icon(
                        imageVector = Icons.Rounded.Person,
                        contentDescription = "Telegram Account",
                        tint = p.accentBright,
                        modifier = Modifier.size(if (compact) 15.dp else 17.dp),
                    )
                }
            }
            if (account.isConnected) {
                Box(
                    modifier = Modifier
                        .align(Alignment.BottomEnd)
                        .size(if (compact) 8.dp else 9.dp)
                        .clip(CircleShape)
                        .background(p.bgSurface)
                        .padding(1.5.dp)
                        .clip(CircleShape)
                        .background(p.accentBright),
                )
            }
        }
        Text(
            text = account.name,
            color = p.textPrimary,
            fontSize = if (compact) 11.sp else 12.sp,
            fontWeight = FontWeight.SemiBold,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun TvUserAvatarBadge(
    userLabel: String,
    compact: Boolean = false,
) = TvAccountBadgePill(
    account = TvAccountBadge(name = userLabel),
    compact = compact,
)

/**
 * Rounded sort-by pill matching reference sort pills (left descending bar icon + sort label).
 */
@Composable
fun TvSortPill(
    sort: TvGridSort,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    compact: Boolean = false,
    selected: Boolean = false,
) {
    val p = LocalTPotPalette.current
    val haptic = LocalHapticFeedback.current
    val interactionSource = remember { MutableInteractionSource() }
    val focused by interactionSource.collectIsFocusedAsState()
    val pressed by interactionSource.collectIsPressedAsState()
    val bg by animateColorAsState(
        targetValue = if (selected) p.accentDim else p.bgSurface.copy(alpha = if (p.isDark) 0.90f else 0.98f),
        label = "tvSortPillBg",
    )
    val baseBorderColor = if (selected) p.accent else p.borderSubtle.copy(alpha = 0.85f)
    val contentColor = if (selected) p.accentBright else p.textPrimary
    val shape = RoundedCornerShape(TvTokens.SortPillRadius)
    Surface(
        modifier = modifier
            .defaultMinSize(minHeight = if (compact) 34.dp else 38.dp)
            .tvFocusCard(
                focused = focused,
                pressed = pressed,
                shape = shape,
                scaleFactor = TvTokens.FocusScale,
                baseBorderWidth = TvTokens.BorderThin,
                baseBorderColor = baseBorderColor,
                glowAlpha = 0.16f,
            )
            .clip(shape)
            .pointerHoverIcon(PointerIcon.Hand)
            .clickable(
                interactionSource = interactionSource,
                indication = ripple(color = p.accentBright),
                onClick = {
                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                    onClick()
                },
            ),
        shape = shape,
        color = bg,
        shadowElevation = 0.dp,
        tonalElevation = 0.dp,
        border = null,
    ) {
        Row(
            modifier = Modifier.padding(
                horizontal = if (compact) 11.dp else 14.dp,
                vertical = if (compact) 6.dp else 8.dp,
            ),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(7.dp),
        ) {
            Icon(
                imageVector = Icons.Rounded.FilterList,
                contentDescription = "Sort by",
                tint = contentColor,
                modifier = Modifier.size(if (compact) 15.dp else 17.dp),
            )
            Text(
                text = sort.label,
                color = contentColor,
                fontSize = if (compact) 12.sp else 13.sp,
                fontWeight = FontWeight.Medium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

/**
 * Small badged update prompt pill with `Install update` action for top header / settings.
 */
@Composable
fun TvUpdateBadgePill(
    label: String = "Install update",
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    version: String? = null,
    isReady: Boolean = false,
    compact: Boolean = true,
) {
    val p = LocalTPotPalette.current
    val haptic = LocalHapticFeedback.current
    val interactionSource = remember { MutableInteractionSource() }
    val focused by interactionSource.collectIsFocusedAsState()
    val pressed by interactionSource.collectIsPressedAsState()
    val shape = RoundedCornerShape(999.dp)
    val bg by animateColorAsState(
        targetValue = if (isReady) p.accent.copy(alpha = 0.90f) else p.accentDim,
        label = "tvUpdatePillBg",
    )
    val contentColor = if (isReady) p.onAccent else p.accentBright
    Surface(
        modifier = modifier
            .defaultMinSize(minHeight = if (compact) 32.dp else 36.dp)
            .tvFocusCard(
                focused = focused,
                pressed = pressed,
                shape = shape,
                scaleFactor = TvTokens.FocusScale,
                borderWidth = if (isReady) TvTokens.FocusRingWidthFilled else TvTokens.FocusRingWidth,
                baseBorderWidth = TvTokens.BorderThin,
                baseBorderColor = p.accent.copy(alpha = 0.65f),
                focusedBorderColor = if (isReady) (if (p.isDark) Color.White else p.textPrimary) else p.accentBright,
                glowAlpha = if (isReady) 0.10f else 0.18f,
            )
            .clip(shape)
            .pointerHoverIcon(PointerIcon.Hand)
            .clickable(
                interactionSource = interactionSource,
                indication = ripple(color = contentColor),
                onClick = {
                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                    onClick()
                },
            ),
        shape = shape,
        color = bg,
        shadowElevation = 0.dp,
        tonalElevation = 0.dp,
        border = null,
    ) {
        Row(
            modifier = Modifier.padding(horizontal = if (compact) 10.dp else 12.dp, vertical = if (compact) 5.dp else 7.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Box(
                modifier = Modifier
                    .size(7.dp)
                    .clip(CircleShape)
                    .background(contentColor),
            )
            Icon(
                imageVector = Icons.Rounded.Download,
                contentDescription = label,
                tint = contentColor,
                modifier = Modifier.size(if (compact) 14.dp else 15.dp),
            )
            Text(
                text = label,
                color = contentColor,
                fontSize = if (compact) 11.sp else 12.sp,
                fontWeight = FontWeight.SemiBold,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            if (!version.isNullOrBlank()) {
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(6.dp))
                        .background(
                            if (isReady) p.onAccent.copy(alpha = 0.18f)
                            else p.accent.copy(alpha = 0.22f),
                        )
                        .padding(horizontal = 5.dp, vertical = 1.dp),
                ) {
                    Text(
                        text = version,
                        color = contentColor,
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold,
                        fontFamily = FontFamily.Monospace,
                        maxLines = 1,
                    )
                }
            }
        }
    }
}

@Composable
fun TvProgressBar(
    progress: Float,
    modifier: Modifier = Modifier,
    height: Dp = 3.dp,
) {
    val p = LocalTPotPalette.current
    val clamped = progress.coerceIn(0f, 1f)
    Box(
        modifier = modifier
            .fillMaxWidth()
            .height(height)
            .background(Color.Black.copy(alpha = 0.38f)),
    ) {
        if (clamped > 0f) {
            Box(
                modifier = Modifier
                    .fillMaxHeight()
                    .fillMaxWidth(clamped)
                    .background(p.accent),
            )
        }
    }
}

@Composable
fun TvDurationPill(
    text: String,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(6.dp))
            .background(Color.Black.copy(alpha = 0.72f))
            .padding(horizontal = 6.dp, vertical = 2.dp),
    ) {
        Text(
            text = text,
            color = Color.White,
            fontSize = 10.sp,
            fontWeight = FontWeight.SemiBold,
            fontFamily = FontFamily.Monospace,
            maxLines = 1,
        )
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
    onRefresh: (() -> Unit)? = null,
    activeTabFocusRequester: FocusRequester? = null,
    accountBadge: TvAccountBadge? = null,
    accountAvatarBitmap: ImageBitmap? = null,
    updateVersion: String? = null,
    updateReadyToInstall: Boolean = false,
    onDownFromHeader: (() -> Unit)? = null,
) {
    val p = LocalTPotPalette.current
    val resolvedAccount = accountBadge ?: TvAccountBadge(name = userLabel)
    val tabRequesters = remember { List(TvNavTab.entries.size) { FocusRequester() } }
    // leave initial focus passive so the active screen grabs focus first
    LaunchedEffect(Unit) {
        androidx.compose.runtime.withFrameNanos { }
    }
    val updateFocus = remember { FocusRequester() }
    val refreshFocus = remember { FocusRequester() }
    val hasUpdate = updateBadgeLabel != null && onClickUpdateBadge != null
    val hasRefresh = onRefresh != null

    BoxWithConstraints(modifier = modifier.fillMaxWidth().background(p.bgSurface.copy(alpha = 0.94f))) {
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
                        TvUpdateBadgePill(
                            label = updateBadgeLabel!!,
                            version = updateVersion,
                            isReady = updateReadyToInstall,
                            compact = true,
                            onClick = onClickUpdateBadge!!,
                            modifier = Modifier
                                .focusRequester(updateFocus)
                                .focusProperties {
                                    left = FocusRequester.Cancel
                                    right = if (hasRefresh) refreshFocus else FocusRequester.Cancel
                                    up = FocusRequester.Cancel
                                    down = activeTabFocusRequester ?: tabRequesters[activeTab.ordinal]
                                },
                        )
                    }

                    if (hasRefresh) {
                        TvIconButton(
                            icon = Icons.Rounded.Refresh,
                            contentDescription = "Refresh",
                            compact = true,
                            onClick = onRefresh!!,
                            modifier = Modifier
                                .focusRequester(refreshFocus)
                                .focusProperties {
                                    left = if (hasUpdate) updateFocus else FocusRequester.Cancel
                                    right = FocusRequester.Cancel
                                    up = FocusRequester.Cancel
                                    down = activeTabFocusRequester ?: tabRequesters[activeTab.ordinal]
                                },
                        )
                    }

                    TvAccountBadgePill(
                        account = resolvedAccount,
                        compact = true,
                        avatarBitmap = accountAvatarBitmap,
                    )
                }

                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(start = 12.dp, end = 12.dp, top = 2.dp, bottom = 8.dp)
                        .focusGroup(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    TvNavTab.entries.forEachIndexed { idx, tab ->
                        TvHeaderNavTab(
                            label = tab.label,
                            icon = tab.icon,
                            selected = activeTab == tab,
                            onClick = { onSelectTab(tab) },
                            onFocused = {
                                if (activeTab != tab) onSelectTab(tab)
                            },
                            modifier = Modifier
                                .weight(1f)
                                .focusRequester(tabRequesters[idx])
                                .then(
                                    if (activeTab == tab && activeTabFocusRequester != null) {
                                        Modifier.focusRequester(activeTabFocusRequester)
                                    } else {
                                        Modifier
                                    },
                                )
                                .onPreviewKeyEvent { ev ->
                                    if (ev.type == KeyEventType.KeyDown && ev.key == Key.DirectionDown && onDownFromHeader != null) {
                                        onDownFromHeader()
                                        true
                                    } else {
                                        false
                                    }
                                }
                                .focusProperties {
                                    left = if (idx > 0) tabRequesters[idx - 1] else FocusRequester.Cancel
                                    right = if (idx < TvNavTab.entries.lastIndex) tabRequesters[idx + 1] else FocusRequester.Cancel
                                    up = FocusRequester.Cancel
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
                        modifier = Modifier.focusGroup(),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        TvNavTab.entries.forEachIndexed { idx, tab ->
                            TvHeaderNavTab(
                                label = tab.label,
                                icon = tab.icon,
                                selected = activeTab == tab,
                                onClick = { onSelectTab(tab) },
                                onFocused = {
                                    if (activeTab != tab) onSelectTab(tab)
                                },
                                modifier = Modifier
                                    .focusRequester(tabRequesters[idx])
                                    .then(
                                        if (activeTab == tab && activeTabFocusRequester != null) {
                                            Modifier.focusRequester(activeTabFocusRequester)
                                        } else {
                                            Modifier
                                        },
                                    )
                                    .onPreviewKeyEvent { ev ->
                                        if (ev.type == KeyEventType.KeyDown && ev.key == Key.DirectionDown && onDownFromHeader != null) {
                                            onDownFromHeader()
                                            true
                                        } else {
                                            false
                                        }
                                    }
                                    .focusProperties {
                                        left = if (idx > 0) tabRequesters[idx - 1] else FocusRequester.Cancel
                                        right = when {
                                            idx < TvNavTab.entries.lastIndex -> tabRequesters[idx + 1]
                                            hasUpdate -> updateFocus
                                            hasRefresh -> refreshFocus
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
                        TvUpdateBadgePill(
                            label = updateBadgeLabel!!,
                            version = updateVersion,
                            isReady = updateReadyToInstall,
                            compact = true,
                            onClick = onClickUpdateBadge!!,
                            modifier = Modifier
                                .focusRequester(updateFocus)
                                .onPreviewKeyEvent { ev ->
                                    if (ev.type == KeyEventType.KeyDown && ev.key == Key.DirectionDown && onDownFromHeader != null) {
                                        onDownFromHeader()
                                        true
                                    } else {
                                        false
                                    }
                                }
                                .focusProperties {
                                    left = tabRequesters.last()
                                    right = if (hasRefresh) refreshFocus else FocusRequester.Cancel
                                    up = FocusRequester.Cancel
                                    down = FocusRequester.Default
                                },
                        )
                    }

                    if (hasRefresh) {
                        TvIconButton(
                            icon = Icons.Rounded.Refresh,
                            contentDescription = "Refresh",
                            compact = true,
                            onClick = onRefresh!!,
                            modifier = Modifier
                                .focusRequester(refreshFocus)
                                .onPreviewKeyEvent { ev ->
                                    if (ev.type == KeyEventType.KeyDown && ev.key == Key.DirectionDown && onDownFromHeader != null) {
                                        onDownFromHeader()
                                        true
                                    } else {
                                        false
                                    }
                                }
                                .focusProperties {
                                    left = if (hasUpdate) updateFocus else tabRequesters.last()
                                    right = FocusRequester.Cancel
                                    up = FocusRequester.Cancel
                                    down = FocusRequester.Default
                                },
                        )
                    }

                    TvAccountBadgePill(
                        account = resolvedAccount,
                        compact = false,
                        avatarBitmap = accountAvatarBitmap,
                    )
                }
            }
            Box(modifier = Modifier.fillMaxWidth().height(1.dp).background(p.borderSubtle.copy(alpha = 0.55f)))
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

private fun formatReleaseNotesForDisplay(raw: String): String {
    val cleaned = raw
        .lineSequence()
        .map { line ->
            line
                .replace(Regex("""\*\*([^*]+)\*\*"""), "$1")
                .replace(Regex("""https?://github\.com/\S*/compare/\S+"""), "")
                .replace(Regex("""^Full Changelog:\s*$""", RegexOption.IGNORE_CASE), "")
                .trim()
        }
        .filter { it.isNotEmpty() }
        .joinToString("\n")
    return cleaned.ifBlank { "Bug fixes and improvements." }.take(1200)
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
    val hideFocus = remember { FocusRequester() }
    val isDownloading = downloadPercent != null
    val formattedNotes = remember(releaseNotes) { formatReleaseNotesForDisplay(releaseNotes) }
    LaunchedEffect(isDownloading) {
        requestFocusWithRetry(if (isDownloading) hideFocus else downloadFocus)
    }
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color.Black.copy(alpha = 0.68f))
            .focusProperties { canFocus = false }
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
                .focusGroup()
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
                        text = formattedNotes,
                        color = p.textSecondary,
                        fontSize = 12.sp,
                        lineHeight = 18.sp,
                    )
                }
            }
            if (!errorMessage.isNullOrBlank()) {
                Text(errorMessage, color = p.danger, fontSize = 11.sp)
            }
            if (downloadPercent != null) {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        androidx.compose.material3.LinearProgressIndicator(
                            progress = { (downloadPercent / 100f).coerceIn(0f, 1f) },
                            modifier = Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(999.dp)),
                            color = p.accent,
                            trackColor = p.bgSurfaceAlt,
                        )
                        Text("Downloading APK... $downloadPercent%", color = p.accentBright, fontSize = 11.sp, fontFamily = FontFamily.Monospace)
                    }
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                        TvSecondaryButton(
                            label = "Hide",
                            onClick = onDismiss,
                            modifier = Modifier.focusRequester(hideFocus),
                        )
                    }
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
 * Dedicated full-screen MTProto Booting splash shown after login / session restore
 * while the Rust engine initializes. GPU-friendly (alpha/scale/translation only).
 */
@Composable
fun TvMtprotoBootingScreen(
    statusText: String = "Booting MTProto Engine...",
) {
    val p = LocalTPotPalette.current

    var mounted by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { mounted = true }
    val mountAlpha by animateFloatAsState(
        targetValue = if (mounted) 1f else 0f,
        animationSpec = tween(durationMillis = 360, easing = FastOutSlowInEasing),
        label = "bootMountAlpha",
    )

    val transition = rememberInfiniteTransition(label = "tpotBoot")
    val iconScale by transition.animateFloat(
        initialValue = 0.95f,
        targetValue = 1.05f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1500, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "bootIconScale",
    )
    val ring1Progress by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1800, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Restart,
        ),
        label = "bootRing1",
    )
    val ring2Progress by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1800, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Restart,
            initialStartOffset = StartOffset(900),
        ),
        label = "bootRing2",
    )
    val barProgress by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1250, easing = LinearEasing),
            repeatMode = RepeatMode.Restart,
        ),
        label = "bootBar",
    )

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
            modifier = Modifier
                .graphicsLayer { alpha = mountAlpha }
                .padding(horizontal = 32.dp),
        ) {
            Box(
                modifier = Modifier.size(132.dp),
                contentAlignment = Alignment.Center,
            ) {
                Box(
                    modifier = Modifier
                        .size(104.dp)
                        .graphicsLayer {
                            val haloScale = 0.94f + (iconScale - 0.95f) * 1.8f
                            scaleX = haloScale
                            scaleY = haloScale
                            alpha = 0.14f + (iconScale - 0.95f) * 0.8f
                        }
                        .clip(CircleShape)
                        .background(
                            Brush.radialGradient(
                                colors = listOf(p.accentBright, p.accent.copy(alpha = 0.18f), Color.Transparent),
                            ),
                        ),
                )

                Box(
                    modifier = Modifier
                        .size(72.dp)
                        .graphicsLayer {
                            val s = 0.95f + ring1Progress * 0.85f
                            scaleX = s
                            scaleY = s
                            alpha = (1f - ring1Progress) * 0.52f
                        }
                        .border(1.5.dp, p.accent, RoundedCornerShape(24.dp)),
                )

                Box(
                    modifier = Modifier
                        .size(72.dp)
                        .graphicsLayer {
                            val s = 0.95f + ring2Progress * 0.85f
                            scaleX = s
                            scaleY = s
                            alpha = (1f - ring2Progress) * 0.40f
                        }
                        .border(1.2.dp, p.accentBright, RoundedCornerShape(24.dp)),
                )

                Box(
                    modifier = Modifier
                        .size(64.dp)
                        .graphicsLayer {
                            scaleX = iconScale
                            scaleY = iconScale
                        }
                        .clip(RoundedCornerShape(20.dp))
                        .background(
                            Brush.linearGradient(
                                colors = listOf(p.accent, p.accentBright),
                            ),
                        )
                        .border(
                            width = 1.dp,
                            color = p.accentBright.copy(alpha = 0.55f),
                            shape = RoundedCornerShape(20.dp),
                        ),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = Icons.AutoMirrored.Rounded.Send,
                        contentDescription = "TPot.G",
                        tint = p.onAccent,
                        modifier = Modifier
                            .size(32.dp)
                            .rotate(-12f),
                    )
                }
            }

            Spacer(Modifier.height(14.dp))

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(
                    text = "TPot.G",
                    color = p.textPrimary,
                    fontSize = 24.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 0.4.sp,
                )
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(6.dp))
                        .background(p.accent.copy(alpha = 0.12f))
                        .border(1.dp, p.accent.copy(alpha = 0.40f), RoundedCornerShape(6.dp))
                        .padding(horizontal = 7.dp, vertical = 2.dp),
                ) {
                    Text(
                        text = "PRO",
                        color = p.accent,
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold,
                        fontFamily = FontFamily.Monospace,
                    )
                }
            }

            Spacer(Modifier.height(10.dp))

            Text(
                text = statusText,
                color = p.textSecondary,
                fontSize = 13.sp,
                fontFamily = FontFamily.Monospace,
            )

            Spacer(Modifier.height(18.dp))

            Box(
                modifier = Modifier
                    .width(200.dp)
                    .height(3.dp)
                    .clip(RoundedCornerShape(999.dp))
                    .background(p.bgSurfaceAlt),
            ) {
                Box(
                    modifier = Modifier
                        .width(76.dp)
                        .height(3.dp)
                        .graphicsLayer {
                            translationX = (-76f + barProgress * 276f) * density
                        }
                        .clip(RoundedCornerShape(999.dp))
                        .background(
                            Brush.horizontalGradient(
                                colors = listOf(
                                    Color.Transparent,
                                    p.accent,
                                    p.accentBright,
                                    Color.Transparent,
                                ),
                            ),
                        ),
                )
            }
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
    val wasOpen = remember { androidx.compose.runtime.mutableStateOf(false) }
    val origin = remember { FocusRequester() }
    LaunchedEffect(confirming.value) {
        if (wasOpen.value && !confirming.value) {
            requestFocusWithRetry(origin)
        }
        wasOpen.value = confirming.value
    }
    TvSecondaryButton(
        label = label,
        onClick = { confirming.value = true },
        modifier = Modifier.focusRequester(origin),
        icon = icon,
        compact = compact,
        accentColor = accentColor,
    )
    if (confirming.value) {
        val cancel = remember { FocusRequester() }
        val p = LocalTPotPalette.current
        androidx.compose.ui.window.Dialog(onDismissRequest = { confirming.value = false }) {
            LaunchedEffect(Unit) {
                requestFocusWithRetry(cancel)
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
            requestFocusWithRetry(first)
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
    val wasOpen = remember { androidx.compose.runtime.mutableStateOf(false) }
    val origin = remember { FocusRequester() }
    val close = { panelOpen.value = false }
    LaunchedEffect(panelOpen.value) {
        if (wasOpen.value && !panelOpen.value) {
            requestFocusWithRetry(origin)
        }
        wasOpen.value = panelOpen.value
    }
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
