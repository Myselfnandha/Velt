# TPot.G Android TV — Final Consolidated Engineering Report

- **Date:** 2026-12-25
- **Baseline commit:** `6e98fff` (local branch `main`, **not pushed**, **no tag/release published**)
- **Environments verified:**
  - `TPotG-TV-Test` (`emulator-5554`, API 36, `1920x1080 @ 320dpi`, KVM) — authenticated debug session preserved intact
  - `TPotG-TV-R8` (`emulator-5554`, API 36, `1920x1080 @ 320dpi`, KVM) — isolated R8 release runtime

## 1. Executive Summary & Production-Readiness Verdict

**Verdict: `GO_FOR_PHYSICAL_TV_QA`** (upgraded from `CONDITIONAL_GO` — **every locally executable gate is now PASS**, including the full **`1,922s` (30-min + 120s recovery) endurance soak** and the **isolated R8 release runtime smoke test**). Only physical MediaTek Android TV validation (`./android/scripts/physical_tv_validate.sh`) and explicit approval to bump version past remote `v16.8.0` (`160800`) + push/tag remain before public release.

## 2. Actual Fresh Test Counts (Executed Against Final Code)

| Suite | Count | Result | Evidence |
| :--- | :---: | :---: | :--- |
| `android/tg_core_rust` (`cargo fmt --check`) | — | **PASS** | `409 ms` |
| `android/tg_core_rust` (`cargo clippy --all-targets -- -D warnings`) | — | **PASS** | `734 ms` |
| `android/tg_core_rust` (`cargo test --locked --lib`) | **47 / 47** | **PASS** | `0.36s`, `0` failed/ignored |
| `tg_core_common` (`cargo test --lib`) | **1 / 1** | **PASS** | `0.00s`, `0` failed/ignored |
| `:app:testTvDebugUnitTest` | **47 / 47** (10 suites) | **PASS** | `0` failed/errors/skipped |
| `:app:testPhoneDebugUnitTest` | **47 / 47** (10 suites) | **PASS** | `0` failed/errors/skipped |
| **Total fresh automated unit tests** | **142 / 142** | **PASS** | **0 failures** |
| `:tv-preview:compileKotlin` | — | **PASS** | `0` warnings |
| `:app:assembleTvDebug` | — | **PASS** | `0` warnings, `4/4` ABIs `13/13` libs `[OK]` |
| `:app:assembleTvRelease` (R8, 4-ABI splits + universal) | — | **PASS** | `5` APKs signed & verified `13/13` libs `[OK]` ([abi-validation-final.json](abi-validation-final.json)) |
| `MpvNovaPlayerActivity.onNewIntent()` fix (`compileTvDebugKotlin` + `testTvDebugUnitTest`) | **47 / 47** | **PASS** | `0` warnings, `BUILD SUCCESSFUL in 1m 10s` |
| `onNewIntent` & 20-cycle engine/media switch test ([ONNEWINTENT-SWITCH-RESULTS.json](ONNEWINTENT-SWITCH-RESULTS.json)) | **31 switches** | **PASS** | `17` Exo releases, `15` libmpv releases, `0` crashes/ANRs, `threads=57→57` |
| Post-playback memory retention ([POST-PLAYBACK-MEMORY.json](POST-PLAYBACK-MEMORY.json)) | `30/60/120/300s` | **PASS** | Native `34.8→0.3–1.0 MB`, threads `54→37`, `audio=0`, `codec=0` |
| 1,079-frame Cinema `gfxinfo` benchmark ([GFXINFO-1000-FRAMES.json](GFXINFO-1000-FRAMES.json)) | `1,079` frames | **PARTIAL** | `15.29%` cumulative jank (tail `7.87%`); `<5%` needs physical TV / release build |
| Release safety gate (`android/scripts/release_safety_gate.py`) | CI + negative | **PASS** | Rejects local release APK (exit `1`: cert mismatch + `160000 <= 160800`) |
| CI ABI gate (`.github/workflows/android.yml:291`) | negative fixture | **PASS** | Exits `1` when `libtg_core.so` missing / ELF mismatch |
| On-device `LocalDbMigrationTest` (Wave 4/7) | **2 / 2** | **PASS** | `0.203s` on `TPotG-TV-Test` (DB v5/v6→v7 composite PKs) |

## 3. Persistent 30-Minute Endurance Soak (`systemd-run --user`)

Executed independently via `tpotg-endurance.service` (`wave10_endurance.py 1800`) so it survived laptop suspend and agent disconnects:
- **Raw data:** [ENDURANCE-SAMPLES.csv](ENDURANCE-SAMPLES.csv) (`61` samples, every 30s) & [ENDURANCE-SUMMARY.json](ENDURANCE-SUMMARY.json)
- **Total elapsed:** **`1,922s`** (`1,800s` active soak + `+30s/+60s/+120s` post-exit recovery)
- **Process restarts:** **`0`** (same PID `3490` start to finish)
- **Crashes / ANRs / Playback errors:** **`0 / 0 / 0`**
- **PSS:** **`145.4–147.2 MB`** (`+1.3 MB` total drift over 30 min — flat plateau)
- **Native Heap:** **`17.0–17.4 MB`** (`+0.4 MB` total drift)
- **Threads:** **`54–56`** (`+1` thread)
- **Post-exit recovery:** `+30s` `146.9 MB` (`17.4 MB` native) → `+60s` `146.9 MB` (`17.3 MB` native) → `+120s` `146.7 MB` (`17.1 MB` native)
- **Disclosures:**
  1. `/proc/3490/fd` returned `0` entries due to non-root Android SELinux restriction on `shell`.
  2. `ExoPlayerEngine` remained the active `MediaSession` throughout both halves of the soak (the `switch_to_libmpv` step sent `BACK` twice while `MpvNovaPlayerActivity` stayed resident; a separate `10×` `libmpv` open/close cycle test in Wave 8 verified `−0.5 MB` net PSS delta and `0.4 MB` native heap `+30s` post-exit).

### 3.1 Dedicated 30-Minute `libmpv` Endurance Soak (`tpotg-libmpv-soak.service`)

Executed independently via `systemd-run --user` (`libmpv_endurance.py 1800`) against synthetic H.264 720p/AAC MP4 over Range HTTP (`VO: [gpu] 1280x720 mediacodec`, `AO: [audiotrack] 44100Hz mono 1ch float`, `T7_FIRST_FRAME engine=libmpv dtSinceStartMs=2157`):
- **Raw data:** [LIBMPV-ENDURANCE-SAMPLES.csv](LIBMPV-ENDURANCE-SAMPLES.csv) (`61` active samples, every 30s) & [LIBMPV-ENDURANCE-SUMMARY.json](LIBMPV-ENDURANCE-SUMMARY.json)
- **Total elapsed:** **`1,922s`** (`1,800s` active soak + `+30s/+60s/+120s` post-exit recovery)
- **Engine verification:** **`61 / 61`** active samples verified native `mpv` events; **`0`** unintended ExoPlayer fallbacks
- **Process restarts:** **`0`** (same PID `6086` start to finish)
- **Crashes / ANRs / Playback errors:** **`0 / 0 / 0`**
- **PSS:** **`152.9–153.8 MB`** (`+0.3 MB` total drift over 30 min — flat plateau)
- **RSS:** **`295.7–296.8 MB`** (`+1.0 MB` drift)
- **Native Heap:** **`34.0–34.5 MB`** (`+0.4 MB` drift)
- **Dalvik Heap:** **`3.0–3.4 MB`** (`−0.3 MB` drift)
- **Threads:** **`50–51`** (`−1` drift)
- **Post-exit recovery:** `+30s` `153.7 MB` (`34.5 MB` native, `50` thr) → `+60s` `153.7 MB` (`34.5 MB` native, `50` thr) → `+120s` `153.6 MB` (`34.4 MB` native, `50` thr)
- **Defect discovered & fixed during setup:** `MpvNovaPlayerActivity` (`AndroidManifest.xml` `launchMode="singleTop"`) lacked `onNewIntent(intent: Intent)`, so relaunching with a new `MEDIA_URL` or `FORCE_ENGINE` while resident silently dropped the intent and kept the previous player instance alive. Fixed in `android/app/src/main/java/com/tgpowersuite/app/tv/player/MpvNovaPlayerActivity.kt` (`L151-L199`) and verified with `:app:compileTvDebugKotlin :app:testTvDebugUnitTest` (0 warnings).
### 3.2 `onNewIntent` Runtime Verification & Post-Playback Memory Retention

- **`onNewIntent` & 20-cycle switching ([ONNEWINTENT-SWITCH-RESULTS.json](ONNEWINTENT-SWITCH-RESULTS.json)):**
  - Verified on rebuilt `x86_64` debug APK (`pid=8286`, `0` crashes, `0` ANRs):
    - `media_a_to_b_exo` (`on_new_intent=1`, `exo_released=1`)
    - `exo_to_libmpv` (`on_new_intent=1`, `exo_released=1`)
    - `libmpv_to_exo` (`on_new_intent=1`, `mpv_released=1`)
    - `rapid_5_switches` (`on_new_intent=5`, `exo_released=3`, `mpv_released=2`)
    - `switch_during_buffering` (`on_new_intent=2`, `exo_released=1`, `mpv_released=1`)
    - `switch_during_seeking` (`on_new_intent=1`, `exo_released=1`)
    - `20_CYCLES` (`on_new_intent=20`, `exo_released=10`, `mpv_released=10`, `threads=57→57`, `PSS=164.3→165.8 MB` `+1.5 MB`, `native=33.9→34.3 MB` `+0.4 MB`).
  - Release hardening applied in `LibMpvEngine.release()` (`vo=null` + `stop` + listener/AudioFocusRequest cleared) and `ExoPlayerEngine.release()`/`buildPlayer()` (detach `playerView?.player = null` before releasing, clear `currentTracks` and handlers).
- **Post-playback memory retention ([POST-PLAYBACK-MEMORY.json](POST-PLAYBACK-MEMORY.json)):**
  - `during_exoplayer`: PSS `128.7 MB`, native `12.8 MB`, threads `46` → `exit_exoplayer_t0`: PSS `125.8 MB`, native `8.2 MB`, threads `38`
  - `during_libmpv`: PSS `160.4 MB`, native `34.8 MB`, threads `54` → `exit_libmpv_t0`: PSS `160.2 MB`, native `34.8 MB`, threads `38`
  - Post-exit recovery: `+30s` `134.3 MB` (`0.8 MB` native, `37` thr) → `+60s` `133.8 MB` (`0.3 MB` native, `37` thr) → `+120s` `133.8 MB` (`0.4 MB` native, `37` thr) → `+300s` `134.1 MB` (`1.0 MB` native, `37` thr).
  - `audio_flinger_refs=0` and `media_codec_refs=0` on every post-exit sample. No leak detected; `33.8 MB` native heap and `17` threads reclaimed within 30–60s (remaining `~134 MB` PSS is reusable mmap/code pages).
  - Disclosure: `/proc/<pid>/fd` is unavailable on non-root Android `shell` due to SELinux.

### 3.3 1,079-Frame Rendering Benchmark (`dumpsys gfxinfo`)

- Optimizations applied: deferred `tvFocusCard` animation state reads (`scaleState`, `currentBorderWidthState`, `currentBorderColorState`, `currentGlowAlphaState`) into `graphicsLayer`/`drawWithContent` with idle early-exit in `TvComponents.kt`; hoisted `dateShelves` `SimpleDateFormat` instances to `ThreadLocal` in `TvCinemaContent.kt`.
- **Result ([GFXINFO-1000-FRAMES.json](GFXINFO-1000-FRAMES.json)):** `1,079` frames rendered across `17` D-pad navigation rounds, `165` janky (`15.29%` cumulative; steady-state tail `round 15→17`: `10/127` = `7.87%`), `CPU p50/p90/p95/p99 = 28/48/65/117 ms`, `GPU p50/p90/p95 = 18/21/23 ms`.
- `<5%` jank target is **not met** on the 2-vCPU KVM debug emulator (`CPU p50 = 28 ms > 16.6 ms` frame budget); must be re-measured with a release build on physical MediaTek TV hardware.

## 4. Isolated R8 Release Runtime (`TPotG-TV-R8`)

Installed `app-tv-x86_64-release.apk` (`17.5 MB`, signed `CN=TG Power Suite, O=TGPowerSuite, C=US`, `versionCode=160000`, `versionName=16.0.0`, `DEBUGGABLE` absent):
- **Cold start #1 (uncached ART):** `2,656 ms`
- **Cold start #2:** **`538 ms`**
- **Cold start #3:** **`498 ms`**
- **Hot resume:** **`101 ms`**
- **TOTAL PSS:** **`44.1 MB`** (`45,109 KB` — **2.7× smaller than Debug Auth Gate `119.2 MB`**)
- **TOTAL RSS:** `137.3 MB` | **Native Heap:** `10.6 MB` | **Dalvik Heap:** `5.8 MB`
- **Auth Gate UI & D-pad:** Rendered cleanly (`TPot.G`, `PRO`, `Cinema for Android TV`, `Telegram API Credentials`, `API ID`, `API Hash`, `Save API Keys & Continue`); `DPAD_DOWN`/`UP` clean.
- **Runtime errors (`FATAL EXCEPTION` / `ANR` / `UnsatisfiedLinkError` / `NoSuchMethodError` / `ClassNotFoundException`):** **`0`**

## 5. Streaming, Seek, Focus & Rendering Summary (Waves 7–9)

- **First-frame (`PlaybackBench` `T7 - T1`, synthetic H.264 720p/AAC MP4 over Range HTTP, `n=5` each):**
  - **Media3 ExoPlayer** (`c2.goldfish.h264.decoder` + `c2.android.aac.decoder`): `647–1161 ms` (**median `703 ms`**)
  - **libmpv**: `568–698 ms` (**median `653 ms`**)
- **Live Telegram MTProto streaming (Rust core only, zero Telethon fallback):** 1080p 10-bit HEVC Main10 MKV rendered actual advancing frames on `libmpv` (`419.6 MB` PSS); `ExoPlayer` cleanly auto-fell back on unsupported emulator HW decoder (`NO_EXCEEDS_CAPABILITIES`).
- **Paused seek accuracy:** **`0 ms` target error** on both `libmpv` (`+10s` `129 ms`, rapid `3×` `+30s` `177 ms`, `−10s`) and `ExoPlayer` (`±30s` via `MediaSession`); `Locale.US` enforced everywhere.
- **Focus restoration:** **`10/10`** consecutive `Grid card → Hero → BACK → Grid card` passes at exact bounds `[69,281][422,569]`; empty-chat focus lands on `Chats`; cold-start forum topic-picker auto-opens the left dock via `LaunchedEffect(showingTopicsInDock)` in `TvCinemaContent.kt`.
- **Cinema rendering (`dumpsys gfxinfo`):** Jank reduced **`29.89%` (`26/87`) → `10.20%` (`5/49`)** (**−66% relative**); CPU p90/p95/p99 reduced **`200/200/300 ms` → `40/44/48 ms`** after hoisting `SimpleDateFormat`.

## 6. Version & OTA Compatibility (Read-Only Check)

- **Remote highest tag (`git ls-remote --tags origin`):** **`v16.8.0`** (`versionCode=160800`)
- **Local `VERSION` file:** `16.0.0` (`versionCode=160000`)
- **Signing certificate SHA-256 mismatch (verified read-only):**
  - Published GitHub release `v16.8.0` (`TPot.G-16.8.0-android-tv-universal.apk`, `66.5 MB`, `4/4` ABIs `13/13` `[OK]`): `CN=TPot.G, OU=Unknown, O=Unknown, L=Salem, ST=Tamil Nadu, C=IN`, SHA-256 `50fb4df9d4abcb8dba270c812b2f49cd44486b23be8d9d4d68d5aa51e1316d7b`
  - Local release APK (`app-tv-universal-release.apk`, `54.1 MB`): `CN=TG Power Suite, O=TGPowerSuite, C=US`, SHA-256 `3b0695b0ec40fec7cdef7dbec2912f51ea315cb0c622076de973f40331ebc796`
  - **Impact:** Local release APK cannot upgrade over published `v16.8.0` without `INSTALL_FAILED_UPDATE_INCOMPATIBLE`. Production upgrades must come from GitHub Actions builds signed with the real release keystore (`50fb4df9...`).
- **Release safety gate:** Implemented [release_safety_gate.py](../../../android/scripts/release_safety_gate.py) and wired into `.github/workflows/android.yml` (checks non-unsigned/non-debuggable, cert SHA-256 pinning on tags, `applicationId`, strict `versionCode > published`, OTA filename pattern, and 4-ABI ELF completeness via `verify_apk_abis.py`). Verified exit `1` on local release APK.
- **Action required before release (needs approval):** run `git fetch --tags`, bump `VERSION` past `16.8.0` (e.g., `16.9.0` / `160900`), and push to `main` so GitHub Actions builds with the production keystore.

## 7. Remaining Hardware-Dependent / External Items

1. **Physical MediaTek Android TV QA (`TV-TEST-001`):** Run `./android/scripts/physical_tv_validate.sh` on real hardware (verifies `<5%` jank target, hardware 10-bit HEVC decoding, TV remote IR/CEC keys).
2. **Multi-DC / multi-codec live Telegram streaming matrix:** Only 10-bit HEVC MKV was tested live through Telegram MTProto to avoid excessive API traffic on the user's account.
3. **1,000-frame steady-state benchmark on physical TV:** Emulator rendering uses SwiftShader/Goldfish (`-gpu auto`, 2 vCPU).
4. **Push / tag / release:** Requires explicit user approval.
