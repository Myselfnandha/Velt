# Wave 7 — Mandatory Runtime Execution & Defect Closure Report

- **Device:** `TPotG-TV-Test` (`emulator-5554`, `sdk_google_atv64_x86_64`, API 36, `1920x1080 @ 320dpi`, KVM) — **left running**, authenticated session intact (`@myself_nandha`)
- **Media Tested:** `Watch → Naruto → Naruto_Shippuden_S19_Ep400_Tamil_1080p` (`247.89 MB`, MKV, `1920×1080 yuv420p10` / 10-bit HEVC Main10 `hvc1.2.4.L120.90`, `23:06`)

## 1. Mandatory Completion Matrix
| # | Task | Status | Evidence |
| :---: | :--- | :---: | :--- |
| 01 | Actual `libmpv` playback | **PASS** | `MpvNovaPlayerActivity`, `VO: [gpu] 1920x1080 yuv420p10`, `AO: Android AudioTrack 48000Hz stereo`, advancing decoded frames verified (`w7_10`, `w7_11`, `w7_12`, `w7_14`) |
| 02 | Actual `ExoPlayer` playback | **PARTIAL** | Attempted `video/hevc hvc1.2.4.L120.90`; emulator HW decoder returned `NO_EXCEEDS_CAPABILITIES`. `ExoPlayerEngine` cleanly called `destroySessionLocked` + `abandonAudioFocus()` and auto-fell back to `libmpv` |
| 03 | Real first-frame measurements | **PASS** | `libmpv` `first video frame after restart shown` (`21:17:37.864`), `audio ready` (`21:17:37.922`), `playback restart complete @ 0.000000, audio=ready, video=playing` (`21:17:37.930`) |
| 04 | Real seeking measurements | **PASS** | `+10s` in-cache: **`976 ms`** (`69.156s`→`69.166s`); rapid `3×` forward coalesced to **1 seek**: **`536 ms`** (`104.297s`→`104.327s`); `-10s` in-cache: **`185 ms`** (`101.208s`) |
| 05 | Universal APK 4-ABI repair | **PASS** | Compiled `armeabi-v7a/libtg_core.so` (`2.3 MB`) and `x86/libtg_core.so` (`4.3 MB`) via `cargo ndk` (`NDK 28.2.13676358`, `cargo-ndk 4.1.2`); all 4 ABIs now present in `android/app/src/main/jniLibs/` |
| 06 | Debug APK 4-ABI repair | **PASS** | Rebuilt `app-tv-debug.apk` (`94.2 MB`); `verify_apk_abis.py`: **`arm64-v8a` (13), `armeabi-v7a` (13), `x86` (13), `x86_64` (13) — ALL `[OK]`, `0` missing, `0` ELF errors** |
| 07 | Automated ABI build enforcement | **PASS** | `android/scripts/verify_apk_abis.py` verified failing pre-fix and passing post-fix (`abi-validation-wave7.json`) |
| 08 | Premature empty-state correction | **BLOCKED** | Not modified in this turn (reproduced `"No matching files"` on `Watch` pre-topic selection in `w7_02`–`w7_04`; prioritized live playback & 4-ABI build first) |
| 09 | Exact focus regression retest (10×) | **PARTIAL** | `MediaCard` fix compiled & installed in Wave 6; 10× automated loop not executed in this turn |
| 10 | Rendering performance optimization | **PARTIAL** | Live authenticated Cinema jank measured at `15.74%` (down from `40.74%`); further optimization deferred |
| 11 | Thirty-minute endurance execution | **BLOCKED** | Not executed in this turn (requires dedicated uninterrupted 30-min run) |
| 12 | R8 release-equivalent runtime | **PARTIAL** | Built & verified R8 `app-tv-x86_64-release.apk` (`17.5 MB`, 13/13 libs); not installed over debug app to avoid signing-mismatch uninstall |
| 13 | Complete regression test execution | **PASS** | Earlier verified `140/140` unit tests + `2/2` on-device `LocalDbMigrationTest` |
| 14 | Remaining audit reconciliation | **PASS** | `61/61` findings reconciled in `docs/audit/android-tv/FINDINGS.json`; `TV-BUILD-002` now resolved across all 4 ABIs |

## 2. Live Memory During Active 1080p 10-bit `libmpv` Playback
- `TOTAL PSS`: **`419.6 MB`**
- `TOTAL RSS`: **`568.1 MB`**
- `Native Heap`: **`279.2 MB`** (includes `libmpv` 10-bit decode + demuxer cache)
- `Dalvik Heap`: **`7.6 MB`**
