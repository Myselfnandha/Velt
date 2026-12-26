# 14 — Playback Audit

Three playback paths exist: Compose `TvPlayerScreen` (ExoPlayer), `MpvNovaPlayerActivity` (`LibMpvEngine` / `ExoPlayerEngine` with 1× automatic swap fallback), and `ExternalPlayerLauncher`.

| ID | Pri | Title | Location | Effort |
| :--- | :---: | :--- | :--- | :---: |
| `TV-PLAY-001` | **P2** | TvPlayerScreen leaves decoder fallback disabled while logging true | `android/app/src/main/java/com/tgpowersuite/app/tv/ui/player/TvPlayerScreen.kt:269-286, 412, 442` | XS |
| `TV-PLAY-002` | **P2** | Inconsistent playback completion thresholds across 3 player paths | `android/app/src/main/java/com/tgpowersuite/app/tv/ui/player/TvPlayerScreen.kt:TvPlayerScreen:364-377, TvAppShell:225, ExternalPlayerLauncher:61` | S |
| `TV-PLAY-003` | **P2** | No AudioFocus or MediaSession in any in-app player | `android/app/src/main/java/com/tgpowersuite/app/tv/player/LibMpvEngine.kt:all player files` | M |
| `TV-PLAY-004` | **P2** | D-pad repeat seeks spam un-debounced HTTP Range requests | `android/app/src/main/java/com/tgpowersuite/app/tv/player/MpvNovaPlayerActivity.kt:238-255, 409-416, 790-804 (TvPlayerScreen:561-583)` | S |
| `TV-PLAY-005` | **P2** | MpvNovaPlayerActivity external launch bypasses StreamingForegroundService | `android/app/src/main/java/com/tgpowersuite/app/tv/player/MpvNovaPlayerActivity.kt:129-133, 636-652` | S |
| `TV-PLAY-006` | **P2** | LibMpvEngine pause observer masks buffering/error/ended states | `android/app/src/main/java/com/tgpowersuite/app/tv/player/LibMpvEngine.kt:412` | S |
