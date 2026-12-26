# 48 — Playback Engineering Report

- **`TV-PLAY-003` (AudioFocus & MediaSession):**
  - `ExoPlayerEngine.kt` & `TvPlayerScreen.kt`: `AudioAttributes` (`USAGE_MEDIA`, `AUDIO_CONTENT_TYPE_MOVIE`, `handleAudioFocus = true`) + per-player `androidx.media3.session.MediaSession` released cleanly before `player.release()`.
  - `LibMpvEngine.kt`: `AudioManager` focus request/abandon (`AudioFocusRequest` on API 26+), pauses on loss/transient loss, ducks to 25% on `CAN_DUCK`, restores/resumes only if paused by focus loss.
- **`TV-PLAY-004` (Debounced D-pad Seeking):**
  - Added pure-Kotlin `SeekAccumulator(debounceMs = 260L)` in `MpvPlayerModels.kt` (accumulates same-direction repeats, cancels on reversal, clamps to `[0, durationMs]`, immediate UI preview, `flush()` on release/play/pause).
  - Wired into `MpvNovaPlayerActivity.kt` and `TvPlayerScreen.kt` (position pollers guarded while `hasPending()`).
  - Verified by 6 new unit tests in `SeekAccumulatorTest.kt`.
- **`TV-SEC-008`:** `mpv_nova_resume_prefs` strips HTTP query/fragment from URL fallback keys and caps entries at 100 (MRU eviction).
