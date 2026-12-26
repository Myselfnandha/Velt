# 56 — Final Engineering Scorecard (Post-Wave 2)

| Category | Weight | Pre-Wave 1 | Post-Wave 2 | Key Driver |
| :--- | :---: | :---: | :---: | :--- |
| Product functionality | 8% | 76 | **80** | Live `/v1/telemetry`, dynamic external player, honest labels |
| Software architecture | 8% | 62 | **70** | `MainSessionViewModel` reuse, single `tvPlayerEngine`, `SeekAccumulator` |
| Television UI design | 7% | 74 | **78** | Color-sandwich ring, Hero tokens, `24dp` overscan, `13sp` body floor |
| User experience | 8% | 68 | **76** | Theme commit-on-OK, focus memory, Hero restore, debounced seeking |
| D-pad navigation | 10% | 72 | **82** | `dispatchKeyEvent` recovery, deterministic `onDownFromHeader`, Settings `Down`, Back priority |
| Playback quality | 10% | 70 | **80** | `AudioFocus`, `MediaSession`, decoder fallback, unified completion, `libmpv` pause guard |
| Streaming performance | 10% | 74 | **84** | `SenderPoolRunner` recovery + backoff/jitter, bounded RPC timeouts, prefetch cancel, express FloodWait cap |
| Runtime performance | 7% | 68 | **74** | Lock-free cache clear unlink, skip no-op fsyncs, single-entry eviction |
| Memory management | 5% | 72 | **76** | `upload_staging` sweep, `PickerDialog` listener fix, capped resume prefs |
| Reliability | 6% | 70 | **82** | Nested SQLite rollback fix, `CancellationException` rethrows, CSPRNG fail-closed |
| Security and privacy | 6% | 60 | **80** | `tls-verify=yes`, exact host check, allowlisted chooser token strip, cleartext off, `account_id` v6 |
| Database and caching | 4% | 64 | **80** | DB v6 `account_id` + 11 indexes + `pruneLibraryCache` + safe error handler |
| Device compatibility | 4% | 55 | **60** | ABI-aware OTA + opt-in splits + `physical_tv_validate.sh` (physical TV still unverified) |
| Code maintainability | 3% | 58 | **62** | Improved docs/tests; God files & Rust drift remain deferred |
| Automated testing | 3% | 45 | **62** | 136 unit tests passing (up from 98) + CI TV tests & strict smoke script |
| Documentation | 1% | 52 | **78** | Synced README, API docs, architecture, security, notices, Wave 1+2 reports |
| **Weighted Total** | **100%** | **67.8** | **77.4** | **+9.6 pts** (physical TV QA still pending) |
