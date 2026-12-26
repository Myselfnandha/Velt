# 47 — Streaming Reliability Report (`android/tg_core_rust`)

- **`TV-STREAM-002` (Runner Recovery):** Implemented `LaneRecoveryState` + `RecoveryDecision` (`Proceed`, `AlreadyInFlight`, `Backoff`, `StormCapped`), 1s..30s exponential backoff with up to 25% `getrandom` jitter, 5-restarts/300s storm cap, intentional shutdown guard (`shutting_down`), and `SlotEntry::recover_dead_lanes()` preserving healthy lanes and FloodWait cooldowns. Added `runner_recoveries` global & per-DC telemetry.
- **`TV-STREAM-003` (Bounded RPC Timeouts):** Wrapped remaining outbound MTProto RPCs (`iter_dialogs`, `resolve_peer`, `GetForumTopics`, `send_message`, `thumb`/`chat_photo` downloads, `get_messages_by_id`) in 15s–20s `tokio::time::timeout` returning `504 GATEWAY_TIMEOUT`.
- **`TV-SEEK-001` (Prefetch Cancellation):** Added `prefetch_gen_tx: watch::Sender<u64>` so superseded `spawn_prewarm` / `spawn_lookahead` tasks abort cleanly via biased `tokio::select!`.
- **`TV-CACHE-001` & `TV-RUST-001`:** `DiskLruCache::clear()` drains paths under mutex and unlinks outside the lock; single-entry eviction avoids full sort; `cache_peer`/`cache_peers` skip fsync on no-op updates.
- **Verification:** `cargo fmt --check` exit `0`, `cargo clippy --all-targets -- -D warnings` exit `0`, `cargo test --locked` **47/47 passed** (`0.26s`).
