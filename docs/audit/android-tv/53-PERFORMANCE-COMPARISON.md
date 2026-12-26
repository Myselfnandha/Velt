# 53 — Performance Comparison (Honest Baseline)

Historical baseline measured on `emulator-5554` (`sdk_google_atv64_x86_64`, API 36, `1920×1080 @ 320dpi`, `v16.1–v16.6`):
- Cold launch: `759 ms` / `73.1 MB` PSS
- Active logged-in: `160.4 MB` PSS / `83.3 MB` native heap / `316.4 MB` RSS
- Universal APK: `67 MB`

Wave 2 changes improve theoretical/structural efficiency (`DiskLruCache::clear()` unlink outside mutex, single-entry eviction without sort, skipping no-op session fsyncs, debounced D-pad seeking, prefetch cancellation on seek). **Live post-Wave-2 runtime benchmarks are NOT measured yet** because Wave 2 commits are local-only (not pushed/built into a signed APK on the emulator).
