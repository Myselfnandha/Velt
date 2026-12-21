#!/usr/bin/env bash
# ==============================================================================
# Velt — Smart Linux Installer & Auto-Updater
# Checks if installed -> Updates -> Falls back to clean reinstall if update fails -> Else installs
# ==============================================================================

set -e

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m'

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
VENV_DIR="$APP_DIR/venv"
SERVICE_NAME="tg-power-suite.service"
DESKTOP_NAME="tg-power-suite.desktop"
CLI_NAME="tg-power-suite"

SYSTEMD_DIR="$HOME/.config/systemd/user"
APPLICATIONS_DIR="$HOME/.local/share/applications"
ICONS_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"
BIN_DIR="$HOME/.local/bin"

echo -e "\n${BLUE}======================================================================${NC}"
echo -e "${BLUE}  🚀 Velt — Smart Linux Installer & Auto-Updater${NC}"
echo -e "${BLUE}======================================================================${NC}\n"

# Function to check if Velt is installed
is_installed() {
    if [ -f "$SYSTEMD_DIR/$SERVICE_NAME" ] || [ -f "$APPLICATIONS_DIR/$DESKTOP_NAME" ] || [ -f "$BIN_DIR/$CLI_NAME" ]; then
        return 0
    fi
    return 1
}

# Function to cleanly uninstall
run_uninstall() {
    echo -e "${YELLOW}[!] Running clean uninstallation routine...${NC}"
    chmod +x "$SCRIPT_DIR/uninstall.sh" 2>/dev/null || true
    "$SCRIPT_DIR/uninstall.sh" || true
}

resolve_port() {
    local p="${PORT:-}"
    local env_file
    if [ -z "$p" ]; then
        for env_file in "$APP_DIR/.env" "$APP_DIR/backend/.env"; do
            if [ -f "$env_file" ]; then
                p=$(grep -E '^[[:space:]]*PORT=' "$env_file" 2>/dev/null | tail -n 1 | cut -d= -f2- | sed -e 's/[[:space:]]*#.*$//' -e 's/^[[:space:]]*["'\'']\{0,1\}//' -e 's/["'\'']\{0,1\}[[:space:]]*$//')
                [ -n "$p" ] && break
            fi
        done
    fi
    echo "${p:-8088}"
}

write_install_manifest() {
    local raw_arch norm_arch app_version
    raw_arch="$(uname -m)"
    case "$raw_arch" in
        aarch64|arm64) norm_arch="arm64" ;;
        *) norm_arch="amd64" ;;
    esac
    if [ -f "$APP_DIR/VERSION" ]; then
        app_version="$(tr -d '[:space:]' < "$APP_DIR/VERSION")"
    else
        app_version="dev"
    fi
    cat > "$APP_DIR/install.json" <<EOF
{
  "method": "portable",
  "platform": "linux",
  "arch": "${norm_arch}",
  "version": "${app_version}",
  "managed_by_updater": false
}
EOF
}

install_launchers_and_units() {
    local app_port
    app_port="$(resolve_port)"

    write_install_manifest
    mkdir -p "$SYSTEMD_DIR" "$APPLICATIONS_DIR" "$ICONS_DIR" "$BIN_DIR"

    if [ -f "$APP_DIR/assets/tg-power-suite.png" ]; then
        cp "$APP_DIR/assets/tg-power-suite.png" "$ICONS_DIR/tg-power-suite.png"
    elif [ -f "$APP_DIR/assets/tray_icon.png" ]; then
        cp "$APP_DIR/assets/tray_icon.png" "$ICONS_DIR/tg-power-suite.png"
    fi

    cat <<EOF > "$BIN_DIR/$CLI_NAME"
#!/usr/bin/env bash
exec "$VENV_DIR/bin/python" "$APP_DIR/backend/run.py" "\$@"
EOF
    chmod +x "$BIN_DIR/$CLI_NAME"

    # Desktop shortcuts disabled — service-only installation
    # (systemd units are the sole launchers)

    sed "s|__APP_DIR__|$APP_DIR|g" "$SCRIPT_DIR/tg-power-suite.service" > "$SYSTEMD_DIR/$SERVICE_NAME"
    if [ -f "$SCRIPT_DIR/tg-rust-core.service" ]; then
        sed "s|__APP_DIR__|$APP_DIR|g" "$SCRIPT_DIR/tg-rust-core.service" > "$SYSTEMD_DIR/tg-rust-core.service"
    fi
    if [ -f "$SCRIPT_DIR/tg-power-suite-tray.service" ]; then
        sed "s|__APP_DIR__|$APP_DIR|g" "$SCRIPT_DIR/tg-power-suite-tray.service" > "$SYSTEMD_DIR/tg-power-suite-tray.service"
    fi

    systemctl --user daemon-reload

    if [ ! -f "$APP_DIR/frontend/dist/index.html" ] && [ -f "$APP_DIR/frontend/package.json" ] && command -v npm >/dev/null 2>&1; then
        echo -e "${YELLOW}[+] Building React ReUI frontend assets...${NC}"
        (cd "$APP_DIR/frontend" && (npm ci --no-audit || npm install --no-audit) && npm run build) || true
    fi
    if [ ! -f "$APP_DIR/rust_core/target/release/tg-rust-core" ] && [ -f "$APP_DIR/rust_core/Cargo.toml" ] && command -v cargo >/dev/null 2>&1; then
        echo -e "${YELLOW}[+] Building Rust core daemon (release)...${NC}"
        cargo build --release --manifest-path "$APP_DIR/rust_core/Cargo.toml" || true
    fi
}

# Function to perform clean installation
do_fresh_install() {
    local app_port
    app_port="$(resolve_port)"

    echo -e "\n${CYAN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    echo -e "${CYAN}  📦 Performing Fresh Installation of Velt${NC}"
    echo -e "${CYAN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}\n"

    # 1. Virtual Environment Setup
    if [ ! -d "$VENV_DIR" ]; then
        echo -e "${YELLOW}[+] Creating Python virtual environment...${NC}"
        python3 -m venv --system-site-packages "$VENV_DIR"
    fi

    echo -e "${YELLOW}[+] Installing / Verifying Python dependencies...${NC}"
    "$VENV_DIR/bin/pip" install --upgrade pip
    "$VENV_DIR/bin/pip" install -r "$APP_DIR/backend/requirements.txt"

    # 2. Icons, CLI wrapper, Desktop Launcher, and Systemd User Units
    echo -e "${YELLOW}[+] Installing icons, CLI wrapper, desktop entries, and systemd units...${NC}"
    install_launchers_and_units
    # Autostart on boot is disabled per user configuration. Can be manually started with: tg-power-suite start

    echo -e "\n${GREEN}======================================================================${NC}"
    echo -e "${GREEN}  🎉 Velt Successfully Installed! (Autostart Disabled)${NC}"
    echo -e "${GREEN}======================================================================${NC}"
    echo -e "  • Web Dashboard   : ${CYAN}http://localhost:${app_port}${NC}"
    echo -e "  • Manual Start    : ${CYAN}tg-power-suite start --daemon${NC}"
    echo -e "  • CLI Commands    : ${CYAN}tg-power-suite [start|stop|restart|status|logs]${NC}"
    echo -e "${GREEN}======================================================================${NC}\n"
}

# Function to perform safe in-place update
do_update() {
    local app_port
    app_port="$(resolve_port)"

    echo -e "${CYAN}[!] Existing Velt installation detected.${NC}"
    echo -e "${CYAN}[+] Attempting safe in-place update...${NC}\n"

    # Step 1: Stop service temporarily
    if systemctl --user is-active --quiet "$SERVICE_NAME" 2>/dev/null; then
        echo -e "${YELLOW}[1/4] Stopping systemd user service...${NC}"
        systemctl --user stop "$SERVICE_NAME" || return 1
    fi

    # Step 2: Update dependencies
    echo -e "${YELLOW}[2/4] Updating Python virtual environment & packages...${NC}"
    if [ ! -d "$VENV_DIR" ]; then
        python3 -m venv --system-site-packages "$VENV_DIR" || return 1
    fi
    "$VENV_DIR/bin/pip" install --upgrade pip || return 1
    "$VENV_DIR/bin/pip" install -r "$APP_DIR/backend/requirements.txt" || return 1

    # Step 3: Update launchers, CLI wrapper, and systemd service units
    echo -e "${YELLOW}[3/4] Updating desktop launchers, CLI wrapper, and systemd units...${NC}"
    install_launchers_and_units

    # Step 4: Restart Service only if already active
    if systemctl --user is-active --quiet "$SERVICE_NAME" 2>/dev/null; then
        echo -e "${YELLOW}[4/4] Restarting background service...${NC}"
        systemctl --user restart "$SERVICE_NAME" || return 1
    fi

    echo -e "\n${GREEN}======================================================================${NC}"
    echo -e "${GREEN}  ✨ Velt Successfully Updated!${NC}"
    echo -e "${GREEN}======================================================================${NC}"
    echo -e "  • Web Dashboard   : ${CYAN}http://localhost:${app_port}${NC}"
    echo -e "  • Manual Start    : ${CYAN}tg-power-suite start --daemon${NC}"
    echo -e "  • CLI Commands    : ${CYAN}tg-power-suite [start|stop|restart|status|logs]${NC}"
    echo -e "${GREEN}======================================================================${NC}\n"
    return 0
}

# Main Execution Flow
if is_installed; then
    if do_update; then
        exit 0
    else
        echo -e "\n${RED}[!] Update encountered an error.${NC}"
        echo -e "${YELLOW}[+] Falling back to clean uninstall and fresh reinstall...${NC}\n"
        run_uninstall
        do_fresh_install
    fi
else
    do_fresh_install
fi
