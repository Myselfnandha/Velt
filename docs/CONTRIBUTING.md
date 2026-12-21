# Contributing to TPot.G

Thank you for contributing to TPot.G!

## Development Setup

1. Clone the repository and create a `.env` from `.env.example`.
2. **Backend (Python 3.12+)**:
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   pip install -r backend/requirements.txt
   ```
3. **Frontend (Node.js 22+)**:
   ```bash
   cd frontend && npm ci && npm run build
   ```
4. **Rust Core (Rust stable)**:
   ```bash
   cd rust_core && cargo test --locked
   ```
5. **Android Native Library (required before local Gradle APK builds)**:
   `libtg_core.so` is gitignored and built by CI with `cargo-ndk`. Before running `./gradlew` locally:
   ```bash
   cd android/tg_core_rust
   cargo ndk -t arm64-v8a -P 26 -o ../app/src/main/jniLibs build --release
   ```

## Running Tests

- **Python**:
  ```bash
  venv/bin/python -m compileall -q backend/app backend/scripts
  TG_TEST_MODE=1 PYTHONPATH=backend venv/bin/python -m pytest backend/tests -m "not playwright" -q --tb=short
  ```
  If your local workspace has `.env` files, saved sessions/DBs, or a live `tg-rust-core` daemon running on port `8099`, isolate the test run with a temporary data directory and unused Rust core port:
  ```bash
  TMPD=$(mktemp -d) && tpot.g_DATA_DIR="$TMPD" ENABLE_MULTI_ACCOUNT_TURBO=true TG_RUST_CORE_PORT=18999 TG_TEST_MODE=1 PYTHONPATH=backend venv/bin/python -m pytest backend/tests -m "not playwright" -q --tb=short; RC=$?; rm -rf "$TMPD"; exit $RC
  ```
- **Rust (`rust_core/` & `android/tg_core_rust/`)**:
  ```bash
  (cd rust_core && cargo fmt --check && cargo clippy --all-targets -- -D warnings && cargo test --locked)
  (cd android/tg_core_rust && cargo fmt --check && cargo clippy --all-targets -- -D warnings && cargo test --locked)
  ```
- **Frontend (`frontend/`)**:
  ```bash
  (cd frontend && ./node_modules/.bin/tsc -b --noEmit && npm run lint && npm run build)
  ```

## Guidelines

- Keep unit tests isolated from production databases, live Telegram sessions, and network calls.
- Never commit `.env`, `.session`, SQLite `.db`, keystores, or personal identifiers.
- Run formatting and tests before opening a pull request.
