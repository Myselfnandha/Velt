#!/usr/bin/env bash
set -euo pipefail

VERSION="${1:-1.1.0}"
DEB_ARCH="${2:-amd64}"
RUST_TARGET="${3:-}"
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT_DIR="${ROOT_DIR}/dist"

if [ "${DEB_ARCH}" = "arm64" ] || [ "${DEB_ARCH}" = "aarch64" ]; then
  DEB_ARCH="arm64"
  ARCHIVE_ARCH="arm64"
  APPIMAGE_ARCH="aarch64"
else
  DEB_ARCH="amd64"
  ARCHIVE_ARCH="x86_64"
  APPIMAGE_ARCH="x86_64"
fi

if [ -n "${RUST_TARGET}" ]; then
  RUST_BIN="${ROOT_DIR}/rust_core/target/${RUST_TARGET}/release/tg-rust-core"
else
  RUST_BIN="${ROOT_DIR}/rust_core/target/release/tg-rust-core"
fi

if [ ! -x "${RUST_BIN}" ]; then
  echo "Missing executable Rust binary at ${RUST_BIN}" >&2
  exit 1
fi

rm -rf "${OUT_DIR}/pyi-build" "${OUT_DIR}/pyi-dist"
mkdir -p "${OUT_DIR}"

pyinstaller --noconfirm --onedir \
  --name "tpot.g" \
  --distpath "${OUT_DIR}/pyi-dist" \
  --workpath "${OUT_DIR}/pyi-build" \
  --paths "${ROOT_DIR}/backend" \
  --add-data "${ROOT_DIR}/frontend/dist:frontend/dist" \
  --add-data "${ROOT_DIR}/assets:assets" \
  --add-data "${ROOT_DIR}/alembic.ini:." \
  --add-binary "${RUST_BIN}:." \
  --collect-data "babelfish" \
  --collect-data "guessit" \
  --collect-data "rebulk" \
  --hidden-import "engineio.async_drivers.asgi" \
  --hidden-import "uvicorn" \
  --hidden-import "telethon" \
  --hidden-import "cryptg" \
  --hidden-import "aiosqlite" \
  --hidden-import "sqlalchemy" \
  --hidden-import "alembic" \
  --hidden-import "app.main" \
  "${ROOT_DIR}/backend/run.py"

# Smoke-test frozen binary help output
"${OUT_DIR}/pyi-dist/tpot.g/tpot.g" --help >/dev/null

write_install_manifest() {
  local target_dir="$1"
  local method="$2"
  cat > "${target_dir}/install.json" <<EOF
{
  "method": "${method}",
  "platform": "linux",
  "arch": "${DEB_ARCH}",
  "version": "${VERSION}",
  "managed_by_updater": true
}
EOF
}

# 1. Build Portable Linux Archive (.tar.gz)
PORTABLE_DIR="${OUT_DIR}/TPot.G-${VERSION}-linux-${ARCHIVE_ARCH}"
rm -rf "${PORTABLE_DIR}"
mkdir -p "${PORTABLE_DIR}"
cp -a "${OUT_DIR}/pyi-dist/tpot.g/." "${PORTABLE_DIR}/"
write_install_manifest "${PORTABLE_DIR}" "portable"
[ -f "${ROOT_DIR}/LICENSE" ] && cp "${ROOT_DIR}/LICENSE" "${PORTABLE_DIR}/" || true
[ -f "${ROOT_DIR}/README.md" ] && cp "${ROOT_DIR}/README.md" "${PORTABLE_DIR}/" || true
tar -C "${OUT_DIR}" -czf "${OUT_DIR}/TPot.G-${VERSION}-linux-${ARCHIVE_ARCH}-portable.tar.gz" "TPot.G-${VERSION}-linux-${ARCHIVE_ARCH}"

# 2. Build .deb package (with desktop entry, icon, and optional systemd user service)
DEB_STAGE="${OUT_DIR}/tpot.g_${VERSION}_${DEB_ARCH}"
rm -rf "${DEB_STAGE}"
mkdir -p \
  "${DEB_STAGE}/DEBIAN" \
  "${DEB_STAGE}/opt/tpot.g" \
  "${DEB_STAGE}/usr/bin" \
  "${DEB_STAGE}/usr/share/applications" \
  "${DEB_STAGE}/usr/share/icons/hicolor/256x256/apps" \
  "${DEB_STAGE}/usr/lib/systemd/user"
cp -a "${OUT_DIR}/pyi-dist/tpot.g/." "${DEB_STAGE}/opt/tpot.g/"
write_install_manifest "${DEB_STAGE}/opt/tpot.g" "deb"
[ -f "${ROOT_DIR}/assets/tg-power-suite.png" ] && cp "${ROOT_DIR}/assets/tg-power-suite.png" "${DEB_STAGE}/usr/share/icons/hicolor/256x256/apps/tpot.g.png" || true
[ -f "${ROOT_DIR}/packaging/linux/tpot.g.service" ] && cp "${ROOT_DIR}/packaging/linux/tpot.g.service" "${DEB_STAGE}/usr/lib/systemd/user/tpot.g.service" || true

cat > "${DEB_STAGE}/usr/bin/tpot.g" <<'EOF'
#!/usr/bin/env bash
exec /opt/tpot.g/tpot.g --no-tray "$@"
EOF
chmod 0755 "${DEB_STAGE}/usr/bin/tpot.g"

cat > "${DEB_STAGE}/usr/share/applications/tpot.g.desktop" <<'EOF'
[Desktop Entry]
Name=Velt
Comment=Local-first Telegram Media Streaming & Turbo Suite
Exec=/usr/bin/tpot.g
Icon=tpot.g
Terminal=false
Type=Application
Categories=AudioVideo;Network;
EOF

cat > "${DEB_STAGE}/DEBIAN/control" <<EOF
Package: tpot.g
Version: ${VERSION}
Section: video
Priority: optional
Architecture: ${DEB_ARCH}
Maintainer: Velt Contributors
Recommends: vlc, ffmpeg
Description: Local-first Telegram media streaming, turbo uploader, and cinema suite
EOF

dpkg-deb --build "${DEB_STAGE}" "${OUT_DIR}/TPot.G-${VERSION}-linux-${ARCHIVE_ARCH}.deb"

# 3. Build AppImage
APPDIR="${OUT_DIR}/tpot.g.AppDir"
rm -rf "${APPDIR}"
mkdir -p "${APPDIR}/usr/bin" "${APPDIR}/usr/share/applications" "${APPDIR}/usr/share/icons/hicolor/256x256/apps" "${APPDIR}/usr/share/metainfo"
cp -a "${OUT_DIR}/pyi-dist/tpot.g/." "${APPDIR}/usr/bin/"
write_install_manifest "${APPDIR}/usr/bin" "appimage"
[ -f "${ROOT_DIR}/assets/tg-power-suite.png" ] && cp "${ROOT_DIR}/assets/tg-power-suite.png" "${APPDIR}/tpot.g.png" && cp "${ROOT_DIR}/assets/tg-power-suite.png" "${APPDIR}/usr/share/icons/hicolor/256x256/apps/tpot.g.png" || true

cat > "${APPDIR}/tpot.g.desktop" <<'EOF'
[Desktop Entry]
Name=Velt
Comment=Local-first Telegram Media Streaming & Turbo Suite
Exec=tpot.g
Icon=tpot.g
Terminal=false
Type=Application
Categories=AudioVideo;Network;
EOF
cp "${APPDIR}/tpot.g.desktop" "${APPDIR}/usr/share/applications/tpot.g.desktop"

cat > "${APPDIR}/usr/share/metainfo/tpot.g.appdata.xml" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<component type="desktop-application">
  <id>tpot.g.desktop</id>
  <metadata_license>MIT</metadata_license>
  <project_license>MIT</project_license>
  <name>Velt</name>
  <summary>Local-first Telegram Media Streaming &amp; Turbo Suite</summary>
  <description>
    <p>Local-first Telegram media streaming, multi-account turbo downloader, and sniffer automation suite.</p>
  </description>
  <developer id="io.github.myselfnandha">
    <name>Myselfnandha</name>
  </developer>
  <content_rating type="oars-1.1" />
  <launchable type="desktop-id">tpot.g.desktop</launchable>
  <url type="homepage">https://github.com/Myselfnandha/Velt</url>
</component>
EOF

cat > "${APPDIR}/AppRun" <<'EOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "${0}")")"
exec "${HERE}/usr/bin/tpot.g" --no-tray "$@"
EOF
chmod 0755 "${APPDIR}/AppRun"

if command -v appimagetool >/dev/null 2>&1; then
  ARCH="${APPIMAGE_ARCH}" APPIMAGE_EXTRACT_AND_RUN=1 appimagetool "${APPDIR}" "${OUT_DIR}/TPot.G-${VERSION}-linux-${ARCHIVE_ARCH}.AppImage"
fi
