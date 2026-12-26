# 39 — Release Readiness

- **Current state:** Playable and stable on Android TV emulator (`v16.6.0`), with 0 crashes/ANRs and 98/98 automated unit tests passing.
- **Blockers before wide public release:** Fix `TV-SEC-001` (`tls-verify=no`), `TV-SEC-002` (prefix token leak), `TV-SEC-003` (global cleartext), `TV-DATA-001` (SQLite rollback), `TV-DEP-001` (`libmpv` notices), and complete physical TV testing.
