package com.tgpowersuite.app.data

import android.content.ContentValues
import android.content.Context
import android.database.Cursor
import android.database.DatabaseErrorHandler
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import android.util.Log
import com.tgpowersuite.app.core.BackendLibraryItem

data class ContinueWatchingEntry(
    val chatId: Long,
    val messageId: Long,
    val title: String,
    val filename: String,
    val positionMs: Long,
    val durationMs: Long,
    val updatedAt: Long,
) {
    val progressPercent: Int
        get() = if (durationMs > 0L) ((positionMs * 100L) / durationMs).toInt().coerceIn(0, 100) else 0
}

data class TransferHistoryEntry(
    val id: Long,
    val kind: String,
    val chatId: Long,
    val messageId: Long,
    val filename: String,
    val sizeBytes: Long,
    val status: String,
    val uriOrPath: String,
    val createdAt: Long,
)

data class WatchlistRule(
    val id: Long,
    val chatId: Long,
    val chatTitle: String,
    val pattern: String,
    val enabled: Boolean,
    val lastSeenMsgId: Long,
    val createdAt: Long,
    val lastWatchedSeason: Int = 1,
    val lastWatchedEpisode: Int = 0,
)

data class ParsedEpisodeInfo(
    val showTitle: String,
    val normalizedTitle: String,
    val season: Int,
    val episode: Int,
) {
    val episodeLabel: String
        get() = "S%02dE%02d".format(season, episode)
}

data class SnifferDetection(
    val id: Long,
    val ruleId: Long,
    val chatId: Long,
    val messageId: Long,
    val title: String,
    val filename: String,
    val sizeBytes: Long,
    val seenAt: Long,
    val watched: Boolean,
)

/**
 * Lightweight SQLiteOpenHelper storage (zero Room/kapt overhead) for playback resume state,
 * upload/download transfer history, watchlist rules, sniffer detections, and library cache.
 *
 * Account isolation model (schema v6+):
 * - Account-scoped tables (tagged with `account_id`, defaulting to [LEGACY_ACCOUNT_ID]):
 *   [TABLE_CONTINUE_WATCHING], [TABLE_TRANSFER_HISTORY], [TABLE_WATCHLIST_RULES],
 *   [TABLE_SNIFFER_DETECTIONS], and [TABLE_LIBRARY_CACHE].
 * - Global (database-level): SQLite schema versioning (`user_version`), WAL mode, and FK settings.
 * - Pre-v6 rows migrated from older installs remain explicitly scoped as `'legacy'` and are never
 *   silently reassigned to an arbitrary Telegram account.
 */
class LocalDbHelper(
    context: Context,
    dbName: String = DATABASE_NAME,
) :
    SQLiteOpenHelper(
        context.applicationContext,
        dbName,
        null,
        DATABASE_VERSION,
        createSafeErrorHandler(),
    ) {

    override fun onConfigure(db: SQLiteDatabase) {
        super.onConfigure(db)
        db.setForeignKeyConstraintsEnabled(true)
        db.enableWriteAheadLogging()
    }

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE $TABLE_CONTINUE_WATCHING (
                chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                filename TEXT NOT NULL,
                position_ms INTEGER NOT NULL DEFAULT 0,
                duration_ms INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL,
                account_id TEXT NOT NULL DEFAULT '$LEGACY_ACCOUNT_ID',
                PRIMARY KEY (account_id, chat_id, message_id)
            )
            """.trimIndent()
        )
        db.execSQL(
            "CREATE INDEX idx_continue_updated ON $TABLE_CONTINUE_WATCHING(updated_at DESC)"
        )

        db.execSQL(
            """
            CREATE TABLE $TABLE_TRANSFER_HISTORY (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL DEFAULT 0,
                filename TEXT NOT NULL,
                size_bytes INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL,
                uri_or_path TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL,
                account_id TEXT NOT NULL DEFAULT '$LEGACY_ACCOUNT_ID'
            )
            """.trimIndent()
        )
        db.execSQL(
            "CREATE INDEX idx_transfer_created ON $TABLE_TRANSFER_HISTORY(created_at DESC)"
        )

        db.execSQL(
            """
            CREATE TABLE $TABLE_WATCHLIST_RULES (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                chat_title TEXT NOT NULL,
                pattern TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                last_seen_msg_id INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL,
                last_watched_season INTEGER NOT NULL DEFAULT 1,
                last_watched_episode INTEGER NOT NULL DEFAULT 0,
                account_id TEXT NOT NULL DEFAULT '$LEGACY_ACCOUNT_ID'
            )
            """.trimIndent()
        )

        db.execSQL(
            """
            CREATE TABLE $TABLE_SNIFFER_DETECTIONS (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rule_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                filename TEXT NOT NULL,
                size_bytes INTEGER NOT NULL DEFAULT 0,
                seen_at INTEGER NOT NULL,
                watched INTEGER NOT NULL DEFAULT 0,
                account_id TEXT NOT NULL DEFAULT '$LEGACY_ACCOUNT_ID',
                UNIQUE(rule_id, chat_id, message_id),
                FOREIGN KEY(rule_id) REFERENCES $TABLE_WATCHLIST_RULES(id) ON DELETE CASCADE
            )
            """.trimIndent()
        )
        db.execSQL(
            "CREATE INDEX idx_detections_seen ON $TABLE_SNIFFER_DETECTIONS(seen_at DESC)"
        )

        createLibraryCacheTable(db)
        createPerformanceIndexes(db)
        createAccountIndexes(db)
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        if (oldVersion < 2) {
            db.execSQL("ALTER TABLE $TABLE_WATCHLIST_RULES ADD COLUMN last_watched_season INTEGER NOT NULL DEFAULT 1")
            db.execSQL("ALTER TABLE $TABLE_WATCHLIST_RULES ADD COLUMN last_watched_episode INTEGER NOT NULL DEFAULT 0")
        }
        if (oldVersion < 3) {
            createLibraryCacheTable(db)
        }
        if (oldVersion < 4) {
            migrateSnifferDetectionsCascade(db)
        }
        if (oldVersion < 5) {
            createPerformanceIndexes(db)
        }
        if (oldVersion < 6) {
            migrateAccountIdV6(db)
        }
        if (oldVersion < 7) {
            migrateCompositePrimaryKeysV7(db)
        }
    }

    /**
     * Rebuilds `continue_watching` and `library_cache` so PRIMARY KEY includes `account_id`.
     * Prevents cross-account row overwrites when two accounts share identical (chat_id, message_id).
     */
    private fun migrateCompositePrimaryKeysV7(db: SQLiteDatabase) {
        db.beginTransaction()
        try {
            val tmpContinue = "${TABLE_CONTINUE_WATCHING}_v7"
            db.execSQL("DROP TABLE IF EXISTS $tmpContinue")
            db.execSQL(
                """
                CREATE TABLE $tmpContinue (
                    chat_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    position_ms INTEGER NOT NULL DEFAULT 0,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL,
                    account_id TEXT NOT NULL DEFAULT '$LEGACY_ACCOUNT_ID',
                    PRIMARY KEY (account_id, chat_id, message_id)
                )
                """.trimIndent()
            )
            db.execSQL(
                """
                INSERT OR REPLACE INTO $tmpContinue (
                    chat_id, message_id, title, filename, position_ms, duration_ms, updated_at, account_id
                )
                SELECT chat_id, message_id, title, filename, position_ms, duration_ms, updated_at,
                       COALESCE(NULLIF(TRIM(account_id), ''), '$LEGACY_ACCOUNT_ID')
                FROM $TABLE_CONTINUE_WATCHING
                """.trimIndent()
            )
            db.execSQL("DROP TABLE $TABLE_CONTINUE_WATCHING")
            db.execSQL("ALTER TABLE $tmpContinue RENAME TO $TABLE_CONTINUE_WATCHING")
            db.execSQL("CREATE INDEX IF NOT EXISTS idx_continue_updated ON $TABLE_CONTINUE_WATCHING(updated_at DESC)")

            val tmpCache = "${TABLE_LIBRARY_CACHE}_v7"
            db.execSQL("DROP TABLE IF EXISTS $tmpCache")
            db.execSQL(
                """
                CREATE TABLE $tmpCache (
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
                    account_id TEXT NOT NULL DEFAULT '$LEGACY_ACCOUNT_ID',
                    PRIMARY KEY (account_id, chat_id, message_id)
                )
                """.trimIndent()
            )
            db.execSQL(
                """
                INSERT OR REPLACE INTO $tmpCache (
                    chat_id, message_id, chat_title, document_id, filename, title, size_bytes,
                    duration_secs, width, height, resolution, is_series, series_name, season,
                    episode, has_thumb, thumb_url, stream_url, mime_type, date_epoch_secs,
                    source_count, scope, category, cached_at, account_id
                )
                SELECT chat_id, message_id, chat_title, document_id, filename, title, size_bytes,
                       duration_secs, width, height, resolution, is_series, series_name, season,
                       episode, has_thumb, thumb_url, stream_url, mime_type, date_epoch_secs,
                       source_count, scope, category, cached_at,
                       COALESCE(NULLIF(TRIM(account_id), ''), '$LEGACY_ACCOUNT_ID')
                FROM $TABLE_LIBRARY_CACHE
                """.trimIndent()
            )
            db.execSQL("DROP TABLE $TABLE_LIBRARY_CACHE")
            db.execSQL("ALTER TABLE $tmpCache RENAME TO $TABLE_LIBRARY_CACHE")
            db.execSQL("CREATE INDEX IF NOT EXISTS idx_library_cache_date ON $TABLE_LIBRARY_CACHE(date_epoch_secs DESC, cached_at DESC)")
            db.execSQL("CREATE INDEX IF NOT EXISTS idx_library_cache_chat ON $TABLE_LIBRARY_CACHE(chat_id, date_epoch_secs DESC)")

            createPerformanceIndexes(db)
            createAccountIndexes(db)
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    private fun migrateAccountIdV6(db: SQLiteDatabase) {
        for (table in ACCOUNT_SCOPED_TABLES_DELETE_ORDER) {
            if (!hasColumn(db, table, "account_id")) {
                db.execSQL(
                    "ALTER TABLE $table ADD COLUMN account_id TEXT NOT NULL DEFAULT '$LEGACY_ACCOUNT_ID'"
                )
            }
        }
        createAccountIndexes(db)
    }

    private fun createAccountIndexes(db: SQLiteDatabase) {
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS idx_continue_account_updated ON $TABLE_CONTINUE_WATCHING(account_id, updated_at DESC)"
        )
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS idx_transfer_account_created ON $TABLE_TRANSFER_HISTORY(account_id, created_at DESC)"
        )
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS idx_watchlist_account_enabled_created ON $TABLE_WATCHLIST_RULES(account_id, enabled, created_at DESC)"
        )
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS idx_detections_account_seen ON $TABLE_SNIFFER_DETECTIONS(account_id, seen_at DESC)"
        )
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS idx_library_cache_account_date ON $TABLE_LIBRARY_CACHE(account_id, date_epoch_secs DESC, cached_at DESC)"
        )
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS idx_library_cache_account_scope_cat ON $TABLE_LIBRARY_CACHE(account_id, scope, category)"
        )
    }

    private fun hasColumn(db: SQLiteDatabase, table: String, column: String): Boolean {
        return db.rawQuery("PRAGMA table_info($table)", null).use { cursor ->
            val nameIdx = cursor.getColumnIndex("name")
            while (cursor.moveToNext()) {
                if (nameIdx >= 0 && cursor.getString(nameIdx) == column) return@use true
            }
            false
        }
    }

    private fun createPerformanceIndexes(db: SQLiteDatabase) {
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS idx_detections_chat_msg ON $TABLE_SNIFFER_DETECTIONS(chat_id, message_id)"
        )
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS idx_detections_rule_watched ON $TABLE_SNIFFER_DETECTIONS(rule_id, watched)"
        )
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS idx_library_cache_scope_cat ON $TABLE_LIBRARY_CACHE(scope, category)"
        )
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS idx_library_cache_is_series ON $TABLE_LIBRARY_CACHE(is_series)"
        )
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS idx_watchlist_enabled_created ON $TABLE_WATCHLIST_RULES(enabled, created_at DESC)"
        )
    }

    private fun migrateSnifferDetectionsCascade(db: SQLiteDatabase) {
        val tempTable = "${TABLE_SNIFFER_DETECTIONS}_v4"
        db.execSQL("DROP TABLE IF EXISTS $tempTable")
        db.execSQL(
            """
            CREATE TABLE $tempTable (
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
                FOREIGN KEY(rule_id) REFERENCES $TABLE_WATCHLIST_RULES(id) ON DELETE CASCADE
            )
            """.trimIndent()
        )
        db.execSQL(
            """
            INSERT INTO $tempTable (id, rule_id, chat_id, message_id, title, filename, size_bytes, seen_at, watched)
            SELECT id, rule_id, chat_id, message_id, title, filename, size_bytes, seen_at, watched
            FROM $TABLE_SNIFFER_DETECTIONS
            WHERE rule_id IN (SELECT id FROM $TABLE_WATCHLIST_RULES)
            """.trimIndent()
        )
        db.execSQL("DROP TABLE $TABLE_SNIFFER_DETECTIONS")
        db.execSQL("ALTER TABLE $tempTable RENAME TO $TABLE_SNIFFER_DETECTIONS")
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS idx_detections_seen ON $TABLE_SNIFFER_DETECTIONS(seen_at DESC)"
        )
    }

    private fun createLibraryCacheTable(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS $TABLE_LIBRARY_CACHE (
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
                account_id TEXT NOT NULL DEFAULT '$LEGACY_ACCOUNT_ID',
                PRIMARY KEY (account_id, chat_id, message_id)
            )
            """.trimIndent()
        )
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS idx_library_cache_date ON $TABLE_LIBRARY_CACHE(date_epoch_secs DESC, cached_at DESC)"
        )
        db.execSQL(
            "CREATE INDEX IF NOT EXISTS idx_library_cache_chat ON $TABLE_LIBRARY_CACHE(chat_id, date_epoch_secs DESC)"
        )
    }


    fun upsertContinueWatching(
        chatId: Long,
        messageId: Long,
        title: String,
        filename: String,
        positionMs: Long,
        durationMs: Long,
        updatedAt: Long = System.currentTimeMillis(),
        accountId: String = LEGACY_ACCOUNT_ID,
    ) {
        val values = ContentValues().apply {
            put("chat_id", chatId)
            put("message_id", messageId)
            put("title", title)
            put("filename", filename)
            put("position_ms", positionMs.coerceAtLeast(0L))
            put("duration_ms", durationMs.coerceAtLeast(0L))
            put("updated_at", updatedAt)
            put("account_id", normalizeAccountId(accountId))
        }
        writableDatabase.insertWithOnConflict(
            TABLE_CONTINUE_WATCHING,
            null,
            values,
            SQLiteDatabase.CONFLICT_REPLACE,
        )
    }

    fun getContinueWatchingEntry(
        chatId: Long,
        messageId: Long,
        accountId: String = LEGACY_ACCOUNT_ID,
    ): ContinueWatchingEntry? {
        return readableDatabase.query(
            TABLE_CONTINUE_WATCHING,
            null,
            "chat_id = ? AND message_id = ? AND account_id = ?",
            arrayOf(chatId.toString(), messageId.toString(), normalizeAccountId(accountId)),
            null,
            null,
            null,
        ).use { cursor ->
            if (cursor.moveToFirst()) cursor.toContinueWatching() else null
        }
    }

    fun getContinueWatching(
        limit: Int = 30,
        accountId: String = LEGACY_ACCOUNT_ID,
    ): List<ContinueWatchingEntry> {
        return readableDatabase.query(
            TABLE_CONTINUE_WATCHING,
            null,
            "account_id = ?",
            arrayOf(normalizeAccountId(accountId)),
            null,
            null,
            "updated_at DESC",
            limit.toString(),
        ).mapRows { it.toContinueWatching() }
    }

    fun deleteContinueWatching(
        chatId: Long,
        messageId: Long,
        accountId: String = LEGACY_ACCOUNT_ID,
    ) {
        writableDatabase.delete(
            TABLE_CONTINUE_WATCHING,
            "chat_id = ? AND message_id = ? AND account_id = ?",
            arrayOf(chatId.toString(), messageId.toString(), normalizeAccountId(accountId)),
        )
    }


    fun insertTransfer(
        kind: String,
        chatId: Long,
        messageId: Long,
        filename: String,
        sizeBytes: Long,
        status: String,
        uriOrPath: String = "",
        createdAt: Long = System.currentTimeMillis(),
        accountId: String = LEGACY_ACCOUNT_ID,
    ): Long {
        val values = ContentValues().apply {
            put("kind", kind)
            put("chat_id", chatId)
            put("message_id", messageId)
            put("filename", filename)
            put("size_bytes", sizeBytes)
            put("status", status)
            put("uri_or_path", uriOrPath)
            put("created_at", createdAt)
            put("account_id", normalizeAccountId(accountId))
        }
        return writableDatabase.insert(TABLE_TRANSFER_HISTORY, null, values)
    }

    fun updateTransferStatus(
        id: Long,
        status: String,
        sizeBytes: Long? = null,
        uriOrPath: String? = null,
    ) {
        if (id <= 0L) return
        val values = ContentValues().apply {
            put("status", status)
            if (sizeBytes != null) put("size_bytes", sizeBytes)
            if (uriOrPath != null) put("uri_or_path", uriOrPath)
        }
        writableDatabase.update(
            TABLE_TRANSFER_HISTORY,
            values,
            "id = ?",
            arrayOf(id.toString()),
        )
    }

    fun getTransferHistory(
        limit: Int = 100,
        accountId: String = LEGACY_ACCOUNT_ID,
    ): List<TransferHistoryEntry> {
        return readableDatabase.query(
            TABLE_TRANSFER_HISTORY,
            null,
            "account_id = ?",
            arrayOf(normalizeAccountId(accountId)),
            null,
            null,
            "created_at DESC, id DESC",
            limit.toString(),
        ).mapRows { it.toTransferHistory() }
    }

    fun clearTransferHistory(accountId: String = LEGACY_ACCOUNT_ID) {
        writableDatabase.delete(
            TABLE_TRANSFER_HISTORY,
            "account_id = ?",
            arrayOf(normalizeAccountId(accountId)),
        )
    }


    fun insertWatchlistRule(
        chatId: Long,
        chatTitle: String,
        pattern: String,
        enabled: Boolean = true,
        lastSeenMsgId: Long = 0L,
        createdAt: Long = System.currentTimeMillis(),
        accountId: String = LEGACY_ACCOUNT_ID,
    ): Long {
        val values = ContentValues().apply {
            put("chat_id", chatId)
            put("chat_title", chatTitle)
            put("pattern", pattern.trim())
            put("enabled", if (enabled) 1 else 0)
            put("last_seen_msg_id", lastSeenMsgId)
            put("created_at", createdAt)
            put("account_id", normalizeAccountId(accountId))
        }
        return writableDatabase.insert(TABLE_WATCHLIST_RULES, null, values)
    }

    fun setWatchlistRuleEnabled(ruleId: Long, enabled: Boolean) {
        val values = ContentValues().apply { put("enabled", if (enabled) 1 else 0) }
        writableDatabase.update(
            TABLE_WATCHLIST_RULES,
            values,
            "id = ?",
            arrayOf(ruleId.toString()),
        )
    }

    fun updateWatchlistLastSeen(ruleId: Long, lastSeenMsgId: Long) {
        val values = ContentValues().apply { put("last_seen_msg_id", lastSeenMsgId) }
        writableDatabase.update(
            TABLE_WATCHLIST_RULES,
            values,
            "id = ?",
            arrayOf(ruleId.toString()),
        )
    }

    fun getWatchlistRules(
        enabledOnly: Boolean = false,
        accountId: String = LEGACY_ACCOUNT_ID,
    ): List<WatchlistRule> {
        val scopedId = normalizeAccountId(accountId)
        val selection = if (enabledOnly) "enabled = 1 AND account_id = ?" else "account_id = ?"
        return readableDatabase.query(
            TABLE_WATCHLIST_RULES,
            null,
            selection,
            arrayOf(scopedId),
            null,
            null,
            "created_at DESC, id DESC",
        ).mapRows { it.toWatchlistRule() }
    }

    fun deleteWatchlistRule(ruleId: Long) {
        writableDatabase.delete(TABLE_WATCHLIST_RULES, "id = ?", arrayOf(ruleId.toString()))
    }


    fun insertDetectionIfNew(
        ruleId: Long,
        chatId: Long,
        messageId: Long,
        title: String,
        filename: String,
        sizeBytes: Long,
        seenAt: Long = System.currentTimeMillis(),
        accountId: String = LEGACY_ACCOUNT_ID,
    ): Long {
        val values = ContentValues().apply {
            put("rule_id", ruleId)
            put("chat_id", chatId)
            put("message_id", messageId)
            put("title", title)
            put("filename", filename)
            put("size_bytes", sizeBytes)
            put("seen_at", seenAt)
            put("watched", 0)
            put("account_id", normalizeAccountId(accountId))
        }
        return writableDatabase.insertWithOnConflict(
            TABLE_SNIFFER_DETECTIONS,
            null,
            values,
            SQLiteDatabase.CONFLICT_IGNORE,
        )
    }

    fun getSnifferDetections(
        limit: Int = 100,
        unwatchedOnly: Boolean = false,
        accountId: String = LEGACY_ACCOUNT_ID,
    ): List<SnifferDetection> {
        val scopedId = normalizeAccountId(accountId)
        val selection = if (unwatchedOnly) "watched = 0 AND account_id = ?" else "account_id = ?"
        return readableDatabase.query(
            TABLE_SNIFFER_DETECTIONS,
            null,
            selection,
            arrayOf(scopedId),
            null,
            null,
            "seen_at DESC, id DESC",
            limit.toString(),
        ).mapRows { it.toSnifferDetection() }
    }

    fun markDetectionWatched(detectionId: Long, watched: Boolean = true) {
        val db = writableDatabase
        db.beginTransaction()
        try {
            val values = ContentValues().apply { put("watched", if (watched) 1 else 0) }
            db.update(
                TABLE_SNIFFER_DETECTIONS,
                values,
                "id = ?",
                arrayOf(detectionId.toString()),
            )
            if (watched) {
                val det = db.query(
                    TABLE_SNIFFER_DETECTIONS,
                    null,
                    "id = ?",
                    arrayOf(detectionId.toString()),
                    null,
                    null,
                    null,
                ).use { if (it.moveToFirst()) it.toSnifferDetection() else null }
                if (det != null) {
                    val parsed = parseEpisodeInfo(det.filename.ifBlank { det.title }, det.title)
                    if (parsed != null) {
                        advanceWatchlistProgressInTransaction(db, det.ruleId, parsed.season, parsed.episode)
                    }
                }
            }
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    fun markMessageWatched(chatId: Long, messageId: Long) {
        val values = ContentValues().apply { put("watched", 1) }
        writableDatabase.update(
            TABLE_SNIFFER_DETECTIONS,
            values,
            "chat_id = ? AND message_id = ?",
            arrayOf(chatId.toString(), messageId.toString()),
        )
    }

    /**
     * Advances (last_watched_season, last_watched_episode) monotonically forward-only for a rule
     * and marks any covered detections <= (season, episode) as watched.
     */
    fun advanceWatchlistProgress(ruleId: Long, season: Int, episode: Int): Boolean {
        if (ruleId <= 0L || season <= 0 || episode <= 0) return false
        val db = writableDatabase
        db.beginTransaction()
        try {
            val advanced = advanceWatchlistProgressInTransaction(db, ruleId, season, episode)
            db.setTransactionSuccessful()
            return advanced
        } finally {
            db.endTransaction()
        }
    }

    private fun advanceWatchlistProgressInTransaction(
        db: SQLiteDatabase,
        ruleId: Long,
        season: Int,
        episode: Int,
    ): Boolean {
        if (ruleId <= 0L || season <= 0 || episode <= 0) return false
        val rule = db.query(
            TABLE_WATCHLIST_RULES,
            null,
            "id = ?",
            arrayOf(ruleId.toString()),
            null,
            null,
            null,
        ).use { if (it.moveToFirst()) it.toWatchlistRule() else null } ?: return false

        val isForward = season > rule.lastWatchedSeason ||
            (season == rule.lastWatchedSeason && episode > rule.lastWatchedEpisode)
        if (!isForward) return false

        val values = ContentValues().apply {
            put("last_watched_season", season)
            put("last_watched_episode", episode)
        }
        db.update(
            TABLE_WATCHLIST_RULES,
            values,
            "id = ?",
            arrayOf(ruleId.toString()),
        )

        val detections = db.query(
            TABLE_SNIFFER_DETECTIONS,
            null,
            "rule_id = ? AND watched = 0",
            arrayOf(ruleId.toString()),
            null,
            null,
            null,
        ).mapRows { it.toSnifferDetection() }

        for (det in detections) {
            val parsed = parseEpisodeInfo(det.filename.ifBlank { det.title }, det.title) ?: continue
            val covered = parsed.season < season ||
                (parsed.season == season && parsed.episode <= episode)
            if (covered) {
                val wv = ContentValues().apply { put("watched", 1) }
                db.update(
                    TABLE_SNIFFER_DETECTIONS,
                    wv,
                    "id = ?",
                    arrayOf(det.id.toString()),
                )
            }
        }
        return true
    }

    /**
     * Called when playback reaches >= 90% or completes.
     * Matches tracked series rules by (chat_id, message_id) on detections AND by normalized
     * show title + parsed S/E against enabled watchlist rules, advancing progress forward-only.
     */
    fun markPlaybackCompleted(
        chatId: Long,
        messageId: Long,
        title: String = "",
        filename: String = "",
    ): Int {
        val db = writableDatabase
        db.beginTransaction()
        try {
            var updatedRules = 0
            val matchedDetections = db.query(
                TABLE_SNIFFER_DETECTIONS,
                null,
                "chat_id = ? AND message_id = ?",
                arrayOf(chatId.toString(), messageId.toString()),
                null,
                null,
                null,
            ).mapRows { it.toSnifferDetection() }

            if (matchedDetections.isNotEmpty()) {
                val wv = ContentValues().apply { put("watched", 1) }
                db.update(
                    TABLE_SNIFFER_DETECTIONS,
                    wv,
                    "chat_id = ? AND message_id = ?",
                    arrayOf(chatId.toString(), messageId.toString()),
                )
                for (det in matchedDetections) {
                    val parsed = parseEpisodeInfo(
                        det.filename.ifBlank { filename.ifBlank { det.title } },
                        det.title.ifBlank { title },
                    )
                    if (parsed != null && advanceWatchlistProgressInTransaction(db, det.ruleId, parsed.season, parsed.episode)) {
                        updatedRules++
                    }
                }
            }

            val parsedPlayed = parseEpisodeInfo(filename.ifBlank { title }, title)
            if (parsedPlayed != null && parsedPlayed.normalizedTitle.length >= 3) {
                val rules = db.query(
                    TABLE_WATCHLIST_RULES,
                    null,
                    "enabled = 1",
                    null,
                    null,
                    null,
                    "created_at DESC, id DESC",
                ).mapRows { it.toWatchlistRule() }
                for (rule in rules) {
                    if (matchesRuleShowTitle(parsedPlayed, rule)) {
                        if (advanceWatchlistProgressInTransaction(db, rule.id, parsedPlayed.season, parsedPlayed.episode)) {
                            updatedRules++
                        }
                    }
                }
            }
            db.setTransactionSuccessful()
            return updatedRules
        } finally {
            db.endTransaction()
        }
    }

    fun countUnwatchedDetections(accountId: String = LEGACY_ACCOUNT_ID): Int {
        return readableDatabase.rawQuery(
            "SELECT COUNT(*) FROM $TABLE_SNIFFER_DETECTIONS WHERE watched = 0 AND account_id = ?",
            arrayOf(normalizeAccountId(accountId)),
        ).use { cursor ->
            if (cursor.moveToFirst()) cursor.getInt(0) else 0
        }
    }


    fun replaceLibraryCache(
        items: List<BackendLibraryItem>,
        scope: String = "all",
        category: String = "all",
        cachedAt: Long = System.currentTimeMillis(),
        accountId: String = LEGACY_ACCOUNT_ID,
    ) {
        val scopedId = normalizeAccountId(accountId)
        val db = writableDatabase
        db.beginTransaction()
        try {
            if (scope == "all" && category == "all") {
                db.delete(TABLE_LIBRARY_CACHE, "account_id = ?", arrayOf(scopedId))
            } else {
                db.delete(
                    TABLE_LIBRARY_CACHE,
                    "scope = ? AND category = ? AND account_id = ?",
                    arrayOf(scope, category, scopedId),
                )
            }
            for (item in items) {
                val values = ContentValues().apply {
                    put("chat_id", item.chatId)
                    put("message_id", item.messageId)
                    put("chat_title", item.chatTitle)
                    if (item.documentId != null) put("document_id", item.documentId) else putNull("document_id")
                    put("filename", item.filename)
                    put("title", item.title)
                    put("size_bytes", item.sizeBytes.coerceAtLeast(0L))
                    put("duration_secs", item.durationSecs.coerceAtLeast(0))
                    put("width", item.width.coerceAtLeast(0))
                    put("height", item.height.coerceAtLeast(0))
                    if (item.resolution != null) put("resolution", item.resolution) else putNull("resolution")
                    put("is_series", if (item.isSeries) 1 else 0)
                    if (item.seriesName != null) put("series_name", item.seriesName) else putNull("series_name")
                    if (item.season != null) put("season", item.season) else putNull("season")
                    if (item.episode != null) put("episode", item.episode) else putNull("episode")
                    put("has_thumb", if (item.hasThumb) 1 else 0)
                    if (item.thumbUrl != null) put("thumb_url", item.thumbUrl) else putNull("thumb_url")
                    if (item.streamUrl != null) put("stream_url", item.streamUrl) else putNull("stream_url")
                    put("mime_type", item.mimeType)
                    put("date_epoch_secs", item.dateEpochSecs)
                    put("source_count", item.sourceCount.coerceAtLeast(1))
                    put("scope", scope)
                    put("category", category)
                    put("cached_at", cachedAt)
                    put("account_id", scopedId)
                }
                db.insertWithOnConflict(
                    TABLE_LIBRARY_CACHE,
                    null,
                    values,
                    SQLiteDatabase.CONFLICT_REPLACE,
                )
            }
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    fun getCachedLibrary(
        category: String? = null,
        chatId: Long? = null,
        limit: Int = 500,
        accountId: String = LEGACY_ACCOUNT_ID,
    ): List<BackendLibraryItem> {
        val clauses = mutableListOf("account_id = ?")
        val args = mutableListOf(normalizeAccountId(accountId))
        when (category?.lowercase()) {
            "movies" -> clauses.add("is_series = 0")
            "series" -> clauses.add("is_series = 1")
        }
        if (chatId != null) {
            clauses.add("chat_id = ?")
            args.add(chatId.toString())
        }
        val selection = clauses.joinToString(" AND ")
        val selectionArgs = args.toTypedArray()
        return readableDatabase.query(
            TABLE_LIBRARY_CACHE,
            null,
            selection,
            selectionArgs,
            null,
            null,
            "date_epoch_secs DESC, message_id DESC",
            limit.coerceAtLeast(1).toString(),
        ).mapRows { it.toLibraryCacheItem() }
    }

    fun getCachedLibraryCount(accountId: String = LEGACY_ACCOUNT_ID): Int {
        return readableDatabase.rawQuery(
            "SELECT COUNT(*) FROM $TABLE_LIBRARY_CACHE WHERE account_id = ?",
            arrayOf(normalizeAccountId(accountId)),
        ).use { cursor ->
            if (cursor.moveToFirst()) cursor.getInt(0) else 0
        }
    }

    fun clearLibraryCache(accountId: String = LEGACY_ACCOUNT_ID) {
        writableDatabase.delete(
            TABLE_LIBRARY_CACHE,
            "account_id = ?",
            arrayOf(normalizeAccountId(accountId)),
        )
    }

    /**
     * Safely prunes stale or excess rows from [TABLE_LIBRARY_CACHE] inside a transaction.
     * Deletes rows older than `nowMs - maxAgeMs` (when `maxAgeMs > 0`) and trims oldest rows
     * beyond [maxRows] (when `maxRows >= 0`). Never touches user-owned data tables.
     */
    fun pruneLibraryCache(
        maxRows: Int = DEFAULT_LIBRARY_CACHE_MAX_ROWS,
        maxAgeMs: Long = DEFAULT_LIBRARY_CACHE_MAX_AGE_MS,
        nowMs: Long = System.currentTimeMillis(),
    ): Int {
        val db = writableDatabase
        var removed = 0
        db.beginTransaction()
        try {
            val cutoffMs = computeCachePruneCutoffMs(nowMs, maxAgeMs)
            if (cutoffMs != null) {
                removed += db.delete(
                    TABLE_LIBRARY_CACHE,
                    "cached_at < ?",
                    arrayOf(cutoffMs.toString()),
                )
            }
            if (maxRows >= 0) {
                val currentCount = db.rawQuery(
                    "SELECT COUNT(*) FROM $TABLE_LIBRARY_CACHE",
                    null,
                ).use { cursor ->
                    if (cursor.moveToFirst()) cursor.getInt(0) else 0
                }
                val excess = currentCount - maxRows
                if (excess > 0) {
                    removed += db.delete(
                        TABLE_LIBRARY_CACHE,
                        "rowid IN (SELECT rowid FROM $TABLE_LIBRARY_CACHE ORDER BY cached_at ASC, date_epoch_secs ASC, message_id ASC LIMIT ?)",
                        arrayOf(excess.toString()),
                    )
                }
            }
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
        return removed
    }

    /**
     * Deletes all account-scoped rows belonging strictly to [accountId] inside a transaction.
     * Other accounts and `'legacy'` rows are untouched unless explicitly targeted.
     */
    fun clearAccountData(accountId: String): Int {
        val scopedId = normalizeAccountId(accountId)
        val db = writableDatabase
        var deleted = 0
        db.beginTransaction()
        try {
            for (table in ACCOUNT_SCOPED_TABLES_DELETE_ORDER) {
                deleted += db.delete(table, "account_id = ?", arrayOf(scopedId))
            }
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
        return deleted
    }

    /**
     * Counts total rows across all account-scoped tables for [accountId].
     */
    fun countRowsForAccount(accountId: String): Int {
        val scopedId = normalizeAccountId(accountId)
        var total = 0
        val db = readableDatabase
        for (table in ACCOUNT_SCOPED_TABLES_DELETE_ORDER) {
            total += db.rawQuery(
                "SELECT COUNT(*) FROM $table WHERE account_id = ?",
                arrayOf(scopedId),
            ).use { cursor ->
                if (cursor.moveToFirst()) cursor.getInt(0) else 0
            }
        }
        return total
    }

    private inline fun <T> Cursor.mapRows(mapper: (Cursor) -> T): List<T> = use { c ->
        val out = ArrayList<T>(c.count.coerceAtLeast(0))
        while (c.moveToNext()) {
            out.add(mapper(c))
        }
        out
    }

    private fun Cursor.toContinueWatching() = ContinueWatchingEntry(
        chatId = getLong(getColumnIndexOrThrow("chat_id")),
        messageId = getLong(getColumnIndexOrThrow("message_id")),
        title = getString(getColumnIndexOrThrow("title")),
        filename = getString(getColumnIndexOrThrow("filename")),
        positionMs = getLong(getColumnIndexOrThrow("position_ms")),
        durationMs = getLong(getColumnIndexOrThrow("duration_ms")),
        updatedAt = getLong(getColumnIndexOrThrow("updated_at")),
    )

    private fun Cursor.toTransferHistory() = TransferHistoryEntry(
        id = getLong(getColumnIndexOrThrow("id")),
        kind = getString(getColumnIndexOrThrow("kind")),
        chatId = getLong(getColumnIndexOrThrow("chat_id")),
        messageId = getLong(getColumnIndexOrThrow("message_id")),
        filename = getString(getColumnIndexOrThrow("filename")),
        sizeBytes = getLong(getColumnIndexOrThrow("size_bytes")),
        status = getString(getColumnIndexOrThrow("status")),
        uriOrPath = getString(getColumnIndexOrThrow("uri_or_path")),
        createdAt = getLong(getColumnIndexOrThrow("created_at")),
    )

    private fun Cursor.toWatchlistRule() = WatchlistRule(
        id = getLong(getColumnIndexOrThrow("id")),
        chatId = getLong(getColumnIndexOrThrow("chat_id")),
        chatTitle = getString(getColumnIndexOrThrow("chat_title")),
        pattern = getString(getColumnIndexOrThrow("pattern")),
        enabled = getInt(getColumnIndexOrThrow("enabled")) == 1,
        lastSeenMsgId = getLong(getColumnIndexOrThrow("last_seen_msg_id")),
        createdAt = getLong(getColumnIndexOrThrow("created_at")),
        lastWatchedSeason = getColumnIndex("last_watched_season").let { idx ->
            if (idx >= 0) getInt(idx) else 1
        },
        lastWatchedEpisode = getColumnIndex("last_watched_episode").let { idx ->
            if (idx >= 0) getInt(idx) else 0
        },
    )

    private fun Cursor.toSnifferDetection() = SnifferDetection(
        id = getLong(getColumnIndexOrThrow("id")),
        ruleId = getLong(getColumnIndexOrThrow("rule_id")),
        chatId = getLong(getColumnIndexOrThrow("chat_id")),
        messageId = getLong(getColumnIndexOrThrow("message_id")),
        title = getString(getColumnIndexOrThrow("title")),
        filename = getString(getColumnIndexOrThrow("filename")),
        sizeBytes = getLong(getColumnIndexOrThrow("size_bytes")),
        seenAt = getLong(getColumnIndexOrThrow("seen_at")),
        watched = getInt(getColumnIndexOrThrow("watched")) == 1,
    )

    private fun Cursor.toLibraryCacheItem(): BackendLibraryItem {
        fun optStr(col: String): String? {
            val idx = getColumnIndex(col)
            return if (idx < 0 || isNull(idx)) null else getString(idx)
        }
        fun optIntVal(col: String): Int? {
            val idx = getColumnIndex(col)
            return if (idx < 0 || isNull(idx)) null else getInt(idx)
        }
        return BackendLibraryItem(
            chatId = getLong(getColumnIndexOrThrow("chat_id")),
            chatTitle = getString(getColumnIndexOrThrow("chat_title")),
            messageId = getLong(getColumnIndexOrThrow("message_id")),
            documentId = optStr("document_id"),
            filename = getString(getColumnIndexOrThrow("filename")),
            title = getString(getColumnIndexOrThrow("title")),
            sizeBytes = getLong(getColumnIndexOrThrow("size_bytes")),
            durationSecs = getInt(getColumnIndexOrThrow("duration_secs")),
            width = getInt(getColumnIndexOrThrow("width")),
            height = getInt(getColumnIndexOrThrow("height")),
            resolution = optStr("resolution"),
            isSeries = getInt(getColumnIndexOrThrow("is_series")) == 1,
            seriesName = optStr("series_name"),
            season = optIntVal("season"),
            episode = optIntVal("episode"),
            hasThumb = getInt(getColumnIndexOrThrow("has_thumb")) == 1,
            thumbUrl = optStr("thumb_url"),
            streamUrl = optStr("stream_url"),
            mimeType = getString(getColumnIndexOrThrow("mime_type")),
            dateEpochSecs = getLong(getColumnIndexOrThrow("date_epoch_secs")),
            sourceCount = getInt(getColumnIndexOrThrow("source_count")),
        )
    }

    fun markInterruptedTransfersFailed(): Int {
        val values = ContentValues().apply {
            put("status", STATUS_FAILED)
        }
        return writableDatabase.update(
            TABLE_TRANSFER_HISTORY,
            values,
            "status = ?",
            arrayOf(STATUS_RUNNING),
        )
    }

    companion object {
        const val DATABASE_NAME = "tg_power_suite.db"
        const val DATABASE_VERSION = 7
        const val LEGACY_ACCOUNT_ID = "legacy"
        const val DEFAULT_LIBRARY_CACHE_MAX_ROWS = 2000
        const val DEFAULT_LIBRARY_CACHE_MAX_AGE_MS = 7L * 86_400_000L

        const val TABLE_CONTINUE_WATCHING = "continue_watching"
        const val TABLE_TRANSFER_HISTORY = "transfer_history"
        const val TABLE_WATCHLIST_RULES = "watchlist_rules"
        const val TABLE_SNIFFER_DETECTIONS = "sniffer_detections"
        const val TABLE_LIBRARY_CACHE = "library_cache"

        private val ACCOUNT_SCOPED_TABLES_DELETE_ORDER = listOf(
            TABLE_SNIFFER_DETECTIONS,
            TABLE_WATCHLIST_RULES,
            TABLE_CONTINUE_WATCHING,
            TABLE_TRANSFER_HISTORY,
            TABLE_LIBRARY_CACHE,
        )

        /**
         * Normalizes an account identifier for SQLite row scoping.
         * Blank or null values fall back to [LEGACY_ACCOUNT_ID] so legacy rows are never
         * silently reassigned to an arbitrary Telegram account.
         */
        fun normalizeAccountId(raw: String?): String {
            val trimmed = raw?.trim().orEmpty()
            return if (trimmed.isEmpty()) LEGACY_ACCOUNT_ID else trimmed
        }

        /**
         * Computes the cutoff timestamp (`cached_at < cutoff`) for age-based library cache pruning.
         * Returns `null` when [maxAgeMs] is `<= 0` (age-based pruning disabled).
         */
        fun computeCachePruneCutoffMs(nowMs: Long, maxAgeMs: Long): Long? {
            if (maxAgeMs <= 0L) return null
            return (nowMs - maxAgeMs).coerceAtLeast(0L)
        }

        /**
         * Non-destructive [DatabaseErrorHandler] for SQLite corruption events.
         * Logs the event and preserves the database file for diagnostic recovery instead of
         * silently deleting user data.
         */
        fun createSafeErrorHandler(): DatabaseErrorHandler = DatabaseErrorHandler { dbObj ->
            Log.e(
                "LocalDbHelper",
                "SQLite corruption reported for ${dbObj.path}; preserving database file without silent deletion. " +
                    "Recovery: export intact tables or explicitly clear app data if unrecoverable."
            )
        }

        const val KIND_UPLOAD = "upload"
        const val KIND_DOWNLOAD = "download"

        const val STATUS_PENDING = "pending"
        const val STATUS_RUNNING = "running"
        const val STATUS_COMPLETED = "completed"
        const val STATUS_FAILED = "failed"
        const val STATUS_CANCELLED = "cancelled"

        private val SE_REGEX = Regex(
            """(?:^|[\s._\-\[\(])S(\d{1,2})[\s._\-]*E(\d{1,3})(?=$|[\s._\-\]\)])""",
            RegexOption.IGNORE_CASE,
        )
        private val X_SE_REGEX = Regex(
            """(?:^|[\s._\-\[\(])(\d{1,2})x(\d{1,3})(?=$|[\s._\-\]\)])""",
            RegexOption.IGNORE_CASE,
        )
        private val WORD_SE_REGEX = Regex(
            """Season\s*(\d{1,2})[\s._\-]*Episode\s*(\d{1,3})""",
            RegexOption.IGNORE_CASE,
        )
        private val EP_ONLY_REGEX = Regex(
            """(?:^|[\s._\-\[\(])(?:EP?|Episode)[\s._\-]*(\d{1,3})(?=$|[\s._\-\]\)])""",
            RegexOption.IGNORE_CASE,
        )
        private val QUALITY_NOISE_REGEX = Regex(
            """\b(?:2160p|1080p|720p|480p|4k|uhd|web-?dl|webrip|bluray|bdrip|hdr10\+?|hdr|dv|x264|x265|hevc|h264|h265|aac|ddp5\.1|eac3|atmos|10bit|mkv|mp4|avi)\b""",
            RegexOption.IGNORE_CASE,
        )

        fun normalizeShowTitle(raw: String): String {
            return raw.lowercase()
                .replace(QUALITY_NOISE_REGEX, " ")
                .replace(Regex("""[^a-z0-9]+"""), "")
        }

        fun cleanShowTitle(raw: String): String {
            return raw.replace('.', ' ')
                .replace('_', ' ')
                .replace(QUALITY_NOISE_REGEX, " ")
                .replace(Regex("""\s+"""), " ")
                .trim(' ', '-', ':', '|', '[', ']', '(', ')')
        }

        fun parseEpisodeInfo(filename: String, fallbackTitle: String = ""): ParsedEpisodeInfo? {
            val candidates = listOf(filename, fallbackTitle).filter { it.isNotBlank() }
            for (text in candidates) {
                val seMatch = SE_REGEX.find(text)
                    ?: X_SE_REGEX.find(text)
                    ?: WORD_SE_REGEX.find(text)
                if (seMatch != null) {
                    val season = seMatch.groupValues[1].toIntOrNull() ?: continue
                    val episode = seMatch.groupValues[2].toIntOrNull() ?: continue
                    if (season <= 0 || episode <= 0) continue
                    val rawShow = text.substring(0, seMatch.range.first)
                    val cleaned = cleanShowTitle(rawShow).ifBlank { cleanShowTitle(fallbackTitle) }
                    val norm = normalizeShowTitle(cleaned)
                    return ParsedEpisodeInfo(
                        showTitle = cleaned.ifBlank { "Unknown Show" },
                        normalizedTitle = norm,
                        season = season,
                        episode = episode,
                    )
                }
                val epMatch = EP_ONLY_REGEX.find(text)
                if (epMatch != null) {
                    val episode = epMatch.groupValues[1].toIntOrNull() ?: continue
                    if (episode <= 0) continue
                    val rawShow = text.substring(0, epMatch.range.first)
                    val cleaned = cleanShowTitle(rawShow).ifBlank { cleanShowTitle(fallbackTitle) }
                    val norm = normalizeShowTitle(cleaned)
                    return ParsedEpisodeInfo(
                        showTitle = cleaned.ifBlank { "Unknown Show" },
                        normalizedTitle = norm,
                        season = 1,
                        episode = episode,
                    )
                }
            }
            return null
        }

        fun matchesRuleShowTitle(parsed: ParsedEpisodeInfo, rule: WatchlistRule): Boolean {
            if (parsed.normalizedTitle.length < 3) return false
            val ruleCandidates = mutableListOf<String>()
            val pat = rule.pattern.trim()
            if (pat.isNotEmpty() && pat != "*" && !pat.startsWith("regex:", ignoreCase = true)) {
                pat.split(',', '|').forEach { term ->
                    val norm = normalizeShowTitle(term)
                    if (norm.length >= 3) ruleCandidates += norm
                }
            }
            val chatNorm = normalizeShowTitle(rule.chatTitle)
            if (chatNorm.length >= 3) ruleCandidates += chatNorm

            return ruleCandidates.any { candidate ->
                candidate == parsed.normalizedTitle ||
                    parsed.normalizedTitle.contains(candidate) ||
                    candidate.contains(parsed.normalizedTitle)
            }
        }
    }
}
