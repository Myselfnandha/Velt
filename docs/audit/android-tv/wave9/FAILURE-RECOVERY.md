# Wave 9 — Failure & Recovery Verification

| Scenario | Evidence | Status |
| :--- | :--- | :---: |
| Invalid / unreachable HTTP stream (`http://127.0.0.1:19999/nonexistent.mp4`) | `ExoPlayerEngine` logged `ERROR_CODE_IO_NETWORK_CONNECTION_FAILED` (`ConnectException`), released cleanly, and `MpvNovaPlayerActivity` auto-switched to `mpv` (`text="mpv"`) with zero crash/ANR. | **PASS** |
| Unsupported codec (`HEVC Main10 hvc1.2.4.L120.90` on emulator HW decoder) | `ExoPlayerEngine` hit `NO_EXCEEDS_CAPABILITIES`, called `destroySessionLocked` + `abandonAudioFocus()`, and auto-fell back to `libmpv` software decode. | **PASS** |
| Cold-launch empty/topic-awaiting chat | No premature `"No matching files"` flash; renders explicit loading skeleton, `"Select a topic to browse videos"`, `"No videos in this chat yet"`, `"No results for \"...\""` + Clear search, or `"Library unavailable"`. | **PASS** |
| Missing/corrupt ABI APK (`libtg_core.so` omitted) | `android/scripts/verify_apk_abis.py` negative fixture exited `1` reporting missing library and ELF mismatch; enforced in `.github/workflows/android.yml:291`. | **PASS** |
| `BACK` from folded grid | Reopens Chat Dock cleanly (`Chats`, `Watch` visible). | **PASS** |
| `Grid card → Hero → BACK` | Restores exact focused card bounds (`[69,281][422,569]`, `focused=1`) **10/10** consecutive times. | **PASS** |
| SQLite v5→v7 / v6→v7 migration | On-device `LocalDbMigrationTest` passed (`2/2` in `0.203s`) preserving user data and composite `(account_id, chat_id, message_id)` PKs. | **PASS** |
| Process recreation / live airplane-mode toggle | Not executed destructively during active 30-min endurance soak. | **NOT_RUN** |
