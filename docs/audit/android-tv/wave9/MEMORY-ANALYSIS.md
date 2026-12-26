# Wave 9 — Memory Analysis

## 1. 10× `libmpv` Open/Close Recovery (`wave8_memory_cycles.json`)
- **Before cycles:** `163.2 MB` PSS / `240.4 MB` RSS / `34.9 MB` Native Heap / `4.5 MB` Dalvik Heap
- **Cycle 1 after:** `162.8 MB` PSS (`34.7 MB` native)
- **Cycle 5 after:** `162.8 MB` PSS (`34.7 MB` native)
- **Cycle 10 after:** **`162.7 MB` PSS (`34.7 MB` native)** — net delta **`−0.5 MB`** (zero leak)
- **+30s post-exit:** **`138.0 MB` PSS** / `176.8 MB` RSS / **`0.4 MB` Native Heap** / **`0.2 MB` Dalvik Heap**

## 2. Active Playback Footprints (Same Device, API 36 `1920x1080`)
- **Idle Auth Gate:** `119.2 MB` PSS / `247.9 MB` RSS
- **Authenticated Cinema Idle (416 chats):** `192.7 MB` PSS / `335.6 MB` RSS / `55.6 MB` Native Heap
- **Synthetic 720p H.264 ExoPlayer:** `139.9–151.0 MB` PSS
- **Synthetic 720p H.264 libmpv:** `165.0–169.3 MB` PSS
- **Live 1080p 10-bit HEVC libmpv (Telegram MKV):** `419.6 MB` PSS / `568.1 MB` RSS / `279.2 MB` Native Heap / `7.6 MB` Dalvik Heap

## 3. 30-Minute Endurance Memory Curve (Partial — Interrupted)
- Captured 3 samples (`3s`, `30s`, `60s`) before the background daemon tasks were canceled at `16:29:02Z` (`docs/audit/android-tv/wave9/ENDURANCE-SAMPLES.csv`):
  - `t=3s`: `168.5 MB` PSS / `317.8 MB` RSS / `27.8 MB` Native Heap / `12.5 MB` Dalvik Heap / `54` threads / `0` crashes/ANRs/errors
  - `t=30s`: `168.1 MB` PSS / `317.5 MB` RSS / `28.0 MB` Native Heap / `11.9 MB` Dalvik Heap / `55` threads / `0` crashes/ANRs/errors
  - `t=60s`: `168.4 MB` PSS / `317.8 MB` RSS / `27.9 MB` Native Heap / `12.2 MB` Dalvik Heap / `53` threads / `0` crashes/ANRs/errors
- Full 1,800-second run remains **PARTIAL** (60s / 1,800s executed); re-run `wave9_endurance.py 1800` in an uninterrupted session to complete the full curve.
