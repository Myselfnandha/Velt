# TPot.G

[![Checks](https://github.com/Myselfnandha/TPot.G/actions/workflows/checks.yml/badge.svg)](https://github.com/Myselfnandha/TPot.G/actions/workflows/checks.yml)
[![Desktop Release](https://github.com/Myselfnandha/TPot.G/actions/workflows/desktop.yml/badge.svg)](https://github.com/Myselfnandha/TPot.G/actions/workflows/desktop.yml)
[![Android](https://github.com/Myselfnandha/TPot.G/actions/workflows/android.yml/badge.svg)](https://github.com/Myselfnandha/TPot.G/actions/workflows/android.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**TPot.G** is a local-first, zero-configuration Telegram media streaming, high-throughput transfer, and cinema suite. It pairs a **Rust MTProto streaming core** (`tg-rust-core`) with a **Python FastAPI/Telethon backend**, a **React 19 + TypeScript web/desktop UI**, and **native Android Phone & Android TV (Leanback) clients**.

---

## Quick Navigation

- [Platform Dashboard Previews](#platform-dashboard-previews)
- [Using TPot.G (User Guide)](#using-tpotg-user-guide)
- [Architecture](#architecture)
- [Core Engineering Highlights](#core-engineering-highlights)
- [Installation & Downloads](#installation--downloads)
- [Setup & Verification](#setup--verification)
- [Safety, Security & Responsible Use](#safety-security--responsible-use)
- [Documentation](#documentation)
- [License](#license)

---

## Using TPot.G (User Guide)

1. **Install & Launch**:
   - Download the installer or binary for your OS from [GitHub Releases](#prebuilt-release-artifacts) (or start the [Docker container](#docker-quick-start)).
   - Open **`http://127.0.0.1:8088`** in your browser (or launch the Android Phone / Android TV app).
2. **Sign In to Telegram**:
   - Provide your own `TG_API_ID` and `TG_API_HASH` from [my.telegram.org](https://my.telegram.org).
   - Sign in using **QR Code** (scan with Telegram mobile or tap **Open in Telegram** on Android Phone) or **Phone Number + OTP / 2FA**.
3. **Stream & Browse in Cinema**:
   - **All Chats vs. Current Chat**: Toggle **All Chats** to aggregate movies and series across your conversations (duplicate files collapse with an `N sources` badge), or **Current Chat** to browse a single channel.
   - **Watch Anywhere**: Play directly in the built-in player (with audio/subtitle track picker), click **VLC** for desktop playback with automatic resume sync, or send downloads to **FDM**.
   - **Telegram Dock**: Open the side Telegram chat dock, widen it into a phone-ratio view, or right-click messages for reactions, replies, forwarding, pinning, and multi-select.
4. **Sniffer, Auto-Watch & Uploads (Dashboard)**:
   - **Sniffer** (default Dashboard tab) tracks your series watchlist, groups upcoming releases and quality upgrades by show, and automatically updates your watched episode number when playback reaches **≥ 90%**.
   - **Upload** supports batch queue controls (`Pause All`, `Resume All`, `Retry Failed`, `Clear Completed`), `1x–3x` concurrency, and caption templates (`{filename}`, `{index}`, `{date}`).
5. **Android Phone & TV + In-App Updates**:
   - Use **Settings → App Updates (GitHub)** on Web, Desktop, Android Phone, or Android TV to check for and install new releases.
   - To sync your desktop library to Android Phone/TV over your LAN or Tailscale, configure **Settings → Backend LAN Sync** using HTTPS and a scoped Device/API token.

---

## Architecture

```mermaid
flowchart LR
    UI["Web / Desktop UI (React 19)"] -->|"HTTP / WS :8088"| API["FastAPI Backend & Scheduler"]
    VLC["VLC / External Players / FDM"] -->|"HTTP Range :8088"| API
    API -->|"Loopback IPC :8099"| RUST["tg-rust-core (Rust / grammers / axum)"]
    RUST -->|"MTProto Multi-DC"| TG["Telegram DCs"]
    API <-->|"Lua HTTP Telemetry"| VLC
    API <-->|"State & Queue"| DB["SQLite (backend/data/)"]
    ANDROID["Android Phone & TV (Kotlin)"] -->|"JNI"| JNI["tg_core_rust (libtg_core.so)"]
    JNI -->|"MTProto"| TG
```

### Technology Stack

| Layer | Stack | Responsibilities |
| :--- | :--- | :--- |
| **Streaming & Transfer Core** | Rust (`grammers`, `axum`, `tokio`) | High-throughput MTProto range streaming, decoupled singleflight foreign-DC auth, session-aware seek cancellation, bounded ring cache, RFC 9110 `206` / `416` serving |
| **Backend & Scheduler** | Python 3.12+ (FastAPI, Telethon, SQLite) | Media proxy, VLC Lua HTTP telemetry sync, AIMD `RateGovernor`, `QueueManager` cooldown scheduler, multi-account transfer pooling, GitHub auto-updater |
| **Web / Desktop UI** | React 19, TypeScript, Vite, Tailwind | Cinema catalog, channel browser, sniffer, multi-account transfers, embedded video player, GitHub update manager, desktop tray integration |
| **Android Phone & TV** | Kotlin, Android SDK 35, Leanback, JNI | Native `phone` and `tv` (Android TV Leanback 10-foot UI) flavors powered by embedded `libtg_core.so` (`arm64-v8a`) with QR login & in-app APK updates |

### Repository Layout

| Path | Description |
| :--- | :--- |
| [`rust_core/`](rust_core/) | Rust MTProto streaming and transfer daemon (`tg-rust-core`) |
| [`backend/`](backend/) | FastAPI + Telethon server (`app/`), SQLite persistence (`data/`), utility scripts (`scripts/`), and test suite (`tests/`) |
| [`frontend/`](frontend/) | React 19 + TypeScript + Vite + Tailwind web/desktop frontend |
| [`android/`](android/) | Native Android Phone & TV Kotlin app (`app/`) and embedded `tg_core_rust/` JNI crate |
| [`scripts/`](scripts/) | Headless launcher (`launch_headless.sh`), desktop tray (`tray_app.py`), and VLC diagnostics (`vlc-diag`) |
| [`packaging/`](packaging/) | Release packaging scripts and manifests for Linux, macOS, and Windows |
| [`packaging/linux/`](packaging/linux/) | Linux `.AppImage` / `.deb` / portable build script (`build_desktop.sh`), `.desktop` entries, systemd user units, `PKGBUILD`, `install.sh` / `uninstall.sh` |
| [`packaging/macos/`](packaging/macos/) | macOS `.dmg` bundle build script (`build_macos_bundle.sh`) |
| [`packaging/windows/`](packaging/windows/) | Windows portable/installer build scripts (`build_windows.ps1`, `build_windows.bat`), startup registration, and watchdog |
| [`docs/`](docs/) | Architecture, installation, security, Android Core API, troubleshooting, and contributor guides |
| [`assets/`](assets/) | Application icons |

---

## Core Engineering Highlights

- **Rust MTProto Streaming & Singleflight DC Auth**:
  - Foreign-DC handshakes (`ExportAuthorization` / `ImportAuthorization`) run in detached singleflight tasks (`watch` channel) with exponential / `FLOOD_WAIT` backoff so client disconnects or seeks never drop auth tokens or repeat cold-start handshakes.
  - Separate auth (`30s`) and `GetFile` (`8s` head chunk) budgets prevent slow DC handshakes from triggering unnecessary Python fallbacks.
- **AIMD `RateGovernor` & `QueueManager`**:
  - `RateGovernor` adapts throughput dynamically (Standard `16 MB/s` start, `4–30 MB/s`; Premium `32 MB/s` start, `16–64 MB/s`), halving on `FloodWait`, sleeping exact wait durations, and recovering gradually on success.
  - `QueueManager` pauses affected tasks in the scheduler until Telegram cooldown deadlines expire while allowing other eligible tasks to continue.
- **FDM & Multi-Port Download Routing**:
  - Download managers (`fdm`, `freedownloadmanager`) route through the dedicated `stream_engine` serving path with `is_unlimited=True` and full parallel pipeline concurrency.
- **Zero-Configuration Loopback Security**:
  - Binds to `127.0.0.1:8088` (backend) and `127.0.0.1:8099` (Rust core) by default with `0600` session files (`*.session*`, `rust_session_*.db*`) and installation-scoped tokens (`.app_auth_token`, `.rust_core_token`).
- **GitHub Auto-Updater**:
  - Built-in release checker (`GET /api/system/update/check`) and platform-aware installer (`POST /api/system/update/install`) across Backend, Web UI (`SettingsView`), and Android (`AppUpdater` with `FileProvider` APK install) with fail-closed `SHA256SUMS.txt` verification on desktop/server builds.
- **Android Phone & TV Leanback + QR Login**:
  - Dedicated `phone` and `tv` (Android TV Leanback 10-foot UI) product flavors backed by embedded `libtg_core.so`, supporting QR code login (`/v1/auth/qr/start`, `/v1/auth/qr/poll`) alongside phone/OTP/2FA authentication.
- **Authoritative VLC & Browser Playback**:
  - Syncs playback progress from VLC's localhost Lua HTTP telemetry, persists Continue Watching state, and cleans up `ffmpeg` transmux processes on seek or disconnect.

---

## Installation & Downloads

### Prebuilt Release Artifacts

Download the latest release for your platform from [GitHub Releases](https://github.com/Myselfnandha/TPot.G/releases):

| Platform | Architecture | Artifact Name |
| :--- | :--- | :--- |
| **Linux** (`.deb`) | `x86_64`, `arm64` | `TPot.G-<version>-linux-<arch>.deb` |
| **Linux** (AppImage) | `x86_64`, `arm64` | `TPot.G-<version>-linux-<arch>.AppImage` |
| **Linux** (Portable) | `x86_64`, `arm64` | `TPot.G-<version>-linux-<arch>-portable.tar.gz` |
| **macOS** | `x86_64`, `arm64` | `TPot.G-<version>-macos-<arch>.dmg` |
| **Windows** (Installer) | `x86_64` | `TPot.G-<version>-windows-x86_64-setup.exe` |
| **Windows** (Portable) | `x86_64` | `TPot.G-<version>-windows-x86_64-portable.zip` |
| **Android Phone** | `universal` (`arm64-v8a`, `armeabi-v7a`, `x86_64`, `x86`) | `TPot.G-<version>-android-phone-universal.apk` |
| **Android TV (Leanback)** | `universal` (`arm64-v8a`, `armeabi-v7a`, `x86_64`, `x86`) | `TPot.G-<version>-android-tv-universal.apk` |

Every release includes `SHA256SUMS.txt` for checksum verification.

### Docker Quick-Start

Run the multi-arch (`linux/amd64`, `linux/arm64`) image from GitHub Container Registry:

```bash
docker run -d --name tpot-g \
  -p 127.0.0.1:8088:8088 \
  -v tpotg_data:/app/backend/data \
  -v tpotg_sessions:/app/backend/sessions \
  -v tpotg_downloads:/app/backend/downloads \
  ghcr.io/myselfnandha/tpot.g:latest
```

Or use the included [`docker-compose.yml`](docker-compose.yml):

```bash
cp .env.example .env
# Optional: set TG_API_ID and TG_API_HASH in .env
docker compose up -d
```

Open `http://127.0.0.1:8088` and sign in via QR code or phone + OTP/2FA.

### Build from Source

```bash
git clone https://github.com/Myselfnandha/TPot.G.git
cd T.pot.g
cp .env.example .env
# Set TG_API_ID and TG_API_HASH from https://my.telegram.org

# 1. Build Rust streaming core
cd rust_core && cargo build --release --locked && cd ..

# 2. Build web/desktop UI
cd frontend && npm ci && npm run build && cd ..

# 3. Install Python dependencies & start backend
python3 -m venv venv
source venv/bin/activate
pip install -r backend/requirements.txt
cd backend && python run.py
```

---

## Setup & Verification

### Prerequisites

- **Rust**: `stable` toolchain (`rustfmt`, `clippy`)
- **Python**: `3.12+` (`venv` or `uv`)
- **Node.js**: `22+`
- **System libraries** (Linux): `pkg-config`, `libssl-dev`, `ffmpeg`, `libmagic1`
- **Android** (optional): Android SDK 35, NDK, and `cargo-ndk` (`arm64-v8a`)

### Build, Lint & Test Commands

```bash
# 1. Rust Streaming Core (rust_core/)
cd rust_core
cargo fmt --check
cargo clippy --all-targets -- -D warnings
cargo test --locked
cargo build --release --locked
cd ..

# 2. Frontend (frontend/)
cd frontend
./node_modules/.bin/tsc -b --noEmit
npm run lint
npm run build
cd ..

# 3. Backend (backend/)
python3 -m compileall -q backend/app
TG_TEST_MODE=1 PYTHONPATH=backend python3 -m pytest backend/tests -m "not playwright" -q --tb=short

# 4. Android JNI Crate (android/tg_core_rust/)
cd android/tg_core_rust
cargo fmt --check
cargo clippy --all-targets -- -D warnings
cargo test --locked
cargo ndk -t arm64-v8a -P 26 -o ../app/src/main/jniLibs build --release
cd ../..

# 5. Android App (android/)
cd android
./gradlew :app:testPhoneDebugUnitTest --no-daemon
./gradlew compilePhoneDebugKotlin compileTvDebugKotlin lintPhoneDebug --no-daemon
cd ..
```

---

## Safety, Security & Responsible Use

> [!IMPORTANT]
> **Not affiliated with Telegram**: TPot.G is an independent open-source client and local media tool built on top of the public MTProto protocol. It is **not** endorsed by, affiliated with, or supported by Telegram FZ-LLC.

### 1. What You Must Know First (TL;DR)

- **Bring your own credentials**: TPot.G connects directly to Telegram DCs using your own Telegram account and `TG_API_ID` / `TG_API_HASH` from [my.telegram.org](https://my.telegram.org). There is no central TPot.G cloud server.
- **Local-first by default**: Backend (`127.0.0.1:8088`) and Rust core (`127.0.0.1:8099`) bind strictly to loopback unless you explicitly opt in to LAN access (`HOST=0.0.0.0`).
- **Protect your session files**: Anyone with your `*.session*` or `rust_session_*.db*` files can act as your Telegram account. Never commit, share, or upload them in bug reports.

### 2. Legal & Responsible Use

- You are solely responsible for ensuring your use of TPot.G complies with Telegram's [Terms of Service](https://telegram.org/tos), API Terms of Service, and all applicable local, national, and international laws.
- Only stream, index, or download media you own, have explicit permission to access, or are legally permitted to view.

### 3. Telegram Account Safety

| Practice | Risk / Impact | Recommendation |
| :--- | :--- | :--- |
| **Aggressive parallel downloads** | Triggers `FLOOD_WAIT` or temporary account limits | Keep AIMD `RateGovernor` enabled and avoid bypassing cooldowns |
| **Fresh / unaged accounts** | Higher sensitivity to automated MTProto traffic | Use an established account and avoid rapid multi-channel scraping |
| **Multi-account pooling** | Splits transfer load across accounts | Only add accounts you own and monitor `QueueManager` cooldowns |
| **Shared `TG_API_ID` / `TG_API_HASH`** | Rate limits or revocations affect all users of that key | Register your own API credentials at [my.telegram.org](https://my.telegram.org) |

> **For Distributors & Packagers**: Do not bundle personal `.env` files, pre-authenticated session databases, or shared API keys inside redistributed builds, Docker images, or third-party forks.

### 4. Security Model

- **Network**:
  - Default bindings are loopback-only (`127.0.0.1:8088` for FastAPI, `127.0.0.1:8099` for `tg-rust-core`).
  - Proxy headers (`X-Forwarded-For`, `CF-Connecting-IP`, `Forwarded`) are never trusted as loopback.
  - State-mutating endpoints (`POST`, `PUT`, `DELETE`, `PATCH`) enforce `Sec-Fetch-Site` and `Origin` validation.
- **Local Files & Secrets**:

| File / Path | Permissions | Purpose |
| :--- | :--- | :--- |
| `backend/data/.app_auth_token` | `0600` | 256-bit installation-scoped API auth secret |
| `backend/data/.rust_core_token` | `0600` | Bearer token for Python → Rust loopback IPC |
| `backend/sessions/*.session*` | `0600` | Telethon MTProto session databases |
| `backend/sessions/rust_session_*.db*` | `0600` | `tg-rust-core` (`grammers`) MTProto session databases |
| `.env` | User-only | Local `TG_API_ID`, `TG_API_HASH`, and runtime overrides |

- **LAN / Remote Access**:
  - When `HOST=0.0.0.0` is enabled for LAN streaming or Android sync, anonymous access is blocked.
  - Remote browsers must pair via a short-lived, rate-limited 6-digit pairing code; Android LAN sync uses a dedicated Device / API token (never a Telethon session string); external players (e.g., VLC) use scoped, revocable `?grant=...` playback tokens.
- **Android**:
  - `tg_core_rust` (`libtg_core.so`) runs MTProto directly on-device via JNI and stores credentials in Android `CredentialStore`.
  - Release APKs are signed with `ANDROID_KEYSTORE_*` secrets in CI (or an ephemeral CI keystore if unset); verify signing fingerprints before upgrading from untrusted sources.

### 5. Privacy

- **Zero telemetry**: TPot.G does not collect analytics, crash reports, or usage telemetry.
- **Direct connections only**: All Telegram traffic goes directly between your machine/device and Telegram's DCs.
- **Optional external requests**: The only non-Telegram outbound requests are optional GitHub Release checks (`api.github.com/repos/Myselfnandha/TPot.G/releases/latest`) when checking for updates.

### 6. Updates & Supply Chain

- Desktop/server auto-updates (`POST /api/system/update/install`) verify downloaded artifacts against `SHA256SUMS.txt` with **fail-closed** enforcement before launching platform installers.
- Official release binaries, APKs, and `SHA256SUMS.txt` are published exclusively via GitHub Actions ([desktop.yml](.github/workflows/desktop.yml), [android.yml](.github/workflows/android.yml)) on [GitHub Releases](https://github.com/Myselfnandha/TPot.G/releases), and container images are published to `ghcr.io/myselfnandha/tpot.g:latest`.

### 7. Reporting a Vulnerability

If you discover a security vulnerability, **do not** open a public GitHub issue. Report it privately using [GitHub Security Advisories](https://github.com/Myselfnandha/TPot.G/security/advisories/new) with reproduction steps and affected versions. Never include `.session*` files, `.env` files, or personal chat IDs in reports.

### 8. Disclaimer

> [!CAUTION]
> ## ⚠️ IMPORTANT LEGAL, ACCOUNT & SAFETY DISCLAIMER — READ BEFORE USE
>
> **USE AT YOUR OWN RISK.** TPot.G is provided **"AS IS"**, WITHOUT WARRANTY OF ANY KIND, express or implied, including warranties of merchantability, fitness for a particular purpose, or non-infringement (see [LICENSE](LICENSE)).
>
> - **NO AFFILIATION & NO CONTENT HOSTED**: TPot.G is an independent, unofficial client for the public Telegram MTProto protocol. It is **not** affiliated with, endorsed by, or supported by Telegram FZ-LLC, and it hosts, indexes, or distributes **zero** media.
> - **ACCOUNT LIMITS & BAN RISK**: Heavy automated indexing, mass downloads, or concurrent scanners on the same account can trigger Telegram `FLOOD_WAIT` rate limits, session revocations, or permanent account bans. **You are solely responsible** for your Telegram account and API credentials.
> - **COPYRIGHT & LEGAL LIABILITY**: You are strictly responsible for ensuring every file you access, stream, or download complies with Telegram's Terms of Service and applicable copyright laws. The authors and contributors assume **NO LIABILITY** for account restrictions, bans, data loss, security misconfigurations (such as exposing local ports or session files), or misuse by any user.

---

## Documentation

- [Installation Guide](docs/INSTALLATION.md)
- [Architecture Overview](docs/ARCHITECTURE.md)
- [Android Core API](docs/ANDROID_CORE_API.md)
- [Security Policy](SECURITY.md)
- [Security Model](docs/SECURITY.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Contributing](docs/CONTRIBUTING.md)
- [Third-Party Notices](docs/THIRD_PARTY_NOTICES.md)

## License

Released under the [MIT License](LICENSE).
