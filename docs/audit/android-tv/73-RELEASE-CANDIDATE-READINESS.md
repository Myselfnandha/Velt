# 73 — Release Candidate Readiness (Post-Wave 3)

**Verdict: `READY FOR PHYSICAL TV VALIDATION`**

## Verified Build & Test Evidence (Wave 3)
- `android/tg_core_rust`: `cargo fmt --check` **PASS**, `cargo clippy --all-targets -- -D warnings` **PASS**, `cargo test --locked` **47 passed, 0 failed**
- `tg_core_common`: `cargo test` **1 passed, 0 failed**
- `:app:testTvDebugUnitTest`: **10 suites, 46 tests, 0 failures, 0 errors, 0 skipped**
- `:app:testPhoneDebugUnitTest`: **10 suites, 46 tests, 0 failures, 0 errors, 0 skipped**
- `:tv-preview:compileKotlin`: **PASS**
- `:app:assembleTvDebug`: **PASS** (`android/app/build/outputs/apk/tv/debug/app-tv-debug.apk`, **89 MB** unminified debug APK)
- **Track L Independent Final Review:** **0 issues** (both `TV-SEC-005` risks addressed via `CoreApiClient.checkBackendReachability` guard & `fragment_settings.xml` hint)
- **Findings Reconciliation:** **61/61** updated in `docs/audit/android-tv/FINDINGS.json`

## Honest Limitations / Remaining Gates Before `PRODUCTION READY`
1. **Live runtime verification:** `emulator-5554` disconnected mid-run (`adb devices` empty); post-Wave-3 APK was built cleanly (`app-tv-debug.apk`, 89 MB) but **not** installed/launched in this turn.
2. **Physical TV QA (`BLOCKED`):** No physical Xiaomi/Redmi MediaTek Android TV connected. Run `./android/scripts/physical_tv_validate.sh` when connected.
3. **Signed R8 release APK:** Pending explicit user approval to push local commits (`209734b`..Wave 3) to `origin/main` so GitHub Actions builds the signed R8 APK and verifies ABI split sizes.
4. **Remaining partial/deferred items:** `TV-DEP-001` (`libmpv`/FFmpeg build flags), `TV-STREAM-004` (coalesced waiter promotion), `TV-TEST-002` (`androidTest`/Macrobenchmark), `TV-ARCH-003`, `TV-XPLAT-001`, `TV-DEP-002`, `TV-BUILD-003`.
