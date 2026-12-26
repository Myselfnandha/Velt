package com.tgpowersuite.app.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class LocalDbHelperTest {

    @Test
    fun parseEpisodeInfoHandlesStandardSeasonEpisodeFormats() {
        val standard = LocalDbHelper.parseEpisodeInfo("Breaking.Bad.S02E05.1080p.WEB-DL.mkv")
        assertNotNull(standard)
        assertEquals("Breaking Bad", standard!!.showTitle)
        assertEquals("breakingbad", standard.normalizedTitle)
        assertEquals(2, standard.season)
        assertEquals(5, standard.episode)
        assertEquals("S02E05", standard.episodeLabel)

        val xFormat = LocalDbHelper.parseEpisodeInfo("Dark_1x03_720p_HEVC.mp4")
        assertNotNull(xFormat)
        assertEquals("Dark", xFormat!!.showTitle)
        assertEquals(1, xFormat.season)
        assertEquals(3, xFormat.episode)

        val wordFormat = LocalDbHelper.parseEpisodeInfo("Severance - Season 2 Episode 10.mkv")
        assertNotNull(wordFormat)
        assertEquals("Severance", wordFormat!!.showTitle)
        assertEquals(2, wordFormat.season)
        assertEquals(10, wordFormat.episode)
    }

    @Test
    fun parseEpisodeInfoHandlesEpisodeOnlyFallbackTitleAndNonEpisodes() {
        val epOnly = LocalDbHelper.parseEpisodeInfo("Solo.Leveling.EP12.1080p.mkv")
        assertNotNull(epOnly)
        assertEquals("Solo Leveling", epOnly!!.showTitle)
        assertEquals(1, epOnly.season)
        assertEquals(12, epOnly.episode)

        val fromFallback = LocalDbHelper.parseEpisodeInfo(
            filename = "video_12345.mp4",
            fallbackTitle = "The.Bear.S03E01.WEB-DL",
        )
        assertNotNull(fromFallback)
        assertEquals("The Bear", fromFallback!!.showTitle)
        assertEquals(3, fromFallback.season)
        assertEquals(1, fromFallback.episode)

        assertNull(LocalDbHelper.parseEpisodeInfo("Inception.2010.1080p.BluRay.mkv"))
        assertNull(LocalDbHelper.parseEpisodeInfo("Show.S00E01.mkv"))
        assertNull(LocalDbHelper.parseEpisodeInfo("", ""))
    }

    @Test
    fun normalizeAndCleanShowTitleStripQualityNoise() {
        assertEquals("Stranger Things", LocalDbHelper.cleanShowTitle("Stranger.Things.1080p.WEB-DL.x265"))
        assertEquals("strangerthings", LocalDbHelper.normalizeShowTitle("Stranger Things 1080p HDR10+"))
    }

    @Test
    fun matchesRuleShowTitleMatchesPatternOrChatTitle() {
        val parsed = LocalDbHelper.parseEpisodeInfo("Andor.S01E04.1080p.mkv")!!
        val ruleByPattern = WatchlistRule(
            id = 1L,
            chatId = 100L,
            chatTitle = "Sci-Fi Releases",
            pattern = "dune, andor",
            enabled = true,
            lastSeenMsgId = 0L,
            createdAt = 0L,
        )
        val ruleByChat = ruleByPattern.copy(chatTitle = "Andor Channel", pattern = "*")
        val unrelatedRule = ruleByPattern.copy(chatTitle = "Comedy", pattern = "seinfeld")

        assertTrue(LocalDbHelper.matchesRuleShowTitle(parsed, ruleByPattern))
        assertTrue(LocalDbHelper.matchesRuleShowTitle(parsed, ruleByChat))
        assertFalse(LocalDbHelper.matchesRuleShowTitle(parsed, unrelatedRule))
    }

    @Test
    fun normalizeAccountIdFallsBackSafelyToLegacy() {
        assertEquals(LocalDbHelper.LEGACY_ACCOUNT_ID, LocalDbHelper.normalizeAccountId(null))
        assertEquals(LocalDbHelper.LEGACY_ACCOUNT_ID, LocalDbHelper.normalizeAccountId(""))
        assertEquals(LocalDbHelper.LEGACY_ACCOUNT_ID, LocalDbHelper.normalizeAccountId("   "))
        assertEquals("acct_12345", LocalDbHelper.normalizeAccountId("  acct_12345  "))
        assertEquals("legacy", LocalDbHelper.LEGACY_ACCOUNT_ID)
    }

    @Test
    fun databaseVersionIsV7AndCachePruneCutoffMathIsDeterministic() {
        assertEquals(7, LocalDbHelper.DATABASE_VERSION)
        assertEquals(2000, LocalDbHelper.DEFAULT_LIBRARY_CACHE_MAX_ROWS)
        assertEquals(7L * 86_400_000L, LocalDbHelper.DEFAULT_LIBRARY_CACHE_MAX_AGE_MS)

        val now = 1_700_000_000_000L
        assertEquals(
            now - LocalDbHelper.DEFAULT_LIBRARY_CACHE_MAX_AGE_MS,
            LocalDbHelper.computeCachePruneCutoffMs(now, LocalDbHelper.DEFAULT_LIBRARY_CACHE_MAX_AGE_MS),
        )
        assertEquals(0L, LocalDbHelper.computeCachePruneCutoffMs(1000L, 5000L))
        assertNull(LocalDbHelper.computeCachePruneCutoffMs(now, 0L))
        assertNull(LocalDbHelper.computeCachePruneCutoffMs(now, -100L))
    }
}
