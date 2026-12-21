package com.tgpowersuite.app.ui

import android.graphics.drawable.GradientDrawable
import android.text.method.LinkMovementMethod
import android.text.util.Linkify
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import androidx.recyclerview.widget.DiffUtil
import androidx.recyclerview.widget.ListAdapter
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.button.MaterialButton
import com.tgpowersuite.app.R
import com.tgpowersuite.app.core.CoreDialog
import com.tgpowersuite.app.core.CoreMedia
import com.tgpowersuite.app.core.CoreMessage
import com.tgpowersuite.app.databinding.ItemChatMessageBinding
import com.tgpowersuite.app.databinding.ItemDialogBinding
import kotlinx.coroutines.CoroutineScope

class DialogAdapter(
    private val onClick: (CoreDialog) -> Unit,
) : ListAdapter<CoreDialog, DialogAdapter.ViewHolder>(DIFF) {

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
                        "Group",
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

            binding.root.setOnClickListener { onClick(dialog) }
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
