package com.tgpowersuite.app.tv.ui.components

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.rounded.Forum
import androidx.compose.material.icons.rounded.Lock
import androidx.compose.material.icons.rounded.PushPin
import androidx.compose.material.icons.rounded.Tag
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.ripple
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.input.pointer.PointerIcon
import androidx.compose.ui.input.pointer.pointerHoverIcon
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.zIndex
import com.tgpowersuite.app.tv.ui.models.TvForumTopicItem
import com.tgpowersuite.app.tv.ui.theme.LocalTPotPalette
import com.tgpowersuite.app.tv.ui.theme.TvTokens
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale

@Composable
fun TvTopicSelectorPane(
    topics: List<TvForumTopicItem>,
    selectedTopic: TvForumTopicItem?,
    loading: Boolean,
    onSelectTopic: (TvForumTopicItem?) -> Unit,
    modifier: Modifier = Modifier,
    headerSubtitle: String = "Select Topic",
    initialFocusRequester: FocusRequester? = null,
    backFocusRequester: FocusRequester? = null,
    onBackToChats: (() -> Unit)? = null,
    onFocusHeader: (() -> Unit)? = null,
    onFocusRight: (() -> Boolean)? = null,
) {
    val p = LocalTPotPalette.current
    val totalUnread = remember(topics) { topics.sumOf { it.unreadCount.coerceAtLeast(0).toLong() } }
    val latestDateSec = remember(topics) { topics.maxOfOrNull { it.lastDateSec } ?: 0L }
    val fallbackFocusRequester = remember { FocusRequester() }
    val allTopicsFocusRequester = remember { FocusRequester() }
    val targetFocusRequester = initialFocusRequester ?: fallbackFocusRequester
    val listState = rememberLazyListState()
    val lastFocus = LocalTvLastFocus.current
    var didRequestInitialFocus by remember { mutableStateOf(false) }
    var paneHasFocus by remember { mutableStateOf(false) }

    LaunchedEffect(loading, topics.isNotEmpty(), selectedTopic?.id) {
        if (!didRequestInitialFocus && !paneHasFocus && topics.isNotEmpty()) {
            val selectedIndex = if (selectedTopic != null) {
                topics.indexOfFirst { it.id == selectedTopic.id }
            } else {
                -1
            }
            if (selectedIndex >= 0) {
                runCatching { listState.scrollToItem(selectedIndex + 1) }
            }
            val focused = requestFocusWithRetry(targetFocusRequester)
            val ok = if (!focused) {
                runCatching { listState.scrollToItem(0) }
                requestFocusWithRetry(allTopicsFocusRequester)
            } else {
                true
            }
            if (ok) didRequestInitialFocus = true
        } else if (!didRequestInitialFocus && !paneHasFocus && !loading && topics.isEmpty()) {
            requestFocusWithRetry(allTopicsFocusRequester)
        }
    }

    Column(
        modifier = modifier
            .fillMaxSize()
            .onFocusChanged { paneHasFocus = it.hasFocus }
            .focusGroup(),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 2.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(
                text = "Topics (${topics.size})",
                color = p.textPrimary,
                fontSize = 15.sp,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
            )
            Text(
                text = headerSubtitle,
                color = p.textMuted,
                fontSize = 11.sp,
                fontWeight = FontWeight.Medium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }

        if (loading && topics.isEmpty()) {
            Box(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(12.dp))
                    .background(p.bgSurface.copy(alpha = 0.6f))
                    .border(1.dp, p.borderSubtle, RoundedCornerShape(12.dp)),
                contentAlignment = Alignment.Center,
            ) {
                Column(
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    CircularProgressIndicator(
                        color = p.accent,
                        strokeWidth = 2.5.dp,
                        modifier = Modifier.size(28.dp),
                    )
                    Text(
                        text = "Loading topics...",
                        color = p.textSecondary,
                        fontSize = 13.sp,
                    )
                }
            }
        } else {
            LazyColumn(
                state = listState,
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth(),
                contentPadding = PaddingValues(horizontal = 10.dp, vertical = 8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                item(key = "all_topics") {
                    val isSelected = selectedTopic == null
                    TvTopicCard(
                        title = "All Topics",
                        metaText = when (topics.size) {
                            0 -> "All messages & media"
                            1 -> "1 topic"
                            else -> "${topics.size} topics"
                        },
                        dateText = formatTopicDate(latestDateSec),
                        unreadCount = totalUnread,
                        selected = isSelected,
                        icon = Icons.Rounded.Forum,
                        iconBgColor = p.accentDim,
                        iconTint = p.accentBright,
                        pinned = false,
                        closed = false,
                        modifier = Modifier
                            .onFocusChanged { if (it.isFocused) lastFocus?.remember(allTopicsFocusRequester) }
                            .onPreviewKeyEvent { ev ->
                                if (ev.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                                when {
                                    ev.key == Key.DirectionUp && onFocusHeader != null -> {
                                        onFocusHeader()
                                        true
                                    }
                                    ev.key == Key.DirectionRight && onFocusRight != null -> {
                                        onFocusRight()
                                    }
                                    else -> false
                                }
                            }
                            .focusRequester(allTopicsFocusRequester)
                            .then(
                                if (isSelected || topics.isEmpty()) Modifier.focusRequester(targetFocusRequester)
                                else Modifier,
                            ),
                        onClick = { onSelectTopic(null) },
                    )
                }

                if (topics.isEmpty()) {
                    item(key = "empty_state") {
                        Box(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(top = 16.dp)
                                .clip(RoundedCornerShape(12.dp))
                                .background(p.bgSurface.copy(alpha = 0.5f))
                                .border(1.dp, p.borderSubtle, RoundedCornerShape(12.dp))
                                .padding(20.dp),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text(
                                text = "No individual topics found. Select \"All Topics\" above to browse everything.",
                                color = p.textSecondary,
                                fontSize = 13.sp,
                            )
                        }
                    }
                } else {
                    items(topics, key = { it.id }) { topic ->
                        val resolvedColor = remember(topic.iconColor, p.accent) {
                            topic.iconColor?.let { raw ->
                                Color(0xFF000000L or (raw.toLong() and 0xFFFFFFL))
                            } ?: p.accent
                        }
                        val meta = buildString {
                            if (topic.unreadCount > 0) {
                                append("${topic.unreadCount} unread")
                            } else if (topic.closed) {
                                append("Closed")
                            } else {
                                append("Topic #${topic.id}")
                            }
                        }
                        val isSelected = selectedTopic?.id == topic.id
                        val topicRowFocus = remember { FocusRequester() }
                        TvTopicCard(
                            title = topic.title,
                            metaText = meta,
                            dateText = formatTopicDate(topic.lastDateSec),
                            unreadCount = topic.unreadCount.toLong(),
                            selected = isSelected,
                            icon = if (topic.closed) Icons.Rounded.Lock else Icons.Rounded.Tag,
                            iconBgColor = resolvedColor.copy(alpha = 0.20f),
                            iconTint = resolvedColor,
                            pinned = topic.pinned,
                            closed = topic.closed,
                            modifier = Modifier
                                .focusRequester(topicRowFocus)
                                .onFocusChanged { if (it.isFocused) lastFocus?.remember(topicRowFocus) }
                                .onPreviewKeyEvent { ev ->
                                    if (ev.type == KeyEventType.KeyDown && ev.key == Key.DirectionRight && onFocusRight != null) {
                                        onFocusRight()
                                    } else {
                                        false
                                    }
                                }
                                .then(if (isSelected) Modifier.focusRequester(targetFocusRequester) else Modifier),
                            onClick = { onSelectTopic(topic) },
                        )
                    }
                }
            }
        }
    }
}

@Composable
fun TvActiveTopicBar(
    selectedTopic: TvForumTopicItem?,
    onBackToTopics: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val p = LocalTPotPalette.current
    val interactionSource = remember { MutableInteractionSource() }
    val focused by interactionSource.collectIsFocusedAsState()
    val topicColor = remember(selectedTopic?.iconColor, p.accent) {
        selectedTopic?.iconColor?.let { raw ->
            Color(0xFF000000L or (raw.toLong() and 0xFFFFFFL))
        } ?: p.accentBright
    }

    Row(
        modifier = modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(12.dp))
            .background(p.bgSurface)
            .border(1.dp, p.borderSubtle, RoundedCornerShape(12.dp))
            .padding(horizontal = 10.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        val backShape = RoundedCornerShape(8.dp)
        Row(
            modifier = Modifier
                .tvFocusCard(
                    focused = focused,
                    shape = backShape,
                    scaleFactor = TvTokens.FocusScale,
                    baseBorderWidth = TvTokens.BorderThin,
                    baseBorderColor = p.borderSubtle,
                    glowAlpha = 0.18f,
                )
                .clip(backShape)
                .background(p.bgSurfaceAlt)
                .pointerHoverIcon(PointerIcon.Hand)
                .clickable(
                    interactionSource = interactionSource,
                    indication = ripple(color = p.accentBright),
                    onClick = onBackToTopics,
                )
                .padding(horizontal = 10.dp, vertical = 5.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(5.dp),
        ) {
            Icon(
                imageVector = Icons.AutoMirrored.Rounded.ArrowBack,
                contentDescription = "Back to topics",
                tint = p.textPrimary,
                modifier = Modifier.size(15.dp),
            )
            Text(
                text = "Topics",
                color = p.textPrimary,
                fontSize = 12.sp,
                fontWeight = FontWeight.SemiBold,
            )
        }

        Box(
            modifier = Modifier
                .size(24.dp)
                .clip(RoundedCornerShape(7.dp))
                .background(topicColor.copy(alpha = 0.20f)),
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                imageVector = if (selectedTopic == null) Icons.Rounded.Forum else if (selectedTopic.closed) Icons.Rounded.Lock else Icons.Rounded.Tag,
                contentDescription = null,
                tint = topicColor,
                modifier = Modifier.size(14.dp),
            )
        }

        Text(
            text = selectedTopic?.title ?: "All Topics",
            color = p.textPrimary,
            fontSize = 13.sp,
            fontWeight = FontWeight.Bold,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f),
        )

        if (selectedTopic != null && selectedTopic.closed) {
            TvBadge(
                text = "CLOSED",
                bgColor = p.bgSurfaceAlt,
                textColor = p.textMuted,
            )
        }
    }
}

@Composable
private fun TvTopicCard(
    title: String,
    metaText: String,
    dateText: String,
    unreadCount: Long,
    selected: Boolean,
    icon: ImageVector,
    iconBgColor: Color,
    iconTint: Color,
    pinned: Boolean,
    closed: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val p = LocalTPotPalette.current
    val interactionSource = remember { MutableInteractionSource() }
    val focused by interactionSource.collectIsFocusedAsState()
    val pressed by interactionSource.collectIsPressedAsState()

    val shape = RoundedCornerShape(12.dp)
    val bgColor by animateColorAsState(
        targetValue = if (selected) {
            p.accent.copy(alpha = if (p.isDark) 0.10f else 0.08f).compositeOver(p.bgSurface)
        } else {
            p.bgSurface
        },
        label = "topicCardBg",
    )
    val baseBorderColor = if (selected) p.accent.copy(alpha = 0.78f) else p.borderSubtle
    val baseBorderWidth = if (selected) 1.5.dp else TvTokens.BorderThin

    Surface(
        modifier = modifier
            .fillMaxWidth()
            .tvFocusCard(
                focused = focused,
                pressed = pressed,
                shape = shape,
                scaleFactor = TvTokens.FocusScale,
                baseBorderWidth = baseBorderWidth,
                baseBorderColor = baseBorderColor,
                glowAlpha = 0.16f,
            )
            .clip(shape)
            .pointerHoverIcon(PointerIcon.Hand)
            .clickable(
                interactionSource = interactionSource,
                indication = ripple(color = p.accentBright),
                onClick = onClick,
            ),
        shape = shape,
        color = bgColor,
        border = null,
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 14.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Box(
                modifier = Modifier
                    .size(40.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .background(iconBgColor)
                    .border(1.dp, iconTint.copy(alpha = 0.30f), RoundedCornerShape(10.dp)),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = icon,
                    contentDescription = null,
                    tint = iconTint,
                    modifier = Modifier.size(20.dp),
                )
            }

            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(3.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Text(
                        text = title,
                        color = p.textPrimary,
                        fontSize = 14.sp,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false),
                    )
                    if (pinned) {
                        Icon(
                            imageVector = Icons.Rounded.PushPin,
                            contentDescription = "Pinned",
                            tint = p.accentBright,
                            modifier = Modifier.size(12.dp),
                        )
                    }
                    if (closed) {
                        TvBadge(
                            text = "LOCKED",
                            bgColor = p.bgSurfaceAlt,
                            textColor = p.textMuted,
                        )
                    }
                }

                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        text = metaText,
                        color = p.textMuted,
                        fontSize = 12.sp,
                        fontFamily = FontFamily.Monospace,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    if (dateText.isNotEmpty()) {
                        Text(
                            text = "·",
                            color = p.textMuted.copy(alpha = 0.6f),
                            fontSize = 12.sp,
                        )
                        Text(
                            text = dateText,
                            color = p.accentBright,
                            fontSize = 12.sp,
                            fontFamily = FontFamily.Monospace,
                            fontWeight = FontWeight.Medium,
                            maxLines = 1,
                        )
                    }
                }
            }

            if (unreadCount > 0L) {
                Spacer(modifier = Modifier.width(4.dp))
                Box(
                    modifier = Modifier
                        .height(22.dp)
                        .clip(RoundedCornerShape(999.dp))
                        .background(if (selected) p.accentBright else p.accent)
                        .padding(horizontal = 9.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = if (unreadCount > 999L) "999+" else unreadCount.toString(),
                        color = p.onAccent,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Bold,
                        fontFamily = FontFamily.Monospace,
                        maxLines = 1,
                    )
                }
            }
        }
    }
}

private val topicTimeFormatter = object : ThreadLocal<SimpleDateFormat>() {
    override fun initialValue(): SimpleDateFormat = SimpleDateFormat("HH:mm", Locale.US)
}
private val topicMonthDayFormatter = object : ThreadLocal<SimpleDateFormat>() {
    override fun initialValue(): SimpleDateFormat = SimpleDateFormat("MMM d", Locale.US)
}
private val topicFullDateFormatter = object : ThreadLocal<SimpleDateFormat>() {
    override fun initialValue(): SimpleDateFormat = SimpleDateFormat("MMM d, yyyy", Locale.US)
}

private fun formatTopicDate(epochSec: Long): String {
    if (epochSec <= 0L) return ""
    val now = Calendar.getInstance()
    val then = Calendar.getInstance().apply { timeInMillis = epochSec * 1000L }
    val sameYear = now.get(Calendar.YEAR) == then.get(Calendar.YEAR)
    val sameDay = sameYear && now.get(Calendar.DAY_OF_YEAR) == then.get(Calendar.DAY_OF_YEAR)
    val date = Date(epochSec * 1000L)
    if (sameDay) return topicTimeFormatter.get()?.format(date).orEmpty()
    val yesterday = (now.clone() as Calendar).apply { add(Calendar.DAY_OF_YEAR, -1) }
    val isYesterday = yesterday.get(Calendar.YEAR) == then.get(Calendar.YEAR) &&
        yesterday.get(Calendar.DAY_OF_YEAR) == then.get(Calendar.DAY_OF_YEAR)
    if (isYesterday) return "Yesterday"
    val formatter = if (sameYear) topicMonthDayFormatter else topicFullDateFormatter
    return formatter.get()?.format(date).orEmpty()
}
