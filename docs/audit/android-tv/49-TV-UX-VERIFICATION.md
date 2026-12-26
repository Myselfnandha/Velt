# 49 — TV UI / UX / Accessibility Verification

- **`TV-A11Y-001` Reassessment:** `TvFixedCanvas(overscanPadding)` raised `12dp` → `20dp` (Wave 1) → **`24dp`** (Wave 2); body/description text raised from `10–11sp` → `12sp` → **`13sp`** in `TvCinemaContent` & `TvSettingsContent`. Badges/pills remain `12sp` minimum.
- **`TV-UI-002`:** Pairing code explicitly labeled `"Local preview code"` and disabled `"+ Add account"` states `"Multi-account login coming soon"`.
- **Remaining:** Small `10–11sp` tags remain inside secondary/legacy components (`TvComponents`, `TvTopicSelectorPane`, `TvChatsContent`, `TvDashboardContent`) and `TvPlayerScreen` metadata pills — tracked in `55-REMAINING-FINDINGS.md`.
