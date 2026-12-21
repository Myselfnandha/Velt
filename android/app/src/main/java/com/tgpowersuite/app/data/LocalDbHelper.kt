package com.tgpowersuite.app.data

import android.content.ContentValues
import android.content.Context
import android.database.Cursor
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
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
 * upload/download transfer history, watchlist rules, and sniffer detections.
 */
class LocalDbHelper(context: Context) :
    SQLiteOpenHelper(context.applicationContext, DATABASE_NAME, null, DATABASE_VERSION) {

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
                PRIMARY KEY (chat_id, message_id)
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
                created_at INTEGER NOT NULL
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
                last_watched_episode INTEGER NOT NULL DEFAULT 0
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
                UNIQUE(rule_id, chat_id, message_id),
                FOREIGN KEY(rule_id) REFERENCES $TABLE_WATCHLIST_RULES(id) ON DELETE CASCADE
            )
            """.trimIndent()
        )
        db.execSQL(
            "CREATE INDEX idx_detections_seen ON $TABLE_SNIFFER_DETECTIONS(seen_at DESC)"
        )

        createLibraryCacheTable(db)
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
                PRIMARY KEY (chat_id, message_id)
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
    ) {
        val values = ContentValues().apply {
            put("chat_id", chatId)
            put("message_id", messageId)
            put("title", title)
            put("filename", filename)
            put("position_ms", positionMs.coerceAtLeast(0L))
            put("duration_ms", durationMs.coerceAtLeast(0L))
            put("updated_at", updatedAt)
        }
        writableDatabase.insertWithOnConflict(
            TABLE_CONTINUE_WATCHING,
            null,
            values,
            SQLiteDatabase.CONFLICT_REPLACE,
        )
    }

    fun getContinueWatchingEntry(chatId: Long, messageId: Long): ContinueWatchingEntry? {
        return readableDatabase.query(
            TABLE_CONTINUE_WATCHING,
            null,
            "chat_id = ? AND message_id = ?",
            arrayOf(chatId.toString(), messageId.toString()),
            null,
            null,
            null,
        ).use { cursor ->
            if (cursor.moveToFirst()) cursor.toContinueWatching() else null
        }
    }

    fun getContinueWatching(limit: Int = 30): List<ContinueWatchingEntry> {
        return readableDatabase.query(
            TABLE_CONTINUE_WATCHING,
            null,
            null,
            null,
            null,
            null,
            "updated_at DESC",
            limit.toString(),
        ).mapRows { it.toContinueWatching() }
    }

    fun deleteContinueWatching(chatId: Long, messageId: Long) {
        writableDatabase.delete(
            TABLE_CONTINUE_WATCHING,
            "chat_id = ? AND message_id = ?",
            arrayOf(chatId.toString(), messageId.toString()),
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

    fun getTransferHistory(limit: Int = 100): List<TransferHistoryEntry> {
        return readableDatabase.query(
            TABLE_TRANSFER_HISTORY,
            null,
            null,
            null,
            null,
            null,
            "created_at DESC, id DESC",
            limit.toString(),
        ).mapRows { it.toTransferHistory() }
    }

    fun clearTransferHistory() {
        writableDatabase.delete(TABLE_TRANSFER_HISTORY, null, null)
    }


    fun insertWatchlistRule(
        chatId: Long,
        chatTitle: String,
        pattern: String,
        enabled: Boolean = true,
        lastSeenMsgId: Long = 0L,
        createdAt: Long = System.currentTimeMillis(),
    ): Long {
        val values = ContentValues().apply {
            put("chat_id", chatId)
            put("chat_title", chatTitle)
            put("pattern", pattern.trim())
            put("enabled", if (enabled) 1 else 0)
            put("last_seen_msg_id", lastSeenMsgId)
            put("created_at", createdAt)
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

    fun getWatchlistRules(enabledOnly: Boolean = false): List<WatchlistRule> {
        val selection = if (enabledOnly) "enabled = 1" else null
        return readableDatabase.query(
            TABLE_WATCHLIST_RULES,
            null,
            selection,
            null,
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
        }
        return writableDatabase.insertWithOnConflict(
            TABLE_SNIFFER_DETECTIONS,
            null,
            values,
            SQLiteDatabase.CONFLICT_IGNORE,
        )
    }

    fun getSnifferDetections(limit: Int = 100, unwatchedOnly: Boolean = false): List<SnifferDetection> {
        val selection = if (unwatchedOnly) "watched = 0" else null
        return readableDatabase.query(
            TABLE_SNIFFER_DETECTIONS,
            null,
            selection,
            null,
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
                        advanceWatchlistProgress(det.ruleId, parsed.season, parsed.episode)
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

            // Reconcile unwatched detections for this rule that are <= (season, episode)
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
            db.setTransactionSuccessful()
            return true
        } finally {
            db.endTransaction()
        }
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
                markMessageWatched(chatId, messageId)
                for (det in matchedDetections) {
                    val parsed = parseEpisodeInfo(
                        det.filename.ifBlank { filename.ifBlank { det.title } },
                        det.title.ifBlank { title },
                    )
                    if (parsed != null && advanceWatchlistProgress(det.ruleId, parsed.season, parsed.episode)) {
                        updatedRules++
                    }
                }
            }

            val parsedPlayed = parseEpisodeInfo(filename.ifBlank { title }, title)
            if (parsedPlayed != null && parsedPlayed.normalizedTitle.length >= 3) {
                val rules = getWatchlistRules(enabledOnly = true)
                for (rule in rules) {
                    if (matchesRuleShowTitle(parsedPlayed, rule)) {
                        if (advanceWatchlistProgress(rule.id, parsedPlayed.season, parsedPlayed.episode)) {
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

    fun countUnwatchedDetections(): Int {
        return readableDatabase.rawQuery(
            "SELECT COUNT(*) FROM $TABLE_SNIFFER_DETECTIONS WHERE watched = 0",
            null,
        ).use { cursor ->
            if (cursor.moveToFirst()) cursor.getInt(0) else 0
        }
    }


    fun replaceLibraryCache(
        items: List<BackendLibraryItem>,
        scope: String = "all",
        category: String = "all",
        cachedAt: Long = System.currentTimeMillis(),
    ) {
        val db = writableDatabase
        db.beginTransaction()
        try {
            if (scope == "all" && category == "all") {
                db.delete(TABLE_LIBRARY_CACHE, null, null)
            } else {
                db.delete(
                    TABLE_LIBRARY_CACHE,
                    "scope = ? AND category = ?",
                    arrayOf(scope, category),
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
    ): List<BackendLibraryItem> {
        val clauses = mutableListOf<String>()
        val args = mutableListOf<String>()
        when (category?.lowercase()) {
            "movies" -> clauses.add("is_series = 0")
            "series" -> clauses.add("is_series = 1")
        }
        if (chatId != null) {
            clauses.add("chat_id = ?")
            args.add(chatId.toString())
        }
        val selection = if (clauses.isEmpty()) null else clauses.joinToString(" AND ")
        val selectionArgs = if (args.isEmpty()) null else args.toTypedArray()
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

    fun getCachedLibraryCount(): Int {
        return readableDatabase.rawQuery(
            "SELECT COUNT(*) FROM $TABLE_LIBRARY_CACHE",
            null,
        ).use { cursor ->
            if (cursor.moveToFirst()) cursor.getInt(0) else 0
        }
    }

    fun clearLibraryCache() {
        writableDatabase.delete(TABLE_LIBRARY_CACHE, null, null)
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
        const val DATABASE_VERSION = 4

        const val TABLE_CONTINUE_WATCHING = "continue_watching"
        const val TABLE_TRANSFER_HISTORY = "transfer_history"
        const val TABLE_WATCHLIST_RULES = "watchlist_rules"
        const val TABLE_SNIFFER_DETECTIONS = "sniffer_detections"
        const val TABLE_LIBRARY_CACHE = "library_cache"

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
