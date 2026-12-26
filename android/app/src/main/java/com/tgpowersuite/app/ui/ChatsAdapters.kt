package com.tgpowersuite.app.ui

import android.graphics.Bitmap
import android.graphics.Outline
import android.graphics.drawable.GradientDrawable
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.view.ViewOutlineProvider
import android.widget.LinearLayout
import android.widget.TextView
import androidx.recyclerview.widget.DiffUtil
import androidx.recyclerview.widget.ListAdapter
import androidx.recyclerview.widget.RecyclerView
import com.tgpowersuite.app.R
import com.tgpowersuite.app.core.CoreDialog
import com.tgpowersuite.app.core.CoreForumTopic
import com.tgpowersuite.app.databinding.ItemDialogBinding
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch

class DialogAdapter(
    private val onClick: (CoreDialog) -> Unit,
    private val onTopicClick: ((CoreDialog, CoreForumTopic?) -> Unit)? = null,
    private val loadTopics: (suspend (Long) -> List<CoreForumTopic>)? = null,
    private val loadAvatar: (suspend (CoreDialog) -> Bitmap?)? = null,
    private val scope: CoroutineScope? = null,
    private val selectedChatId: Long? = null,
    private val selectedTopicId: Int? = null,
) : ListAdapter<CoreDialog, DialogAdapter.ViewHolder>(DIFF) {

    private data class CachedAvatar(val photoId: String?, val bitmap: Bitmap)

    private val expandedForumIds = mutableSetOf<Long>()
    private val loadingForumIds = mutableSetOf<Long>()
    private val topicsCache = mutableMapOf<Long, List<CoreForumTopic>>()
    private val avatarCache = mutableMapOf<Long, CachedAvatar>()
    private val loadingAvatarKeys = mutableSetOf<String>()

    fun invalidateCachesForRefresh() {
        avatarCache.clear()
        topicsCache.clear()
        loadingAvatarKeys.clear()
        loadingForumIds.clear()
        notifyDataSetChanged()
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): ViewHolder {
        val binding = ItemDialogBinding.inflate(LayoutInflater.from(parent.context), parent, false)
        return ViewHolder(binding)
    }

    override fun onBindViewHolder(holder: ViewHolder, position: Int) {
        holder.bind(getItem(position))
    }

    inner class ViewHolder(
        private val binding: ItemDialogBinding,
    ) : RecyclerView.ViewHolder(binding.root) {

        init {
            binding.ivDialogAvatar.outlineProvider = object : ViewOutlineProvider() {
                override fun getOutline(view: View, outline: Outline) {
                    outline.setOval(0, 0, view.width, view.height)
                }
            }
            binding.ivDialogAvatar.clipToOutline = true
        }

        fun bind(dialog: CoreDialog) {
            val ctx = binding.root.context
            binding.tvDialogTitle.text = dialog.title
            binding.tvDialogInitials.text = if (dialog.kind == MainSessionViewModel.KIND_SAVED_MESSAGES) {
                "SM"
            } else {
                UiFormatters.initialsFor(dialog.title)
            }

            val density = ctx.resources.displayMetrics.density
            val strokePx = (1.25f * density).toInt().coerceAtLeast(1)
            val (bgColor, strokeColor, textColor, kindLabel) = when (dialog.kind) {
                MainSessionViewModel.KIND_SAVED_MESSAGES -> {
                    val accent = ThemeManager.color(ctx, R.attr.suiteAccentPrimary)
                    QuadColors(
                        ThemeManager.color(ctx, R.attr.suiteAccentPrimaryContainer),
                        accent,
                        accent,
                        "Saved Messages",
                    )
                }
                "channel" -> {
                    val accent = ThemeManager.color(ctx, R.attr.suiteAccentSecondary)
                    QuadColors(
                        ThemeManager.color(ctx, R.attr.suiteAccentSecondaryContainer),
                        accent,
                        accent,
                        "Channel",
                    )
                }
                "group" -> {
                    val accent = ThemeManager.color(ctx, R.attr.suiteAccentTertiary)
                    QuadColors(
                        ThemeManager.withAlpha(accent, 0.18f),
                        accent,
                        accent,
                        if (dialog.isForum) "Forum" else "Group",
                    )
                }
                else -> QuadColors(
                    ThemeManager.color(ctx, R.attr.suiteSurfaceVariant),
                    ThemeManager.color(ctx, R.attr.suiteOutline),
                    ThemeManager.color(ctx, R.attr.suiteTextPrimary),
                    "Direct Chat",
                )
            }

            (binding.tvDialogInitials.background?.mutate() as? GradientDrawable)?.let { circle ->
                circle.setColor(bgColor)
                circle.setStroke(strokePx, strokeColor)
                binding.tvDialogInitials.background = circle
            }
            binding.tvDialogInitials.setTextColor(textColor)

            bindAvatar(dialog)

            val subtitle = buildString {
                append(kindLabel)
                if (!dialog.username.isNullOrBlank()) {
                    append(" • @").append(dialog.username)
                }
            }
            binding.tvDialogSubtitle.text = subtitle

            if (dialog.unreadCount > 0) {
                binding.tvDialogUnread.visibility = View.VISIBLE
                binding.tvDialogUnread.text = dialog.unreadCount.toString()
            } else {
                binding.tvDialogUnread.visibility = View.GONE
            }

            bindForumTopics(dialog, density)

            binding.root.setOnClickListener { onClick(dialog) }
        }

        private fun bindAvatar(dialog: CoreDialog) {
            val avatarKey = "${dialog.chatId}:${dialog.photoId.orEmpty()}"
            binding.ivDialogAvatar.tag = avatarKey

            val cached = avatarCache[dialog.chatId]
            val cachedMatches = cached != null && (dialog.photoId.isNullOrBlank() || cached.photoId == dialog.photoId)
            if (cached != null && !cachedMatches) {
                avatarCache.remove(dialog.chatId)
            }

            if (cachedMatches && cached != null) {
                binding.ivDialogAvatar.setImageBitmap(cached.bitmap)
                binding.ivDialogAvatar.visibility = View.VISIBLE
                binding.tvDialogInitials.visibility = View.INVISIBLE
                return
            }

            binding.ivDialogAvatar.setImageDrawable(null)
            binding.ivDialogAvatar.visibility = View.GONE
            binding.tvDialogInitials.visibility = View.VISIBLE

            val fetcher = loadAvatar
            val coroutineScope = scope
            if (fetcher == null || coroutineScope == null || dialog.chatId == 0L) return
            if (!loadingAvatarKeys.add(avatarKey)) return

            coroutineScope.launch {
                val bmp = runCatching { fetcher(dialog) }.getOrNull()
                loadingAvatarKeys.remove(avatarKey)
                if (bmp != null) {
                    avatarCache[dialog.chatId] = CachedAvatar(dialog.photoId, bmp)
                    if (binding.ivDialogAvatar.tag == avatarKey) {
                        binding.ivDialogAvatar.setImageBitmap(bmp)
                        binding.ivDialogAvatar.visibility = View.VISIBLE
                        binding.tvDialogInitials.visibility = View.INVISIBLE
                    }
                }
            }
        }

        private fun bindForumTopics(dialog: CoreDialog, density: Float) {
            val canExpandTopics = dialog.isForum && loadTopics != null && scope != null
            if (!canExpandTopics) {
                binding.btnDialogForumToggle.visibility = View.GONE
                binding.layoutDialogTopics.visibility = View.GONE
                binding.layoutDialogTopics.removeAllViews()
                return
            }

            val isExpanded = dialog.chatId in expandedForumIds
            binding.btnDialogForumToggle.visibility = View.VISIBLE
            binding.btnDialogForumToggle.text = if (isExpanded) "▾" else "▸"
            binding.btnDialogForumToggle.setOnClickListener {
                toggleForumExpanded(dialog)
            }

            val container = binding.layoutDialogTopics
            container.removeAllViews()
            if (!isExpanded) {
                container.visibility = View.GONE
                return
            }

            container.visibility = View.VISIBLE
            val ctx = binding.root.context
            val outlineColor = ThemeManager.color(ctx, R.attr.suiteOutline)
            val secondaryText = ThemeManager.color(ctx, R.attr.suiteTextSecondary)
            val primaryText = ThemeManager.color(ctx, R.attr.suiteTextPrimary)
            val accentColor = ThemeManager.color(ctx, R.attr.suiteAccentPrimary)
            val accentBg = ThemeManager.color(ctx, R.attr.suiteAccentPrimaryContainer)

            val listWrapper = LinearLayout(ctx).apply {
                orientation = LinearLayout.HORIZONTAL
                layoutParams = LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT,
                )
            }

            val guideLine = View(ctx).apply {
                setBackgroundColor(ThemeManager.withAlpha(outlineColor, 0.7f))
                layoutParams = LinearLayout.LayoutParams(
                    (1.5f * density).toInt().coerceAtLeast(1),
                    ViewGroup.LayoutParams.MATCH_PARENT,
                ).apply {
                    marginEnd = (10f * density).toInt()
                }
            }
            listWrapper.addView(guideLine)

            val rowsColumn = LinearLayout(ctx).apply {
                orientation = LinearLayout.VERTICAL
                layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
            }

            fun addTopicRow(
                label: String,
                unreadCount: Int,
                active: Boolean,
                onRowClick: () -> Unit,
            ) {
                val row = LinearLayout(ctx).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    isClickable = true
                    isFocusable = true
                    val padH = (8f * density).toInt()
                    val padV = (7f * density).toInt()
                    setPadding(padH, padV, padH, padV)
                    val outValue = TypedValue()
                    ctx.theme.resolveAttribute(android.R.attr.selectableItemBackground, outValue, true)
                    if (active) {
                        background = GradientDrawable().apply {
                            cornerRadius = 8f * density
                            setColor(accentBg)
                        }
                    } else if (outValue.resourceId != 0) {
                        setBackgroundResource(outValue.resourceId)
                    }
                    layoutParams = LinearLayout.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        ViewGroup.LayoutParams.WRAP_CONTENT,
                    ).apply {
                        bottomMargin = (2f * density).toInt()
                    }
                    setOnClickListener { onRowClick() }
                }

                val prefix = TextView(ctx).apply {
                    text = "#"
                    textSize = 12f
                    setTextColor(if (active) accentColor else secondaryText)
                    setPadding(0, 0, (6f * density).toInt(), 0)
                }
                row.addView(prefix)

                val titleTv = TextView(ctx).apply {
                    text = label
                    textSize = 12.5f
                    maxLines = 1
                    ellipsize = TextUtils.TruncateAt.END
                    setTextColor(if (active) accentColor else primaryText)
                    layoutParams = LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
                }
                row.addView(titleTv)

                if (unreadCount > 0) {
                    val badge = TextView(ctx).apply {
                        text = unreadCount.toString()
                        textSize = 10.5f
                        setTextColor(accentColor)
                        setBackgroundResource(R.drawable.bg_pill_badge)
                        val bh = (6f * density).toInt()
                        val bv = (2f * density).toInt()
                        setPadding(bh, bv, bh, bv)
                    }
                    row.addView(badge)
                }
                rowsColumn.addView(row)
            }

            if (dialog.chatId in loadingForumIds) {
                val loadingTv = TextView(ctx).apply {
                    text = "Loading topics…"
                    textSize = 12f
                    setTextColor(secondaryText)
                    setPadding((8f * density).toInt(), (6f * density).toInt(), (8f * density).toInt(), (6f * density).toInt())
                }
                rowsColumn.addView(loadingTv)
            } else {
                val isChatSelected = selectedChatId == dialog.chatId
                addTopicRow(
                    label = "All Topics",
                    unreadCount = 0,
                    active = isChatSelected && selectedTopicId == null,
                ) {
                    onTopicClick?.invoke(dialog, null) ?: onClick(dialog)
                }
                val cachedTopics = topicsCache[dialog.chatId].orEmpty()
                for (topic in cachedTopics) {
                    addTopicRow(
                        label = topic.title,
                        unreadCount = topic.unreadCount,
                        active = isChatSelected && selectedTopicId == topic.id,
                    ) {
                        onTopicClick?.invoke(dialog, topic) ?: onClick(dialog)
                    }
                }
            }

            listWrapper.addView(rowsColumn)
            container.addView(listWrapper)
        }

        private fun toggleForumExpanded(dialog: CoreDialog) {
            val chatId = dialog.chatId
            val pos = bindingAdapterPosition
            if (chatId in expandedForumIds) {
                expandedForumIds.remove(chatId)
                if (pos != RecyclerView.NO_POSITION) notifyItemChanged(pos)
                return
            }
            expandedForumIds.add(chatId)
            val fetcher = loadTopics
            val coroutineScope = scope
            if (fetcher != null && coroutineScope != null && !topicsCache.containsKey(chatId) && loadingForumIds.add(chatId)) {
                if (pos != RecyclerView.NO_POSITION) notifyItemChanged(pos)
                coroutineScope.launch {
                    val fetched = runCatching { fetcher(chatId) }.getOrDefault(emptyList())
                    loadingForumIds.remove(chatId)
                    topicsCache[chatId] = fetched
                    val idx = currentList.indexOfFirst { it.chatId == chatId }
                    if (idx >= 0) notifyItemChanged(idx)
                }
            } else {
                if (pos != RecyclerView.NO_POSITION) notifyItemChanged(pos)
            }
        }
    }

    private data class QuadColors(
        val bgColor: Int,
        val strokeColor: Int,
        val textColor: Int,
        val kindLabel: String,
    )

    private companion object {
        val DIFF = object : DiffUtil.ItemCallback<CoreDialog>() {
            override fun areItemsTheSame(oldItem: CoreDialog, newItem: CoreDialog): Boolean =
                oldItem.chatId == newItem.chatId && oldItem.kind == newItem.kind

            override fun areContentsTheSame(oldItem: CoreDialog, newItem: CoreDialog): Boolean =
                oldItem == newItem
        }
    }
}
