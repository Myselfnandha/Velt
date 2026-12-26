# Wave 6 — Defect Resolution, ABI Validator & Live Verification Report

- **Base Revision:** `9f8e488`
- **Device:** `TPotG-TV-Test` (`emulator-5554`, `sdk_google_atv64_x86_64`, API 36, `1920x1080 @ 320dpi`, KVM) — **left running**, authenticated session (`@myself_nandha`) preserved across in-place `install -r`
- **Build & Tests:** `:app:testTvDebugUnitTest`, `:app:assembleTvDebug`, `:tv-preview:compileKotlin` — **`BUILD SUCCESSFUL in 2m 29s`**, **`0` crashes / `0` ANRs**

## 1. Confirmed Defects Resolved in Wave 6
1. **Automated ABI & ELF Validator (`TV-BUILD-002`):**
   - Added `android/scripts/verify_apk_abis.py` (checks ELF `e_machine` + required `libtg_core.so`, `libmpv.so`, `libavcodec.so` per packaged ABI, emits JSON).
   - **Root cause verified:** CI (`.github/workflows/android.yml:125-291`) compiles all 4 ABIs (`arm64-v8a`, `armeabi-v7a`, `x86_64`, `x86`) via `cargo ndk`, while locally only `arm64-v8a/libtg_core.so` (`3.5M`) and `x86_64/libtg_core.so` (`4.1M`) were prebuilt and `splits.abi.isUniversalApk = true` pulls 32-bit `.so`s from AAR dependencies.
   - Evidence saved to `docs/audit/android-tv/emulator/abi-validation.json`:
     - `[PASS] app-tv-x86_64-release.apk (17.5 MB)` — `x86_64: 13 libs [OK]`
     - `[FAIL] app-tv-universal-release.apk (51.1 MB)` — caught missing `libtg_core.so` in `armeabi-v7a` and `x86`
     - `[FAIL] app-tv-debug.apk (88.5 MB)` — caught missing `libtg_core.so` in `armeabi-v7a` and `x86`
2. **Invisible Cinema grid focus border (`w5_03`/`w5_04`):**
   - **Root cause:** `MediaCard` in `TvCinemaContent.kt` relied only on `cardInteraction.collectIsFocusedAsState()` for `.tvFocusCard(focused = ...)`.
   - **Fix:** Added `var nodeFocused by remember { mutableStateOf(false) }` updated inside `.onFocusChanged` and passed `focused = nodeFocused || cardFocused` so visual focus cannot desync from real Compose focus.
3. **Playback fallback-chain pill truncation (`w5_08`):**
   - **Root cause:** `TvSettingsValuePill` in `TvSettingsContent.kt` had hardcoded `maxWidth = 260.dp`.
   - **Fix:** Widened to `maxWidth = 420.dp`.
   - **Live-verified (`w6_02_settings_playback_wide.png`, Onyx Dark theme):** Both `"Tamil -> English -> Regional -> File's default"` and `"English -> Tamil -> Hindi -> Any (Default)"` render in full with zero truncation.

## 2. Honest Remaining Gates (Not Fabricated)
- Live Telegram video playback benchmarks (`libmpv` & ExoPlayer click-to-first-frame, TTFB, seeking matrix), 30–60 min endurance soak, and physical Xiaomi/Redmi MediaTek TV validation were **not** executed in this turn.
- Empty-grid notice observed right after cold start (`w6_00_loaded.png`: `"No matching files"` on `Watch` before topic/refresh load) is worth investigating as a follow-up startup UX improvement.
- Local builds remain unpushed pending explicit user approval.
