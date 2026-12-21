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
    CYBER_EMERALD(
        key = "cyber_emerald",
        displayName = "Cyber Emerald",
        subtitle = "Deep obsidian canvas · Emerald & teal accents",
    ),
    CRIMSON_NEON(
        key = "crimson_neon",
        displayName = "Crimson Neon",
        subtitle = "Obsidian plum canvas · Neon crimson & sky",
    ),
    DARK(
        key = "midnight_obsidian",
        displayName = "Dark",
        subtitle = "Pure carbon canvas · Sky & emerald accents",
    ),
    LIGHT(
        key = "clean_daylight",
        displayName = "Light",
        subtitle = "High-clarity slate · Emerald & sky accents",
    );

    companion object {
        fun fromKey(key: String?): TPotThemeMode = when (key) {
            "pure_amoled" -> DARK
            else -> entries.firstOrNull { it.key == key } ?: CYBER_EMERALD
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

private val CyberEmeraldPalette = TPotPalette(
    isDark = true,
    bgRoot = Color(0xFF081012),
    bgSurface = Color(0xFF101D20),
    bgSurfaceAlt = Color(0xFF17282B),
    borderSubtle = Color(0x4D1E4D48),
    accent = Color(0xFF21C8AB),
    accentBright = Color(0xFF65EBD4),
    accentDim = Color(0xFF0B2E26),
    accentBlue = Color(0xFF0EA5E9),
    accentAmber = Color(0xFFF59E0B),
    danger = Color(0xFFEF4444),
    textPrimary = Color(0xFFF1FAF6),
    textSecondary = Color(0xFFA1BAC0),
    textMuted = Color(0xFF6B858D),
    onAccent = Color(0xFF081012),
    ambientGlow = Color(0x1F10B981),
    ambientGlowSecondary = Color(0x0D06B6D4),
)

private val CrimsonNeonPalette = TPotPalette(
    isDark = true,
    bgRoot = Color(0xFF0D060D),
    bgSurface = Color(0xD9160C16),
    bgSurfaceAlt = Color(0xFF1F121F),
    borderSubtle = Color(0x526A2B2E),
    accent = Color(0xFFF43F5E),
    accentBright = Color(0xFFFB7185),
    accentDim = Color(0xFF3D111C),
    accentBlue = Color(0xFF38BDF8),
    accentAmber = Color(0xFFF59E0B),
    danger = Color(0xFFEF4444),
    textPrimary = Color(0xFFFAF5F8),
    textSecondary = Color(0xFFBBA8B5),
    textMuted = Color(0xFF7D6B78),
    onAccent = Color(0xFFFAF5F8),
    ambientGlow = Color(0x1FF43F5E),
    ambientGlowSecondary = Color(0x0DA855F7),
)

private val DarkPalette = TPotPalette(
    isDark = true,
    bgRoot = Color(0xFF0A0A0B),
    bgSurface = Color(0xFF17171A),
    bgSurfaceAlt = Color(0xFF262629),
    borderSubtle = Color(0x1AFFFFFF),
    accent = Color(0xFF21C8AB),
    accentBright = Color(0xFF65EBD4),
    accentDim = Color(0xFF0B2E26),
    accentBlue = Color(0xFF38BDF8),
    accentAmber = Color(0xFFF59E0B),
    danger = Color(0xFFEF4444),
    textPrimary = Color(0xFFFAFAFA),
    textSecondary = Color(0xFFB4B4BA),
    textMuted = Color(0xFF71717A),
    onAccent = Color(0xFF09090B),
    ambientGlow = Color(0x1438BDF8),
    ambientGlowSecondary = Color(0x0A10B981),
)

private val LightPalette = TPotPalette(
    isDark = false,
    bgRoot = Color(0xFFFFFFFF),
    bgSurface = Color(0xFFFFFFFF),
    bgSurfaceAlt = Color(0xFFF4F4F5),
    borderSubtle = Color(0xFFE4E4E7),
    accent = Color(0xFF21C8AB),
    accentBright = Color(0xFF059669),
    accentDim = Color(0xFFD1FAE5),
    accentBlue = Color(0xFF0284C7),
    accentAmber = Color(0xFFD97706),
    danger = Color(0xFFDC2626),
    textPrimary = Color(0xFF09090B),
    textSecondary = Color(0xFF71717A),
    textMuted = Color(0xFFA1A1AA),
    onAccent = Color(0xFFFFFFFF),
    ambientGlow = Color(0x1010B981),
    ambientGlowSecondary = Color(0x080EA5E9),
)

fun paletteFor(mode: TPotThemeMode): TPotPalette = when (mode) {
    TPotThemeMode.CYBER_EMERALD -> CyberEmeraldPalette
    TPotThemeMode.CRIMSON_NEON -> CrimsonNeonPalette
    TPotThemeMode.DARK -> DarkPalette
    TPotThemeMode.LIGHT -> LightPalette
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

val LocalTPotPalette = staticCompositionLocalOf { CyberEmeraldPalette }

@Composable
fun TPotTheme(
    mode: TPotThemeMode = TPotThemeMode.CYBER_EMERALD,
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
