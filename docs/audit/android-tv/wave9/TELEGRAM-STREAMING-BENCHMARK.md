# Wave 9 — Streaming Benchmark (Telegram MTProto & Synthetic HTTP Range)

## 1. Synthetic H.264 720p/AAC MP4 over Range-Capable HTTP (`PlaybackBench` `T7 - T1`)
- **Stream:** `http://127.0.0.1:18080/synth_h264_720p_90s.mp4` (`4.9 MB`, H.264 High@L3.1 8-bit `yuv420p` 1280×720 30fps, AAC 96kbps, `+faststart`)
- **Clock:** monotonic `SystemClock.elapsedRealtime()` (`T1_ENGINE_START` → `T7_FIRST_FRAME`).

| Engine | Active Decoders | Samples (`n`) | Min | Median | Max | PSS Range |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **Media3 ExoPlayer** | `c2.goldfish.h264.decoder` + `c2.android.aac.decoder` | `5` | `647 ms` | **`703 ms`** | `1161 ms` | `139.9–151.0 MB` |
| **libmpv** | `VO: [gpu]` + `AO: [audiotrack]` | `5` | `568 ms` | **`653 ms`** | `698 ms` | `165.0–169.3 MB` |

## 2. Live Telegram MTProto Streaming (Authorized Account, Rust Core Only)
- **Media:** 1080p 10-bit HEVC Main10 (`hvc1.2.4.L120.90`, `yuv420p10`, MKV, `247.89 MB`, `23:06`) — sanitized, no personal identifiers.
- **Pipeline:** Rust `SenderPool` → local HTTP Range proxy (`X-Core-Token`) → `MpvNovaPlayerActivity`. Zero Telethon fallback.
- **libmpv:** Rendered actual advancing frames (`VO: [gpu] 1920x1080 yuv420p10`, `AO: [audiotrack] 48000Hz stereo 2ch float`, `419.6 MB` PSS / `568.1 MB` RSS / `279.2 MB` Native Heap).
- **ExoPlayer:** Emulator HW decoder rejected `hvc1.2.4.L120.90` with `NO_EXCEEDS_CAPABILITIES`; `ExoPlayerEngine` released `MediaSession` + `AudioFocus` and auto-fell back cleanly to `libmpv`.

## 3. Limitations
- Only 10-bit HEVC MKV Telegram media was tested end-to-end in Wave 7/8; a 5-trial matrix across H.264/HEVC-8bit/4K Telegram media and multiple Telegram DCs was **NOT_RUN** in this session to avoid excessive API traffic on the user's live Telegram account.
