# TPot.G Architecture

TPot.G combines a Rust MTProto streaming engine, a Python FastAPI control plane, a React/Vite UI, and an optional Android native client.

```
┌─────────────────────────┐      HTTP / WebSocket       ┌──────────────────────────────┐
│  React + Vite UI        │ ◄─────────────────────────► │  Python FastAPI Backend      │
│  (frontend)             │   HttpOnly Cookie + CSRF    │  (backend/app)               │
└─────────────────────────┘                             │  - Telethon Auth & Metadata  │
                                                        │  - Playback Grants & History │
┌─────────────────────────┐   HTTP Range + ?grant=...   │  - Upload Queue & Sniffer    │
│  VLC / Web / Android    │ ◄─────────────────────────► └──────────────┬───────────────┘
└─────────────────────────┘                                            │
                                                        Bearer Token   │ 127.0.0.1:8099
                                                        (0600 secret)  ▼
                                                        ┌──────────────────────────────┐
                                                        │  Rust Core (tg-rust-core)    │
                                                        │  - axum HTTP Range Server    │
                                                        │  - grammers MTProto Pool     │
                                                        │  - Bounded Memory Cache      │
                                                        │  - Adaptive AIMD Pacing      │
                                                        └──────────────────────────────┘
```

## Components

- **`rust_core/` (`tg-rust-core`)**: Handles byte-range video streaming, multi-account DC routing, single-flight chunk deduplication, bounded LRU caching, and rate pacing.
- **`tg_core_common/`**: Shared Rust crate used by both `rust_core/` and `android/tg_core_rust/` for common pacing/timing helpers.
- **`backend/`**: FastAPI + Socket.IO server managing Telegram authentication (QR, phone, OTP, 2FA), chat/media indexing, upload jobs, SQLite persistence (`history.db`, `tg_power_suite.db`), playback grant signing/revocation, and Rust daemon lifecycle supervision.
- **`frontend/`**: React 19 + TypeScript + Vite + Tailwind CSS + ReUI interface with Cinema browser, Management Dashboard, Uploader, Channel Sniffer, and Settings.
- **`android/`**: Native Android Phone & TV (Leanback) Kotlin client.
- **`android/tv-ui-shared/`**: Shared Jetpack Compose TV UI module (`TPotTheme`, design tokens, screens, components, and UI models) consumed by the Android TV app and preview target.
- **`android/tv-preview/`**: Standalone preview module for iterating on Android TV Compose screens independently.
- **`android/tg_core_rust/`**: Embedded Rust JNI library (`libtg_core.so`) providing local MTProto streaming, upload, and cache control for Android.
- **`workers/telemetry/`**: Optional Cloudflare Worker (`tpotg-telemetry`) implementing `/v1/health` and `/v1/events` ingestion.
- **`scripts/`**: Headless service control (`launch_headless.sh`), desktop tray integration (`tray_app.py`), and VLC freeze diagnostics (`vlc-diag`).
- **`packaging/`**: Release packaging scripts and manifests for Linux (`.AppImage`, `.deb`, `PKGBUILD`, `tpot.g.service`), macOS (`.dmg`), and Windows (Inno Setup installer and portable archive).
- **`packaging/linux/` & `packaging/windows/`**: Platform integration assets (Linux systemd user units, `.desktop` files, and `install.sh`/`uninstall.sh`; Windows build, startup registration, and watchdog scripts).
- **`docs/`**: Project documentation (`INSTALLATION.md`, `ARCHITECTURE.md`, `SECURITY.md`, `TROUBLESHOOTING.md`, `CONTRIBUTING.md`, `THIRD_PARTY_NOTICES.md`).
