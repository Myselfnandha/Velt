package com.tgpowersuite.app

import com.tgpowersuite.app.core.AuthSignInResponse
import com.tgpowersuite.app.core.CoreMedia
import com.tgpowersuite.app.core.CoreMessage
import com.tgpowersuite.app.core.CoreTask
import com.tgpowersuite.app.data.CredentialStore
import com.tgpowersuite.app.service.ExternalPlayerLauncher
import com.tgpowersuite.app.service.MediaDownloadManager
import com.tgpowersuite.app.service.SnifferWatchlistWorker
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FoundationUnitTest {

    @Test
    fun resolveMimeTypeUsesDeclaredOrFallsBackToExtension() {
        assertEquals("video/mp4", ExternalPlayerLauncher.resolveMimeType("movie.bin", "video/mp4"))
        assertEquals(
            "video/x-matroska",
            ExternalPlayerLauncher.resolveMimeType("Episode.01.MKV", "application/octet-stream"),
        )
        assertEquals("audio/flac", ExternalPlayerLauncher.resolveMimeType("track.flac", null))
        assertEquals("video/*", ExternalPlayerLauncher.resolveMimeType("unknown.dat", ""))
    }

    @Test
    fun sanitizeFilenameStripsIllegalCharacters() {
        assertEquals("dir_sub_file_name.mkv", MediaDownloadManager.sanitizeFilename("dir/sub:file*name.mkv"))
        assertTrue(MediaDownloadManager.sanitizeFilename("   ").startsWith("tg_media_"))
    }

    @Test
    fun snifferPatternMatchingSupportsWildcardsKeywordsAndRegex() {
        val videoMsg = CoreMessage(
            messageId = 42L,
            chatId = 100L,
            date = 1700000000L,
            senderName = "Bot",
            text = "New release S02E05 1080p",
            links = emptyList(),
            media = CoreMedia(
                kind = "video",
                filename = "Show.S02E05.1080p.WEB-DL.mkv",
                mimeType = "video/x-matroska",
                sizeBytes = 1_500_000_000L,
                durationSecs = 2700,
                width = 1920,
                height = 1080,
                dcId = 4,
                docId = 999L,
                accessHash = 12345L,
                fileRefB64 = "",
                hasThumb = true,
            ),
        )
        val textOnlyMsg = videoMsg.copy(messageId = 43L, text = "Hello world", media = null)

        assertTrue(SnifferWatchlistWorker.matchesPattern("*", videoMsg))
        assertFalse(SnifferWatchlistWorker.matchesPattern("*", textOnlyMsg))
        assertTrue(SnifferWatchlistWorker.matchesPattern("4k, 1080p", videoMsg))
        assertFalse(SnifferWatchlistWorker.matchesPattern("720p, xvid", videoMsg))
        assertTrue(SnifferWatchlistWorker.matchesPattern("regex:S\\d{2}E\\d{2}", videoMsg))
        assertFalse(SnifferWatchlistWorker.matchesPattern("regex:[unclosed", videoMsg))
    }

    @Test
    fun coreModelsComputeProgressAndTerminalStates() {
        val running = CoreTask("t1", "upload", "running", 50L, 200L, 1024L, null)
        assertEquals(25, running.progressPercent)
        assertFalse(running.isTerminal)
        assertFalse(running.isSuccess)

        val completed = CoreTask("t1", "upload", "completed", 200L, 200L, 0L, null)
        assertEquals(100, completed.progressPercent)
        assertTrue(completed.isTerminal)
        assertTrue(completed.isSuccess)

        val failed = CoreTask("t1", "upload", "failed", 20L, 200L, 0L, "network error")
        assertTrue(failed.isTerminal)
        assertFalse(failed.isSuccess)

        assertTrue(AuthSignInResponse("authorized").isAuthorized)
        assertTrue(AuthSignInResponse("password_required", "my hint").isPasswordRequired)
    }

    @Test
    fun sessionKeyHexEncodingAndValidationHandleValidAndInvalidInputs() {
        val sequentialBytes = ByteArray(32) { it.toByte() }
        val sequentialHex = CredentialStore.bytesToHex(sequentialBytes)
        assertEquals(64, sequentialHex.length)
        assertEquals(
            "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f",
            sequentialHex,
        )
        assertTrue(CredentialStore.isValidSessionKeyHex(sequentialHex))

        val highBytes = ByteArray(32) { (0xE0 + (it % 32)).toByte() }
        val highHex = CredentialStore.bytesToHex(highBytes)
        assertEquals(64, highHex.length)
        assertTrue(highHex.all { it in '0'..'9' || it in 'a'..'f' })
        assertTrue(CredentialStore.isValidSessionKeyHex(highHex))
        assertTrue(CredentialStore.isValidSessionKeyHex(highHex.uppercase()))

        assertFalse(CredentialStore.isValidSessionKeyHex(""))
        assertFalse(CredentialStore.isValidSessionKeyHex(sequentialHex.dropLast(1)))
        assertFalse(CredentialStore.isValidSessionKeyHex("${sequentialHex}0"))
        assertFalse(CredentialStore.isValidSessionKeyHex("g".repeat(64)))
        assertFalse(CredentialStore.isValidSessionKeyHex("${sequentialHex.dropLast(1)}z"))
        assertFalse(CredentialStore.isValidSessionKeyHex("${sequentialHex.dropLast(1)} "))
        assertFalse(CredentialStore.isValidSessionKeyHex(" $sequentialHex "))
    }
}
