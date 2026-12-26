package com.tgpowersuite.app.tv.ui.theme

import org.junit.Assert.assertEquals
import org.junit.Test

class TPotThemeModeTest {

    @Test
    fun fromKeyMapsKnownLegacyAndFallbackThemes() {
        assertEquals(TPotThemeMode.LIGHT, TPotThemeMode.fromKey("clean_daylight"))
        assertEquals(TPotThemeMode.DARK, TPotThemeMode.fromKey("pure_amoled"))
        assertEquals(TPotThemeMode.DARK, TPotThemeMode.fromKey("midnight_obsidian"))
        assertEquals(TPotThemeMode.CRIMSON_NEON, TPotThemeMode.fromKey("crimson_neon"))
        assertEquals(TPotThemeMode.CYBER_EMERALD, TPotThemeMode.fromKey("cyber_emerald"))
        assertEquals(TPotThemeMode.TEAL_LIBRARY, TPotThemeMode.fromKey("teal_library"))
        assertEquals(TPotThemeMode.PURE_BLACK, TPotThemeMode.fromKey("pure_black"))

        assertEquals(TPotThemeMode.CYBER_EMERALD, TPotThemeMode.fromKey(null))
        assertEquals(TPotThemeMode.CYBER_EMERALD, TPotThemeMode.fromKey(""))
        assertEquals(TPotThemeMode.CYBER_EMERALD, TPotThemeMode.fromKey("unknown_theme"))
    }
}
