package com.tgpowersuite.app.tv.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.Send
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.foundation.focusable
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.tgpowersuite.app.tv.ui.components.TvBadge
import com.tgpowersuite.app.tv.ui.components.TvDpadTextField
import com.tgpowersuite.app.tv.ui.components.TvFocusPill
import com.tgpowersuite.app.tv.ui.components.TvIconButton
import com.tgpowersuite.app.tv.ui.components.TvPrimaryButton
import com.tgpowersuite.app.tv.ui.components.TvSurfaceCard
import com.tgpowersuite.app.tv.ui.models.TvChatMsgItem
import com.tgpowersuite.app.tv.ui.models.TvDialogItem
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
) {
    val p = LocalTPotPalette.current
    var searchQuery by remember { mutableStateOf("") }
    var filter by remember { mutableStateOf(TvChatFilter.ALL) }
    var composerText by remember(selectedDialog?.chatId) { mutableStateOf("") }

    val filteredDialogs = remember(dialogs, searchQuery, filter) {
        val q = searchQuery.trim().lowercase(Locale.US)
        dialogs.filter { d ->
            val matchesQuery = q.isEmpty() || d.title.lowercase(Locale.US).contains(q) || (d.username?.lowercase(Locale.US)?.contains(q) == true)
            val matchesType = when (filter) {
                TvChatFilter.ALL -> true
                TvChatFilter.CHANNELS -> d.kind == "channel"
                TvChatFilter.CHATS -> d.kind == "user" || d.kind == "private"
                TvChatFilter.GROUPS -> d.kind == "group" || d.kind == "supergroup"
                TvChatFilter.BOTS -> d.kind == "bot"
                TvChatFilter.SAVED -> d.kind == "saved_messages" || d.kind == "saved" || (selfUserId != null && d.chatId == selfUserId)
            }
            matchesQuery && matchesType
        }
    }

    Row(modifier = Modifier.fillMaxSize().background(p.bgRoot)) {
        Column(
            modifier = Modifier
                .width(280.dp)
                .fillMaxHeight()
                .background(p.bgSurface)
                .border(1.dp, p.borderSubtle)
                .padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Chats", color = p.textPrimary, fontSize = 14.sp, fontWeight = FontWeight.Bold)
                    TvBadge(dialogs.size.toString(), p.accentDim, p.accentBright)
                }
                TvIconButton(
                    icon = Icons.Rounded.Refresh,
                    contentDescription = "Refresh chats",
                    onClick = onRefreshDialogs,
                    compact = true,
                    loading = loadingDialogs,
                )
            }

            TvDpadTextField(value = searchQuery, onValueChange = { searchQuery = it }, label = "Search chats or @user")

            LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                items(TvChatFilter.entries) { f ->
                    TvFocusPill(label = f.label, selected = filter == f, onClick = { filter = f })
                }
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
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    items(filteredDialogs, key = { it.chatId }) { dlg ->
                        TvSurfaceCard(
                            selected = selectedDialog?.chatId == dlg.chatId,
                            onClick = { onSelectDialog(dlg) },
                            cornerRadius = TvTokens.CardRadiusSmall,
                        ) {
                            Row(
                                modifier = Modifier.fillMaxWidth().padding(11.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.SpaceBetween,
                            ) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(dlg.title, color = p.textPrimary, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                    Text(dlg.username?.let { "@$it" } ?: dlg.kind, color = p.textMuted, fontSize = 11.sp, fontFamily = FontFamily.Monospace)
                                }
                                if (dlg.unreadCount > 0) {
                                    TvBadge(dlg.unreadCount.toString(), p.accentBlue, Color.White)
                                }
                            }
                        }
                    }
                }
            }
        }

        Column(modifier = Modifier.weight(1f).fillMaxHeight().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Column {
                Text(selectedDialog?.title ?: "Select a chat", color = p.textPrimary, fontSize = 17.sp, fontWeight = FontWeight.Bold)
                Text(selectedDialog?.username?.let { "@$it" } ?: selectedDialog?.kind.orEmpty(), color = p.accent, fontSize = 12.sp, fontFamily = FontFamily.Monospace)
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
                    Text(if (selectedDialog == null) "Choose a conversation" else "No messages available",
                        color = p.textSecondary, modifier = Modifier.align(Alignment.Center))
                } else {
                    LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp), reverseLayout = true) {
                        items(messages, key = { it.messageId }) { msg ->
                            var reading by remember { mutableStateOf(false) }
                            TvSurfaceCard(
                                cornerRadius = TvTokens.CardRadiusSmall,
                                selected = reading,
                                modifier = Modifier.fillMaxWidth().onFocusChanged { reading = it.isFocused }.focusable(),
                            ) {
                                Column(modifier = Modifier.fillMaxWidth().padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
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
                    label = "Message ${selectedDialog?.title.orEmpty()}",
                    modifier = Modifier.weight(1f),
                )
                TvPrimaryButton(
                    label = "Send",
                    icon = Icons.AutoMirrored.Rounded.Send,
                    enabled = selectedDialog != null && composerText.isNotBlank(),
                    onClick = {
                        val txt = composerText.trim()
                        val chatId = selectedDialog?.chatId ?: return@TvPrimaryButton
                        if (txt.isNotEmpty()) {
                            onSendMessage(chatId, txt)
                            composerText = ""
                        }
                    },
                )
            }
        }
    }
}
