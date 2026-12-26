# Wave 9 — R8 Release Runtime Status

## Completed
- Created isolated Android TV AVD **`TPotG-TV-R8`** (`avdmanager create avd -n TPotG-TV-R8 -k "system-images;android-36;android-tv;x86_64" -d "tv_1080p"`), sharing the local API 36 TV system image with zero download and preserving `TPotG-TV-Test`.
- Built and statically validated **all 5 TV release APKs** (R8 minified, resource-shrunk) via `android/scripts/verify_apk_abis.py`:
  - `app-tv-universal-release.apk` (`54.1 MB`): `arm64-v8a` (13), `armeabi-v7a` (13), `x86` (13), `x86_64` (13) — **ALL `[OK]`**
  - `app-tv-arm64-v8a-release.apk` (`16.7 MB`): `13/13` `[OK]`
  - `app-tv-armeabi-v7a-release.apk` (`15.8 MB`): `13/13` `[OK]`
  - `app-tv-x86_64-release.apk` (`17.5 MB`): `13/13` `[OK]`
  - `app-tv-x86-release.apk` (`17.3 MB`): `13/13` `[OK]`
- Enforced `verify_apk_abis.py` automatically in `.github/workflows/android.yml:291`.

## Pending / Not Run Simultaneously
- Booting `TPotG-TV-R8` concurrently with `TPotG-TV-Test` during the 1,800-second endurance soak was intentionally skipped to avoid RAM/CPU contention distorting the 30-minute endurance metrics on this 4-core/14 GB host.
- Launch `TPotG-TV-R8` after the soak ends to execute the live R8 startup/JNI/playback smoke test.
