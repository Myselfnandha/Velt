# 45 — Independent Review of Wave 1

Conducted by independent read-only subagent (**Track H**) against commits `209734b`, `808191a`, `8ea217c`, `ddec8f8`.

- **VERIFIED:** `24 / 35` (`TV-SEC-003` flagged for LAN `http://` interaction with `TV-SEC-005`)
- **PARTIAL:** `11 / 35`
- **INCORRECT:** `0 / 35`

## Key Review Catches Addressed in Wave 2
1. **`TV-SEC-004` (Fixed in Wave 2):** Non-allowlisted `targetPackage` previously retained `X-Core-Token` when falling through to `Intent.createChooser`. Fixed in `ExternalPlayerLauncher.kt` by explicitly allowlisting supported player packages before keeping `X-Core-Token`.
2. **`TV-A11Y-001` (Improved in Wave 2):** Overscan bumped `20dp` → `24dp`; body/description text raised `12sp` → `13sp` in `TvCinemaContent` & `TvSettingsContent`. Remaining `10–11sp` tags in secondary components noted in `55-REMAINING-FINDINGS.md`.
3. **`TV-STREAM-001` (Documented):** `stream.rs` calls `wait_for_slot_bounded` safely; `safety.rs:95` `wait_for_slot()` wrapper silently discards `Err(rem_secs)` for express callers (only `upload.rs` calls it with `is_express = false`).
4. **Non-regression confirmed:** Phone unit tests & R8 on `main` leave desktop workflows unaffected.
