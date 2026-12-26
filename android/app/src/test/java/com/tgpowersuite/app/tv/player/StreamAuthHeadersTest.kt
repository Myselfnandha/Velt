package com.tgpowersuite.app.tv.player

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class StreamAuthHeadersTest {

    @Test
    fun buildHeaderMapReturnsCoreTokenForExactLoopbackHosts() {
        val token = "secret-core-token"
        assertEquals(
            mapOf("X-Core-Token" to token),
            StreamAuthHeaders.buildHeaderMap("http://127.0.0.1:8080/stream/1/2", token),
        )
        assertEquals(
            mapOf("X-Core-Token" to token),
            StreamAuthHeaders.buildHeaderMap("https://127.0.0.1:8443/stream/1/2", token),
        )
        assertEquals(
            mapOf("X-Core-Token" to token),
            StreamAuthHeaders.buildHeaderMap("http://localhost:8080/stream/1/2", token),
        )
        assertEquals(
            mapOf("X-Core-Token" to token),
            StreamAuthHeaders.buildHeaderMap("https://LOCALHOST/stream", token),
        )
    }

    @Test
    fun buildHeaderMapRejectsLookalikeHostsForCoreToken() {
        val token = "secret-core-token"
        val lookalikes = listOf(
            "http://127.0.0.1.evil.example/stream",
            "https://127.0.0.1.evil.example:8080/stream",
            "http://localhost.evil.example/stream",
            "http://evil.example/http://127.0.0.1",
            "http://evil.example/?next=http://localhost",
            "http://127.0.0.1@evil.example/stream",
            "http://localhost@evil.example/stream",
            "ftp://127.0.0.1/stream",
        )
        for (url in lookalikes) {
            val headers = StreamAuthHeaders.buildHeaderMap(url, token)
            assertNull("Expected no X-Core-Token for $url", headers["X-Core-Token"])
            assertEquals("Bearer $token", headers["Authorization"])
            assertFalse("Expected isLocalCoreUrl=false for $url", StreamAuthHeaders.isLocalCoreUrl(url))
        }
    }

    @Test
    fun buildHeaderMapReturnsEmptyWhenTokenMissingOrBlank() {
        assertTrue(StreamAuthHeaders.buildHeaderMap("http://127.0.0.1:8080/stream", null).isEmpty())
        assertTrue(StreamAuthHeaders.buildHeaderMap("http://127.0.0.1:8080/stream", "   ").isEmpty())
    }
}
