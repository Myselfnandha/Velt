# 28 — Test Coverage

Structured results saved to [TEST-RESULTS.json](TEST-RESULTS.json).

- `android/tg_core_rust` `cargo test --lib`: **40 passed, 0 failed** (`0.27s`)
- `:app:testTvDebugUnitTest`: **29 passed, 0 failed**
- `:app:testPhoneDebugUnitTest`: **29 passed, 0 failed**
- Missing: `androidTest`, Compose UI tests, Macrobenchmark.

| ID | Pri | Title | Location | Effort |
| :--- | :---: | :--- | :--- | :---: |
| `TV-TEST-001` | **P2** | CI skips :app:testTvDebugUnitTest and Android Lint | `.github/workflows/android.yml:90` | XS |
| `TV-TEST-002` | **P2** | Zero androidTest / Compose UI tests for TV D-pad & playback | `android/app/src/androidTest/:N/A` | M |
| `TV-TEST-003` | **P3** | tv_dpad_smoke.sh passes if either key changes pixels; tv_live_watch misses shared UI | `android/scripts/tv_dpad_smoke.sh:132 (tv_live_watch.sh:5)` | XS |
