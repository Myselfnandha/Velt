# 02 — Repository Map

| Area | Path | Files / LOC | Role |
| :--- | :--- | :--- | :--- |
| Android TV UI (shared) | `android/tv-ui-shared/src/main/kotlin/` | 10 files | Compose screens, theme, tokens, components (shared with desktop preview) |
| Android App | `android/app/src/` | 177 Android files total | `MainActivity` (phone), `TvMainActivity` (TV), players, DB, services, updater |
| Android Native Core | `android/tg_core_rust/src/` | 9 `.rs` files (8,815 LOC) | `libtg_core.so` (Axum proxy, MTProto pool, TGS1 session, RAM/Disk cache, telemetry) |
| Shared Rust Common | `tg_core_common/src/` | 1 file (88 LOC) | `TokenBucket`, `extract_flood_wait_secs` |
| Desktop Rust Core | `rust_core/src/` | 5 `.rs` files (3,604 LOC) | Desktop daemon (`:8099`) |
| Backend (Python) | `backend/app/` | 187 `.py` files | FastAPI backend for Web/Desktop |
| Web Frontend | `frontend/src/` | 68 files | React/TS web app |
| CI Workflows | `.github/workflows/` | 5 workflows | `android.yml`, `checks.yml`, `desktop.yml`, `docker.yml`, `e2e-smoke.yml` |
