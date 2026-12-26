# Wave 9 — Root Cause Analysis

## 1. Wave 8 `0/10` Focus Regression
- **Observed symptom:** Pressing `KEYCODE_BACK` inside the folded Cinema grid shifted onto `Auto Movie Bot Group` with `focused=0` nodes on the empty chat.
- **Root causes (both automation AND application):**
  1. **Automation contract mismatch:** `TvCinemaContent.kt` intentionally maps `BACK` inside a folded grid (`!showChatDock`) to *reopen the chat dock* (`showChatDock = true`). The Wave 8 script sent `BACK` first and then `DPAD_CENTER`, which selected whatever chat was focused in the reopened dock instead of opening a Hero overlay. Additionally, `5× DPAD_UP` during the earlier `gfxinfo` pass had walked focus up onto the `Cinema` header tab (`[805,37][941,107]`).
  2. **Application empty-chat focus gap:** When a folded chat finished loading with `0` videos (`!loading && !loadingTopics && sortedFilteredVideos.isEmpty() && !showChatDock`), `TvCinemaContent.kt` did not re-request focus on `reopenDockFocus` (`Chats`), leaving `focused=0` nodes.
  3. **Application stale-focus risk:** `MediaCard` tracked `nodeFocused = it.isFocused || it.hasFocus`. Simplified to `nodeFocused = it.isFocused` to guarantee the visual focus ring drops immediately when focus leaves the card.
  4. **Application cold-start forum UX gap (discovered in Wave 9):** When the persisted `selectedChatId` is a forum/supergroup (`Watch`) and `showChatDock == false`, the app renders `"Select a topic to browse videos / Use the topic list on the left"` while the left dock is hidden. Recorded as an open polish defect in `REMAINING-FINDINGS.md`.

## 2. Wave 8 Cinema Rendering Jank (`29.89%` → `10.20%`)
- **Root cause:** `CinemaCardsArea` allocated a new `SimpleDateFormat("MMM d", Locale.getDefault())` inside every `itemsIndexed` card composition, amplifying GC/layout pressure during vertical D-pad scrolling.
- **Fix:** Hoisted `shortDateFmt` once via `remember(now.timeZone)` and passed it to each card.
- **Result:** Janky frames fell from `29.89%` (`26/87`) to `10.20%` (`5/49`); CPU p90/p95/p99 dropped from `200 / 200 / 300 ms` to `40 / 44 / 48 ms`.

## 3. Compiler Warning Cleanup
- Removed the redundant `if (activeDialog != null)` branch in `TvCinemaContent.kt:458` (`Condition is always 'true'`). Both `:app:compileTvDebugKotlin` and `:tv-preview:compileKotlin` now compile with **0 warnings**.
