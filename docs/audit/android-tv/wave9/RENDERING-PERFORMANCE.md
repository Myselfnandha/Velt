# Wave 9 — Rendering Performance Report

- **Device:** `TPotG-TV-Test` (`emulator-5554`, KVM, `-gpu auto`, `1920x1080 @ 320dpi`)
- **Matched workload:** `dumpsys gfxinfo com.tgpowersuite.app reset` → `5× KEYCODE_DPAD_DOWN` (250 ms spacing) → `5× KEYCODE_DPAD_UP` (250 ms spacing) on live authenticated Cinema.

## Before vs. After Optimization (`TvCinemaContent.kt`)
Optimization applied: hoisted `SimpleDateFormat("MMM d", Locale.getDefault())` out of per-card composition via `remember(now.timeZone)` and simplified `MediaCard` `nodeFocused` to `it.isFocused`.

| Metric | Before (Wave 8 baseline) | After (Wave 9) | Change |
| :--- | :---: | :---: | :---: |
| Total frames rendered | `87` | `49` | — |
| Janky frames | `26 (29.89%)` | **`5 (10.20%)`** | **−66% relative** |
| CPU p50 | `30 ms` | `30 ms` | unchanged |
| CPU p90 | `200 ms` | **`40 ms`** | **5.0× faster** |
| CPU p95 | `200 ms` | **`44 ms`** | **4.5× faster** |
| CPU p99 | `300 ms` | **`48 ms`** | **6.25× faster** |
| GPU p50 | `16 ms` | `18 ms` | +2 ms |
| GPU p90 | `22 ms` | `23 ms` | +1 ms |
| GPU p95 | `24 ms` | `23 ms` | −1 ms |

## Honest Gap vs. `<5%` Target
- Steady-state jank improved sharply (`29.89%` → `10.20%`) and tail CPU latency collapsed (`200–300 ms` → `40–48 ms`).
- Remaining `10.20%` jank is measured on an x86_64 software/emulated SwiftShader-backed TV AVD (`-gpu auto`, 2 vCPU). Further validation against the `<5%` target requires physical MediaTek Android TV hardware or additional profiling of Compose thumbnail bitmap decoding & overscan card shadow passes.
