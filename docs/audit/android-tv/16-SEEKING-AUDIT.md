# 16 — Seeking Audit

- **Good:** `YouTubeTimelineSeekBar` defers seek until OK/drag-end; `TvPlayerScreen` uses `SeekParameters.CLOSEST_SYNC`; RFC 9110 Range handling is well tested.
- **Gaps:** D-pad repeat seeks are un-debounced (`TV-PLAY-004`); prewarm/lookahead tasks aren't cancelled on rapid seek (`TV-SEEK-001`).

| ID | Pri | Title | Location | Effort |
| :--- | :---: | :--- | :--- | :---: |
| `TV-SEEK-001` | **P2** | Prewarm and lookahead tasks lack cancellation on rapid seeking | `android/tg_core_rust/src/stream.rs:956-1012` | M |
