# 33 — Engineering Scorecard

| Category | Weight | Score | Confidence | Notes |
| :--- | :---: | :---: | :---: | :--- |
| Product functionality | 8% | **76** | High | Core TV cinema/playback/auth/settings work; several stubbed settings rows |
| Software architecture | 8% | **62** | High | Working separation of Rust core + Compose UI, but God files & VM bypass |
| Television UI design | 7% | **74** | High | Strong dark themes & color-sandwich focus; 10-12sp text & 12dp overscan need bump |
| User experience | 8% | **68** | High | Clean 30/70 Cinema & drawer UX; theme auto-persist on focus & stubbed controls hurt |
| D-pad navigation | 10% | **72** | High | Major recent fixes (dispatchKeyEvent, color-sandwich, Back priority); TvLastFocusHolder unused & hero restore missing |
| Playback quality | 10% | **70** | Medium | Dual libmpv + ExoPlayer + external handoff; missing AudioFocus/MediaSession & completion consistency |
| Streaming performance | 10% | **74** | Medium | Strong express/bulk lanes, RAM/Disk cache, single-flight; FloodWait express sleep & dead-runner respawn gaps |
| Runtime performance | 7% | **68** | Medium | 160MB PSS observed on emulator; O(n) LRU & per-peer fsync; no Baseline Profiles |
| Memory management | 5% | **72** | Medium | Shared IO scope fixed; orphaned staging files, PickerDialog listener, high native heap on live run |
| Reliability | 6% | **70** | Medium | Good HTTP EOF guards & atomic writes; nested SQLite rollback & runCatching CancellationException |
| Security and privacy | 6% | **60** | High | Strong TGS1 AES-256-GCM + signed APK SHA-256 checks; tls-verify=no, cleartext base-config, prefix token check |
| Database and caching | 4% | **64** | High | WAL+FK+migrations solid; nested rollback bug, no account isolation, missing indexes |
| Device compatibility | 4% | **55** | Low | Tested on API 36 x86_64 emulator only; physical Xiaomi/Redmi MediaTek TV NOT tested |
| Code maintainability | 3% | **58** | High | God files (1.4k-2.1k LOC), 5.7k LOC Rust drift, dead Dashboard/Chats screens |
| Automated testing | 3% | **45** | High | 40 Rust + 29 JVM tests pass; 0 androidTest/Compose UI tests, CI skips TV tests |
| Documentation | 1% | **52** | High | Good baseline docs, but stale badges, APK names, 6 missing API routes, missing libmpv notice |
| **Weighted Total** | **100%** | **67.8** | Medium-High | Physical TV device untested |

**Production readiness:** *Acceptable for beta/daily personal use after fixing the P1 security/data/focus items; physical TV validation required before wide release.*
