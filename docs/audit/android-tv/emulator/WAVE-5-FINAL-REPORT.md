# Wave 5 — Authenticated Live Emulator Verification Report

- **Device:** `TPotG-TV-Test` (`emulator-5554`, `sdk_google_atv64_x86_64`, API 36, `1920x1080 @ 320dpi`, KVM) — **left running**
- **Installed App:** `com.tgpowersuite.app` **`16.0.0`** (`versionCode=160000`, `primaryCpuAbi=x86_64`, authenticated session preserved, **`0` crashes / `0` ANRs**)
- **Account Verified Loaded:** **416 chats**, `Watch · GOT-Game Of Thrones` (68 episodes with thumbnails)

## 1. Live Authenticated UI & D-pad Verification (14 Screenshots Captured, Gitignored)
| Screenshot | Flow / Screen | Result |
| :--- | :--- | :---: |
| `w5_00_state.png` | Authenticated Cinema (dock open, `Watch` focused) | **PASS** — Crisp 2-tone color-sandwich ring, 416 chats, thumbnails loaded |
| `w5_01_grid_focus.png` | `DPAD_RIGHT` from `Watch` → dock close `X` button | **PASS** |
| `w5_02_hero_overlay.png` | `DPAD_CENTER` on `X` → dock folds, full 5-col grid, `S08E06` focused | **PASS** |
| `w5_03_hero_back_restore.png` | `BACK` on folded grid | **BUG FOUND** — Focus border disappeared visually (though `S08E06` retained focus!) |
| `w5_04_after_back_down.png` | `DPAD_DOWN` after `BACK` | **BUG CONFIRMED** — Focus remained visually hidden before opening Hero |
| `w5_05_hero_open.png` | `DPAD_CENTER` → Hero overlay opens on `S08E06` (`3.25 GB`, `MKV`) | **PASS** — Dynamic `"Open in external player"`, crisp `Play` ring |
| `w5_06_after_hero_close.png` | `BACK` from Hero overlay | **PASS (`TV-FOCUS-002` LIVE-VERIFIED)** — Focus border restored on `S08E06` |
| `w5_07_settings_tab.png` | `UP` × 2 → `RIGHT` → header `Settings` tab focused | **PASS** |
| `w5_08_settings_playback.png` | Settings → `Playback` | **PASS** (minor pill truncation on fallback chains) |
| `w5_09_settings_appearance.png` | Settings → `Appearance` (`Onyx Dark` / `Midnight Emerald`) | **PASS (`TV-UX-001` LIVE-VERIFIED)** — Focus stays on rail, `"Press OK to apply."` |
| `w5_10_settings_system.png` | Settings → `System` (`v16.0.0`, `Auto update` ON, `Minor` OFF, `Telemetry` ON) | **PASS** |
| `w5_11_settings_telemetry.png` | Scrolled `System` → `Last playback diagnostics`, `Core Health`, `Reset` | **PASS** — `Healthy · Active accounts: 1`, crisp ring on `Test connection` |
| `w5_12_telemetry_refreshed.png` | `OK` on `Refresh` in `Last playback diagnostics` | **PASS** (all `-` before first playback in session) |
| `w5_13_storage.png` | `UP` → `Minor update` row focus | **PASS** — Zero ring clipping |

## 2. CRITICAL Artifact Discovery — Universal Release APK Missing 32-bit `libtg_core.so`
Inspected `android/app/build/outputs/apk/tv/release/app-tv-universal-release.apk`:
- `arm64-v8a`: **13** `.so` files (includes `libtg_core.so`)
- `x86_64`: **13** `.so` files (includes `libtg_core.so`)
- **`armeabi-v7a`:** **12** `.so` files (**MISSING `libtg_core.so`!**)
- **`x86`:** **12** `.so` files (**MISSING `libtg_core.so`!**)

**Impact:** Installing the universal APK on a 32-bit `armeabi-v7a` or `x86` TV would throw `UnsatisfiedLinkError` when loading `libtg_core.so`. Restrict universal builds to `arm64-v8a,x86_64` or add 32-bit Rust cross-compilation before claiming 32-bit TV support.

## 3. OTA Version Verification (`gh release list -R Myselfnandha/TPot.G`)
- Latest published release: **`TPot.G v16.8.0`** (`versionCode = 160800`, published ~1 hr ago).
- Local git tags only go up to **`v16.0.0`** (local `VERSION` file = `16.0.0`). Run `git fetch --tags` before cutting any local release build; CI `scripts/bump_version.py` will cleanly bump above `v16.8.0` (`v16.9.0` / `v17.0.0`).

## 4. Live Performance & Memory (Authenticated Debug APK `16.0.0`)
- **Frame stats (`dumpsys gfxinfo`, live Cinema navigation):**
  - Total frames: **`108`**
  - Janky frames: **`17 (15.74%)`** — down from **`40.74%`** on initial cold Auth Gate!
  - CPU p50 **`31 ms`**, p90 **`53 ms`**, p95 **`61 ms`**, p99 **`89 ms`**
  - GPU p50 **`16 ms`**, p90 **`24 ms`**, p95 **`25 ms`**
- **Active logged-in memory (416 chats + 68 episodes + thumbnails):**
  - `TOTAL PSS`: **`192.7 MB`**
  - `TOTAL RSS`: **`335.6 MB`**
  - `Native Heap`: **`55.6 MB`**
  - `Dalvik Heap`: **`16.0 MB`**
- **Crashes / ANRs / App `UnsatisfiedLinkError`:** **`0`**.

## 5. Honest Remaining Items (Not Fabricated)
- Live Telegram video playback (`libmpv` & ExoPlayer TTFB/first-frame/seek benchmarks) and 30-min endurance soak were **not** executed in this turn.
- Physical Xiaomi/Redmi MediaTek Android TV validation remains separate & pending.
- Fix queued for next turn: invisible focus border on folded Cinema grid after `KEYCODE_BACK` (`w5_03`/`w5_04`), and 32-bit `libtg_core.so` ABI packaging guard.
