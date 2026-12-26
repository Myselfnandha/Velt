# 20 — Memory Audit

Active emulator run (`v16.6.0`) shows **83.3 MB native heap** (vs 10.8 MB cold launch) driven by `libtg_core.so` 32 MiB RAM cache + decoded thumbnails/photos. Dalvik heap stays lean (`9.6 MB`).

| ID | Pri | Title | Location | Effort |
| :--- | :---: | :--- | :--- | :---: |
| `TV-MEM-001` | **P3** | Orphaned upload_staging temp files on mid-upload kill | `android/app/src/main/java/com/tgpowersuite/app/service/StreamingForegroundService.kt:336-344` | XS |
| `TV-MEM-002` | **P3** | PickerDialog OnGlobalLayoutListener is never removed | `android/app/src/main/java/com/tgpowersuite/app/tv/player/PickerDialog.kt:67` | XS |
| `TV-MEM-003` | **P3** | Uncaught exceptions possible in playerProgressIoScope DB writes | `android/app/src/main/java/com/tgpowersuite/app/tv/ui/player/TvPlayerScreen.kt:155, 366` | XS |
