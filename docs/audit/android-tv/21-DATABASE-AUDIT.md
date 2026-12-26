# 21 — Database Audit

`LocalDbHelper.kt` enables WAL, foreign keys, and clean v1→v4 migrations. Major issues:

| ID | Pri | Title | Location | Effort |
| :--- | :---: | :--- | :--- | :---: |
| `TV-DATA-001` | **P1** | Nested SQLite transaction rollback reverts watched/completed updates | `android/app/src/main/java/com/tgpowersuite/app/data/LocalDbHelper.kt:471-578, 586-633` | S |
| `TV-DATA-002` | **P2** | LocalDbHelper tables lack account isolation | `android/app/src/main/java/com/tgpowersuite/app/data/LocalDbHelper.kt:83-242` | M |
| `TV-DATA-003` | **P3** | Missing SQLite indexes on hot query columns | `android/app/src/main/java/com/tgpowersuite/app/data/LocalDbHelper.kt:133-155, 211-241` | S |
| `TV-DATA-004` | **P3** | No SQLite corruption handler or library_cache TTL cap | `android/app/src/main/java/com/tgpowersuite/app/data/LocalDbHelper.kt:73-75, 649-660` | S |
