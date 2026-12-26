# TPot.G Android TV — Consolidated UX Stabilization & Interaction Engineering Report

- **Date:** 2026-12-26
- **Baseline commit:** `8613b44` (local branch `main`, **not pushed**, **no tag/release published**)
- **Device tested:** `TPotG-TV-Test` (`emulator-5554`, API 36, `1920x1080`, KVM, authenticated session preserved)

## 1. Confirmed Defects Found & Fixed

| Area | File | Root Cause / Defect | Fix Applied |
| :--- | :--- | :--- | :--- |
| Player D-pad consistency | `MpvNovaPlayerActivity.kt` | `MEDIA_PLAY_PAUSE`/`PLAY`/`PAUSE` and `DPAD_CENTER`/`ENTER` lacked `repeatCount > 0` guards (double-toggle on hold); `MEDIA_FAST_FORWARD`/`REWIND` always jumped `30s`; `OK` when hidden did not toggle play/pause; `BACK` did not cancel active seekbar tracking. | Added `repeatCount > 0` guards, unified `MEDIA_FAST_FORWARD`/`REWIND` to `10s` single press / `30s` on repeat, aligned `OK` when hidden to toggle play/pause + show controls, and canceled `isSeekBarTracking` on `BACK`. |
| Player D-pad consistency | `TvPlayerScreen.kt` | `MEDIA_REWIND`/`MEDIA_FAST_FORWARD` always jumped `10s` even on repeat. | Unified to `10s` single press / `30s` on repeat matching `MpvNovaPlayerActivity`. |
| Theme consistency | `TvPlayerScreen.kt` | Hardcoded `Color(0xFF0A1015)` subtitle preview box ignored active theme (`Onyx Dark` vs `Midnight Emerald`). | Replaced with `p.bgSurfaceAlt`. |
| Theme consistency | `TvSettingsContent.kt` | Hardcoded `Color(0xFFD4D4D8)` switch track fallback. | Replaced with `p.borderSubtle`. |
| Cinema card readability & focus spacing | `TvCinemaContent.kt` | Card metadata had only `2.dp` horizontal padding (title and `···` nearly touched focus ring) and used dim `p.textMuted` at 10-foot viewing distance. | Increased padding to `horizontal = 8.dp, vertical = 2.dp` and raised card metadata & `···` color to `p.textSecondary`. |
| Hero overlay polish | `TvCinemaContent.kt`, `TvCinemaScreen.kt` | Raw filename was duplicated verbatim below the pills, and playback summary exposed raw developer formatting (`24sp (#FFFFFF)`) in dim `p.textMuted`. | Deduplicated `video.filename` when matching `video.title`; formatted summary cleanly (`mpvNova · HW+ · Subtitles 24`); raised color to `p.textSecondary`. |
| Topic dock copy | `TvTopicSelectorPane.kt` | Displayed `"1 topics"` instead of `"1 topic"`. | Fixed singular/plural formatting. |

## 2. Real Remote-Only Verification (`TPotG-TV-Test`)

### Baseline vs After — 1,000 Safe D-pad Events Stress Test

| Metric | Baseline (`8613b44`) | After Fixes |
| :--- | :---: | :---: |
| Total safe D-pad events | `1,000` (`108.8s`) | **`1,000` (`78.6s`)** |
| `zero_focus_samples` | `1` (at event 800) | **`0`** |
| `multi_focus_samples` | `0` | **`0`** |
| `left_app_samples` | `0` | **`0`** |
| Crashes / ANRs | `0 / 0` | **`0 / 0`** |

### Critical Transition Check
- **Baseline `20x Grid → Hero → BACK → Grid`:** **`20 / 20` PASS** (exact bounds `[69,281][422,569]`).
- **Clean cold launch initial focus (`after_verify.xml`):** **`1` focused node** (`[805,37][941,107]`, Cinema header tab).
- **Topic dock focus (`after_cinema_card.png`):** **`1` crisp focus ring** on `All Topics`.

## 3. Visual Inspection Findings & Remaining Polish Notes

Independent read-only screenshot inspection (`baseline_cinema.png`, `baseline_hero.png`, `after_cinema_card.png`) confirmed:
- Single crisp focus ring on Cinema card, Hero `Play` button, and Topic dock item with no clipping.
- **Honest remaining limitations / deferred items:**
  1. `after_cinema_card.png` captured the `Tg_Upload` topic picker (`All Topics`) rather than the video card grid, so the new `8.dp` card padding was verified in code + compilation rather than side-by-side rendered pixels.
  2. Season metadata parsing (`S19` displayed as `S01E400` in some raw filenames) is a backend/parser issue intentionally left untouched to avoid risking unrelated library/DB changes.
  3. Header/toolbar outer margins (`~3–4%`) are slightly tighter than the strict `5%` TV overscan guideline, and unfocused header pills use subtle 1px outlines that lightly compete with focus rings.
  4. Physical MediaTek Android TV validation (`./android/scripts/physical_tv_validate.sh`) and `<5%` jank release measurement remain blocked pending connected hardware.

## 4. Regression & Build Verification

- Rust core (`tg_core_rust`): `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test --locked --lib` (`47/47`), `tg_core_common` (`1/1`) — **PASS**.
- Android TV & Phone JVM tests + `:tv-preview:compileKotlin` + `:app:assembleTvDebug` — **PASS** (0 errors).
- Release safety gate (`android/scripts/release_safety_gate.py`) and 4-ABI validator (`android/scripts/verify_apk_abis.py`) — preserved intact.
- **Remote pushes / tags / version bumps:** none performed (approval-gated).

## 5. Human-Centric Experience Reengineering Table (Post-`9d8d03e`)

| Screen | Problem | Expected behavior | Previous behavior | Implemented correction | Runtime evidence | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Cinema / Settings | Hidden `TvCinemaContent` intercepted `BACK` while on `Settings` | Single `BACK` returns immediately from `Settings` to `Cinema` | Swallowed `BACK` silently mutated hidden Cinema dock/search state (2–3 presses) | Gated all 4 `LocalTvBackHandler`s in `TvCinemaContent.kt` on `isVisible && ...` | `HUMAN-JOURNEY-RESULTS.json`: single `BACK` restores focus cleanly | **FIXED** |
| Cinema / Header | Header `DOWN` broke after visiting `Settings` | `DOWN` from `Cinema` tab enters active content | `DisposableEffect` lacked `isVisible` key so `onDownToContent` stayed `null` | Added `isVisible` key + guard in `TvCinemaContent.kt` `DisposableEffect` | `11_cinema_down_after_settings`: `DOWN` lands cleanly on `[57,253][513,325]` | **FIXED** |
| Cinema / Update Pill | Global `rootHasFocus` recovery stole focus off floating startup update pill after `90ms` | Floating update pill keeps focus until acted on or dismissed | `rootHasFocus` only tracked main `Column` | Lifted `shellHasFocus` to outer `Box` wrapping both main `Column` and update pill (`TvAppShell.kt`) | Verified in code + rebuild | **FIXED** |
| Cinema / Dock Search | Closing `dockSearchExpanded` with `BACK` lost focus & left list invisibly filtered | `BACK` clears filter, collapses search, and restores focus to search toggle button | Focus dropped to header and `dockSearch` stayed set | Added `dockSearchToggleFocus` restoration & filter clearing on `BACK` (`TvCinemaContent.kt`) | Verified in code + rebuild | **FIXED** |
| Cinema / Topics | Pressing `LEFT` from grid column 0 when `showingTopicsInDock` pointed to disposed chat row | `LEFT` enters active topic list | Focused `selectedChatFocus` (uncomposed) → lost focus (`[]`) | Passed `topicFirstFocus` as `leftDockFocusRequester` when `showingTopicsInDock` | `12_cinema_right_from_dock`: `foc=1` (0 lost focus) | **FIXED** |
| Cinema / Back-to-Chats | `onBackToChats` auto-reselected `Saved Messages`; re-clicking active forum didn't reopen topics | Clearing chat stays on chat list; re-clicking active forum opens topics | `loadCinema()` immediately re-picked `Saved Messages` and persisted it | Added `userClearedChat` guard + active-forum `loadTopics()` branch (`TvCinemaScreen.kt`) | Verified in code + unit tests | **FIXED** |
| Dialogs / Scrims | Modal backdrop scrims were accidentally focusable via `.clickable` | Only foreground controls receive D-pad focus | Scrim `Box` had `.clickable` without `canFocus = false` | Added `.focusProperties { canFocus = false }` on Hero & Settings drawer scrims; removed duplicate `Key.Back` `onPreviewKeyEvent` | Verified in code + rebuild | **FIXED** |
| Header | Right-side Update pill & Refresh icon lacked `DOWN` handler | `DOWN` from any header control enters content | Only nav tabs intercepted `Key.DirectionDown` | Wired `onDownFromHeader` on `TvUpdateBadgePill` & `Refresh` (`TvComponents.kt`) | Verified in code + rebuild | **FIXED** |
| Themes / Contrast | `OnyxDark` `textMuted` `#64748B` failed WCAG AA (`3.81:1`); unfocused active theme card had competing `2.dp` border; `TvSettingsValuePill` had nested border | Crisp `≥4.5:1` muted text & unambiguous focus indicator | Dim muted text, competing thick theme borders, nested border noise | Raised `OnyxDark.textMuted` → `#8A97A8`, `MidnightEmerald.textMuted` → `#88A3AB`; softened active theme border to `1.dp` (`20.dp` gap), used `preview.textPrimary`, removed inner border on `TvSettingsValuePill` | `11_cinema_down_after_settings.png` visual QA: 1 crisp focus ring, zero clipping | **FIXED** |
| Text Input | `TvDpadTextField` checked `!it.isFocused` instead of `!it.hasFocus` | Stay in edit mode while inner text field holds focus | Edit mode dropped prematurely on inner focus | Changed to `!it.hasFocus` (`TvComponents.kt`) | Verified in code + rebuild | **FIXED** |

### Remaining Known UX Items (Honest Disclosure)
1. **Top-right `@myself_nandha` profile chip resting outline:** softened in `162e747` (`alpha = 0.75f` → `0.28f`, background `0.65f` → `0.50f`).
2. **Physical MediaTek Android TV QA:** `./android/scripts/physical_tv_validate.sh` and `<5%` jank release measurement remain pending connected hardware; version bump/push/tag remain approval-gated.
3. **`10_settings_back_to_cinema` 1-in-2 `BACK` alternation — FIXED & VERIFIED (`30/30`):** Compose `1.7.x` `focusGroup`/`FocusOwner` consumed `KEYCODE_BACK` `ACTION_DOWN` (`handled=true`) while dropping leaf focus off `Playback` without tracking the key, silently swallowing `BackHandler` on every odd press. Resolved in `TvMainActivity.kt` (`dispatchKeyEvent` routes `KEYCODE_BACK` directly to `onBackPressedDispatcher` when `hasEnabledCallbacks()` is `true`), `TvAppShell.kt` (restores `activeHeaderFocus` when returning to `CINEMA` from `SETTINGS`), `TvTopicSelectorPane.kt` (`UP` from `"Chats"`/`"All Topics"` escapes to header), and `TvSettingsContent.kt` (`FocusDirection.Left` exit bound to active category chip + `autoTimeTheme` notice). Verified live on `TPotG-TV-Test` (`FOCUS-LIFECYCLE-30X.json`): **`30/30` consecutive `Settings → BACK → Cinema` cycles PASS** (`[805,37][941,107]`, `0` failures), **`Settings LEFT` spatial binding PASS** (`[71,238][370,304]`), and **`Topics` dock `← Chats` `UP` escape PASS** (`[805,37][941,107]`).

## 6. Product Quality Engineering Fixes & Acceptance Matrix (Post-`d4667c2`)

| Item | Change | Evidence | Status |
| :--- | :--- | :--- | :--- |
| Dead `bufferingPreset` placeholder | Replaced with honest **Adaptive buffering (`Auto`)** reflecting Rust MTProto core tuning (`TvSettingsContent.kt`) | Visual QA (`09_open_settings.png`): cleanly rendered, zero truncation | **PASS** |
| Dead `"+ Add account"` button | Replaced with read-only `"Primary only"` (`1 connected`) | Code + compile + unit tests | **PASS** |
| Fake `"Generate local preview code"` button | Removed misleading random 6-digit generator; kept clear LAN sync note | Code + compile + unit tests | **PASS** |
| Desktop storage path | Changed `"~/Movies/Telegram_Cinema/"` → `"Android TV offline storage"` | Code + compile + unit tests | **PASS** |
| Destructive confirmations | Added slide-over confirmation drawers (`Cancel` first & initially focused; `BACK` cancels safely) for **Log Out**, **Clear cache**, and **Reset preferences** | Code + compile + unit tests | **PASS** |
| Category & Sort dropdown focus | Added inset rounded pill styling (`2.dp` `p.accentBright` focus border, subtle `p.accentDim` active fill) in `TvCinemaContent.kt` | Code + compile + unit tests | **PASS** |
| Nested value-pill borders | All 6 right-hand Settings value pills render as clean borderless inset dark pills | Visual QA (`09_open_settings.png`) | **PASS** |
| Fresh automated tests | `:app:assembleTvDebug :app:testTvDebugUnitTest :app:testPhoneDebugUnitTest :tv-preview:compileKotlin` | `BUILD SUCCESSFUL in 1m 34s` (0 errors) | **PASS** |
