package com.tgpowersuite.app.tv.player

import android.app.Dialog
import android.content.Context
import android.graphics.Color
import android.graphics.drawable.ColorDrawable
import android.os.Bundle
import android.util.DisplayMetrics
import android.view.KeyEvent
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.view.ViewTreeObserver
import android.view.Window
import android.widget.TextView
import androidx.core.content.ContextCompat
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.tgpowersuite.app.R
import kotlin.math.min

/**
 * mpvNova-inspired wide TV picker dialog styled in Cyber Emerald (#081012 / #101D20 / #65EBD4).
 */
class PickerDialog(
    context: Context,
    private val titleText: String,
    private val subtitleText: String? = null,
    private val choices: List<PickerChoice>,
    private val onChoiceSelected: (PickerChoice) -> Unit,
    private val onUserInteraction: (() -> Unit)? = null
) : Dialog(context) {

    private var heightCapTarget: RecyclerView? = null
    private var heightCapListener: ViewTreeObserver.OnGlobalLayoutListener? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        requestWindowFeature(Window.FEATURE_NO_TITLE)
        setContentView(R.layout.dialog_mpv_nova_picker)

        window?.apply {
            setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
            val dm: DisplayMetrics = context.resources.displayMetrics
            val maxWidthPx = (560f * dm.density).toInt()
            val targetWidth = min((dm.widthPixels * 0.44f).toInt(), maxWidthPx)
            setLayout(targetWidth.coerceAtLeast((360f * dm.density).toInt()), ViewGroup.LayoutParams.WRAP_CONTENT)
        }

        val titleView = findViewById<TextView>(R.id.picker_title)
        val subtitleView = findViewById<TextView>(R.id.picker_subtitle)
        val listView = findViewById<RecyclerView>(R.id.picker_list)
        val emptyView = findViewById<TextView>(R.id.picker_empty)

        titleView.text = titleText
        if (!subtitleText.isNullOrBlank()) {
            subtitleView.text = subtitleText
            subtitleView.visibility = View.VISIBLE
        } else {
            subtitleView.visibility = View.GONE
        }

        if (choices.isEmpty()) {
            listView.visibility = View.GONE
            emptyView.visibility = View.VISIBLE
            return
        }

        listView.visibility = View.VISIBLE
        emptyView.visibility = View.GONE

        val dm = context.resources.displayMetrics
        val maxHeightPx = min((dm.heightPixels * 0.62f).toInt(), (420f * dm.density).toInt())
        heightCapTarget = listView
        val listener = object : ViewTreeObserver.OnGlobalLayoutListener {
            override fun onGlobalLayout() {
                if (listView.height > maxHeightPx) {
                    val lp = listView.layoutParams
                    lp.height = maxHeightPx
                    listView.layoutParams = lp
                    removeHeightCapListener()
                }
            }
        }
        heightCapListener = listener
        listView.viewTreeObserver.addOnGlobalLayoutListener(listener)

        val layoutManager = LinearLayoutManager(context)
        listView.layoutManager = layoutManager

        val selectedIndex = choices.indexOfFirst { it.isSelected }.coerceAtLeast(0)
        listView.adapter = ChoiceAdapter(choices) { choice ->
            onUserInteraction?.invoke()
            dismiss()
            onChoiceSelected(choice)
        }

        listView.post {
            layoutManager.scrollToPosition(selectedIndex)
            listView.findViewHolderForAdapterPosition(selectedIndex)?.itemView?.requestFocus()
                ?: listView.getChildAt(0)?.requestFocus()
        }
    }

    private fun removeHeightCapListener() {
        val listener = heightCapListener ?: return
        val target = heightCapTarget
        if (target != null && target.viewTreeObserver.isAlive) {
            target.viewTreeObserver.removeOnGlobalLayoutListener(listener)
        }
        heightCapListener = null
        heightCapTarget = null
    }

    override fun onStop() {
        removeHeightCapListener()
        super.onStop()
    }

    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        onUserInteraction?.invoke()
        return super.dispatchKeyEvent(event)
    }

    private class ChoiceAdapter(
        private val items: List<PickerChoice>,
        private val onClick: (PickerChoice) -> Unit
    ) : RecyclerView.Adapter<ChoiceAdapter.VH>() {

        class VH(view: View) : RecyclerView.ViewHolder(view) {
            val check: TextView = view.findViewById(R.id.choice_check)
            val label: TextView = view.findViewById(R.id.choice_label)
            val detail: TextView = view.findViewById(R.id.choice_detail)
        }

        override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): VH {
            val v = LayoutInflater.from(parent.context)
                .inflate(R.layout.item_mpv_nova_choice, parent, false)
            return VH(v)
        }

        override fun getItemCount(): Int = items.size

        override fun onBindViewHolder(holder: VH, position: Int) {
            val item = items[position]
            val ctx = holder.itemView.context

            holder.label.text = item.label
            holder.check.text = if (item.isSelected) "●" else "○"
            holder.check.setTextColor(
                ContextCompat.getColor(
                    ctx,
                    if (item.isSelected) R.color.mpv_nova_accent_bright else R.color.mpv_nova_text_muted
                )
            )
            holder.label.setTextColor(
                ContextCompat.getColor(
                    ctx,
                    if (item.isSelected) R.color.mpv_nova_accent_bright else R.color.mpv_nova_text_primary
                )
            )

            if (item.detail.isNotBlank()) {
                holder.detail.text = item.detail
                holder.detail.visibility = View.VISIBLE
            } else {
                holder.detail.visibility = View.GONE
            }

            holder.itemView.isSelected = item.isSelected
            holder.itemView.setOnClickListener { onClick(item) }
        }
    }
}
