package com.tgpowersuite.app.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CredentialStoreLanUrlTest {

    @Test
    fun normalizeLanUrlAddsHttpSchemeWhenMissing() {
        assertEquals("", CredentialStore.normalizeLanUrl("   "))
        assertEquals("http://192.168.1.10:8080", CredentialStore.normalizeLanUrl("192.168.1.10:8080/"))
        assertEquals("https://nas.local:8443", CredentialStore.normalizeLanUrl("https://nas.local:8443/"))
        assertEquals("http://127.0.0.1:8099", CredentialStore.normalizeLanUrl("http://127.0.0.1:8099"))
    }

    @Test
    fun isCleartextLanUrlFlagsRemoteHttpAndAllowsHttpsAndLoopback() {
        assertFalse(CredentialStore.isCleartextLanUrl(""))
        assertFalse(CredentialStore.isCleartextLanUrl("https://192.168.1.10:8443"))
        assertFalse(CredentialStore.isCleartextLanUrl("http://127.0.0.1:8099"))
        assertFalse(CredentialStore.isCleartextLanUrl("http://localhost:8099"))

        assertTrue(CredentialStore.isCleartextLanUrl("192.168.1.10:8080"))
        assertTrue(CredentialStore.isCleartextLanUrl("http://192.168.1.10:8080"))
        assertTrue(CredentialStore.isCleartextLanUrl("http://127.0.0.1.evil.com:8080"))
        assertTrue(CredentialStore.isCleartextLanUrl("http://localhost.evil.com:8080"))
    }
}
