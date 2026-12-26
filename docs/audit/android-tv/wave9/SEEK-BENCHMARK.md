# Wave 9 — Seek Benchmark & Unit Conversion Verification

## Verified Paused Seek Accuracy (0 ms target error)
| Engine | Media | Start Position | Command | Queued Target | Rendered / MediaSession Position | Target Error | Seek Latency |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `libmpv` | Telegram 10-bit HEVC 1080p MKV | `550.721s` | `+10s` (`DPAD_RIGHT`) | `560.721s` | `560.741s` | `0 ms` (target) / `+20 ms` (hr-seek) | `129 ms` |
| `libmpv` | Telegram 10-bit HEVC 1080p MKV | `560.721s` | Rapid `3× +10s` | `590.721s` | `590.729s` | `0 ms` (target) / `+8 ms` (hr-seek) | `177 ms` |
| `libmpv` | Telegram 10-bit HEVC 1080p MKV | `590.721s` | `−10s` (`DPAD_LEFT`) | `580.721s` | exact target | `0 ms` | logged |
| `ExoPlayer` | Synthetic H.264 720p AAC MP4 | `31,579 ms` | `+30s` (`FAST_FORWARD`) | `61,579 ms` | `61,579 ms` | **`0 ms`** | immediate |
| `ExoPlayer` | Synthetic H.264 720p AAC MP4 | `61,579 ms` | `−30s` (`REWIND`) | `31,579 ms` | `31,579 ms` | **`0 ms`** | immediate |

## Regression Tests
- `SeekAccumulatorTest.deterministicMillisecondSeekTargets`: verifies `60,000 + 10,000 = 70,000 ms`, `60,000 + 3×10,000 = 90,000 ms`, `60,000 − 10,000 = 50,000 ms`, and `StreamAuthHeaders.formatDurationMs` formatting (`01:10`, `01:30`, `00:50`) using `Locale.US`.
- All `String.format` calls inside `LibMpvEngine.kt` and `MpvPlayerModels.kt` now enforce `Locale.US` to prevent decimal-comma bugs on non-English locales.
