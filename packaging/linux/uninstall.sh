#!/usr/bin/env bash
# ==============================================================================
# Velt — Clean Linux Uninstaller
# ==============================================================================

set -e

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

echo -e "\n${BLUE}======================================================${NC}"
echo -e "${BLUE}  🗑️  Uninstalling Velt${NC}"
echo -e "${BLUE}======================================================${NC}\n"

# Stop and disable systemd services (main + tray + rust sidecar)
for UNIT in tg-power-suite-tray.service tg-power-suite.service tg-rust-core.service; do
    if systemctl --user is-active --quiet "$UNIT" 2>/dev/null; then
        echo -e "${YELLOW}[+] Stopping $UNIT...${NC}"
        systemctl --user stop "$UNIT" 2>/dev/null || true
    fi
    if systemctl --user is-enabled --quiet "$UNIT" 2>/dev/null; then
        echo -e "${YELLOW}[+] Disabling $UNIT...${NC}"
        systemctl --user disable "$UNIT" 2>/dev/null || true
    fi
    if [ -f "$HOME/.config/systemd/user/$UNIT" ]; then
        rm -f "$HOME/.config/systemd/user/$UNIT"
        echo -e "${GREEN}[OK] Removed systemd user unit ($UNIT)${NC}"
    fi
done
systemctl --user daemon-reload 2>/dev/null || true

# Remove desktop & autostart launchers
for DESKTOP_FILE in \
    "$HOME/.local/share/applications/tg-power-suite.desktop" \
    "$HOME/.local/share/applications/tg-power-suite-tray.desktop" \
    "$HOME/.config/autostart/tg-power-suite-tray.desktop"; do
    if [ -f "$DESKTOP_FILE" ]; then
        rm -f "$DESKTOP_FILE"
        echo -e "${GREEN}[OK] Removed launcher ($DESKTOP_FILE)${NC}"
    fi
done

# Remove icon
if [ -f "$HOME/.local/share/icons/hicolor/256x256/apps/tg-power-suite.png" ]; then
    rm -f "$HOME/.local/share/icons/hicolor/256x256/apps/tg-power-suite.png"
    echo -e "${GREEN}[OK] Removed application icon${NC}"
fi

# Remove CLI wrapper
if [ -f "$HOME/.local/bin/tg-power-suite" ]; then
    rm -f "$HOME/.local/bin/tg-power-suite"
    echo -e "${GREEN}[OK] Removed CLI wrapper${NC}"
fi

# Update desktop database
update-desktop-database "$HOME/.local/share/applications/" 2>/dev/null || true

echo -e "\n${GREEN}✅ Velt uninstalled successfully.${NC}\n"
