# 07 — Television UI Audit

- Two dark themes (`Onyx Dark`, `Midnight Emerald`) with two-tone inset color-sandwich focus ring.
- Issues: widespread `10-12sp` metadata (`TV-A11Y-001`), `12dp` overscan margin (~1.5% vs recommended 5%), hardcoded colors in `CinemaDetailHeroOverlay` (`TV-UI-003`), stubbed controls (`TV-UI-002`).

| ID | Pri | Title | Location | Effort |
| :--- | :---: | :--- | :--- | :---: |
| `TV-UI-001` | **P1** | GateState.Error message is never displayed on Auth Error screen | `android/app/src/main/java/com/tgpowersuite/app/tv/ui/auth/TvAuthGateScreen.kt:140-141` | XS |
| `TV-UI-002` | **P2** | Stubbed/ephemeral controls in Settings look interactive | `android/tv-ui-shared/src/main/kotlin/com/tgpowersuite/app/tv/ui/screens/TvSettingsContent.kt:525-545, 648-655, 768-773, 1126-1138` | M |
| `TV-UI-003` | **P2** | CinemaDetailHeroOverlay hardcodes colors and 'mpvNova' button text | `android/tv-ui-shared/src/main/kotlin/com/tgpowersuite/app/tv/ui/screens/TvCinemaContent.kt:1203-1397` | S |
| `TV-A11Y-001` | **P2** | 10-12sp text and 12dp overscan fall below 10-foot TV guidelines | `android/tv-ui-shared/src/main/kotlin/com/tgpowersuite/app/tv/ui/screens/TvSettingsContent.kt:Settings:721-1440; Cinema:1546,1610; TvAppShell:748` | M |
| `TV-UI-004` | **P3** | Unreachable TV screens & dead models (Dashboard, Chats, legacy enums) | `android/app/src/main/java/com/tgpowersuite/app/tv/ui/screens/TvDashboardScreen.kt:full files` | S |
