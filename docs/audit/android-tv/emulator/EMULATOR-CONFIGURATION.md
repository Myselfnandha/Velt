# Emulator Configuration — `TPotG-TV-Test`

- **Host Machine:** Arch Linux, HP EliteBook 840 G7 (8 logical CPU cores, 14 GiB RAM / 8.3 GiB free, 62 GiB free disk)
- **KVM:** `/dev/kvm` (`crw-rw-rw-`) enabled
- **SDK:** `ANDROID_HOME=/home/nandha/Android/Sdk`
- **System Image:** `system-images;android-36;android-tv;x86_64` (Android 16 / API 36)
- **Device Profile:** `tv_1080p` (Google, `android-tv`)
- **Hardware Tuning (`config.ini`):** `hw.cpu.ncore=2`, `hw.ramSize=2560`, `hw.gpu.enabled=yes`, `hw.gpu.mode=auto`, `hw.dPad=yes`, `hw.keyboard=yes`, `hw.initialOrientation=landscape`, `hw.lcd.width=1920`, `hw.lcd.height=1080`, `hw.lcd.density=320`, `disk.dataPartition.size=4096M`, `vm.heapSize=256`
- **Existing AVD Preserved:** `Pocket_Emulator` untouched
- **Boot Result:** `BOOT_COMPLETED` in `48s` (`-gpu auto -no-boot-anim -no-snapshot-load`)
- **Confirmed TV Features:** `android.hardware.type.television`, `android.software.leanback`, `android.software.leanback_only`
- **APK Installed:** `android/app/build/outputs/apk/tv/debug/app-tv-debug.apk` (89 MB, `primaryCpuAbi=x86_64`, `versionCode=2`, `versionName=1.1.0`, commit `6beeb8d`)
- **Packaged `x86_64` Native Libs (13):** `libtg_core.so` (4.26 MB), `libmpv.so` (5.7 MB), `libavcodec.so` (16.2 MB), `libavformat.so`, `libavutil.so`, `libavfilter.so`, `libavdevice.so`, `libplayer.so`, `libpostproc.so`, `libswresample.so`, `libswscale.so`, `libc++_shared.so`, `libandroidx.graphics.path.so`
