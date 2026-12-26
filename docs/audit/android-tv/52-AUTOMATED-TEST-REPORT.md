# 52 — Automated Test Report

| Suite | Before Audit | After Wave 1 | After Wave 2 | Status |
| :--- | :---: | :---: | :---: | :---: |
| `android/tg_core_rust` `cargo fmt --check` | — | exit `0` | exit `0` | **PASS** |
| `android/tg_core_rust` `cargo clippy --all-targets -- -D warnings` | — | exit `0` | exit `0` | **PASS** |
| `android/tg_core_rust` `cargo test --locked` | 40 | 44 | **47 passed, 0 failed** (`0.26s`) | **PASS** |
| `tg_core_common` `cargo test` | — | 1 | **1 passed, 0 failed** (`0.00s`) | **PASS** |
| `:app:testTvDebugUnitTest` | 29 (7 suites) | 32 (8 suites) | **44 passed, 0 failed** (9 suites) | **PASS** |
| `:app:testPhoneDebugUnitTest` | 29 (7 suites) | 32 (8 suites) | **44 passed, 0 failed** (9 suites) | **PASS** |
| `:tv-preview:compileKotlin` | PASS | PASS | **PASS** | **PASS** |
| `physical_tv_validate.sh --no-launch` | — | — | **PASS** (`emulator-5554`, `v16.8.0`) | **PASS** |

Total automated unit tests passing: **136** (47 Rust + 1 common + 44 TV JVM + 44 Phone JVM), **0 failed, 0 skipped**.
