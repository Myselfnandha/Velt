# Wave 9 — Focus Regression Verification

- **Device:** `TPotG-TV-Test` (`emulator-5554`, API 36, `1920x1080 @ 320dpi`)
- **Media grid:** `Watch → Naruto` (100 episodes, folded dock, 5-column grid)
- **Focused card verified:** `S01E400` (`bounds="[69,281][422,569]"`, `long-clickable="true"`)

## 1. Critical Sequence: Grid Card → Hero Overlay → BACK → Grid Card (10/10)
| Iteration | Hero Opened (`OK`) | Hero Closed (`BACK`) | Focused Nodes | Restored Bounds | Empty Flash | Result |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1 | `true` | `false` | `1` | `[69,281][422,569]` | `false` | **PASS** |
| 2 | `true` | `false` | `1` | `[69,281][422,569]` | `false` | **PASS** |
| 3 | `true` | `false` | `1` | `[69,281][422,569]` | `false` | **PASS** |
| 4 | `true` | `false` | `1` | `[69,281][422,569]` | `false` | **PASS** |
| 5 | `true` | `false` | `1` | `[69,281][422,569]` | `false` | **PASS** |
| 6 | `true` | `false` | `1` | `[69,281][422,569]` | `false` | **PASS** |
| 7 | `true` | `false` | `1` | `[69,281][422,569]` | `false` | **PASS** |
| 8 | `true` | `false` | `1` | `[69,281][422,569]` | `false` | **PASS** |
| 9 | `true` | `false` | `1` | `[69,281][422,569]` | `false` | **PASS** |
| 10 | `true` | `false` | `1` | `[69,281][422,569]` | `false` | **PASS** |

- **Pass rate:** **`10 / 10`** (raw JSON: `docs/audit/android-tv/wave9/FOCUS-10X-RESULTS.json`).

## 2. Additional Verified Sequences
- **Folded grid → `BACK`:** Reopens the Chat Dock (`Chats`, `Watch` present) — **PASS**.
- **Empty/topic-awaiting folded chat cold launch:** Focus lands cleanly on `Chats` button (`bounds="[60,128][156,194]"`, `focused="true"`) — **PASS**.
- **Topic dock navigation (`Watch` → `Topics (4)` → `Naruto` → grid):** **PASS**.
- **Stale focus ring fix:** `MediaCard` now uses `nodeFocused = it.isFocused` instead of `it.isFocused || it.hasFocus`.
