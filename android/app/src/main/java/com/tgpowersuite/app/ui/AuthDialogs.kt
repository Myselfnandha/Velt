package com.tgpowersuite.app.ui

import android.content.Context
import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.net.Uri
import android.view.LayoutInflater
import android.view.View
import androidx.core.widget.doAfterTextChanged
import androidx.recyclerview.widget.LinearLayoutManager
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.google.zxing.BarcodeFormat
import com.google.zxing.EncodeHintType
import com.google.zxing.qrcode.QRCodeWriter
import com.tgpowersuite.app.R
import com.tgpowersuite.app.TgPowerApp
import com.tgpowersuite.app.core.CoreDialog
import com.tgpowersuite.app.core.CoreForumTopic
import com.tgpowersuite.app.core.QrLoginResponse
import com.tgpowersuite.app.data.AccountMetadata
import com.tgpowersuite.app.databinding.DialogApiCredentialsBinding
import com.tgpowersuite.app.databinding.DialogChatPickerBinding
import com.tgpowersuite.app.databinding.DialogSlotLoginBinding
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

object AuthDialogs {

    private const val QR_POLL_INTERVAL_MS = 2_000L

    private enum class LoginStep {
        QR,
        PHONE,
        OTP,
        TWO_FACTOR,
    }

    internal fun generateQrBitmap(content: String, sizePx: Int = 512): Bitmap {
        val hints = mapOf(EncodeHintType.MARGIN to 1)
        val matrix = QRCodeWriter().encode(content, BarcodeFormat.QR_CODE, sizePx, sizePx, hints)
        val pixels = IntArray(sizePx * sizePx)
        for (y in 0 until sizePx) {
            val rowOffset = y * sizePx
            for (x in 0 until sizePx) {
                pixels[rowOffset + x] = if (matrix.get(x, y)) Color.BLACK else Color.WHITE
            }
        }
        return Bitmap.createBitmap(sizePx, sizePx, Bitmap.Config.ARGB_8888).apply {
            setPixels(pixels, 0, sizePx, 0, 0, sizePx, sizePx)
        }
    }

    internal fun openTelegramDeepLink(context: Context, url: String, onError: (String) -> Unit) {
        val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url))
        runCatching { context.startActivity(intent) }.onFailure {
            onError("Telegram app is not installed on this device. Scan the QR code from another device instead.")
        }
    }

    fun showChatPickerDialog(
        context: Context,
        dialogs: List<CoreDialog>,
        title: String = "Select Chat or Channel",
        selectedChatId: Long? = null,
        selectedTopicId: Int? = null,
        onTopicSelected: ((CoreDialog, CoreForumTopic?) -> Unit)? = null,
        onSelected: (CoreDialog) -> Unit,
    ) {
        val binding = DialogChatPickerBinding.inflate(LayoutInflater.from(context))
        val pickerScope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
        var dialogRef: androidx.appcompat.app.AlertDialog? = null

        val adapter = DialogAdapter(
            onClick = { chosen ->
                onSelected(chosen)
                dialogRef?.dismiss()
            },
            onTopicClick = { chosen, topic ->
                if (onTopicSelected != null) {
                    onTopicSelected(chosen, topic)
                } else {
                    onSelected(chosen)
                }
                dialogRef?.dismiss()
            },
            loadTopics = { chatId ->
                withContext(Dispatchers.IO) {
                    val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrNull()
                        ?: return@withContext emptyList()
                    runCatching { api.getForumTopics(chatId = chatId, limit = 100) }
                        .getOrDefault(emptyList())
                }
            },
            loadAvatar = { dlg ->
                withContext(Dispatchers.IO) {
                    val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrNull()
                        ?: return@withContext null
                    val bytes = runCatching {
                        api.fetchChatPhotoBytes(chatId = dlg.chatId, photoId = dlg.photoId)
                    }.getOrNull() ?: return@withContext null
                    BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                }
            },
            scope = pickerScope,
            selectedChatId = selectedChatId,
            selectedTopicId = selectedTopicId,
        )

        binding.rvChatPicker.layoutManager = LinearLayoutManager(context)
        binding.rvChatPicker.adapter = adapter

        fun applyFilter(rawQuery: String) {
            val q = rawQuery.trim()
            val filtered = if (q.isEmpty()) {
                dialogs
            } else {
                dialogs.filter {
                    it.title.contains(q, ignoreCase = true) ||
                        (it.username?.contains(q, ignoreCase = true) == true)
                }
            }
            adapter.submitList(filtered)
            binding.tvChatPickerEmpty.visibility = if (filtered.isEmpty()) View.VISIBLE else View.GONE
        }

        applyFilter("")
        binding.etChatPickerSearch.doAfterTextChanged { editable ->
            applyFilter(editable?.toString().orEmpty())
        }

        dialogRef = MaterialAlertDialogBuilder(context, R.style.ThemeOverlay_TGPowerSuite_AlertDialog)
            .setTitle(title)
            .setView(binding.root)
            .setNegativeButton("Close", null)
            .show()
        dialogRef.setOnDismissListener {
            pickerScope.cancel()
        }
    }
}
