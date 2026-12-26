package com.tgpowersuite.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AppUpdaterTest {

    @Test
    fun normalizeVersionStripsWhitespaceAndLeadingV() {
        assertEquals("1.2.3", AppUpdater.normalizeVersion("1.2.3"))
        assertEquals("1.2.3", AppUpdater.normalizeVersion("v1.2.3"))
        assertEquals("1.2.3", AppUpdater.normalizeVersion("V1.2.3"))
        assertEquals("2.0.0-beta.1", AppUpdater.normalizeVersion("  v2.0.0-beta.1  "))
        assertEquals("", AppUpdater.normalizeVersion("   "))
    }

    @Test
    fun compareSemverHandlesCorePreReleaseAndBuildMetadata() {
        assertTrue(AppUpdater.compareSemver("2.0.0", "1.9.9") > 0)
        assertTrue(AppUpdater.compareSemver("1.2.0", "1.1.9") > 0)
        assertTrue(AppUpdater.compareSemver("1.1.2", "1.1.1") > 0)
        assertEquals(0, AppUpdater.compareSemver("1.2", "1.2.0"))
        assertEquals(0, AppUpdater.compareSemver("1.2.0+build42", "1.2.0"))

        assertTrue(AppUpdater.compareSemver("1.2.0", "1.2.0-beta.1") > 0)
        assertTrue(AppUpdater.compareSemver("1.2.0-beta.1", "1.2.0") < 0)

        assertTrue(AppUpdater.compareSemver("1.2.0-beta.2", "1.2.0-beta.1") > 0)
        assertTrue(AppUpdater.compareSemver("1.2.0-alpha.1", "1.2.0-beta.1") < 0)
        assertEquals(0, AppUpdater.compareSemver("1.2.0-rc.1", "1.2.0-rc.1"))
    }

    @Test
    fun isReleaseEligibleMajorOnlyModeRejectsMinorAndBeta() {
        assertTrue(
            AppUpdater.isReleaseEligible(
                remoteVersion = "2.0.0",
                localVersion = "1.1.0",
                isPrerelease = false,
                includeMinor = false,
                includeBeta = false,
            ),
        )
        assertFalse(
            AppUpdater.isReleaseEligible(
                remoteVersion = "1.2.0",
                localVersion = "1.1.0",
                isPrerelease = false,
                includeMinor = false,
                includeBeta = false,
            ),
        )
        assertFalse(
            AppUpdater.isReleaseEligible(
                remoteVersion = "1.1.1",
                localVersion = "1.1.0",
                isPrerelease = false,
                includeMinor = false,
                includeBeta = false,
            ),
        )
        assertFalse(
            AppUpdater.isReleaseEligible(
                remoteVersion = "2.0.0-beta.1",
                localVersion = "1.1.0",
                isPrerelease = false,
                includeMinor = false,
                includeBeta = false,
            ),
        )
        assertFalse(
            AppUpdater.isReleaseEligible(
                remoteVersion = "2.0.0",
                localVersion = "1.1.0",
                isPrerelease = true,
                includeMinor = false,
                includeBeta = false,
            ),
        )
    }

    @Test
    fun isReleaseEligibleWithMinorAndBetaEnabledAllowsMajorMinorAndPrereleaseUpdates() {
        assertTrue(
            AppUpdater.isReleaseEligible(
                remoteVersion = "2.0.0",
                localVersion = "1.1.0",
                isPrerelease = false,
                includeMinor = true,
                includeBeta = true,
            ),
        )
        assertTrue(
            AppUpdater.isReleaseEligible(
                remoteVersion = "2.0.0-beta.1",
                localVersion = "1.1.0",
                isPrerelease = true,
                includeMinor = true,
                includeBeta = true,
            ),
        )
        assertTrue(
            AppUpdater.isReleaseEligible(
                remoteVersion = "1.2.0",
                localVersion = "1.1.0",
                isPrerelease = false,
                includeMinor = true,
                includeBeta = true,
            ),
        )
        assertTrue(
            AppUpdater.isReleaseEligible(
                remoteVersion = "1.2.0-alpha.1",
                localVersion = "1.1.0",
                isPrerelease = false,
                includeMinor = true,
                includeBeta = true,
            ),
        )
        assertFalse(
            AppUpdater.isReleaseEligible(
                remoteVersion = "1.1.0",
                localVersion = "1.1.0",
                isPrerelease = false,
                includeMinor = true,
                includeBeta = true,
            ),
        )
        assertFalse(
            AppUpdater.isReleaseEligible(
                remoteVersion = "1.1.0-beta.1",
                localVersion = "1.1.0",
                isPrerelease = true,
                includeMinor = true,
                includeBeta = true,
            ),
        )
    }

    @Test
    fun isReleaseEligibleWithBetaOnlyRejectsStableMinorButAllowsPrerelease() {
        assertFalse(
            AppUpdater.isReleaseEligible(
                remoteVersion = "1.2.0",
                localVersion = "1.1.0",
                isPrerelease = false,
                includeMinor = false,
                includeBeta = true,
            ),
        )
        assertTrue(
            AppUpdater.isReleaseEligible(
                remoteVersion = "1.2.0-beta.1",
                localVersion = "1.1.0",
                isPrerelease = true,
                includeMinor = false,
                includeBeta = true,
            ),
        )
    }

    @Test
    fun selectBestApkAssetPrefersExactAbiOrderAndFallsBackToUniversal() {
        val assets = listOf(
            AppUpdater.ApkAsset("TPot.G-1.2.0-android-tv-universal.apk", "https://example.com/tv-universal.apk", 100L),
            AppUpdater.ApkAsset("TPot.G-1.2.0-android-tv-armeabi-v7a.apk", "https://example.com/tv-v7a.apk", 60L),
            AppUpdater.ApkAsset("TPot.G-1.2.0-android-tv-arm64-v8a.apk", "https://example.com/tv-arm64.apk", 65L),
            AppUpdater.ApkAsset("TPot.G-1.2.0-android-phone-arm64-v8a.apk", "https://example.com/phone-arm64.apk", 64L),
        )

        val arm64First = AppUpdater.selectBestApkAsset(
            assets = assets,
            flavor = "tv",
            supportedAbis = listOf("arm64-v8a", "armeabi-v7a"),
        )
        assertEquals("TPot.G-1.2.0-android-tv-arm64-v8a.apk", arm64First?.name)

        val v7aOnly = AppUpdater.selectBestApkAsset(
            assets = assets,
            flavor = "tv",
            supportedAbis = listOf("armeabi-v7a"),
        )
        assertEquals("TPot.G-1.2.0-android-tv-armeabi-v7a.apk", v7aOnly?.name)

        val v7aBeforeArm64 = AppUpdater.selectBestApkAsset(
            assets = assets,
            flavor = "tv",
            supportedAbis = listOf("armeabi-v7a", "arm64-v8a"),
        )
        assertEquals("TPot.G-1.2.0-android-tv-armeabi-v7a.apk", v7aBeforeArm64?.name)

        val fallback = AppUpdater.selectBestApkAsset(
            assets = assets,
            flavor = "tv",
            supportedAbis = listOf("mips"),
        )
        assertEquals("TPot.G-1.2.0-android-tv-universal.apk", fallback?.name)
    }

    @Test
    fun selectBestApkAssetHandlesX8664EmulatorAndIgnoresWrongFlavor() {
        val assets = listOf(
            AppUpdater.ApkAsset("TPot.G-1.2.0-android-phone-x86_64.apk", "https://example.com/phone-x86_64.apk", 70L),
            AppUpdater.ApkAsset("TPot.G-1.2.0-android-tv-x86.apk", "https://example.com/tv-x86.apk", 68L),
            AppUpdater.ApkAsset("TPot.G-1.2.0-android-tv-x86_64.apk", "https://example.com/tv-x86_64.apk", 72L),
            AppUpdater.ApkAsset("TPot.G-1.2.0-android-tv-universal.apk", "https://example.com/tv-universal.apk", 100L),
        )

        val emulator = AppUpdater.selectBestApkAsset(
            assets = assets,
            flavor = "tv",
            supportedAbis = listOf("x86_64", "x86"),
        )
        assertEquals("TPot.G-1.2.0-android-tv-x86_64.apk", emulator?.name)

        val phoneOnlyAssets = listOf(
            AppUpdater.ApkAsset("TPot.G-1.2.0-android-phone-arm64-v8a.apk", "https://example.com/phone-arm64.apk", 64L),
            AppUpdater.ApkAsset("TPot.G-1.2.0-android-phone-universal.apk", "https://example.com/phone-universal.apk", 99L),
        )
        assertNull(
            AppUpdater.selectBestApkAsset(
                assets = phoneOnlyAssets,
                flavor = "tv",
                supportedAbis = listOf("arm64-v8a"),
            ),
        )
    }

    @Test
    fun selectBestApkAssetFallsBackToUniversalReleaseWithoutAbiSplits() {
        val legacyReleaseAssets = listOf(
            AppUpdater.ApkAsset("TPot.G-1.2.0-android-tv-universal.apk", "https://example.com/tv-universal.apk", 100L),
            AppUpdater.ApkAsset("TPot.G-1.2.0-android-phone-universal.apk", "https://example.com/phone-universal.apk", 95L),
        )
        val selected = AppUpdater.selectBestApkAsset(
            assets = legacyReleaseAssets,
            flavor = "tv",
            supportedAbis = listOf("arm64-v8a", "armeabi-v7a"),
        )
        assertEquals("TPot.G-1.2.0-android-tv-universal.apk", selected?.name)
    }

    @Test
    fun parseSha256SumsHandlesMissingAndMatchingEntries() {
        val validDigest = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
        val sums = """
            # Release checksums
            $validDigest  dist/TPot.G-1.2.0-android-tv-arm64-v8a.apk
            not-a-digest  TPot.G-1.2.0-android-tv-universal.apk
        """.trimIndent()

        assertEquals(validDigest, AppUpdater.parseSha256Sums(sums, "TPot.G-1.2.0-android-tv-arm64-v8a.apk"))
        assertNull(AppUpdater.parseSha256Sums(sums, "TPot.G-1.2.0-android-tv-universal.apk"))
        assertNull(AppUpdater.parseSha256Sums(sums, "TPot.G-1.2.0-android-tv-x86_64.apk"))
        assertNull(AppUpdater.parseSha256Sums("", "TPot.G-1.2.0-android-tv-arm64-v8a.apk"))
    }
}
