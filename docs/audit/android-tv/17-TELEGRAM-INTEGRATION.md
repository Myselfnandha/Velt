# 17 — Telegram Integration Audit

- `FileSession` uses TGS1 AES-256-GCM + AAD + `0o600` atomic write + explicit zeroization.
- `AntiBanPacer` applies AIMD pacing (`+0.5 MB/s` / `×0.7`).
- Gaps:

| ID | Pri | Title | Location | Effort |
| :--- | :---: | :--- | :--- | :---: |
| `TV-TG-001` | **P2** | Shared media_meta refreshes file_reference via slot0 only | `android/tg_core_rust/src/stream.rs:835-883, 932-954` | M |
| `TV-TG-002` | **P3** | extract_flood_wait_secs can misparse digits after FLOOD | `tg_core_common/src/lib.rs:64-83` | XS |
