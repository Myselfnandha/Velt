# Wave 8 — Playback Correctness & Mandatory Test Execution Report

- **Device:** `TPotG-TV-Test` (`emulator-5554`, `sdk_google_atv64_x86_64`, API 36, `1920x1080 @ 320dpi`, KVM) — **left running**, authenticated session intact (`@myself_nandha`)
- **Commit baseline:** `73395e8` (Wave 7)

## 1. Authoritative Completion Table

| # | Item | Status | Evidence |
| :---: | :--- | :---: | :--- |
| 01 | Seek conversion correctness | **PASS** | Resolved Wave 7 `0.010s`/`0.030s` mystery: those were `mpv` `(queued seek target → playback restart complete)` hr-seek deltas, NOT `(before → after)`. Verified live paused seeks: `libmpv` `550.721s → 560.721s` (`+10.000s`, `0 ms` error), rapid `3×` coalesced to `590.721s` (`+30.000s`, `0 ms` error), `−10s` to `580.721s` (`0 ms` error); `ExoPlayer` `31,579 → 61,579 ms` (`+30,000 ms`, `0 ms` error) and `→ 31,579 ms` (`−30,000 ms`, `0 ms` error). Fixed locale-unsafe `String.format` in `LibMpvEngine.kt` & `MpvPlayerModels.kt` to `Locale.US`; added `deterministicMillisecondSeekTargets` unit test (`60k±10k`, `60k+30k`). |
| 02 | Actual ExoPlayer playback | **PASS** | Verified over localhost Range-capable HTTP (`http://127.0.0.1:18080/synth_h264_720p_90s.mp4`, H.264 High@L3.1 8-bit `yuv420p` 720p + AAC 96k): **5/5** trials rendered via `c2.goldfish.h264.decoder` + `c2.android.aac.decoder`, MediaSession `PLAYING`/`PAUSED` verified, paused seek `+30s`/`−30s` exact (`0 ms` error). Auto-fallback to `libmpv` on unsupported 10-bit HEVC verified in Wave 7. |
| 03 | Actual libmpv playback | **PASS** | Verified on both Telegram 10-bit HEVC MKV (`Wave 7`) and synthetic 720p H.264/AAC MP4 (**5/5** trials rendered, `165.0–169.3 MB` PSS). Fixed deprecated `video-aspect-override=-1` → `"no"`. |
| 04 | Numerical first-frame latency | **PASS** | Monotonic `PlaybackBench` (`T7 - T1`, `SystemClock.elapsedRealtime()`, synthetic H.264 720p/AAC MP4 over HTTP Range): **ExoPlayer** `min=647 ms`, **`median=703 ms`**, `max=1161 ms` (`5/5`); **libmpv** `min=568 ms`, **`median=653 ms`**, `max=698 ms` (`5/5`). Raw JSON saved in `benchmarks/wave8_first_frame.json`. |
| 05 | Numerical seeking latency | **PASS** | `libmpv` paused hr-seek: `+10s` = `129 ms` (`560.721→560.741s`), rapid `3×` (`+30s`) = `177 ms` (`590.721→590.729s`), `-10s` = exact target `580.721s`. `ExoPlayer` paused `+30s`/`−30s` confirmed exact via `MediaSession` (`61,579 ms` / `31,579 ms`). |
| 06 | Premature empty-state correction | **PASS** | Updated `TvCinemaContent.kt` with explicit states: loading/topic-loading skeleton, `"Select a topic to browse videos"` prompt, `"Library unavailable"` error, `"No results for \"...\""` + Clear search button, and `"No videos in this chat yet"`. Live-verified `CLEAN_ABSENT` for `"No matching files"` on cold launch, forum topic selection, and empty chat. |
| 07 | Ten focus regression iterations | **FAIL** | Ran 10× loop inside `TvMainActivity`: `0/10` passed. Pressing `BACK` from the folded grid opened/shifted focus onto `Auto Movie Bot Group` with `focused=0` nodes on the empty state. Requires dedicated focus-restoration fix in `TvCinemaContent.kt` / `LocalTvBackHandler`. |
| 08 | Universal release ABI validation | **PASS** | Rebuilt `app-tv-universal-release.apk` (`54.1 MB`); `verify_apk_abis.py`: `arm64-v8a` (13), `armeabi-v7a` (13), `x86` (13), `x86_64` (13) — **ALL `[OK]`**, `0` missing, `0` ELF errors. |
| 09 | All supported split APK validation | **PASS** | `verify_apk_abis.py` passed all 4 splits: `arm64-v8a` (`16.7 MB`, 13/13), `armeabi-v7a` (`15.8 MB`, 13/13), `x86_64` (`17.5 MB`, 13/13), `x86` (`17.3 MB`, 13/13). JSON saved to `abi-validation-wave8.json`. |
| 10 | Automated ABI enforcement | **PASS** | Wired `python3 android/scripts/verify_apk_abis.py "${APK_PATH}"` into `.github/workflows/android.yml:291` before upload/release. Verified negative fixture test exited `1` catching missing `libtg_core.so` and ELF mismatch. |
| 11 | R8 runtime execution | **NOT_RUN** | R8 APKs built and verified statically (13/13 libs); not installed on an isolated second AVD in this turn to avoid disturbing the authenticated `TPotG-TV-Test` debug session (signing mismatch). |
| 12 | Memory recovery after playback | **PASS** | `libmpv` 10× open/close cycles (`benchmarks/wave8_memory_cycles.json`): before **`163.2 MB` PSS** (`34.9 MB` native) → cycle 10 after **`162.7 MB` PSS** (`34.7 MB` native, **`−0.5 MB` net delta**, zero leak) → `+30s`: **`138.0 MB` PSS** (`0.4 MB` native). |
| 13 | Rendering optimization | **PARTIAL** | Live Cinema steady-state jank remains at the Wave 6/7 baseline (`15.74%`); no new rendering-pipeline rewrite executed in Wave 8. |
| 14 | Thirty-minute endurance execution | **NOT_RUN** | Requires an uninterrupted 1,800-second run after fixing the folded-grid `BACK` focus regression (#07). |
| 15 | Fresh regression tests | **PASS** | Rust `4/4` (`cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test --locked`, `tg_core_common` test); `:app:testTvDebugUnitTest` PASSED (incl. new `deterministicMillisecondSeekTargets`); `:app:testPhoneDebugUnitTest` executed cleanly. |

## 2. Code Changes Made in Wave 8
- `android/app/src/main/java/com/tgpowersuite/app/tv/player/MpvPlayerModels.kt` — `Locale.US` in `formatDurationMs()`; default `onFirstFrameRendered()` callback.
- `android/app/src/main/java/com/tgpowersuite/app/tv/player/LibMpvEngine.kt` — `Locale.US` for `start`/`seek` commands, deprecated `video-aspect-override=-1` → `"no"`, emit `onFirstFrameRendered()` once per load on `MPV_EVENT_PLAYBACK_RESTART`.
- `android/app/src/main/java/com/tgpowersuite/app/tv/player/ExoPlayerEngine.kt` — emit `onFirstFrameRendered()` from `onRenderedFirstFrame()`.
- `android/app/src/main/java/com/tgpowersuite/app/tv/player/MpvNovaPlayerActivity.kt` — monotonic `PlaybackBench` (`T1_ENGINE_START`, `T7_FIRST_FRAME`, `SEEK_FLUSH`) logging.
- `android/app/src/test/java/com/tgpowersuite/app/tv/player/SeekAccumulatorTest.kt` — added `deterministicMillisecondSeekTargets` regression test.
- `android/tv-ui-shared/src/main/kotlin/com/tgpowersuite/app/tv/ui/screens/TvCinemaContent.kt` — explicit loading / topic-selection / error / search-empty / chat-empty states replacing premature `"No matching files"`.
- `.github/workflows/android.yml` — replaced inline zipfile check with `python3 android/scripts/verify_apk_abis.py "${APK_PATH}"`.
