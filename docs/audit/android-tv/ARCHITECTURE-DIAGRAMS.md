# Architecture Diagrams (Commit `1fcef4b`)

## Current Android TV Architecture
```mermaid
flowchart TD
    A["TvMainActivity (dispatchKeyEvent recovery)"] --> B["TvAppShell (Compose, 2 tabs)"]
    B --> C["TvAuthGateScreen"]
    B --> D["TvCinemaScreen (30/70 Dock + Grid + Hero)"]
    B --> E["TvSettingsScreen (Slide-over Drawer)"]
    B --> F["MpvNovaPlayerActivity (libmpv / ExoPlayer)"]
    B --> G["TvPlayerScreen (Compose ExoPlayer)"]
    D --> H["CoreApiClient (127.0.0.1 + X-Core-Token)"]
    C --> H
    E --> H
    H --> I["libtg_core.so (Axum HTTP + MTProto)"]
    I --> J["RamRingCache (32MB) / DiskLruCache (512MB)"]
    I --> K["FileSession (TGS1 AES-256-GCM)"]
    I --> L["Telegram DCs (1..5)"]
    D --> M["LocalDbHelper (SQLite WAL)"]
    F --> M
```

## Proposed Target Architecture (Incremental Refactor)
```mermaid
flowchart TD
    UI["Slim Compose Screens (Cinema / Settings / Player)"] --> VM["Screen ViewModels (UDF StateFlow)"]
    VM --> REPO["Repositories (Library / Playback / Accounts / Updates)"]
    REPO --> CORE["CoreApiClient + /v1/telemetry"]
    REPO --> DB["LocalDbHelper (Account-isolated + indexed)"]
    REPO --> POL["Shared PlaybackProgressPolicy + AudioFocus/MediaSession"]
    CORE --> RUST["libtg_core.so (tg_core_common shared crate)"]
```

## Playback Sequence
```mermaid
sequenceDiagram
    participant U as User (Remote)
    participant UI as Cinema/Hero
    participant API as CoreApiClient
    participant RS as libtg_core.so
    participant P as libmpv / ExoPlayer
    U->>UI: Press OK (Play)
    UI->>API: POST /v1/stream/url
    API->>RS: Generate streamToken URL
    RS-->>UI: http://127.0.0.1:port/stream/token/...
    UI->>P: Launch with resume position
    P->>RS: GET Range bytes=start-
    RS-->>P: 206 Partial Content (512KB pages)
```
