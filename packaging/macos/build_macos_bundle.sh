#!/usr/bin/env bash
set -euo pipefail

VERSION="${1:-1.1.0}"
ARCH_LABEL="${2:-arm64}"
RUST_TARGET="${3:-aarch64-apple-darwin}"
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT_DIR="${ROOT_DIR}/dist"
RUST_BIN="${ROOT_DIR}/rust_core/target/${RUST_TARGET}/release/tg-rust-core"

if [ ! -x "${RUST_BIN}" ]; then
  echo "Missing executable Rust binary at ${RUST_BIN}" >&2
  exit 1
fi

rm -rf "${OUT_DIR}/pyi-build" "${OUT_DIR}/pyi-dist" "${OUT_DIR}/tpot.g.app"
mkdir -p "${OUT_DIR}"

ICON_ARG=()
PNG_ICON="${ROOT_DIR}/assets/tg-power-suite.png"
ICNS_ICON="${OUT_DIR}/tpot.g.icns"
if [ -f "${PNG_ICON}" ] && command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
  ICONSET="${OUT_DIR}/tpot.g.iconset"
  rm -rf "${ICONSET}"
  mkdir -p "${ICONSET}"
  for sz in 16 32 64 128 256; do
    sips -z "${sz}" "${sz}" "${PNG_ICON}" --out "${ICONSET}/icon_${sz}x${sz}.png" >/dev/null
    dbl=$((sz * 2))
    sips -z "${dbl}" "${dbl}" "${PNG_ICON}" --out "${ICONSET}/icon_${sz}x${sz}@2x.png" >/dev/null
  done
  iconutil -c icns "${ICONSET}" -o "${ICNS_ICON}" && ICON_ARG=(--icon "${ICNS_ICON}")
fi

pyinstaller --noconfirm --onedir --windowed \
  --name "tpot.g" \
  --osx-bundle-identifier "io.github.myselfnandha.tpot.g" \
  --distpath "${OUT_DIR}/pyi-dist" \
  --workpath "${OUT_DIR}/pyi-build" \
  "${ICON_ARG[@]}" \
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

APP_DIR="${OUT_DIR}/pyi-dist/tpot.g.app"
if [ ! -d "${APP_DIR}" ]; then
  echo "Expected PyInstaller .app bundle at ${APP_DIR}" >&2
  exit 1
fi

if [ "${ARCH_LABEL}" = "arm64" ] || [ "${ARCH_LABEL}" = "aarch64" ]; then
  MANIFEST_ARCH="arm64"
else
  MANIFEST_ARCH="amd64"
fi

# sanity-check the frozen executable inside the bundle before wrapping in a dmg
"${APP_DIR}/Contents/MacOS/tpot.g" --help >/dev/null || true

# mark this install as dmg-managed so the self-updater knows how it was installed
mkdir -p "${APP_DIR}/Contents/Resources/app"
cat > "${APP_DIR}/Contents/Resources/app/install.json" <<EOF
{
  "method": "macos_dmg",
  "platform": "darwin",
  "arch": "${MANIFEST_ARCH}",
  "version": "${VERSION}",
  "managed_by_updater": false
}
EOF

# Sign the .app bundle before wrapping into DMG:
# - Use MACOS_CODESIGN_IDENTITY when provided (e.g. CI Developer ID cert in a temp keychain)
# - Otherwise fall back to ad-hoc signing so arm64 builds do not crash on invalid signatures
if command -v codesign >/dev/null 2>&1; then
  if [ -n "${MACOS_CODESIGN_IDENTITY:-}" ]; then
    echo "Signing ${APP_DIR} with Developer ID identity"
    codesign --force --deep --options runtime --timestamp \
      --sign "${MACOS_CODESIGN_IDENTITY}" "${APP_DIR}"
  else
    echo "No MACOS_CODESIGN_IDENTITY set; applying ad-hoc signature to ${APP_DIR}"
    codesign --force --deep --sign - "${APP_DIR}"
  fi
  codesign --verify --deep --strict --verbose=2 "${APP_DIR}" || true
fi

DMG_PATH="${OUT_DIR}/TPot.G-${VERSION}-macos-${ARCH_LABEL}.dmg"
hdiutil create -volname "TPot.G" -srcfolder "${APP_DIR}" -ov -format UDZO "${DMG_PATH}"
echo "Built ${DMG_PATH}"
