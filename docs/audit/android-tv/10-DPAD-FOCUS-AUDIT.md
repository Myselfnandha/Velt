# 10 — D-pad & Focus Audit

Full focus graph saved to [FOCUS-GRAPH.json](FOCUS-GRAPH.json).

Recent wins verified live on emulator (`v16.1–v16.6`): `TvMainActivity.dispatchKeyEvent` 0-node recovery, deterministic `onDownFromHeader` (`1fcef4b`), inset color-sandwich ring (`7089386`), Settings drawer Back priority (`bf64307`).

Remaining gaps:

| ID | Pri | Title | Location | Effort |
| :--- | :---: | :--- | :--- | :---: |
| `TV-FOCUS-001` | **P1** | TvLastFocusHolder.remember() is never called | `android/app/src/main/java/com/tgpowersuite/app/tv/ui/TvAppShell.kt:324, 381, 409, 465` | S |
| `TV-FOCUS-002` | **P1** | Closing CinemaDetailHeroOverlay does not restore focus to selected card | `android/tv-ui-shared/src/main/kotlin/com/tgpowersuite/app/tv/ui/screens/TvCinemaContent.kt:1129-1166` | S |
| `TV-FOCUS-003` | **P2** | TvSettingsScreen does not register onRegisterDownFromHeader | `android/app/src/main/java/com/tgpowersuite/app/tv/ui/TvAppShell.kt:507-531` | XS |
