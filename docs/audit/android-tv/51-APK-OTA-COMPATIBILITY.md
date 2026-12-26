# 51 — APK & OTA Compatibility Report

- **`TV-BUILD-002`:** Added backward-compatible `selectBestApkAsset(assets, flavor, supportedAbis)` in `AppUpdater.kt`:
  1. Prefers exact `-android-<flavor>-<abi>.apk` matching `Build.SUPPORTED_ABIS` order.
  2. Falls back cleanly to `-android-<flavor>-universal.apk` so existing universal releases remain 100% compatible.
- Added opt-in `-PTPOT_ABI_SPLITS=true` flag in `android/app/build.gradle.kts` (default `false`; universal builds unchanged; `verifyReleaseJniLibs` updated for both modes).
- Added 4 deterministic JVM tests in `AppUpdaterTest.kt`.
- **APK Size Measurement:** Not re-measured locally in Wave 2 (CI universal APK baseline from `v16.1–v16.5` = `67 MB`; ABI split sizes to be measured once a split build is run).
