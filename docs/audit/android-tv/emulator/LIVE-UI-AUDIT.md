# Live UI Audit — `TPotG-TV-Test`

Screenshots captured under `docs/audit/android-tv/emulator/screenshots/before/` (gitignored).

| Screenshot | Screen / State | Visual Result |
| :--- | :--- | :--- |
| `01_launch.png` | Auth Gate (`API ID` focused) | **PASS** — Clean 2-column Midnight Emerald layout, crisp TPot.G logo + `PRO` badge, generous overscan margins, clear emerald focus border |
| `02_dpad_hash.png` | Auth Gate (`API Hash` focused) | **PASS** — Focus border moves cleanly with zero shift or clipping |
| `03_dpad_save_button.png` | Auth Gate (`Save API Keys & Continue` focused) | **PASS** — Crisp two-tone color-sandwich focus ring clearly visible over emerald fill |
| `04_validation_error.png` | Empty submit validation | **PASS** — Honest error `"Enter a valid positive numeric api_id."` rendered cleanly without losing focus |
| `05_after_resume_focus.png` | Post-Home/Resume | **PASS** — Focus cleanly restored to `API ID (numeric)` with error preserved |

## Pending Private Auth
Cinema, Movies/Series/Episodes, Hero overlay, Search, Filters, Settings, Appearance, Storage, Diagnostics, and live Telegram streaming require private Telegram credentials (`api_id`/`api_hash` + QR/phone login). Left on the Auth Gate screen for private user sign-in.
