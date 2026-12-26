# 08 — UX Audit

- Clean 2-tab TV nav (`Cinema`, `Settings`), Telegram-style 30/70 Cinema dock folding cleanly to a 5-column grid, right-side Settings drawer.
- Friction: D-padding past an Appearance theme card persists it immediately (`TV-UX-001`); stubbed controls mislead users (`TV-UI-002`); `Open in external mpvNova` hardcoded even when VLC is used (`TV-UI-003`).

| ID | Pri | Title | Location | Effort |
| :--- | :---: | :--- | :--- | :---: |
| `TV-UX-001` | **P1** | Focusing Appearance theme card mutates & persists theme immediately | `android/tv-ui-shared/src/main/kotlin/com/tgpowersuite/app/tv/ui/screens/TvSettingsContent.kt:860-864 (TvAppShell.kt:515-519)` | S |
