# 25 — Code Quality Audit

- Oversized files (`TvPlayerScreen.kt` 2,071L, `TvCinemaContent.kt` 1,832L, `TvComponents.kt` 1,770L, `TvSettingsContent.kt` 1,488L).
- 5,788 unified diff lines of drift between `rust_core/` and `android/tg_core_rust/`.
- Dead unreachable TV screens (`TvDashboardScreen`, `TvChatsScreen`) and unused legacy params.
