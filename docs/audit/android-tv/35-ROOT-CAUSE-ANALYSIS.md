# 35 — Root Cause Analysis

| Symptom | Root Cause |
| :--- | :--- |
| Watched flag resets after playback | Nested SQLite transaction returns early without `setTransactionSuccessful()` (`TV-DATA-001`) |
| Focus jumps to header on `ON_RESUME` | `TvLastFocusHolder.remember()` never called (`TV-FOCUS-001`) |
| Theme changes while browsing Settings | `LaunchedEffect(focused)` persists theme (`TV-UX-001`) |
| Auth error shows no reason | `GateState.Error.message` not wired to `errorMsg` (`TV-UI-001`) |
| Universal APK is 67 MB | 4 ABIs bundled + `useLegacyPackaging=true` (`TV-BUILD-002`) |
| R8 bugs only hit on tag releases | `TPOT_FAST_RELEASE=true` on `main` (`TV-BUILD-001`) |
