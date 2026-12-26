package com.tgpowersuite.app.data

import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Real on-device SQLite instrumentation tests for Wave 3 DB v7 composite primary keys
 * and v5 -> v6 -> v7 upgrade migration using an isolated temporary database file.
 * Never touches the user's real `tg_power_suite.db`.
 */
@RunWith(AndroidJUnit4::class)
class LocalDbMigrationTest {

    private val ctx: Context = InstrumentationRegistry.getInstrumentation().targetContext
    private val testDbNames = mutableListOf<String>()

    @After
    fun tearDown() {
        for (name in testDbNames) {
            ctx.deleteDatabase(name)
        }
        testDbNames.clear()
    }

    private fun newDbName(label: String): String {
        val name = "tpotg_test_${label}_${System.nanoTime()}.db"
        testDbNames.add(name)
        return name
    }

    @Test
    fun freshV7IsolatesIdenticalChatAndMessageIdsAcrossAccounts() {
        val dbName = newDbName("fresh_v7")
        val helper = LocalDbHelper(ctx, dbName)
        try {
            helper.upsertContinueWatching(
                chatId = 100L,
                messageId = 200L,
                title = "Movie A",
                filename = "movie_a.mkv",
                positionMs = 11_000L,
                durationMs = 100_000L,
                accountId = "acct_a",
            )
            helper.upsertContinueWatching(
                chatId = 100L,
                messageId = 200L,
                title = "Movie B",
                filename = "movie_b.mkv",
                positionMs = 77_000L,
                durationMs = 200_000L,
                accountId = "acct_b",
            )

            val entryA = helper.getContinueWatchingEntry(100L, 200L, accountId = "acct_a")
            val entryB = helper.getContinueWatchingEntry(100L, 200L, accountId = "acct_b")
            val entryLegacy = helper.getContinueWatchingEntry(100L, 200L, accountId = "legacy")

            assertNotNull(entryA)
            assertNotNull(entryB)
            assertNull(entryLegacy)
            assertEquals("Movie A", entryA!!.title)
            assertEquals(11_000L, entryA.positionMs)
            assertEquals("Movie B", entryB!!.title)
            assertEquals(77_000L, entryB.positionMs)

            helper.deleteContinueWatching(100L, 200L, accountId = "acct_a")
            assertNull(helper.getContinueWatchingEntry(100L, 200L, accountId = "acct_a"))
            assertNotNull(helper.getContinueWatchingEntry(100L, 200L, accountId = "acct_b"))
        } finally {
            helper.close()
        }
    }

    @Test
    fun upgradeFromV5PreservesLegacyRowsAndEnablesCompositeKeys() {
        val dbName = newDbName("upgrade_v5")

        val seedHelper = object : SQLiteOpenHelper(ctx, dbName, null, 5) {
            override fun onCreate(db: SQLiteDatabase) {
                db.execSQL(
                    """
                    CREATE TABLE continue_watching (
                        chat_id INTEGER NOT NULL,
                        message_id INTEGER NOT NULL,
                        title TEXT NOT NULL,
                        filename TEXT NOT NULL,
                        position_ms INTEGER NOT NULL DEFAULT 0,
                        duration_ms INTEGER NOT NULL DEFAULT 0,
                        updated_at INTEGER NOT NULL,
                        PRIMARY KEY (chat_id, message_id)
                    )
                    """.trimIndent()
                )
                db.execSQL(
                    """
                    CREATE TABLE transfer_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        kind TEXT NOT NULL,
                        chat_id INTEGER NOT NULL,
                        message_id INTEGER NOT NULL DEFAULT 0,
                        filename TEXT NOT NULL,
                        size_bytes INTEGER NOT NULL DEFAULT 0,
                        status TEXT NOT NULL,
                        uri_or_path TEXT NOT NULL DEFAULT '',
                        created_at INTEGER NOT NULL
                    )
                    """.trimIndent()
                )
                db.execSQL(
                    """
                    CREATE TABLE watchlist_rules (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        chat_id INTEGER NOT NULL,
                        chat_title TEXT NOT NULL,
                        pattern TEXT NOT NULL,
                        enabled INTEGER NOT NULL DEFAULT 1,
                        last_seen_msg_id INTEGER NOT NULL DEFAULT 0,
                        created_at INTEGER NOT NULL,
                        last_watched_season INTEGER NOT NULL DEFAULT 1,
                        last_watched_episode INTEGER NOT NULL DEFAULT 0
                    )
                    """.trimIndent()
                )
                db.execSQL(
                    """
                    CREATE TABLE sniffer_detections (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        rule_id INTEGER NOT NULL,
                        chat_id INTEGER NOT NULL,
                        message_id INTEGER NOT NULL,
                        title TEXT NOT NULL,
                        filename TEXT NOT NULL,
                        size_bytes INTEGER NOT NULL DEFAULT 0,
                        seen_at INTEGER NOT NULL,
                        watched INTEGER NOT NULL DEFAULT 0,
                        UNIQUE(rule_id, chat_id, message_id),
                        FOREIGN KEY(rule_id) REFERENCES watchlist_rules(id) ON DELETE CASCADE
                    )
                    """.trimIndent()
                )
                db.execSQL(
                    """
                    CREATE TABLE library_cache (
                        chat_id INTEGER NOT NULL,
                        message_id INTEGER NOT NULL,
                        chat_title TEXT NOT NULL DEFAULT '',
                        document_id TEXT,
                        filename TEXT NOT NULL DEFAULT '',
                        title TEXT NOT NULL DEFAULT '',
                        size_bytes INTEGER NOT NULL DEFAULT 0,
                        duration_secs INTEGER NOT NULL DEFAULT 0,
                        width INTEGER NOT NULL DEFAULT 0,
                        height INTEGER NOT NULL DEFAULT 0,
                        resolution TEXT,
                        is_series INTEGER NOT NULL DEFAULT 0,
                        series_name TEXT,
                        season INTEGER,
                        episode INTEGER,
                        has_thumb INTEGER NOT NULL DEFAULT 0,
                        thumb_url TEXT,
                        stream_url TEXT,
                        mime_type TEXT NOT NULL DEFAULT 'video/mp4',
                        date_epoch_secs INTEGER NOT NULL DEFAULT 0,
                        source_count INTEGER NOT NULL DEFAULT 1,
                        scope TEXT NOT NULL DEFAULT 'all',
                        category TEXT NOT NULL DEFAULT 'all',
                        cached_at INTEGER NOT NULL DEFAULT 0,
                        PRIMARY KEY (chat_id, message_id)
                    )
                    """.trimIndent()
                )
                db.execSQL(
                    "INSERT INTO continue_watching VALUES (42, 99, 'Legacy Movie', 'legacy.mkv', 55000, 120000, 1700000000000)"
                )
            }

            override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {}
        }
        seedHelper.writableDatabase.close()
        seedHelper.close()

        val helper = LocalDbHelper(ctx, dbName)
        try {
            val legacy = helper.getContinueWatchingEntry(42L, 99L, accountId = LocalDbHelper.LEGACY_ACCOUNT_ID)
            assertNotNull("Legacy row must be preserved under 'legacy' account_id", legacy)
            assertEquals("Legacy Movie", legacy!!.title)
            assertEquals(55_000L, legacy.positionMs)

            helper.upsertContinueWatching(
                chatId = 42L,
                messageId = 99L,
                title = "Acct A Movie",
                filename = "acct_a.mkv",
                positionMs = 12_000L,
                durationMs = 120_000L,
                accountId = "acct_a",
            )
            assertEquals("Legacy Movie", helper.getContinueWatchingEntry(42L, 99L, "legacy")!!.title)
            assertEquals("Acct A Movie", helper.getContinueWatchingEntry(42L, 99L, "acct_a")!!.title)
        } finally {
            helper.close()
        }
    }
}
