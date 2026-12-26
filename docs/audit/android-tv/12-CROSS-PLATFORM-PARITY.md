# 12 — Cross-Platform Feature Parity

Both Android flavors share `TvAppShell` (no `src/phone/` source set).

| ID | Pri | Title | Location | Effort |
| :--- | :---: | :--- | :--- | :---: |
| `TV-XPLAT-001` | **P2** | Heavy code drift between rust_core/ and android/tg_core_rust/ | `tg_core_common/src/lib.rs:5,788 unified diff lines across 4 files` | L |
| `TV-XPLAT-002` | **P2** | TV hardcodes external player to org.videolan.vlc | `android/app/src/tv/java/com/tgpowersuite/app/tv/ui/TvMainActivity.kt:112 (vs MainActivity.kt:103)` | S |
| `TV-XPLAT-003` | **P3** | TV inherits ShareReceiverActivity and omits POST_NOTIFICATIONS wiring | `android/app/src/tv/AndroidManifest.xml:6-39` | XS |
