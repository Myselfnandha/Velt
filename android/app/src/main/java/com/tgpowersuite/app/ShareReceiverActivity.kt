package com.tgpowersuite.app

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.view.View
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.IntentCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.updatePadding
import androidx.lifecycle.lifecycleScope
import com.tgpowersuite.app.core.CoreDialog
import com.tgpowersuite.app.core.CoreForumTopic
import com.tgpowersuite.app.databinding.ActivityShareReceiverBinding
import com.tgpowersuite.app.service.StreamingForegroundService
import com.tgpowersuite.app.ui.AuthDialogs
import com.tgpowersuite.app.ui.MainSessionViewModel
import com.tgpowersuite.app.ui.StagedUploadFile
import com.tgpowersuite.app.ui.ThemeManager
import com.tgpowersuite.app.ui.UiFormatters
import kotlinx.coroutines.launch

class ShareReceiverActivity : AppCompatActivity() {

    private lateinit var binding: ActivityShareReceiverBinding

    private val stagedFiles = mutableListOf<StagedUploadFile>()
    private var sharedPlainText: String = ""
    private var dialogs: List<CoreDialog> = emptyList()
    private var selectedDialog: CoreDialog? = null
    private var selectedTopic: CoreForumTopic? = null
    private var stagingInProgress = false
    private var coreAuthorized = false
    private var uploadDispatched = false

    override fun onCreate(savedInstanceState: Bundle?) {
        ThemeManager.applyTheme(this, TgPowerApp.instance.credentialStore)
        super.onCreate(savedInstanceState)
        binding = ActivityShareReceiverBinding.inflate(layoutInflater)
        setContentView(binding.root)
        applySystemBarInsets()

        binding.btnShareCancel.setOnClickListener {
            cleanupStagedFiles()
            finish()
        }

        binding.btnShareOpenApp.setOnClickListener {
            cleanupStagedFiles()
            val launchIntent = packageManager.getLeanbackLaunchIntentForPackage(packageName)
                ?: packageManager.getLaunchIntentForPackage(packageName)
            if (launchIntent != null) {
                launchIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
                startActivity(launchIntent)
            }
            finish()
        }

        binding.btnSharePickChat.setOnClickListener {
            if (dialogs.isEmpty()) {
                Toast.makeText(this, "Chats are still loading...", Toast.LENGTH_SHORT).show()
                return@setOnClickListener
            }
            AuthDialogs.showChatPickerDialog(
                context = this,
                dialogs = dialogs,
                title = "Upload Destination",
                selectedChatId = selectedDialog?.chatId,
                selectedTopicId = selectedTopic?.id,
                onTopicSelected = { chosen, topic ->
                    selectedDialog = chosen
                    selectedTopic = topic
                    binding.btnSharePickChat.text = if (topic != null) {
                        "${chosen.title} / #${topic.title} ▾"
                    } else {
                        "${chosen.title} ▾"
                    }
                },
            ) { chosen ->
                selectedDialog = chosen
                selectedTopic = null
                binding.btnSharePickChat.text = "${chosen.title} ▾"
            }
        }

        binding.btnShareUpload.setOnClickListener {
            dispatchUploadOrSend()
        }

        val uris = extractSharedUris(intent)
        sharedPlainText = intent?.getStringExtra(Intent.EXTRA_TEXT)?.trim().orEmpty()
        if (sharedPlainText.isNotEmpty() && uris.isNotEmpty()) {
            binding.etShareCaption.setText(sharedPlainText)
        }

        if (uris.isEmpty() && sharedPlainText.isEmpty()) {
            binding.tvShareFilesSummary.text = "No supported file or media found in share intent."
            binding.btnShareUpload.isEnabled = false
            return
        }

        if (uris.isNotEmpty()) {
            stageSharedUris(uris)
        } else {
            binding.tvShareFilesHeader.text = "Shared Text Message"
            binding.tvShareFilesSummary.text = sharedPlainText
        }

        loadCoreAndDialogs()
    }

    private fun applySystemBarInsets() {
        val scroll = binding.shareScrollView
        val baseLeft = scroll.paddingLeft
        val baseTop = scroll.paddingTop
        val baseRight = scroll.paddingRight
        val baseBottom = scroll.paddingBottom

        ViewCompat.setOnApplyWindowInsetsListener(binding.root) { _, insets ->
            val bars = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout(),
            )
            val ime = insets.getInsets(WindowInsetsCompat.Type.ime())
            scroll.updatePadding(
                left = baseLeft + bars.left,
                top = baseTop + bars.top,
                right = baseRight + bars.right,
                bottom = baseBottom + maxOf(bars.bottom, ime.bottom),
            )
            insets
        }
        ViewCompat.requestApplyInsets(binding.root)
    }

    override fun onDestroy() {
        if (!uploadDispatched && isFinishing) {
            cleanupStagedFiles()
        }
        super.onDestroy()
    }

    private fun extractSharedUris(intent: Intent?): List<Uri> {
        if (intent == null) return emptyList()
        val result = LinkedHashSet<Uri>()
        when (intent.action) {
            Intent.ACTION_SEND -> {
                IntentCompat.getParcelableExtra(intent, Intent.EXTRA_STREAM, Uri::class.java)?.let {
                    result.add(it)
                }
            }
            Intent.ACTION_SEND_MULTIPLE -> {
                IntentCompat.getParcelableArrayListExtra(intent, Intent.EXTRA_STREAM, Uri::class.java)
                    ?.forEach { result.add(it) }
            }
        }
        val clip = intent.clipData
        if (result.isEmpty() && clip != null) {
            for (i in 0 until clip.itemCount) {
                clip.getItemAt(i)?.uri?.let { result.add(it) }
            }
        }
        return result.toList()
    }

    private fun stageSharedUris(uris: List<Uri>) {
        stagingInProgress = true
        updateUploadButtonState()
        binding.shareStagingProgressGroup.visibility = View.VISIBLE
        binding.tvShareStagingStatus.text = "Copying ${uris.size} file(s) to uploads cache..."
        binding.tvShareFilesSummary.text = ""

        lifecycleScope.launch {
            val errors = mutableListOf<String>()
            uris.forEachIndexed { idx, uri ->
                val res = UiFormatters.stageContentUriToUploads(this@ShareReceiverActivity, uri, idx)
                res.onSuccess { staged ->
                    stagedFiles.add(staged)
                }.onFailure { err ->
                    errors.add(err.message ?: "Failed to read item ${idx + 1}")
                }
            }

            stagingInProgress = false
            binding.shareStagingProgressGroup.visibility = View.GONE
            binding.tvShareFilesHeader.text = "Staged Files (${stagedFiles.size})"

            if (stagedFiles.isNotEmpty()) {
                binding.tvShareFilesSummary.text = stagedFiles.joinToString("\n") {
                    "• ${it.filename} (${UiFormatters.formatBytes(it.sizeBytes)})"
                }
            } else {
                binding.tvShareFilesSummary.text = "Could not copy shared file(s)."
            }

            if (errors.isNotEmpty()) {
                showError(errors.first())
            }
            updateUploadButtonState()
        }
    }

    private fun loadCoreAndDialogs() {
        val app = TgPowerApp.instance
        if (!app.credentialStore.hasApiCredentials()) {
            showAuthRequired("Configure your Telegram API credentials in TPot.G first.")
            return
        }

        lifecycleScope.launch {
            val res = runCatching {
                val api = app.ensureCoreReady(restoreSavedSlots = true).getOrThrow()
                val accounts = api.getAccounts()
                val slot0 = accounts.firstOrNull { it.slot == 0 && it.authorized }
                    ?: return@runCatching null
                val rawDialogs = api.getDialogs(limit = 200)
                MainSessionViewModel.mergeWithSavedMessages(rawDialogs, slot0.userId)
            }

            res.onSuccess { loaded ->
                if (loaded == null) {
                    showAuthRequired("Sign in to Primary Account (Slot 0) in TPot.G first.")
                    return@onSuccess
                }
                coreAuthorized = true
                dialogs = loaded
                binding.shareAuthRequiredCard.visibility = View.GONE
                binding.shareComposerCard.visibility = View.VISIBLE

                val defaultTarget = loaded.firstOrNull {
                    it.kind == MainSessionViewModel.KIND_SAVED_MESSAGES
                } ?: loaded.firstOrNull()
                selectedDialog = defaultTarget
                binding.btnSharePickChat.text = defaultTarget?.let { "${it.title} ▾" } ?: "Select Chat ▾"
                updateUploadButtonState()
            }.onFailure { err ->
                showAuthRequired(err.message ?: "Unable to connect to TPot.G core.")
            }
        }
    }

    private fun dispatchUploadOrSend() {
        val target = selectedDialog
        if (!coreAuthorized || target == null) {
            showError("Select a destination chat first.")
            return
        }
        if (stagingInProgress) return

        val caption = binding.etShareCaption.text?.toString()?.trim().orEmpty()
        if (stagedFiles.isNotEmpty()) {
            uploadDispatched = true
            stagedFiles.forEachIndexed { idx, staged ->
                StreamingForegroundService.enqueueUpload(
                    context = applicationContext,
                    chatId = target.chatId,
                    sourceUriOrPath = staged.file.absolutePath,
                    filename = staged.filename,
                    mimeType = staged.mimeType,
                    caption = if (idx == 0) caption else "",
                )
            }
            Toast.makeText(
                this,
                "Queued ${stagedFiles.size} upload(s) to ${target.title}",
                Toast.LENGTH_SHORT,
            ).show()
            finish()
            return
        }

        val textToSend = caption.ifBlank { sharedPlainText }
        if (textToSend.isBlank()) {
            showError("Nothing to send.")
            return
        }
        binding.btnShareUpload.isEnabled = false
        val targetTopicId = selectedTopic?.id?.toLong()
        lifecycleScope.launch {
            val sendRes = runCatching {
                val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrThrow()
                api.sendMessage(target.chatId, textToSend, replyTo = targetTopicId)
            }
            sendRes.onSuccess {
                uploadDispatched = true
                Toast.makeText(this@ShareReceiverActivity, "Sent to ${target.title}", Toast.LENGTH_SHORT).show()
                finish()
            }.onFailure { err ->
                binding.btnShareUpload.isEnabled = true
                showError(err.message ?: "Failed to send message")
            }
        }
    }

    private fun showAuthRequired(message: String) {
        coreAuthorized = false
        binding.shareAuthRequiredCard.visibility = View.VISIBLE
        binding.tvShareAuthMessage.text = message
        binding.shareComposerCard.visibility = View.GONE
        updateUploadButtonState()
    }

    private fun showError(msg: String) {
        binding.tvShareError.visibility = View.VISIBLE
        binding.tvShareError.text = msg
    }

    private fun updateUploadButtonState() {
        val hasPayload = stagedFiles.isNotEmpty() || sharedPlainText.isNotEmpty()
        binding.btnShareUpload.isEnabled =
            !stagingInProgress && coreAuthorized && selectedDialog != null && hasPayload
        if (stagedFiles.isEmpty() && sharedPlainText.isNotEmpty()) {
            binding.btnShareUpload.text = "Send Text"
        } else {
            binding.btnShareUpload.text = "Upload Now"
        }
    }

    private fun cleanupStagedFiles() {
        stagedFiles.forEach { staged ->
            runCatching { staged.file.delete() }
        }
        stagedFiles.clear()
    }
}
