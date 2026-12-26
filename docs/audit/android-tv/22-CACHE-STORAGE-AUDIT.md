# 22 — Cache & Storage Audit

- Rust caches: 32 MiB RAM LRU + 512 MiB Disk LRU (`chunks/` + `thumbs/`), atomic `.tmp.<seq>` rename, stale `.tmp.` sweep on startup.
- Android caches: separate global `LruCache`s in `TvCinemaScreen` + unbounded `library_cache` SQLite table.

| ID | Pri | Title | Location | Effort |
| :--- | :---: | :--- | :--- | :---: |
| `TV-DATA-004` | **P3** | No SQLite corruption handler or library_cache TTL cap | `android/app/src/main/java/com/tgpowersuite/app/data/LocalDbHelper.kt:73-75, 649-660` | S |
| `TV-CACHE-001` | **P3** | O(n) LRU eviction and blocking clear() under mutex in Rust cache | `android/tg_core_rust/src/cache.rs:47, 67, 382-403, 433-453` | M |
| `TV-CACHE-002` | **P3** | JNI cache config/clear run blocking IO under global SERVER_INSTANCE lock | `android/tg_core_rust/src/lib.rs:212-240` | XS |
| `TV-MEM-001` | **P3** | Orphaned upload_staging temp files on mid-upload kill | `android/app/src/main/java/com/tgpowersuite/app/service/StreamingForegroundService.kt:336-344` | XS |
