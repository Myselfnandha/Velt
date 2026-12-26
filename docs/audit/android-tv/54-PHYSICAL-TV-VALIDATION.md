# 54 — Physical TV Validation

- **Status:** **PENDING / BLOCKED** (no physical Xiaomi/Redmi MediaTek Android TV connected to ADB; only `emulator-5554` present).
- **Executable Suite Added:** `android/scripts/physical_tv_validate.sh` (non-mutating, verified via `bash -n` and `--no-launch` on `emulator-5554`).
- **How to run when TV is connected:**
  ```bash
  adb connect <tv-ip>:5555
  ./android/scripts/physical_tv_validate.sh
  ```
