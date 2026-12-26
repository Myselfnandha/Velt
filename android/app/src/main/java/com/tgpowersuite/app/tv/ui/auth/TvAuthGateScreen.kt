package com.tgpowersuite.app.tv.ui.auth

import android.graphics.Bitmap
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import com.google.zxing.BarcodeFormat
import com.google.zxing.EncodeHintType
import com.google.zxing.qrcode.QRCodeWriter
import com.tgpowersuite.app.TgPowerApp
import com.tgpowersuite.app.data.AccountMetadata
import com.tgpowersuite.app.ui.GateState
import com.tgpowersuite.app.ui.MainSessionViewModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

private enum class TvAuthStep { QR, PHONE, OTP, TWO_FACTOR }

@Composable
fun TvAuthGateScreen(
    gateState: GateState,
    sessionVm: MainSessionViewModel,
    brandIconAlpha: Float = 1f,
    onBrandIconPositioned: ((Rect) -> Unit)? = null,
) {
    val scope = rememberCoroutineScope()
    val creds = TgPowerApp.instance.credentialStore

    var apiIdText by remember { mutableStateOf(if (creds.apiId > 0) creds.apiId.toString() else "") }
    var apiHashText by remember { mutableStateOf(creds.apiHash) }

    var authStep by remember { mutableStateOf(TvAuthStep.QR) }
    var twoFactorOrigin by remember { mutableStateOf(TvAuthStep.QR) }
    var phoneText by remember { mutableStateOf("") }
    var otpText by remember { mutableStateOf("") }
    var twoFaText by remember { mutableStateOf("") }
    var twoFaHint by remember { mutableStateOf<String?>(null) }
    var loginTokenId by remember { mutableStateOf("") }

    var busy by remember { mutableStateOf(false) }
    var errorMsg by remember { mutableStateOf<String?>(null) }
    var qrBitmap by remember { mutableStateOf<ImageBitmap?>(null) }
    var qrStatus by remember { mutableStateOf("Generating QR code...") }
    var qrRefreshTrigger by remember { mutableIntStateOf(0) }

    LaunchedEffect(gateState, authStep, qrRefreshTrigger) {
        if (gateState !is GateState.NeedsSlot0Login || authStep != TvAuthStep.QR) return@LaunchedEffect
        qrBitmap = null
        qrStatus = "Generating QR code..."
        errorMsg = null

        val api = runCatching {
            TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrThrow()
        }.getOrElse { err ->
            qrStatus = "Core unavailable. Press Refresh QR."
            errorMsg = err.message ?: "Failed to connect to MTProto core"
            return@LaunchedEffect
        }

        val initial = runCatching { api.startQrLogin(slot = 0) }.getOrElse { err ->
            qrStatus = "Failed to generate QR code."
            errorMsg = err.message ?: "QR login start failed"
            return@LaunchedEffect
        }

        when {
            initial.isAuthorized -> {
                sessionVm.onSlot0Authorized(AccountMetadata(0, initial.userId, initial.name, initial.username, initial.phone, initial.isPremium, true))
                return@LaunchedEffect
            }
            initial.isTwoFactorRequired -> {
                twoFactorOrigin = TvAuthStep.QR
                loginTokenId = initial.loginTokenId.orEmpty()
                twoFaHint = initial.hint
                twoFaText = ""
                authStep = TvAuthStep.TWO_FACTOR
                return@LaunchedEffect
            }
        }

        val url = initial.url.orEmpty()
        val tok = initial.loginTokenId.orEmpty()
        if (url.isBlank() || tok.isBlank()) {
            qrStatus = "Invalid QR token from core."
            return@LaunchedEffect
        }

        loginTokenId = tok
        qrBitmap = withContext(Dispatchers.Default) { generateQr(url, 480).asImageBitmap() }
        qrStatus = "Scan with Telegram → Settings → Devices → Link Desktop Device"
        var lastUrl = url

        while (isActive && authStep == TvAuthStep.QR) {
            delay(2_000L)
            val polled = runCatching { api.pollQrLogin(slot = 0, loginTokenId = loginTokenId) }.getOrNull() ?: continue
            when {
                polled.isAuthorized -> {
                    sessionVm.onSlot0Authorized(AccountMetadata(0, polled.userId, polled.name, polled.username, polled.phone, polled.isPremium, true))
                    return@LaunchedEffect
                }
                polled.isTwoFactorRequired -> {
                    twoFactorOrigin = TvAuthStep.QR
                    if (!polled.loginTokenId.isNullOrBlank()) loginTokenId = polled.loginTokenId
                    twoFaHint = polled.hint
                    twoFaText = ""
                    authStep = TvAuthStep.TWO_FACTOR
                    return@LaunchedEffect
                }
                polled.isExpired -> {
                    qrStatus = "QR code expired. Press Refresh QR."
                    return@LaunchedEffect
                }
                polled.isPending -> {
                    if (!polled.loginTokenId.isNullOrBlank()) loginTokenId = polled.loginTokenId
                    if (!polled.url.isNullOrBlank() && polled.url != lastUrl) {
                        lastUrl = polled.url
                        qrBitmap = withContext(Dispatchers.Default) { generateQr(polled.url, 480).asImageBitmap() }
                    }
                }
            }
        }
    }

    val phase = when (gateState) {
        GateState.Checking, GateState.StartingCore -> TvAuthPhase.LOADING
        GateState.NeedsApiCreds -> TvAuthPhase.API_CREDS
        GateState.NeedsSlot0Login -> when (authStep) {
            TvAuthStep.QR -> TvAuthPhase.QR
            TvAuthStep.PHONE -> TvAuthPhase.PHONE
            TvAuthStep.OTP -> TvAuthPhase.OTP
            TvAuthStep.TWO_FACTOR -> TvAuthPhase.TWO_FACTOR
        }
        is GateState.Error -> TvAuthPhase.ERROR
        GateState.Ready -> TvAuthPhase.LOADING
    }

    TvAuthGateContent(
        phase = phase,
        loadingMessage = if (gateState == GateState.Checking) "Initializing TPot.G..." else "Booting embedded Rust MTProto engine...",
        apiIdText = apiIdText,
        apiHashText = apiHashText,
        onApiIdChange = { apiIdText = it; errorMsg = null },
        onApiHashChange = { apiHashText = it; errorMsg = null },
        onSaveApiCreds = {
            errorMsg = null
            val parsed = apiIdText.trim().toIntOrNull()
            val hash = apiHashText.trim()
            if (parsed == null || parsed <= 0) {
                errorMsg = "Enter a valid positive numeric api_id."
            } else if (hash.length < 16) {
                errorMsg = "Enter a valid Telegram api_hash."
            } else {
                creds.setApiCredentials(parsed, hash)
                authStep = TvAuthStep.QR
                sessionVm.onApiCredentialsSaved()
            }
        },
        qrBitmap = qrBitmap,
        qrStatus = qrStatus,
        onRefreshQr = { qrRefreshTrigger++ },
        phoneText = phoneText,
        onPhoneChange = { phoneText = it; errorMsg = null },
        onSendPhoneCode = {
            if (busy) return@TvAuthGateContent
            val phone = phoneText.trim()
            if (phone.length < 6) {
                errorMsg = "Enter a valid phone number with country code."
                return@TvAuthGateContent
            }
            busy = true
            errorMsg = null
            scope.launch {
                val res = runCatching {
                    val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrThrow()
                    api.sendAuthCode(slot = 0, phone = phone)
                }
                busy = false
                res.onSuccess {
                    loginTokenId = it.loginTokenId
                    otpText = ""
                    authStep = TvAuthStep.OTP
                }.onFailure {
                    errorMsg = it.message ?: "Failed to send verification code"
                }
            }
        },
        otpText = otpText,
        onOtpChange = { otpText = it },
        onVerifyOtp = {
            if (busy) return@TvAuthGateContent
            val code = otpText.trim()
            if (code.length < 3) {
                errorMsg = "Enter the verification code sent to Telegram."
                return@TvAuthGateContent
            }
            busy = true
            errorMsg = null
            scope.launch {
                val res = runCatching {
                    val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrThrow()
                    api.signIn(slot = 0, phone = phoneText.trim(), code = code, loginTokenId = loginTokenId)
                }
                busy = false
                res.onSuccess { resp ->
                    when {
                        resp.isAuthorized -> sessionVm.onSlot0Authorized(
                            AccountMetadata(0, resp.userId, resp.name, resp.username, resp.phone ?: phoneText.trim(), resp.isPremium, true),
                        )
                        resp.isPasswordRequired -> {
                            twoFactorOrigin = TvAuthStep.OTP
                            twoFaHint = resp.hint
                            twoFaText = ""
                            authStep = TvAuthStep.TWO_FACTOR
                        }
                        else -> errorMsg = "Unexpected auth response: ${resp.status}"
                    }
                }.onFailure {
                    errorMsg = it.message ?: "Invalid OTP code"
                }
            }
        },
        onChangePhone = { errorMsg = null; authStep = TvAuthStep.PHONE },
        twoFaText = twoFaText,
        twoFaHint = twoFaHint,
        onTwoFaChange = { twoFaText = it },
        onVerifyTwoFa = {
            if (busy || twoFaText.isEmpty()) return@TvAuthGateContent
            busy = true
            errorMsg = null
            scope.launch {
                val res = runCatching {
                    val api = TgPowerApp.instance.ensureCoreReady(restoreSavedSlots = false).getOrThrow()
                    api.verifyTwoFactor(slot = 0, password = twoFaText, loginTokenId = loginTokenId)
                }
                busy = false
                res.onSuccess { resp ->
                    if (resp.isAuthorized) {
                        sessionVm.onSlot0Authorized(
                            AccountMetadata(0, resp.userId, resp.name, resp.username, resp.phone ?: phoneText.trim().ifBlank { null }, resp.isPremium, true),
                        )
                    } else {
                        errorMsg = "Unexpected 2FA response: ${resp.status}"
                    }
                }.onFailure {
                    errorMsg = it.message ?: "Invalid 2FA password"
                }
            }
        },
        backToQrLabel = if (twoFactorOrigin == TvAuthStep.QR) "Back to QR Login" else "Back to Phone Login",
        onBackFromTwoFa = { errorMsg = null; authStep = twoFactorOrigin },
        onSwitchToQr = { errorMsg = null; authStep = TvAuthStep.QR },
        onSwitchToPhone = { errorMsg = null; authStep = TvAuthStep.PHONE },
        onRetry = { sessionVm.evaluateStartupGate() },
        busy = busy,
        errorMsg = if (gateState is GateState.Error) gateState.message else errorMsg,
        brandIconAlpha = brandIconAlpha,
        onBrandIconPositioned = onBrandIconPositioned,
    )
}

private fun generateQr(content: String, sizePx: Int): Bitmap {
    val matrix = QRCodeWriter().encode(content, BarcodeFormat.QR_CODE, sizePx, sizePx, mapOf(EncodeHintType.MARGIN to 1))
    val pixels = IntArray(sizePx * sizePx)
    for (y in 0 until sizePx) {
        val row = y * sizePx
        for (x in 0 until sizePx) {
            pixels[row + x] = if (matrix.get(x, y)) android.graphics.Color.BLACK else android.graphics.Color.WHITE
        }
    }
    return Bitmap.createBitmap(sizePx, sizePx, Bitmap.Config.ARGB_8888).apply {
        setPixels(pixels, 0, sizePx, 0, 0, sizePx, sizePx)
    }
}
