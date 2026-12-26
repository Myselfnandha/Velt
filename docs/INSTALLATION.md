# Installation Guide

## Prerequisites

- **Telegram API Credentials**: Obtain `TG_API_ID` and `TG_API_HASH` from [my.telegram.org](https://my.telegram.org).
- **VLC Media Player** (recommended for native desktop playback with resume sync).
- **FFmpeg** (recommended for subtitle extraction and thumbnail generation).

---

## Prebuilt Releases (GitHub Releases)

Download the package for your platform from [GitHub Releases](https://github.com/Myselfnandha/TPot.G/releases/latest) and verify its checksum against `SHA256SUMS.txt`.

### Linux (`x86_64` & `arm64`)

- **AppImage**: `chmod +x tpot.g-*-linux-*.AppImage && ./tpot.g-*-linux-*.AppImage`
- **Debian / Ubuntu (`.deb`)**:
  ```bash
  sudo apt install ./tpot.g-*-linux-x86_64.deb
  tpot.g
  ```
  Optional systemd user service (included in `/usr/lib/systemd/user/tpot.g.service`):
  ```bash
  systemctl --user enable --now tpot.g.service
  ```
- **Arch Linux (`PKGBUILD`)**:
  See [packaging/linux/PKGBUILD](../packaging/linux/PKGBUILD) (`makepkg -si`).
- **Portable Archive**: Extract `tpot.g-*-linux-*-portable.tar.gz` and run `./tpot.g --no-tray`.

### Windows (`x86_64`)

- **Installer**: Run `tpot.g-*-windows-x86_64-setup.exe`.
- **Portable**: Extract `tpot.g-*-windows-x86_64-portable.zip` and launch `tpot.g.exe`.
- **VLC Detection**: Automatically locates `vlc.exe` on `PATH` or in standard `Program Files\VideoLAN\VLC` directories.
- *Note*: Native Windows ARM64 PyInstaller bundles are not currently built in CI due to upstream native Python dependency wheel constraints; x86_64 builds run on Windows 11 ARM64 via emulation.

### macOS (`x86_64` Intel / Apple Silicon via Rosetta 2, native `arm64` build script)

- Download `tpot.g-*-macos-x86_64.dmg` and drag `tpot.g.app` to **Applications** (runs on Intel Macs and on Apple Silicon Macs via Rosetta 2).
- *Note*: Prebuilt native Apple Silicon (`arm64`) DMGs are omitted when GitHub-hosted ARM64 macOS runners (`macos-15` / `macos-latest`) lack runner capacity. On Apple Silicon hardware, you can build a native `.dmg` directly via `./packaging/macos/build_macos_bundle.sh 1.1.0 arm64 aarch64-apple-darwin` or run the `linux/arm64` Docker image.
- **Unsigned Build Notice**: Release `.app`/`.dmg` packages are not notarized with an Apple Developer ID certificate. On first launch, right-click `tpot.g.app` -> **Open**, or run:
  ```bash
  xattr -dr com.apple.quarantine /Applications/tpot.g.app
  ```
- **VLC Detection**: Automatically locates `/Applications/VLC.app/Contents/MacOS/VLC`, `~/Applications/VLC.app`, or Homebrew `vlc`.

### Android (`arm64-v8a`)

- Download `tpot.g-*-android-phone-arm64-v8a.apk` (Android Phone) or `tpot.g-*-android-tv-arm64-v8a.apk` (Android TV Leanback), allow installation from trusted sources when prompted, and install.
- Signed consistently with the release signing key so future releases upgrade in place without losing local sessions or data.

### Docker & Self-Hosting (`linux/amd64` & `linux/arm64`)

```bash
docker run -d --name tpot.g \
  --restart unless-stopped \
  -p 127.0.0.1:8088:8088 \
  -e TG_API_ID=your_api_id \
  -e TG_API_HASH=your_api_hash \
  -v tpot.g_data:/app/backend/data \
  -v tpot.g_sessions:/app/backend/sessions \
  -v tpot.g_downloads:/app/backend/downloads \
  ghcr.io/myselfnandha/tpot.g:latest
```

Or with Docker Compose ([docker-compose.yml](../docker-compose.yml)):

```bash
docker compose up -d
```

---

## Building from Source

```bash
git clone https://github.com/Myselfnandha/TPot.G.git
cd T.pot.g
cp .env.example .env
# Set TG_API_ID and TG_API_HASH in .env

cd rust_core && cargo build --release && cd ..
cd frontend && npm ci && npm run build && cd ..

python3 -m venv venv
source venv/bin/activate
pip install -r backend/requirements.txt
cd backend && python run.py
```

Open `http://127.0.0.1:8088` and connect your Telegram account via QR code or phone number.

## Enabling Optional LAN Access

By default, TPot.G binds strictly to `127.0.0.1`. To access it from another device on your LAN:
1. Set `HOST=0.0.0.0` in `.env` (or container environment) and restart TPot.G.
2. Open **Settings -> LAN Device Pairing** on the host and generate a 6-digit pairing code.
3. Open `http://<host-lan-ip>:8088` on your phone/tablet and enter the pairing code.
