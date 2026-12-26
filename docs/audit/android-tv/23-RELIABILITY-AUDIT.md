# 23 — Reliability Audit

- Good: EOF/UnexpectedEof guards in HTTP proxy, debounced `disconnect_from_dc`, automatic `libmpv <-> exoplayer` swap on fatal error.
- Gaps: `runCatching` swallowing `CancellationException` (`TV-REL-001`), dead-runner respawn missing (`TV-STREAM-002`), missing RPC timeouts (`TV-STREAM-003`), uncaught DB write exceptions (`TV-MEM-003`).
