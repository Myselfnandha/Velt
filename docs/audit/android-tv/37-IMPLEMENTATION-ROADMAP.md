# 37 — Implementation Roadmap

| Stage | Scope | Key IDs | Effort |
| :--- | :--- | :--- | :---: |
| Stage 0 | Baseline & CI protection (enable TV unit tests, lint, R8 check) | `TV-TEST-001`, `TV-BUILD-001` | S |
| Stage 1 | Critical P1 security & data integrity fixes | `TV-SEC-001..003`, `TV-DATA-001`, `TV-UI-001` | S |
| Stage 2 | Focus memory & Hero/Settings UX fixes | `TV-FOCUS-001..003`, `TV-UX-001` | S |
| Stage 3 | Streaming & seeking resilience | `TV-STREAM-001..004`, `TV-SEEK-001`, `TV-PLAY-004` | M |
| Stage 4 | Playback polish (`AudioFocus`, `MediaSession`, unified progress policy) | `TV-PLAY-001..003`, `TV-PLAY-005..006` | M |
| Stage 5 | Account-isolated DB & indexes | `TV-DATA-002..004` | M |
| Stage 6 | TV readability (13–16sp, 24–32dp overscan) & Hero tokens | `TV-A11Y-001`, `TV-UI-003` | M |
| Stage 7 | Architecture cleanup, `tg_core_common`, ABI splits & Baseline Profile | `TV-ARCH-001..003`, `TV-XPLAT-001`, `TV-BUILD-002..003` | L |
| Stage 8 | Telemetry diagnostics UI & docs/notices | `TV-FEATURE-001`, `TV-DEP-001`, `TV-DOC-001..002` | S |
| Stage 9 | Physical Xiaomi/Redmi MediaTek TV validation & endurance soak | Device QA | M |
