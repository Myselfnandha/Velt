package com.tgpowersuite.app.tv.ui.screens

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.Image
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.Send
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.FilterList
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.zIndex
import com.tgpowersuite.app.tv.ui.components.TvActiveTopicBar
import com.tgpowersuite.app.tv.ui.components.TvBadge
import com.tgpowersuite.app.tv.ui.components.TvDpadTextField
import com.tgpowersuite.app.tv.ui.components.TvIconButton
import com.tgpowersuite.app.tv.ui.components.TvPrimaryButton
import com.tgpowersuite.app.tv.ui.components.TvSurfaceCard
import com.tgpowersuite.app.tv.ui.components.TvTopicSelectorPane
import com.tgpowersuite.app.tv.ui.components.tvFocusCard
import com.tgpowersuite.app.tv.ui.models.TvChatCategory
import com.tgpowersuite.app.tv.ui.models.TvChatMsgItem
import com.tgpowersuite.app.tv.ui.models.TvDialogItem
import com.tgpowersuite.app.tv.ui.models.TvForumTopicItem
import com.tgpowersuite.app.tv.ui.theme.LocalTPotPalette
import com.tgpowersuite.app.tv.ui.theme.TvTokens
import java.util.Locale

enum class TvChatFilter(val label: String) {
    ALL("All"),
    CHANNELS("Channels"),
    CHATS("Chats"),
    GROUPS("Groups"),
    BOTS("Bots"),
    SAVED("Saved"),
}

@Composable
fun TvChatsContent(
    dialogs: List<TvDialogItem>,
    selectedDialog: TvDialogItem?,
    messages: List<TvChatMsgItem>,
    loadingDialogs: Boolean,
    loadingMessages: Boolean,
    onRefreshDialogs: () -> Unit,
    onSelectDialog: (TvDialogItem) -> Unit,
    onSendMessage: (Long, String) -> Unit,
    selfUserId: Long? = null,
    topics: List<TvForumTopicItem> = emptyList(),
    selectedTopic: TvForumTopicItem? = null,
    showTopicPicker: Boolean = false,
    loadingTopics: Boolean = false,
    onSelectTopic: (TvForumTopicItem?) -> Unit = {},
    onBackToTopics: () -> Unit = {},
    chatPhotoProvider: @Composable (Long) -> ImageBitmap? = { null },
    onBackToChats: () -> Unit = {},
) {
    val p = LocalTPotPalette.current
    var searchQuery by remember { mutableStateOf("") }
    var searchExpanded by remember { mutableStateOf(false) }
    var category by remember { mutableStateOf(TvChatCategory.ALL) }
    var categoryMenuOpen by remember { mutableStateOf(false) }
    var composerText by remember(selectedDialog?.chatId, selectedTopic?.id) { mutableStateOf("") }

    LocalTvBackHandler.current(selectedDialog?.isForum == true && topics.isNotEmpty() && !showTopicPicker) {
        onBackToTopics()
    }

    val filteredDialogs = remember(dialogs, searchQuery, category) {
        val q = searchQuery.trim().lowercase(Locale.US)
        dialogs.filter { d ->
            val matchesQuery = q.isEmpty() ||
                d.title.lowercase(Locale.US).contains(q) ||
                (d.username?.lowercase(Locale.US)?.contains(q) == true)
            matchesQuery && d.matchesCategory(category)
        }
    }

    Row(modifier = Modifier.fillMaxSize().background(p.bgRoot)) {
        Column(
            modifier = Modifier
                .weight(TvTokens.DockWidthFraction)
                .fillMaxHeight()
                .focusGroup()
                .background(p.bgSurface)
                .padding(horizontal = 14.dp, vertical = 14.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            if (showTopicPicker && selectedDialog != null && selectedDialog.isSupergroup) {
                TvTopicSelectorPane(
                    topics = topics,
                    selectedTopic = selectedTopic,
                    loading = loadingTopics,
                    onSelectTopic = onSelectTopic,
                    headerSubtitle = selectedDialog.title,
                    onBackToChats = onBackToChats,
                    modifier = Modifier.fillMaxSize(),
                )
            } else {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = "Chats (${dialogs.size})",
                        color = p.textPrimary,
                        fontSize = 18.sp,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                    )
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(4.dp),
                    ) {
                        TvIconButton(
                            icon = if (searchExpanded) Icons.Rounded.Close else Icons.Rounded.Search,
                            contentDescription = "Search chats",
                            onClick = {
                                if (searchExpanded) searchQuery = ""
                                searchExpanded = !searchExpanded
                            },
                            compact = true,
                        )
                        Box {
                            TvIconButton(
                                icon = Icons.Rounded.FilterList,
                                contentDescription = "Filter category",
                                onClick = { categoryMenuOpen = true },
                                compact = true,
                            )
                            DropdownMenu(
                                expanded = categoryMenuOpen,
                                onDismissRequest = { categoryMenuOpen = false },
                                modifier = Modifier
                                    .background(p.bgSurface)
                                    .border(1.dp, p.borderSubtle, RoundedCornerShape(12.dp)),
                            ) {
                                TvChatCategory.entries.forEach { cat ->
                                    val active = category == cat
                                    DropdownMenuItem(
                                        text = {
                                            Row(
                                                verticalAlignment = Alignment.CenterVertically,
                                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                                            ) {
                                                Text(
                                                    text = cat.label,
                                                    color = if (active) p.accentBright else p.textPrimary,
                                                    fontSize = 13.sp,
                                                    fontWeight = if (active) FontWeight.Bold else FontWeight.Medium,
                                                )
                                                if (active) {
                                                    Icon(
                                                        imageVector = Icons.Rounded.Check,
                                                        contentDescription = null,
                                                        tint = p.accentBright,
                                                        modifier = Modifier.size(14.dp),
                                                    )
                                                }
                                            }
                                        },
                                        onClick = {
                                            category = cat
                                            categoryMenuOpen = false
                                        },
                                    )
                                }
                            }
                        }
                        TvIconButton(
                            icon = Icons.Rounded.Refresh,
                            contentDescription = "Refresh chats",
                            onClick = onRefreshDialogs,
                            compact = true,
                            loading = loadingDialogs,
                        )
                    }
                }

                AnimatedVisibility(visible = searchExpanded) {
                    TvDpadTextField(
                        value = searchQuery,
                        onValueChange = { searchQuery = it },
                        label = "Search chats or @user",
                    )
                }

                if (category != TvChatCategory.ALL) {
                    Text(
                        text = category.label,
                        color = p.accentBright,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.padding(horizontal = 4.dp),
                    )
                }

                if (loadingDialogs && dialogs.isEmpty()) {
                    Box(modifier = Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
                        CircularProgressIndicator(color = p.accent)
                    }
                } else if (filteredDialogs.isEmpty()) {
                    Box(modifier = Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
                        Text("No matching chats", color = p.textMuted, fontSize = 12.sp)
                    }
                } else {
                    LazyColumn(
                        modifier = Modifier.weight(1f).fillMaxWidth(),
                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 8.dp),
                        verticalArrangement = Arrangement.spacedBy(4.dp),
                    ) {
                        items(filteredDialogs, key = { it.chatId }) { dlg ->
                            val isSelected = selectedDialog?.chatId == dlg.chatId
                            val interaction = remember { MutableInteractionSource() }
                            val focused by interaction.collectIsFocusedAsState()
                            val avatarLabel = remember(dlg.title) {
                                dlg.title.trim().firstOrNull()?.uppercaseChar()?.toString() ?: "#"
                            }
                            val badgeColor = remember(dlg.chatId) {
                                val palette = listOf(
                                    Color(0xFF0EA5E9), Color(0xFF10B981), Color(0xFF8B5CF6), Color(0xFFF59E0B),
                                    Color(0xFFEF4444), Color(0xFF06B6D4), Color(0xFFEC4899), Color(0xFF14B8A6),
                                )
                                palette[((dlg.chatId % palette.size) + palette.size).toInt() % palette.size]
                            }
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .tvFocusCard(
                                        focused = focused,
                                        shape = RoundedCornerShape(12.dp),
                                        scaleFactor = TvTokens.FocusScale,
                                        elevation = 0.dp,
                                    )
                                    .background(
                                        if (isSelected) p.accentDim else Color.Transparent,
                                        RoundedCornerShape(12.dp),
                                    )
                                    .clickable(interactionSource = interaction, indication = null) {
                                        onSelectDialog(dlg)
                                    }
                                    .padding(horizontal = 10.dp, vertical = 8.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(12.dp),
                            ) {
                                val chatPhoto = chatPhotoProvider(dlg.chatId)
                                Box(
                                    modifier = Modifier
                                        .size(TvTokens.AvatarSizeMedium)
                                        .clip(CircleShape)
                                        .background(badgeColor),
                                    contentAlignment = Alignment.Center,
                                ) {
                                    if (chatPhoto != null) {
                                        Image(
                                            bitmap = chatPhoto,
                                            contentDescription = dlg.title,
                                            contentScale = ContentScale.Crop,
                                            modifier = Modifier.fillMaxSize(),
                                        )
                                    } else {
                                        Text(
                                            text = avatarLabel,
                                            color = Color.White,
                                            fontSize = 14.sp,
                                            fontWeight = FontWeight.Bold,
                                        )
                                    }
                                }
                                Text(
                                    text = dlg.title,
                                    color = if (isSelected) p.textPrimary else p.textSecondary,
                                    fontSize = 14.sp,
                                    fontWeight = if (isSelected || dlg.hasUnread) FontWeight.SemiBold else FontWeight.Medium,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                    modifier = Modifier.weight(1f),
                                )
                                if (dlg.hasUnread) {
                                    Box(
                                        modifier = Modifier
                                            .clip(RoundedCornerShape(999.dp))
                                            .background(p.accentBlue)
                                            .padding(horizontal = 8.dp, vertical = 2.dp),
                                    ) {
                                        Text(
                                            text = dlg.unreadCount.toString(),
                                            color = Color.White,
                                            fontSize = 11.sp,
                                            fontWeight = FontWeight.Bold,
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        Box(modifier = Modifier.width(1.dp).fillMaxHeight().background(p.borderSubtle))

        Column(
            modifier = Modifier
                .weight(TvTokens.GridWidthFraction)
                .fillMaxHeight()
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            if (selectedDialog == null) {
                Box(modifier = Modifier.fillMaxSize())
            } else {
                Column {
                    Text(selectedDialog.title, color = p.textPrimary, fontSize = 17.sp, fontWeight = FontWeight.Bold)
                    Text(
                        selectedDialog.username?.let { "@$it" } ?: selectedDialog.kind,
                        color = p.accent,
                        fontSize = 12.sp,
                        fontFamily = FontFamily.Monospace,
                    )
                }

                if (selectedDialog.isForum && topics.isNotEmpty() && !showTopicPicker) {
                    TvActiveTopicBar(
                        selectedTopic = selectedTopic,
                        onBackToTopics = onBackToTopics,
                    )
                }

                Box(
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(TvTokens.CardRadius))
                        .background(p.bgSurface)
                        .border(1.dp, p.borderSubtle, RoundedCornerShape(TvTokens.CardRadius))
                        .padding(14.dp),
                ) {
                    if (loadingMessages) {
                        CircularProgressIndicator(color = p.accent, modifier = Modifier.align(Alignment.Center))
                    } else if (messages.isEmpty()) {
                        Text(
                            "No messages available",
                            color = p.textSecondary,
                            modifier = Modifier.align(Alignment.Center),
                        )
                    } else {
                        LazyColumn(
                            contentPadding = PaddingValues(horizontal = 10.dp, vertical = 8.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp),
                            reverseLayout = true,
                        ) {
                            items(messages, key = { it.messageId }) { msg ->
                                var reading by remember { mutableStateOf(false) }
                                TvSurfaceCard(
                                    cornerRadius = TvTokens.CardRadiusSmall,
                                    selected = false,
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .tvFocusCard(
                                            focused = reading,
                                            shape = RoundedCornerShape(TvTokens.CardRadiusSmall),
                                            scaleFactor = 1.0f,
                                            elevation = 0.dp,
                                        )
                                        .onFocusChanged { reading = it.isFocused }
                                        .focusable(),
                                ) {
                                    Column(
                                        modifier = Modifier.fillMaxWidth().padding(12.dp),
                                        verticalArrangement = Arrangement.spacedBy(4.dp),
                                    ) {
                                        if (!msg.mediaBadge.isNullOrBlank()) {
                                            TvBadge(text = msg.mediaBadge, bgColor = p.accentDim, textColor = p.accentBright)
                                        }
                                        if (msg.text.isNotBlank()) {
                                            Text(msg.text, color = p.textPrimary, fontSize = 13.sp)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    TvDpadTextField(
                        value = composerText,
                        onValueChange = { composerText = it },
                        label = if (selectedTopic != null) "Message #${selectedTopic.title}" else "Message ${selectedDialog.title}",
                        modifier = Modifier.weight(1f),
                    )
                    TvPrimaryButton(
                        label = "Send",
                        icon = Icons.AutoMirrored.Rounded.Send,
                        enabled = composerText.isNotBlank(),
                        onClick = {
                            val txt = composerText.trim()
                            if (txt.isNotEmpty()) {
                                onSendMessage(selectedDialog.chatId, txt)
                                composerText = ""
                            }
                        },
                    )
                }
            }
        }
    }
}
