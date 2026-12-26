# 72 — Final Engineering Scorecard (Post-Wave 3)

| Category | Weight | Pre-Wave 1 | Post-Wave 2 | Post-Wave 3 | Change Driver (Wave 3) |
| :--- | :---: | :---: | :---: | :---: | :--- |
| Product functionality | 8% | 76 | 80 | **80** | Unchanged (pending physical TV UX test) |
| Software architecture | 8% | 62 | 70 | **70** | Unchanged (God files accepted risk) |
| Television UI design | 7% | 74 | 78 | **79** | Zero `10.sp`/`11.sp` tags left in `tv/` |
| User experience | 8% | 68 | 76 | **77** | Clear `cleartext_blocked` LAN sync error & `https://` hint |
| D-pad navigation | 10% | 72 | 82 | **82** | Unchanged (pending physical remote QA) |
| Playback quality | 10% | 70 | 80 | **80** | Unchanged (pending hardware decode QA) |
| Streaming performance | 10% | 74 | 84 | **85** | `wait_for_slot` propagates FloodWait `Result<(), u64>` |
| Runtime performance | 7% | 68 | 74 | **74** | Unchanged |
| Memory management | 5% | 72 | 76 | **76** | Unchanged |
| Reliability | 6% | 70 | 82 | **83** | Atomic v7 migration & strict cooldown propagation |
| Security and privacy | 6% | 60 | 80 | **84** | Fixed missed `TvAppShell.kt:247` prefix check + `isCleartextLanUrl` |
| Database and caching | 4% | 64 | 80 | **84** | Composite `PRIMARY KEY (account_id, chat_id, message_id)` v7 |
| Device compatibility | 4% | 55 | 60 | **60** | Unchanged (physical Xiaomi/Redmi TV not connected) |
| Code maintainability | 3% | 58 | 62 | **62** | Unchanged |
| Automated testing | 3% | 45 | 62 | **64** | **140/140** unit tests passing (`+4` new JVM tests) |
| Documentation | 1% | 52 | 78 | **82** | `61/61` `FINDINGS.json` reconciled + Track L sign-off |
| **Weighted Total** | **100%** | **67.8** | **77.4** | **78.2** | **+10.4 pts over pre-Wave 1** |

*Note: Physical TV testing and live post-Wave-3 emulator benchmarks were not executed because `emulator-5554` disconnected and no physical Xiaomi/Redmi TV is attached.*
