# Remote Navigation Test — `TPotG-TV-Test`

Tested on live `TPotG-TV-Test` (`com.tgpowersuite.app/.tv.ui.TvMainActivity`, commit `6beeb8d`).

| Step | Input | Resulting State (Screenshot Verified) | Status |
| :--- | :--- | :--- | :---: |
| 1 | Initial launch | Focus on `API ID (numeric)` (`01_launch.png`) | **PASS** |
| 2 | `KEYCODE_DPAD_DOWN` | Focus moves to `API Hash` (`02_dpad_hash.png`) | **PASS** |
| 3 | `KEYCODE_DPAD_DOWN` | Focus moves to `Save API Keys & Continue` (`03_dpad_save_button.png`) | **PASS** |
| 4 | `KEYCODE_DPAD_CENTER` | Inline error `"Enter a valid positive numeric api_id."`, focus retained (`04_validation_error.png`) | **PASS** |
| 5 | `KEYCODE_DPAD_UP` × 2 | Returns cleanly to `API ID (numeric)` | **PASS** |
| 6 | `KEYCODE_HOME` → Resume | Focus restored to `API ID (numeric)` (`05_after_resume_focus.png`), `HOT` `96 ms` | **PASS** |
| 7 | Rapid `DOWN/DOWN/UP/DOWN/UP/UP` | Zero crashes, zero ANRs, stable memory | **PASS** |

*Post-login screens (Cinema, Settings, Hero overlay, Player seek) remain pending private Telegram authentication.*
