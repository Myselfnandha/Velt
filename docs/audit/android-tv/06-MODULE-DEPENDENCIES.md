# 06 — Module Dependencies

- `:app` (flavors: `phone`, `tv`) compiles `../tv-ui-shared/src/main/kotlin` directly and links prebuilt `libtg_core.so`.
- `:tv-preview` compiles `../tv-ui-shared/src/main/kotlin` on JVM desktop.
- `android/tg_core_rust` and `rust_core` both depend on `tg_core_common` (88 LOC).
- See `TV-XPLAT-001` for high-value shared crate extraction.
