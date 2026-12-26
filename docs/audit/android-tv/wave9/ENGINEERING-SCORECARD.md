# Wave 9 — Engineering Scorecard

| Area | Wave 3 Baseline | Wave 9 Status | Score / Notes |
| :--- | :---: | :---: | :--- |
| Streaming & Seek Correctness | 80 | **92** | Exact paused seek verified on both engines (`0 ms` target error), `Locale.US`, `PlaybackBench` telemetry |
| Playback Engine Reliability | 76 | **90** | Both `ExoPlayer` (`c2.goldfish.h264.decoder`) & `libmpv` verified `5/5`, clean fallback on IO/codec errors |
| Multi-ABI Packaging & CI | 55 | **95** | All 4 ABIs (`13/13` libs `[OK]`) in debug, universal release, and 4 splits; CI gate enforced |
| Focus & D-pad Navigation | 72 | **88** | `10/10` Grid→Hero→BACK exact-bounds restoration, empty-chat focus fixed; cold forum dock polish pending |
| Rendering Performance | 68 | **82** | Cinema jank `29.89%` → `10.20%`, CPU p90/p95/p99 `200/200/300` → `40/44/48 ms` |
| Database & Account Isolation | 88 | **92** | DB v7 composite PKs, `2/2` on-device `LocalDbMigrationTest` passed |
| Release Readiness (Pre-Hardware) | 78.2 | **86.5** | Blocked only by endurance soak completion, isolated R8 runtime run, and physical MediaTek TV QA |
