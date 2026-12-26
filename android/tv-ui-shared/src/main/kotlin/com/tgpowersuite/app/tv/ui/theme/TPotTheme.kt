package com.tgpowersuite.app.tv.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import java.util.Calendar

enum class TPotThemeMode(
    val key: String,
    val displayName: String,
    val subtitle: String,
) {
    ONYX_DARK(
        key = "onyx_dark",
        displayName = "Onyx Dark",
        subtitle = "Monochrome Slate",
    ),
    MIDNIGHT_EMERALD(
        key = "midnight_emerald",
        displayName = "Midnight Emerald",
        subtitle = "Cyber Core Glow",
    );

    companion object {
        val CYBER_EMERALD: TPotThemeMode = MIDNIGHT_EMERALD
        val TEAL_LIBRARY: TPotThemeMode = MIDNIGHT_EMERALD
        val DARK: TPotThemeMode = ONYX_DARK
        val PURE_BLACK: TPotThemeMode = ONYX_DARK
        val CRIMSON_NEON: TPotThemeMode = ONYX_DARK
        val LIGHT: TPotThemeMode = ONYX_DARK

        fun fromKey(key: String?): TPotThemeMode = when (key?.trim()?.lowercase()) {
            "onyx_dark",
            "midnight_obsidian",
            "pure_amoled",
            "pure_black",
            "dark",
            "crimson_neon",
            "clean_daylight",
            "light",
            -> ONYX_DARK
            "midnight_emerald",
            "cyber_emerald",
            "teal_library",
            -> MIDNIGHT_EMERALD
            else -> MIDNIGHT_EMERALD
        }
    }
}

@Immutable
data class TPotPalette(
    val isDark: Boolean,
    val bgRoot: Color,
    val bgSurface: Color,
    val bgSurfaceAlt: Color,
    val borderSubtle: Color,
    val accent: Color,
    val accentBright: Color,
    val accentDim: Color,
    val accentBlue: Color,
    val accentAmber: Color,
    val danger: Color,
    val textPrimary: Color,
    val textSecondary: Color,
    val textMuted: Color,
    val onAccent: Color,
    val ambientGlow: Color,
    val ambientGlowSecondary: Color,
)

private val OnyxDarkPalette = TPotPalette(
    isDark = true,
    bgRoot = Color(0xFF090A0C),
    bgSurface = Color(0xFF14161A),
    bgSurfaceAlt = Color(0xFF1E2228),
    borderSubtle = Color(0x26FFFFFF),
    accent = Color(0xFFE2E8F0),
    accentBright = Color(0xFFFFFFFF),
    accentDim = Color(0xFF272C35),
    accentBlue = Color(0xFF94A3B8),
    accentAmber = Color(0xFFF59E0B),
    danger = Color(0xFFEF4444),
    textPrimary = Color(0xFFF8FAFC),
    textSecondary = Color(0xFF94A3B8),
    textMuted = Color(0xFF8A97A8),
    onAccent = Color(0xFF090A0C),
    ambientGlow = Color(0x1494A3B8),
    ambientGlowSecondary = Color(0x0A475569),
)

private val MidnightEmeraldPalette = TPotPalette(
    isDark = true,
    bgRoot = Color(0xFF060E10),
    bgSurface = Color(0xFF0E1A1D),
    bgSurfaceAlt = Color(0xFF152529),
    borderSubtle = Color(0x4D1E4D48),
    accent = Color(0xFF21C8AB),
    accentBright = Color(0xFF65EBD4),
    accentDim = Color(0xFF0B2E26),
    accentBlue = Color(0xFF0EA5E9),
    accentAmber = Color(0xFFF59E0B),
    danger = Color(0xFFEF4444),
    textPrimary = Color(0xFFF1FAF6),
    textSecondary = Color(0xFFA1BAC0),
    textMuted = Color(0xFF88A3AB),
    onAccent = Color(0xFF060E10),
    ambientGlow = Color(0x2410B981),
    ambientGlowSecondary = Color(0x1006B6D4),
)

fun paletteFor(mode: TPotThemeMode): TPotPalette = when (mode) {
    TPotThemeMode.ONYX_DARK -> OnyxDarkPalette
    TPotThemeMode.MIDNIGHT_EMERALD -> MidnightEmeraldPalette
}

fun isDaytimeNow(hourOfDay: Int = Calendar.getInstance().get(Calendar.HOUR_OF_DAY)): Boolean =
    hourOfDay in 6..17

fun resolveAdaptiveTheme(
    autoEnabled: Boolean,
    manualTheme: TPotThemeMode,
    dayTheme: TPotThemeMode,
    nightTheme: TPotThemeMode,
    isDay: Boolean = isDaytimeNow(),
): TPotThemeMode = if (autoEnabled) (if (isDay) dayTheme else nightTheme) else manualTheme

val LocalTPotPalette = staticCompositionLocalOf { MidnightEmeraldPalette }

@Composable
fun TPotTheme(
    mode: TPotThemeMode = TPotThemeMode.MIDNIGHT_EMERALD,
    content: @Composable () -> Unit,
) {
    val palette = paletteFor(mode)
    val m3Colors = if (palette.isDark) {
        darkColorScheme(
            primary = palette.accent,
            onPrimary = palette.onAccent,
            secondary = palette.accentBlue,
            background = palette.bgRoot,
            onBackground = palette.textPrimary,
            surface = palette.bgSurface,
            onSurface = palette.textPrimary,
            surfaceVariant = palette.bgSurfaceAlt,
            onSurfaceVariant = palette.textSecondary,
            outline = palette.borderSubtle,
            error = palette.danger,
        )
    } else {
        lightColorScheme(
            primary = palette.accent,
            onPrimary = palette.onAccent,
            secondary = palette.accentBlue,
            background = palette.bgRoot,
            onBackground = palette.textPrimary,
            surface = palette.bgSurface,
            onSurface = palette.textPrimary,
            surfaceVariant = palette.bgSurfaceAlt,
            onSurfaceVariant = palette.textSecondary,
            outline = palette.borderSubtle,
            error = palette.danger,
        )
    }

    CompositionLocalProvider(LocalTPotPalette provides palette) {
        MaterialTheme(colorScheme = m3Colors, content = content)
    }
}
