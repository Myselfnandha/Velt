package com.tgpowersuite.app.tv.ui.auth

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Phone
import androidx.compose.material.icons.rounded.QrCode2
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Shield
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.tgpowersuite.app.tv.ui.components.TvBrandLogo
import com.tgpowersuite.app.tv.ui.components.TvDpadTextField
import com.tgpowersuite.app.tv.ui.components.TvFocusPill
import com.tgpowersuite.app.tv.ui.components.TvPrimaryButton
import com.tgpowersuite.app.tv.ui.components.TvSecondaryButton
import com.tgpowersuite.app.tv.ui.components.TvSurfaceCard
import com.tgpowersuite.app.tv.ui.components.requestFocusWithRetry
import com.tgpowersuite.app.tv.ui.theme.LocalTPotPalette

enum class TvAuthPhase {
    LOADING,
    API_CREDS,
    QR,
    PHONE,
    OTP,
    TWO_FACTOR,
    ERROR,
}

@Composable
fun TvAuthGateContent(
    phase: TvAuthPhase,
    loadingMessage: String,
    apiIdText: String,
    apiHashText: String,
    onApiIdChange: (String) -> Unit,
    onApiHashChange: (String) -> Unit,
    onSaveApiCreds: () -> Unit,
    qrBitmap: ImageBitmap?,
    qrStatus: String,
    onRefreshQr: () -> Unit,
    phoneText: String,
    onPhoneChange: (String) -> Unit,
    onSendPhoneCode: () -> Unit,
    otpText: String,
    onOtpChange: (String) -> Unit,
    onVerifyOtp: () -> Unit,
    onChangePhone: () -> Unit,
    twoFaText: String,
    twoFaHint: String?,
    onTwoFaChange: (String) -> Unit,
    onVerifyTwoFa: () -> Unit,
    backToQrLabel: String,
    onBackFromTwoFa: () -> Unit,
    onSwitchToQr: () -> Unit,
    onSwitchToPhone: () -> Unit,
    onRetry: () -> Unit,
    busy: Boolean,
    errorMsg: String?,
    brandIconAlpha: Float = 1f,
    onBrandIconPositioned: ((Rect) -> Unit)? = null,
) {
    val p = LocalTPotPalette.current
    val primaryFocus = remember { FocusRequester() }
    val density = LocalDensity.current
    val brandIconSize = 48.dp
    val brandIconSizePx = with(density) { brandIconSize.toPx() }

    LaunchedEffect(phase) {
        if (phase != TvAuthPhase.LOADING) {
            requestFocusWithRetry(primaryFocus)
        }
    }

    Box(
        modifier = Modifier.fillMaxSize().background(p.bgRoot).imePadding(),
        contentAlignment = Alignment.Center,
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth(0.92f)
                .widthIn(max = 880.dp)
                .padding(20.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(28.dp),
        ) {
            Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                Box(
                    modifier = Modifier
                        .graphicsLayer { alpha = brandIconAlpha }
                        .onGloballyPositioned { coords ->
                            if (onBrandIconPositioned != null) {
                                val r = coords.boundsInRoot()
                                val iconTop = r.top + ((r.height - brandIconSizePx) / 2f).coerceAtLeast(0f)
                                onBrandIconPositioned(
                                    Rect(
                                        left = r.left,
                                        top = iconTop,
                                        right = r.left + brandIconSizePx,
                                        bottom = iconTop + brandIconSizePx,
                                    ),
                                )
                            }
                        },
                ) {
                    TvBrandLogo(size = brandIconSize, titleSizeSp = 24, subtitle = "Cinema for Android TV")
                }

                Text(
                    text = "Connect Telegram to watch videos on your TV. Set up your API keys once, then sign in by QR code or phone.",
                    color = p.textSecondary,
                    fontSize = 14.sp,
                    lineHeight = 20.sp,
                )

                if (phase == TvAuthPhase.QR || phase == TvAuthPhase.PHONE || phase == TvAuthPhase.OTP) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(24.dp))
                            .background(p.bgSurface)
                            .border(1.dp, p.borderSubtle, RoundedCornerShape(24.dp))
                            .padding(4.dp)
                            .focusGroup(),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        TvFocusPill(label = "QR Code", icon = Icons.Rounded.QrCode2, selected = phase == TvAuthPhase.QR, onClick = onSwitchToQr, modifier = Modifier.weight(1f))
                        TvFocusPill(label = "Phone Number", icon = Icons.Rounded.Phone, selected = phase == TvAuthPhase.PHONE || phase == TvAuthPhase.OTP, onClick = onSwitchToPhone, modifier = Modifier.weight(1f))
                    }
                }

                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Icon(Icons.Rounded.Shield, contentDescription = null, tint = p.accent, modifier = Modifier.size(16.dp))
                    Text("Credentials stored on this device", color = p.textSecondary, fontSize = 12.sp, fontFamily = FontFamily.Monospace)
                }
            }

            TvSurfaceCard(
                modifier = Modifier.weight(1f).widthIn(max = 420.dp),
                cornerRadius = 22.dp,
            ) {
                Column(
                    modifier = Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(22.dp).focusGroup(),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    when (phase) {
                        TvAuthPhase.LOADING -> {
                            Column(
                                modifier = Modifier.fillMaxWidth().padding(vertical = 28.dp),
                                horizontalAlignment = Alignment.CenterHorizontally,
                                verticalArrangement = Arrangement.spacedBy(14.dp),
                            ) {
                                CircularProgressIndicator(color = p.accent, modifier = Modifier.size(40.dp))
                                Text(loadingMessage, color = p.textSecondary, fontSize = 14.sp)
                            }
                        }

                        TvAuthPhase.API_CREDS -> {
                            Text("Telegram API Credentials", color = p.textPrimary, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                            Text("my.telegram.org · api_id & api_hash", color = p.textMuted, fontSize = 11.sp, fontFamily = FontFamily.Monospace)
                            TvDpadTextField(value = apiIdText, onValueChange = onApiIdChange, label = "API ID (numeric)", modifier = Modifier.focusRequester(primaryFocus), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number, imeAction = ImeAction.Next))
                            TvDpadTextField(value = apiHashText, onValueChange = onApiHashChange, label = "API Hash", visualTransformation = PasswordVisualTransformation(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Ascii, imeAction = ImeAction.Done))
                            TvPrimaryButton(label = "Save API Keys & Continue", onClick = onSaveApiCreds, enabled = !busy, loading = busy, modifier = Modifier.fillMaxWidth())
                        }

                        TvAuthPhase.QR -> {
                            Column(modifier = Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(10.dp)) {
                                Text("Scan QR with Telegram", color = p.textPrimary, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                                Text("Settings → Devices → Link a device", color = p.textMuted, fontSize = 12.sp)
                                Box(
                                    modifier = Modifier.size(200.dp).clip(RoundedCornerShape(16.dp)).background(Color.White).padding(8.dp),
                                    contentAlignment = Alignment.Center,
                                ) {
                                    if (qrBitmap != null) {
                                        Image(bitmap = qrBitmap, contentDescription = "Telegram sign-in QR code", modifier = Modifier.fillMaxSize())
                                    } else {
                                        CircularProgressIndicator(color = p.accent, modifier = Modifier.size(36.dp))
                                    }
                                }
                                Text(qrStatus, color = p.textSecondary, fontSize = 12.sp, textAlign = TextAlign.Center)
                                TvPrimaryButton(label = "Refresh QR", icon = Icons.Rounded.Refresh, onClick = onRefreshQr, enabled = !busy, loading = busy, modifier = Modifier.fillMaxWidth().focusRequester(primaryFocus))
                            }
                        }

                        TvAuthPhase.PHONE -> {
                            Text("Phone Sign In", color = p.textPrimary, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                            Text("Enter your Telegram phone number with country code.", color = p.textMuted, fontSize = 12.sp)
                            TvDpadTextField(value = phoneText, onValueChange = onPhoneChange, label = "Phone Number", placeholder = "+1 555 014 8820", modifier = Modifier.focusRequester(primaryFocus), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Phone, imeAction = ImeAction.Done))
                            TvPrimaryButton(label = if (busy) "Sending Code..." else "Send Verification Code", onClick = onSendPhoneCode, enabled = !busy, loading = busy, modifier = Modifier.fillMaxWidth())
                        }

                        TvAuthPhase.OTP -> {
                            Text("Verification Code", color = p.textPrimary, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                            Text("Sent to •••• ${phoneText.takeLast(4)}", color = p.textMuted, fontSize = 12.sp)
                            TvDpadTextField(value = otpText, onValueChange = onOtpChange, label = "OTP Code", visualTransformation = PasswordVisualTransformation(), modifier = Modifier.focusRequester(primaryFocus), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number, imeAction = ImeAction.Done))
                            TvPrimaryButton(label = if (busy) "Signing In..." else "Verify & Sign In", onClick = onVerifyOtp, enabled = !busy, loading = busy, modifier = Modifier.fillMaxWidth())
                            TvSecondaryButton(label = "Change Phone", onClick = onChangePhone, enabled = !busy, modifier = Modifier.fillMaxWidth())
                        }

                        TvAuthPhase.TWO_FACTOR -> {
                            Text("Two-Step Verification", color = p.textPrimary, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                            Text("Enter your Telegram 2FA cloud password.", color = p.textSecondary, fontSize = 12.sp)
                            if (!twoFaHint.isNullOrBlank()) {
                                Text("Hint: $twoFaHint", color = p.accent, fontSize = 12.sp, fontFamily = FontFamily.Monospace)
                            }
                            TvDpadTextField(value = twoFaText, onValueChange = onTwoFaChange, label = "2FA Cloud Password", visualTransformation = PasswordVisualTransformation(), modifier = Modifier.focusRequester(primaryFocus), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Done))
                            TvPrimaryButton(label = if (busy) "Verifying..." else "Verify 2FA Password", onClick = onVerifyTwoFa, enabled = !busy, loading = busy, modifier = Modifier.fillMaxWidth())
                            TvSecondaryButton(label = backToQrLabel, onClick = onBackFromTwoFa, enabled = !busy, modifier = Modifier.fillMaxWidth())
                        }

                        TvAuthPhase.ERROR -> {
                            Text("Connection Error", color = p.danger, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                            TvPrimaryButton(label = "Retry", onClick = onRetry, enabled = !busy, loading = busy, modifier = Modifier.fillMaxWidth().focusRequester(primaryFocus))
                        }
                    }

                    if (!errorMsg.isNullOrBlank()) {
                        Text(errorMsg, color = p.danger, fontSize = 12.sp)
                    }
                }
            }
        }
    }
}
