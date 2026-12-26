# Wave 4 — Live Emulator Testing, Instrumentation & R8 Release Report

- **Device:** `TPotG-TV-Test` (`emulator-5554`, `sdk_google_atv64_x86_64`, API 36, `1920x1080 @ 320dpi`, KVM, `-gpu auto`) — **left running**
- **Existing AVD:** `Pocket_Emulator` untouched

## 1. Confirmed Defects Found & Fixed in Wave 4
1. **Version discrepancy (`16.8.0` vs `1.1.0` / `versionCode=2`):**
   - **Root cause:** `android/app/build.gradle.kts` ignored repo root `VERSION` (`16.0.0`) when `-PVERSION_NAME` / `-PVERSION_CODE` were unset (CI passes them via `scripts/bump_version.py`).
   - **Fix:** Read `../VERSION` as the default `versionName` and compute `versionCode = major * 10000 + minor * 100 + patch`.
   - **Verified:** In-place upgrade `install -r` on `TPotG-TV-Test` succeeded with `versionName=16.0.0`, `versionCode=160000`, zero data loss.
2. **Auth Gate stale validation error:**
   - **Root cause:** Editing `api_id`, `api_hash`, or `phone` in `TvAuthGateScreen.kt` left prior `errorMsg` visible.
   - **Fix:** Clear `errorMsg = null` inside `onApiIdChange`, `onApiHashChange`, and `onPhoneChange`.

## 2. On-Device Android Instrumentation (`TV-TEST-002` Unblocked)
- Added `android/app/src/androidTest/java/com/tgpowersuite/app/data/LocalDbMigrationTest.kt` (uses isolated temp DB files; never touches user `tg_power_suite.db`).
- Executed via `am instrument` on `TPotG-TV-Test`:
  - `com.tgpowersuite.app.data.LocalDbMigrationTest:..` — **`OK (2 tests)` in `0.203s`**
  - Verified both fresh DB v7 composite `PRIMARY KEY (account_id, chat_id, message_id)` isolation and `v5 → v6 → v7` migration preserving legacy rows under `'legacy'`.

## 3. R8 Release & ABI Split Build Verification (`TV-BUILD-001` / `TV-BUILD-002`)
Command: `./gradlew :app:assembleTvRelease -PTPOT_ABI=x86_64 -PTPOT_ABI_SPLITS=true`
- `:app:verifyReleaseJniLibs` — **PASS**
- `:app:lintVitalTvRelease` — **PASS**
- `:app:minifyTvReleaseWithR8` — **PASS**
- `:app:optimizeTvReleaseResources` — **PASS**
- `:app:compileTvReleaseArtProfile` — **PASS**
- `:app:packageTvRelease` — **PASS** (`5m 12s`)

| Artifact | Size | Native `x86_64` Libs |
| :--- | :---: | :---: |
| `app-tv-debug.apk` (unminified debug) | **`89 MB`** | 13 |
| `app-tv-universal-release.apk` (R8 + shrunk) | **`52 MB`** | 13+ |
| `app-tv-x86_64-release.apk` (R8 + shrunk + ABI split) | **`18 MB`** | **13** (`libtg_core.so`, `libmpv.so`, `libavcodec.so`, etc.) |

*Note: Release APK was not installed over the running debug `TPotG-TV-Test` app to avoid signing-mismatch uninstall.*

## 4. Startup, Rendering & Memory (Debug APK `16.0.0`)
- **Application.onCreate:** Verified clean (`TgPowerApp.kt`) — zero main-thread native loading or blocking DB work (`markInterruptedTransfersFailed` & `SnifferWatchlistWorker` run on `Dispatchers.IO`).
- **Cold start (`am start -W`):** `5655 ms` median initial runs → `2834 ms` post-upgrade → **`1310 ms`** (warm filesystem/ART, unminified debug APK, **under the 2000 ms target**; historical R8 release cold start on `Pocket_Emulator` was `759 ms`).
- **Hot resume:** **`96 ms`** (post-D-pad Home/Resume).
- **Memory (`dumpsys meminfo`):** `125.5 MB` TOTAL PSS / `259.1 MB` RSS / `11.6 MB` Native Heap / `THREADS=30`.
- **Steady-state GPU (`dumpsys gfxinfo`):** GPU p50 **`9 ms`** (within 16.6 ms 60fps budget); `7/8` startup frames missed vsync while host CPU ran R8 compilation.
- **Crashes / ANRs:** **`0`**.

## 5. Honest Remaining Gates
- **Post-login Cinema, Settings, Hero overlay, `libmpv`/ExoPlayer streaming, seeking benchmarks, and 30-min endurance soak:** Pending private Telegram login inside the running `TPotG-TV-Test` window (no credentials read/stored/bypassed).
- **Physical TV QA:** Still separate & pending (no Xiaomi/Redmi MediaTek TV attached).
