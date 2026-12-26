# Wave 9 — Remaining Findings

## Closed / Improved in Waves 8–9
- **`TV-BUILD-002` (4-ABI packaging):** **RESOLVED** — all 4 ABIs (`arm64-v8a`, `armeabi-v7a`, `x86`, `x86_64`) compiled with `libtg_core.so`, verified `13/13` libs `[OK]` in debug, universal release, and all 4 split release APKs, and enforced in `.github/workflows/android.yml:291`.
- **`TV-TEST-002` (on-device SQLite migration):** **RESOLVED** — `LocalDbMigrationTest` passed `2/2` on `TPotG-TV-Test`.
- **Seek unit-conversion / locale safety:** **RESOLVED** — Wave 7 `0.010s`/`0.030s` confirmed as mpv hr-seek deltas; `Locale.US` enforced; deterministic unit tests + live paused `±10s`/`±30s` verified `0 ms` target error.
- **Premature `"No matching files"` empty state:** **RESOLVED** — explicit states live-verified.
- **Folded-grid `Grid → Hero → BACK` focus regression:** **RESOLVED** — **`10/10`** consecutive PASS at exact bounds `[69,281][422,569]`.
- **Empty-chat `focused=0` gap:** **RESOLVED** — auto-focuses `Chats` button (`reopenDockFocus`).
- **Cinema rendering jank:** **IMPROVED** — `29.89%` → `10.20%`, CPU p90/p95/p99 `200/200/300 ms` → `40/44/48 ms`.
- **Kotlin compiler warning (`TvCinemaContent.kt:458`):** **RESOLVED** — 0 warnings on both `:app:compileTvDebugKotlin` and `:tv-preview:compileKotlin`.

## Open / Remaining
1. **UX polish (`showTopicPicker && !showChatDock` on cold launch):** If the persisted `selectedChatId` is a forum/supergroup (`Watch`) and `showChatDock` was saved as `false`, the screen shows `"Select a topic to browse videos / Use the topic list on the left"` while the left dock is hidden. Fix: force `showChatDock = true` whenever `showTopicPicker` becomes true on cold launch (or show an inline `"Open topics"` button).
2. **Cinema jank `<5%` target:** Currently `10.20%` on emulated x86_64 TV; verify on physical MediaTek Android TV hardware.
3. **Isolated `TPotG-TV-R8` runtime smoke test:** AVD created; execute after the 30-min endurance soak finishes.
4. **Multi-DC / multi-codec Telegram streaming matrix:** Only 10-bit HEVC MKV was tested live through Telegram MTProto; H.264/HEVC-8bit/4K Telegram trials not yet executed.
5. **Physical MediaTek TV validation (`TV-TEST-001`):** Separate hardware gate via `./android/scripts/physical_tv_validate.sh`.
6. **GitHub push & release (`v16.9.0`+):** Requires explicit user approval after `git fetch --tags` (remote latest release is `v16.8.0` / `versionCode=160800`).
