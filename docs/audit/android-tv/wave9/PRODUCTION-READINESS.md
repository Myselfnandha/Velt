# Wave 9 — Production Readiness Verdict

**Verdict: `CONDITIONAL_GO` (pending 30-min soak completion, isolated R8 runtime check, and physical MediaTek TV QA)**

## Ready / Verified
- 4-ABI native packaging (`arm64-v8a`, `armeabi-v7a`, `x86`, `x86_64`) passes `verify_apk_abis.py` across debug, universal release (`54.1 MB`), and all 4 split APKs, enforced in `.github/workflows/android.yml:291`.
- Both internal video engines (**Media3 ExoPlayer** and **libmpv**) verified live with `5/5` first-frame timings (`703 ms` / `653 ms` median on 720p H.264/AAC), exact paused seeking (`0 ms` target error), and clean bidirectional fallback.
- `10/10` Grid → Hero → `BACK` focus restoration passed at exact bounds `[69,281][422,569]`.
- Premature `"No matching files"` flash fixed and live-verified.
- Zero leak across `10×` `libmpv` open/close cycles (`−0.5 MB` net delta, `0.4 MB` native heap `+30s` post-exit).
- Rust `4/4`, TV/Phone unit tests, `:tv-preview:compileKotlin` (`0` warnings), and on-device SQLite v7 migration (`2/2`) all pass.

## Required Before Public Tag / Release
1. Re-run `wave9_endurance.py 1800` to complete the full `1,800s` endurance soak (60s partial run captured `168.1–168.5 MB` PSS with `0` crashes/ANRs/errors before daemon cancellation).
2. Boot `TPotG-TV-R8` and execute the R8 minified runtime smoke test.
3. Fix the cold-start forum UX polish (`showTopicPicker && !showChatDock` on `Watch`).
4. Run `git fetch --tags` and bump version past remote `v16.8.0` (`160800`) before pushing to `origin/main` (requires explicit user approval).
5. Execute physical Xiaomi/Redmi MediaTek TV validation (`./android/scripts/physical_tv_validate.sh`).
