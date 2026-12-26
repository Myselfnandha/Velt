# 11 — Design System Audit

- Centralized tokens exist in `TvTokens.kt` and `TPotTheme.kt`, but `TvCinemaContent.kt` and `TvSettingsContent.kt` still contain hardcoded hex colors, mixed radii (`10.dp` vs `14.dp`), and `10-12sp` text.
- KDoc mismatch in `TvFixedCanvas` (`1280x720` comment vs `1440x810` actual).
- Dead light-theme branch & 6 deprecated theme aliases still remain in `TPotTheme.kt`.
