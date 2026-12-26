# 04 — Current Architecture

See [ARCHITECTURE-DIAGRAMS.md](ARCHITECTURE-DIAGRAMS.md).

- **Strengths:** Clean loopback separation between Compose UI and `libtg_core.so`; TGS1 AES-256-GCM sessions; single-flight DC auth & chunk dedup.
- **Weaknesses:** Singletons (`TgPowerApp.instance`) called directly from composables; `TvCinemaScreen` bypasses `MainSessionViewModel`; oversized God files (1.4k–2.1k LOC); duplicated Rust code.

| ID | Pri | Title | Location | Effort |
| :--- | :---: | :--- | :--- | :---: |
| `TV-ARCH-001` | **P1** | Screens bypass MainSessionViewModel and duplicate getDialogs calls | `android/app/src/main/java/com/tgpowersuite/app/tv/ui/screens/TvCinemaScreen.kt:205 (Chats:49, VM:159)` | M |
| `TV-ARCH-002` | **P2** | Dual playback engine preference (preferredPlayerPackage vs tvPlayerEngine) | `android/app/src/main/java/com/tgpowersuite/app/tv/ui/screens/TvCinemaScreen.kt:337-338 (TvAppShell.kt:496-498)` | S |
| `TV-ARCH-003` | **P2** | Oversized God files in TV UI layer | `android/tv-ui-shared/src/main/kotlin/com/tgpowersuite/app/tv/ui/screens/TvCinemaContent.kt:full files` | L |
