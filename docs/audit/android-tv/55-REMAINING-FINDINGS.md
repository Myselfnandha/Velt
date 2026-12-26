# 55 — Remaining & Deferred Findings

| ID | Status | Reason / Next Step |
| :--- | :--- | :--- |
| `TV-STREAM-001` (wrapper) | Partial | `safety.rs:95` `wait_for_slot()` drops `Err(rem_secs)` for express callers (`stream.rs` is safe). |
| `TV-STREAM-004` (waiters) | Partial | Stale eviction race fixed; coalesced waiters still error on leader cancel rather than promoting. |
| `TV-SEC-005` | Deferred | LAN sync defaults to `http://`; document HTTPS requirement under `network_security_config` `base-config=false`. |
| `TV-ARCH-003` | Deferred | Splitting 1.5k–2.1k LOC files deferred to avoid churn. |
| `TV-XPLAT-001` | Deferred | Consolidating `rust_core` ↔ `android/tg_core_rust` into `tg_core_common`. |
| `TV-DEP-002` | Deferred | Migrating off deprecated `security-crypto:1.1.0-alpha06`. |
| `TV-DEP-001` (legal) | Partial | Exact `libmpv`/FFmpeg build flags & source links still need release-time verification. |
| `TV-TEST-002` | Deferred | Instrumented `androidTest` / Compose UI tests & Baseline Profiles. |
| `TV-A11Y-001` (minor) | Partial | Remaining `10–11sp` tags in secondary/legacy files. |
| Physical TV QA | Blocked | No physical Xiaomi/Redmi MediaTek TV connected. |
