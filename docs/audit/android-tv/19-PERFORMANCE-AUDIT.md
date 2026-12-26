# 19 — Performance Audit

Baseline saved in [PERFORMANCE-BASELINE.json](PERFORMANCE-BASELINE.json).

- Cold launch (`v16.1.0` emulator): **759 ms**, **73.1 MB PSS**.
- Active logged-in (`v16.6.0` emulator): **160.4 MB PSS** (**83.3 MB native heap**, **316.4 MB RSS**).
- Not measured (requires controlled harness/physical TV): TTFB, first frame, seek ms, frame drop %, 4K decode.

| ID | Pri | Title | Location | Effort |
| :--- | :---: | :--- | :--- | :---: |
| `TV-RUST-001` | **P2** | Session writes re-serialize, re-encrypt, and fsync on every peer update | `android/tg_core_rust/src/session.rs:365-426, 463-574` | M |
| `TV-CACHE-001` | **P3** | O(n) LRU eviction and blocking clear() under mutex in Rust cache | `android/tg_core_rust/src/cache.rs:47, 67, 382-403, 433-453` | M |
| `TV-CACHE-002` | **P3** | JNI cache config/clear run blocking IO under global SERVER_INSTANCE lock | `android/tg_core_rust/src/lib.rs:212-240` | XS |
| `TV-BUILD-003` | **P3** | No Baseline Profile / profileinstaller for Compose TV startup | `android/app/build.gradle.kts:147-177` | M |
| `TV-RUST-002` | **P4** | Release profile uses opt-level='z'; stale .tmp.* cleanup missing on startup | `android/tg_core_rust/Cargo.toml:30-35 (session.rs:195-225)` | S |
