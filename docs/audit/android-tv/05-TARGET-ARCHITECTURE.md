# 05 — Target Architecture

### Alternatives Evaluated
| Option | Complexity | Perf | Risk | Verdict |
| :--- | :---: | :---: | :---: | :--- |
| A. Incremental optimization | Low | Good | Low | Good baseline |
| **B. Modular restructure (preserve working core)** | **Medium** | **High** | **Low-Med** | **RECOMMENDED** |
| C. Selective/full rebuild | Very High | High | High | Rejected (unnecessary; Rust core is strong) |

Target: Thin Compose screens → Screen ViewModels (UDF `StateFlow`) → Repositories → shared `PlaybackProgressPolicy` / `CoreApiClient` / account-isolated `LocalDbHelper` → `libtg_core.so` sharing `range.rs`, error parsing, and AIMD pacer via `tg_core_common`.
