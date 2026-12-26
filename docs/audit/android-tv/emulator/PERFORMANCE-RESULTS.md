# Performance & Memory Results — `TPotG-TV-Test`

**Build:** Unminified debug APK (`app-tv-debug.apk`, `isMinifyEnabled=false`, commit `6beeb8d`)
**Device:** `TPotG-TV-Test` (`sdk_google_atv64_x86_64`, API 36, 2 vCPU, 2.5 GB RAM, `1920x1080 @ 320dpi`, `-gpu auto`)

## Startup Latency (`am start -W`)
| Run | Launch State | TotalTime (ms) | WaitTime (ms) |
| :--- | :---: | :---: | :---: |
| Initial post-install | `COLD` | `7197` | `7207` |
| Cold 1 | `COLD` | `5726` | `5729` |
| Cold 2 | `COLD` | `5655` | `5657` |
| Cold 3 | `COLD` | `4393` | `4444` |
| Warm 1 (post force-stop) | `COLD` | `3842` | `3893` |
| Warm 2 | `HOT` | `404` | `446` |
| Warm 3 | `HOT` | `139` | `150` |
| Post-D-pad Home/Resume | `HOT` | **`96`** | — |

*Note: Debug builds run without R8 optimization or Baseline Profiles; historical R8 release cold start on `Pocket_Emulator` was `759 ms`.*

## Memory (`dumpsys meminfo com.tgpowersuite.app`)
| Snapshot | TOTAL PSS | Native Heap | Dalvik Heap | TOTAL RSS |
| :--- | :---: | :---: | :---: | :---: |
| Post-launch (Auth Gate) | `119.2 MB` | `12.0 MB` | `4.4 MB` | `247.9 MB` |
| Post-D-pad + Home/Resume | `129.8 MB` | `13.2 MB` | `5.8 MB` | `269.1 MB` |

## Frame Stats (`dumpsys gfxinfo`, Auth Gate debug build)
- Total frames: `81`, Janky frames: `33 (40.74%)` (debug Compose + cold shader compile on 2-vCPU emulator)
- CPU p50: `28 ms`, p90: `133 ms`, p95: `250 ms`
- GPU p50: `17 ms`, p90: `22 ms`
- Pipeline: `Skia (OpenGL)`
