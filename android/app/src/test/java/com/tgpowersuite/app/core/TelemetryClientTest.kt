package com.tgpowersuite.app.core

import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.UUID

class TelemetryClientTest {

    @Test
    fun isEnabledDefaultsToTrueAndPersistsToggle() {
        val context = FakePrefsContext()
        assertTrue(TelemetryClient.isEnabled(context))

        TelemetryClient.setEnabled(context, false)
        assertFalse(TelemetryClient.isEnabled(context))

        TelemetryClient.setEnabled(context, true)
        assertTrue(TelemetryClient.isEnabled(context))
    }

    @Test
    fun getOrCreateInstallIdReturnsStableUuid() {
        val prefs = InMemorySharedPreferences()
        val context1 = FakePrefsContext(prefs)
        val context2 = FakePrefsContext(prefs)

        val first = TelemetryClient.getOrCreateInstallId(context1)
        val second = TelemetryClient.getOrCreateInstallId(context2)

        assertTrue(first.isNotBlank())
        assertEquals(first, second)
        // Must parse as a valid UUID
        UUID.fromString(first)

        // Distinct backing prefs produce a distinct install ID
        val other = TelemetryClient.getOrCreateInstallId(FakePrefsContext())
        assertNotEquals(first, other)
    }

    @Test
    fun buildPayloadConstructsAnonymizedPayloadAndStripsPiiMeta() {
        val payload = TelemetryClient.buildPayload(
            installId = "11111111-2222-3333-4444-555555555555",
            event = "playback_start",
            player = "  exo  ",
            durationMs = 1234L,
            errorCode = "  ",
            meta = mapOf(
                "user_id" to 123456L,
                "USERID" to "999",
                "phone" to "+15551234567",
                "Phone_Number" to "+15551234567",
                "chat_id" to -100123L,
                "chatid" to -100123L,
                "filename" to "secret.mkv",
                "file_name" to "secret.mkv",
                "path" to "/storage/emulated/0/secret.mkv",
                "token" to "abc-secret-token",
                "session" to "deadbeef",
                "  " to "ignored-blank-key",
                "nullable" to null,
                "source" to "cinema",
                "retry_count" to 2,
                "is_tv" to true,
            ),
        )

        assertEquals("11111111-2222-3333-4444-555555555555", payload.getString("install_id"))
        assertEquals("playback_start", payload.getString("event"))
        assertTrue(payload.has("app_version"))
        assertTrue(payload.has("flavor"))
        assertEquals("exo", payload.getString("player"))
        assertEquals(1234L, payload.getLong("duration_ms"))
        assertFalse(payload.has("error_code"))

        val meta = payload.getJSONObject("meta")
        assertEquals(3, meta.length())
        assertEquals("cinema", meta.getString("source"))
        assertEquals(2, meta.getInt("retry_count"))
        assertTrue(meta.getBoolean("is_tv"))
    }

    @Test
    fun buildPayloadOmitsMetaWhenAllEntriesAreBlockedOrNull() {
        val payload = TelemetryClient.buildPayload(
            installId = "11111111-2222-3333-4444-555555555555",
            event = "app_open",
            player = null,
            durationMs = null,
            errorCode = "E_TIMEOUT",
            meta = mapOf(
                "user_id" to 42L,
                "phone" to "+1000",
                "token" to "secret",
                "empty" to null,
            ),
        )

        assertEquals("E_TIMEOUT", payload.getString("error_code"))
        assertFalse(payload.has("player"))
        assertFalse(payload.has("duration_ms"))
        assertFalse(payload.has("meta"))
    }

    private class FakePrefsContext(
        private val prefs: InMemorySharedPreferences = InMemorySharedPreferences(),
    ) : ContextWrapper(null) {
        override fun getApplicationContext(): Context = this
        override fun getSharedPreferences(name: String?, mode: Int): SharedPreferences = prefs
    }

    private class InMemorySharedPreferences : SharedPreferences {
        private val data = linkedMapOf<String, Any?>()

        override fun getAll(): MutableMap<String, *> = data.toMutableMap()
        override fun getString(key: String?, defValue: String?): String? =
            (data[key] as? String) ?: defValue

        @Suppress("UNCHECKED_CAST")
        override fun getStringSet(key: String?, defValues: MutableSet<String>?): MutableSet<String>? =
            (data[key] as? MutableSet<String>) ?: defValues

        override fun getInt(key: String?, defValue: Int): Int =
            (data[key] as? Int) ?: defValue

        override fun getLong(key: String?, defValue: Long): Long =
            (data[key] as? Long) ?: defValue

        override fun getFloat(key: String?, defValue: Float): Float =
            (data[key] as? Float) ?: defValue

        override fun getBoolean(key: String?, defValue: Boolean): Boolean =
            (data[key] as? Boolean) ?: defValue

        override fun contains(key: String?): Boolean = data.containsKey(key)

        override fun edit(): SharedPreferences.Editor = Editor(data)

        override fun registerOnSharedPreferenceChangeListener(
            listener: SharedPreferences.OnSharedPreferenceChangeListener?,
        ) = Unit

        override fun unregisterOnSharedPreferenceChangeListener(
            listener: SharedPreferences.OnSharedPreferenceChangeListener?,
        ) = Unit

        private class Editor(
            private val target: MutableMap<String, Any?>,
        ) : SharedPreferences.Editor {
            private val pending = linkedMapOf<String, Any?>()
            private var clearAll = false

            override fun putString(key: String?, value: String?): SharedPreferences.Editor = apply {
                if (key != null) pending[key] = value
            }

            override fun putStringSet(key: String?, values: MutableSet<String>?): SharedPreferences.Editor = apply {
                if (key != null) pending[key] = values?.toMutableSet()
            }

            override fun putInt(key: String?, value: Int): SharedPreferences.Editor = apply {
                if (key != null) pending[key] = value
            }

            override fun putLong(key: String?, value: Long): SharedPreferences.Editor = apply {
                if (key != null) pending[key] = value
            }

            override fun putFloat(key: String?, value: Float): SharedPreferences.Editor = apply {
                if (key != null) pending[key] = value
            }

            override fun putBoolean(key: String?, value: Boolean): SharedPreferences.Editor = apply {
                if (key != null) pending[key] = value
            }

            override fun remove(key: String?): SharedPreferences.Editor = apply {
                if (key != null) pending[key] = REMOVE_SENTINEL
            }

            override fun clear(): SharedPreferences.Editor = apply {
                clearAll = true
            }

            override fun commit(): Boolean {
                apply()
                return true
            }

            override fun apply() {
                if (clearAll) target.clear()
                for ((k, v) in pending) {
                    if (v === REMOVE_SENTINEL || v == null) {
                        target.remove(k)
                    } else {
                        target[k] = v
                    }
                }
                pending.clear()
                clearAll = false
            }

            private companion object {
                val REMOVE_SENTINEL = Any()
            }
        }
    }
}
