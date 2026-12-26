# 15 — Streaming Audit

`android/tg_core_rust` runs an Axum loopback proxy with 512 KiB pages, 32 MiB RAM LRU, 512 MiB Disk LRU, single-flight dedup, express vs bulk lanes, round-robin multi-account pool, and 5s debounced `disconnect_from_dc`.

| ID | Pri | Title | Location | Effort |
| :--- | :---: | :--- | :--- | :---: |
| `TV-STREAM-001` | **P1** | wait_for_slot sleeps on express lane during FloodWait cooldowns | `android/tg_core_rust/src/stream.rs:672-674 (safety.rs:65-78)` | S |
| `TV-STREAM-002` | **P1** | Dead SenderPoolRunner tasks are detected but never respawned | `android/tg_core_rust/src/stream.rs:708-717, 896-900 (session.rs:731-754)` | M |
| `TV-STREAM-003` | **P2** | Multiple MTProto RPCs lack tokio::time::timeout bounds | `android/tg_core_rust/src/server.rs:1192, 1317, 1914, 2131, 2201, 2456, 2704 (stream.rs:943)` | M |
| `TV-STREAM-004` | **P2** | InFlightGuard drop fails coalesced waiters and races new leaders | `android/tg_core_rust/src/stream.rs:176-193, 550-566` | M |
