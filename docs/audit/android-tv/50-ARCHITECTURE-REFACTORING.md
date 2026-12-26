# 50 — Architecture Refactoring Summary

- **`TV-ARCH-001`:** `TvCinemaScreen` now accepts optional `sessionVm: MainSessionViewModel?` and reuses `sessionVm.dialogs` (wired from `TvAppShell`), avoiding redundant startup `getDialogs(500)` calls.
- **`TV-ARCH-002`:** Consolidated `TvCinemaScreen.onPlay` onto `creds.tvPlayerEngine == CredentialStore.TV_ENGINE_EXTERNAL` as single source of truth.
- **`TV-XPLAT-002` & `TV-XPLAT-003`:** `TvMainActivity` now resolves installed external players via `ExternalPlayerLauncher.getInstalledPlayers(this)` (no hardcoded VLC); `ShareReceiverActivity` removed from `tv/AndroidManifest.xml`.
- **`TV-MEM-001`:** Startup background sweep deletes orphaned `cacheDir/upload_staging` files older than 1 hour.
