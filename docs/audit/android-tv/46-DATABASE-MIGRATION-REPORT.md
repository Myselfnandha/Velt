# 46 — Database Migration & Account Isolation Report

- **File:** `android/app/src/main/java/com/tgpowersuite/app/data/LocalDbHelper.kt`
- **Schema Version:** `5` → `6` (`LEGACY_ACCOUNT_ID = "legacy"`)
- **Strategy:** Adds `account_id TEXT NOT NULL DEFAULT 'legacy'` idempotently (guarded by `PRAGMA table_info`) to all 5 tables (`continue_watching`, `transfer_history`, `watchlist_rules`, `sniffer_detections`, `library_cache`). Existing historical rows are **never** assigned to an arbitrary real Telegram account.
- **Indexes:** Preserves all v5 indexes and adds 6 account-scoped composite indexes.
- **Helpers:** `clearAccountData(accountId)` (transactional, child-first FK order), `countRowsForAccount(accountId)`, `pruneLibraryCache(maxRows, maxAgeMs)`, and safe `DatabaseErrorHandler` (logs corruption, preserves DB file instead of silent deletion).
- **Tests:** `LocalDbHelperTest` expanded for `normalizeAccountId`, DB v6 constant, and `computeCachePruneCutoffMs` (`44/44` TV & Phone JVM tests pass).
