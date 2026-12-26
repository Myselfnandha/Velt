# 36 — Migration Strategy

Low-risk incremental strategy (no big-bang rewrite):
1. Land isolated P1 bug fixes (security, SQLite transaction, errorMsg, focus remember, theme commit-on-click).
2. Add CI safety net (`:app:testTvDebugUnitTest`, `:app:lintTvDebug`, R8 check on `main`).
3. Extract `tg_core_common` shared modules (`range.rs`, error classification, AIMD pacer) one PR at a time.
4. Split oversized Compose files and migrate screens to ViewModel-owned state.
