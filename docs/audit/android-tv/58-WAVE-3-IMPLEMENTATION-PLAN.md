# 58 — Wave 3 Implementation Plan

- **Base Revision:** `25b195b` (after 4 Wave 1 commits + 6 Wave 2 commits)
- **Scope:** Close remaining actionable High/Medium/Low defects discovered by reading actual source code, reconcile all 61 entries in `FINDINGS.json`, execute Track L independent final review, verify full Rust + JVM test suites + `assembleTvDebug`, and prepare release-candidate documentation.
- **Constraints Preserved:** No push to `origin/main`, no public release, no credential exposure, no fabricated measurements.

## Targeted Fixes Executed in Wave 3
1. **`TV-DATA-002` (DB v6 → v7):** Rebuilt `continue_watching` and `library_cache` with composite `PRIMARY KEY (account_id, chat_id, message_id)` inside an atomic transaction in `LocalDbHelper.kt` so two accounts sharing identical `(chat_id, message_id)` cannot overwrite each other.
2. **`TV-SEC-002` (missed site):** Replaced `req.streamUrl.startsWith("http://127.0.0.1:")` at `TvAppShell.kt:247` with `StreamAuthHeaders.isLocalCoreUrl(req.streamUrl)`.
3. **`TV-STREAM-001` (wrapper):** Changed `AntiBanPacer::wait_for_slot()` in `android/tg_core_rust/src/safety.rs` to return `Result<(), u64>` so express callers cannot silently swallow FloodWait cooldowns; updated `upload.rs` to propagate `Err("FLOOD_WAIT_<rem>")`.
4. **`TV-A11Y-001` (final 2 tags):** Bumped `TvPlayerScreen.kt` lines `932` and `2015` from `11.sp` → `12.sp` (zero `10.sp`/`11.sp` matches remain under `tv/`).
5. **`TV-SEC-005` (cleartext LAN guard):** Added exact-URI `CredentialStore.isCleartextLanUrl()`, wired it into `CoreApiClient.checkBackendReachability()` to return an explicit `cleartext_blocked` error, updated `fragment_settings.xml` hint to `https://`, and added `CredentialStoreLanUrlTest.kt`.
6. **Reconciliation:** Updated all `61/61` statuses in `docs/audit/android-tv/FINDINGS.json`.
