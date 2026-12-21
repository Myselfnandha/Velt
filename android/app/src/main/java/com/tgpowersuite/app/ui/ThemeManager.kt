package com.tgpowersuite.app.ui

import android.app.Activity
import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Color
import android.os.Handler
import android.os.Looper
import android.util.TypedValue
import android.view.Window
import androidx.annotation.AttrRes
import androidx.annotation.ColorInt
import androidx.annotation.StyleRes
import androidx.core.content.ContextCompat
import androidx.core.view.WindowCompat
import com.google.android.material.color.MaterialColors
import com.tgpowersuite.app.R
import com.tgpowersuite.app.data.CredentialStore

/**
 * Selectable dark-first TG Power Suite themes matching the desktop experience.
 */
enum class SuiteTheme(
    val key: String,
    val displayName: String,
    val subtitle: String,
    @StyleRes val styleResId: Int,
    val canvasHex: String,
    val surfaceHex: String,
    val primaryHex: String,
    val secondaryHex: String,
    val tertiaryHex: String,
    @ColorInt val canvasColor: Int,
    @ColorInt val surfaceColor: Int,
    @ColorInt val primaryColor: Int,
    @ColorInt val secondaryColor: Int,
    @ColorInt val tertiaryColor: Int,
) {
    CYBER_EMERALD(
        key = CredentialStore.THEME_CYBER_EMERALD,
        displayName = "Cyber Emerald",
        subtitle = "Deep slate canvas · Emerald & cyan accents",
        styleResId = R.style.Theme_TGPowerSuite_CyberEmerald,
        canvasHex = "#070D17",
        surfaceHex = "#0E1726",
        primaryHex = "#10B981",
        secondaryHex = "#22D3EE",
        tertiaryHex = "#8B5CF6",
        canvasColor = 0xFF070D17.toInt(),
        surfaceColor = 0xFF0E1726.toInt(),
        primaryColor = 0xFF10B981.toInt(),
        secondaryColor = 0xFF22D3EE.toInt(),
        tertiaryColor = 0xFF8B5CF6.toInt(),
    ),
    CRIMSON_NEON(
        key = CredentialStore.THEME_CRIMSON_NEON,
        displayName = "Crimson Neon",
        subtitle = "Obsidian plum canvas · Neon crimson & sky",
        styleResId = R.style.Theme_TGPowerSuite_CrimsonNeon,
        canvasHex = "#0C0710",
        surfaceHex = "#170E1D",
        primaryHex = "#F43F5E",
        secondaryHex = "#38BDF8",
        tertiaryHex = "#A855F7",
        canvasColor = 0xFF0C0710.toInt(),
        surfaceColor = 0xFF170E1D.toInt(),
        primaryColor = 0xFFF43F5E.toInt(),
        secondaryColor = 0xFF38BDF8.toInt(),
        tertiaryColor = 0xFFA855F7.toInt(),
    ),
    MIDNIGHT_OBSIDIAN(
        key = CredentialStore.THEME_MIDNIGHT_OBSIDIAN,
        displayName = "Midnight Obsidian",
        subtitle = "Pure carbon canvas · Sky & emerald accents",
        styleResId = R.style.Theme_TGPowerSuite_MidnightObsidian,
        canvasHex = "#09090B",
        surfaceHex = "#131317",
        primaryHex = "#38BDF8",
        secondaryHex = "#10B981",
        tertiaryHex = "#A78BFA",
        canvasColor = 0xFF09090B.toInt(),
        surfaceColor = 0xFF131317.toInt(),
        primaryColor = 0xFF38BDF8.toInt(),
        secondaryColor = 0xFF10B981.toInt(),
        tertiaryColor = 0xFFA78BFA.toInt(),
    ),
    PURE_AMOLED(
        key = CredentialStore.THEME_PURE_AMOLED,
        displayName = "Pure AMOLED",
        subtitle = "True #000000 black · Emerald & sky accents",
        styleResId = R.style.Theme_TGPowerSuite_PureAmoled,
        canvasHex = "#000000",
        surfaceHex = "#0A0A0D",
        primaryHex = "#10B981",
        secondaryHex = "#22D3EE",
        tertiaryHex = "#A78BFA",
        canvasColor = 0xFF000000.toInt(),
        surfaceColor = 0xFF0A0A0D.toInt(),
        primaryColor = 0xFF10B981.toInt(),
        secondaryColor = 0xFF22D3EE.toInt(),
        tertiaryColor = 0xFFA78BFA.toInt(),
    ),
    CLEAN_DAYLIGHT(
        key = CredentialStore.THEME_CLEAN_DAYLIGHT,
        displayName = "Clean Daylight",
        subtitle = "Crisp light canvas · Cobalt blue & emerald accents",
        styleResId = R.style.Theme_TGPowerSuite_CleanDaylight,
        canvasHex = "#F5F7FA",
        surfaceHex = "#FFFFFF",
        primaryHex = "#0039A6",
        secondaryHex = "#127A3E",
        tertiaryHex = "#B91C1C",
        canvasColor = 0xFFF5F7FA.toInt(),
        surfaceColor = 0xFFFFFFFF.toInt(),
        primaryColor = 0xFF0039A6.toInt(),
        secondaryColor = 0xFF127A3E.toInt(),
        tertiaryColor = 0xFFB91C1C.toInt(),
    );

    companion object {
        fun fromKey(key: String?): SuiteTheme =
            entries.firstOrNull { it.key == CredentialStore.normalizeThemeKey(key) } ?: CLEAN_DAYLIGHT
    }
}

/**
 * Central runtime theme helper for applying the active [SuiteTheme] and resolving
 * theme-scoped color attributes in Kotlin UI code.
 */
object ThemeManager {

    const val KEY_CYBER_EMERALD = CredentialStore.THEME_CYBER_EMERALD
    const val KEY_CRIMSON_NEON = CredentialStore.THEME_CRIMSON_NEON
    const val KEY_MIDNIGHT_OBSIDIAN = CredentialStore.THEME_MIDNIGHT_OBSIDIAN
    const val KEY_PURE_AMOLED = CredentialStore.THEME_PURE_AMOLED
    const val KEY_CLEAN_DAYLIGHT = CredentialStore.THEME_CLEAN_DAYLIGHT

    fun currentTheme(store: CredentialStore): SuiteTheme =
        SuiteTheme.fromKey(store.suiteTheme)

    fun applyTheme(activity: Activity, store: CredentialStore): SuiteTheme {
        val selected = currentTheme(store)
        activity.setTheme(selected.styleResId)

        val window = activity.window ?: return selected
        @Suppress("DEPRECATION")
        run {
            window.statusBarColor = selected.canvasColor
            window.navigationBarColor = selected.canvasColor
        }

        val isLight = selected == SuiteTheme.CLEAN_DAYLIGHT
        if (window.peekDecorView() != null) {
            applySystemBarAppearance(window, isLight)
        } else {
            Handler(Looper.getMainLooper()).post {
                if (!activity.isFinishing && !activity.isDestroyed && window.peekDecorView() != null) {
                    applySystemBarAppearance(window, isLight)
                }
            }
        }
        return selected
    }

    private fun applySystemBarAppearance(window: Window, isLight: Boolean) {
        val decor = window.peekDecorView() ?: return
        WindowCompat.getInsetsController(window, decor).apply {
            isAppearanceLightStatusBars = isLight
            isAppearanceLightNavigationBars = isLight
        }
    }

    @ColorInt
    fun color(context: Context, @AttrRes attr: Int): Int {
        val typedValue = TypedValue()
        if (context.theme.resolveAttribute(attr, typedValue, true)) {
            if (typedValue.type in TypedValue.TYPE_FIRST_COLOR_INT..TypedValue.TYPE_LAST_COLOR_INT) {
                return typedValue.data
            }
            if (typedValue.resourceId != 0) {
                return ContextCompat.getColor(context, typedValue.resourceId)
            }
        }
        return MaterialColors.getColor(context, attr, Color.WHITE)
    }

    fun colorStateList(context: Context, @AttrRes attr: Int): ColorStateList =
        ColorStateList.valueOf(color(context, attr))

    @ColorInt
    fun withAlpha(@ColorInt color: Int, alpha: Float): Int {
        val clamped = (alpha.coerceIn(0f, 1f) * 255f).toInt()
        return (color and 0x00FFFFFF) or (clamped shl 24)
    }
}
