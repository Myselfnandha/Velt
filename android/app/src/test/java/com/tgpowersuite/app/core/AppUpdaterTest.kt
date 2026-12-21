package com.tgpowersuite.app.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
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

        // Stable release is newer than pre-release of the same core version
        assertTrue(AppUpdater.compareSemver("1.2.0", "1.2.0-beta.1") > 0)
        assertTrue(AppUpdater.compareSemver("1.2.0-beta.1", "1.2.0") < 0)

        // Pre-release ordering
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
        // Major update eligibility when minor & beta are both enabled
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
        // Same or older versions are never eligible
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
}
