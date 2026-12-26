package com.tgpowersuite.app.core

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CoreApiClientTest {

    private val client = CoreApiClient(port = 8080, authToken = "test-token")

    @Test
    fun normalizeLanBaseUrlTrimsSlashesAndPrependsHttpWhenMissing() {
        assertEquals("", CoreApiClient.normalizeLanBaseUrl(""))
        assertEquals("", CoreApiClient.normalizeLanBaseUrl("   "))
        assertEquals("http://192.168.1.50:8080", CoreApiClient.normalizeLanBaseUrl("192.168.1.50:8080"))
        assertEquals("http://192.168.1.50:8080", CoreApiClient.normalizeLanBaseUrl("  http://192.168.1.50:8080/  "))
        assertEquals("HTTPS://nas.local:8443", CoreApiClient.normalizeLanBaseUrl("HTTPS://nas.local:8443///"))
    }

    @Test
    fun jsonOptSafeHelpersHandleMissingAndNullValues() {
        val obj = JSONObject()
            .put("str", "hello")
            .put("empty_str", "")
            .put("null_field", JSONObject.NULL)
            .put("num_long", 9876543210L)
            .put("num_int", 42)
            .put("num_double", 3.5)

        with(client) {
            assertEquals("hello", obj.optNullableString("str"))
            assertNull(obj.optNullableString("empty_str"))
            assertNull(obj.optNullableString("null_field"))
            assertNull(obj.optNullableString("missing"))

            assertEquals("fallback", obj.optSafeString("null_field", "fallback"))
            assertEquals("fallback", obj.optSafeString("missing", "fallback"))
            assertEquals("hello", obj.optSafeString("str", "fallback"))

            assertEquals(9876543210L, obj.optSafeLong("num_long", 0L))
            assertEquals(-1L, obj.optSafeLong("null_field", -1L))

            assertEquals(42, obj.optSafeInt("num_int", 0))
            assertEquals(7, obj.optSafeInt("null_field", 7))

            assertEquals(3.5, obj.optSafeDouble("num_double", 0.0), 0.0001)
            assertEquals(1.25, obj.optSafeDouble("null_field", 1.25), 0.0001)
        }
    }

    @Test
    fun extractErrorPairParsesStructuredAndPlainErrors() {
        assertEquals(null to "Empty error response", client.extractErrorPair("   "))
        assertEquals(
            "AUTH_REQUIRED" to "Session expired",
            client.extractErrorPair("""{"error":"AUTH_REQUIRED","message":"Session expired"}"""),
        )
        assertEquals(
            null to "Invalid token",
            client.extractErrorPair("""{"detail":"Invalid token"}"""),
        )
        assertEquals(
            null to "plain text error",
            client.extractErrorPair("plain text error"),
        )
    }

    @Test
    fun parseAccountAndAuthResponsesHandleNullsAndFlags() {
        val acc = client.parseAccount(
            JSONObject()
                .put("slot", 0)
                .put("connected", true)
                .put("authorized", true)
                .put("user_id", 12345L)
                .put("name", "Nandha")
                .put("username", JSONObject.NULL)
                .put("phone", "+910000000000")
                .put("is_premium", true)
                .put("has_saved_session", true),
        )
        assertEquals(0, acc.slot)
        assertTrue(acc.connected)
        assertTrue(acc.authorized)
        assertEquals(12345L, acc.userId)
        assertEquals("Nandha", acc.name)
        assertNull(acc.username)
        assertEquals("+910000000000", acc.phone)
        assertTrue(acc.isPremium)
        assertTrue(acc.hasSavedSession)

        val signIn = client.parseSignInResponse(
            JSONObject()
                .put("status", "password_required")
                .put("hint", "my pet"),
        )
        assertTrue(signIn.isPasswordRequired)
        assertFalse(signIn.isAuthorized)
        assertEquals("my pet", signIn.hint)

        val qr = client.parseQrLoginResponse(
            JSONObject()
                .put("status", "pending")
                .put("login_token_id", "tok_1")
                .put("url", "tg://login?token=abc")
                .put("expires", 30),
        )
        assertTrue(qr.isPending)
        assertEquals("tok_1", qr.loginTokenId)
        assertEquals("tg://login?token=abc", qr.url)
        assertEquals(30, qr.expires)
    }

    @Test
    fun parseMessageAndTaskHandleMediaLinksAndDefaults() {
        val msgJson = JSONObject()
            .put("message_id", 555L)
            .put("date", 1700000000L)
            .put("sender_name", "CinemaBot")
            .put("text", "Watch now")
            .put("links", JSONArray().put("https://example.com").put("").put("null"))
            .put(
                "media",
                JSONObject()
                    .put("kind", "video")
                    .put("filename", "")
                    .put("mime_type", "video/x-matroska")
                    .put("size_bytes", 1024L * 1024L)
                    .put("duration_secs", 3600.0)
                    .put("width", 1920)
                    .put("height", 1080)
                    .put("dc_id", 4)
                    .put("doc_id", 777L)
                    .put("access_hash", 888L)
                    .put("file_ref_b64", "AAAA")
                    .put("has_thumb", true),
            )

        val msg = client.parseMessage(msgJson, fallbackChatId = -100999L)
        assertEquals(555L, msg.messageId)
        assertEquals(-100999L, msg.chatId)
        assertEquals(listOf("https://example.com"), msg.links)
        assertNotNull(msg.media)
        assertEquals("media_555", msg.media!!.filename)
        assertEquals(3600, msg.media!!.durationSecs)
        assertTrue(msg.media!!.hasThumb)

        val task = client.parseTask(
            JSONObject()
                .put("task_id", "t-1")
                .put("kind", "download")
                .put("status", "completed")
                .put("progress_bytes", 100L)
                .put("total_bytes", 100L)
                .put("speed_bps", 5000L)
                .put("error", JSONObject.NULL),
        )
        assertEquals("t-1", task.taskId)
        assertTrue(task.isTerminal)
        assertTrue(task.isSuccess)
        assertEquals(100, task.progressPercent)
        assertNull(task.error)
    }

    @Test
    fun parseBackendLibraryItemHandlesPolymorphicFieldsAndFallbacks() {
        val obj = JSONObject()
            .put("chat_id", "-100123456")
            .put("chat_title", "")
            .put("message_id", 9001L)
            .put("document_id", JSONObject.NULL)
            .put("filename", "")
            .put("title", "Dune Part Two")
            .put("file_size", 4_200_000_000L)
            .put("duration", 9960.5)
            .put("width", 3840)
            .put("height", 2160)
            .put("resolution", "4K")
            .put("is_series", false)
            .put("has_thumb", true)
            .put("thumb_url", "/api/thumb/9001")
            .put("stream_url", "/api/stream/9001")
            .put("mime_type", "")
            .put("date", "1700001234")
            .put("source_count", 0)

        val item = CoreApiClient.parseBackendLibraryItem(obj)
        assertEquals(-100123456L, item.chatId)
        assertEquals("Chat -100123456", item.chatTitle)
        assertEquals(9001L, item.messageId)
        assertNull(item.documentId)
        assertEquals("Dune Part Two", item.filename)
        assertEquals("Dune Part Two", item.title)
        assertEquals(4_200_000_000L, item.sizeBytes)
        assertEquals(9960, item.durationSecs)
        assertEquals("4K", item.resolution)
        assertEquals("video/mp4", item.mimeType)
        assertEquals(1700001234L, item.dateEpochSecs)
        assertEquals(1, item.sourceCount)
    }

    @Test
    fun buildChatPhotoPathIncludesVersionAndRefreshParamsWhenSet() {
        assertEquals("/v1/chat_photo/-100123", CoreApiClient.buildChatPhotoPath(-100123L))
        assertEquals(
            "/v1/chat_photo/-100123?v=998877",
            CoreApiClient.buildChatPhotoPath(-100123L, photoId = "998877"),
        )
        assertEquals(
            "/v1/chat_photo/-100123?refresh=true",
            CoreApiClient.buildChatPhotoPath(-100123L, photoId = "   ", refresh = true),
        )
        assertEquals(
            "/v1/chat_photo/-100123?v=abc+1&refresh=true",
            CoreApiClient.buildChatPhotoPath(-100123L, photoId = "abc 1", refresh = true),
        )
    }
}
