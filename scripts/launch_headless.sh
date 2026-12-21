#!/usr/bin/env bash
# ==============================================================================
# TPot.G — Headless Background Launcher with Desktop Notifications
#
# Launches the application manually in the background without opening any GUI or
# browser window, displaying a lightweight native desktop notification.
#
# Supported Commands:
#   ./launch_headless.sh          (starts headless server and notifies)
#   ./launch_headless.sh start    (starts headless server and notifies)
#   ./launch_headless.sh stop     (stops running server and notifies)
#   ./launch_headless.sh restart  (restarts headless server and notifies)
#   ./launch_headless.sh toggle   (toggles running state and notifies)
#   ./launch_headless.sh status   (checks health and displays notification)
#   ./launch_headless.sh open     (opens Web UI dashboard in default browser)
# ==============================================================================

set -eo pipefail

# Resolve canonical path across symlinks
SOURCE="${BASH_SOURCE[0]}"
while [ -h "$SOURCE" ]; do
    DIR="$(cd -P "$(dirname "$SOURCE")" >/dev/null 2>&1 && pwd)"
    SOURCE="$(readlink "$SOURCE")"
    [[ $SOURCE != /* ]] && SOURCE="$DIR/$SOURCE"
done
SCRIPT_DIR="$(cd -P "$(dirname "$SOURCE")" >/dev/null 2>&1 && pwd)"
if [ -f "$SCRIPT_DIR/backend/run.py" ]; then
    APP_DIR="$(cd "$SCRIPT_DIR" && pwd)"
else
    APP_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
fi
VENV_PYTHON="$APP_DIR/venv/bin/python"
BACKEND_RUN="$APP_DIR/backend/run.py"
PID_FILE="$APP_DIR/backend/data/tg_power_suite.pid"
LOG_FILE="$APP_DIR/backend/data/tg_power_suite.log"
_read_env_var() {
    local key="$1"
    local env_file
    for env_file in "$APP_DIR/.env" "$APP_DIR/backend/.env"; do
        if [ -f "$env_file" ]; then
            local val
            val=$(grep -E "^[[:space:]]*${key}=" "$env_file" 2>/dev/null | tail -n 1 | cut -d= -f2- | sed -e 's/[[:space:]]*#.*$//' -e 's/^[[:space:]]*["'\'']\{0,1\}//' -e 's/["'\'']\{0,1\}[[:space:]]*$//')
            if [ -n "$val" ]; then
                echo "$val"
                return 0
            fi
        fi
    done
    return 1
}

ICON_PATH="$APP_DIR/assets/tg-power-suite.png"
HOST="${HOST:-$(_read_env_var HOST || true)}"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-$(_read_env_var PORT || true)}"
PORT="${PORT:-8088}"
PROBE_HOST="$HOST"
if [ "$PROBE_HOST" = "0.0.0.0" ] || [ "$PROBE_HOST" = "::" ]; then
    PROBE_HOST="127.0.0.1"
fi
HEALTH_URL="http://${PROBE_HOST}:${PORT}/api/system/health"

# Fall back to alternative icon if primary is absent
if [ ! -f "$ICON_PATH" ]; then
    ICON_PATH="$APP_DIR/assets/tray_icon.png"
fi

# ------------------------------------------------------------------------------
# Notification Dispatcher
# Sanitizes LD_LIBRARY_PATH to avoid AppImage library clashes and falls back to D-Bus
# ------------------------------------------------------------------------------
send_notification() {
    local title="$1"
    local message="$2"
    local urgency="${3:-normal}"
    local expire_ms="${4:-4000}"

    # Attempt standard notify-send with clean environment
    if env -u LD_LIBRARY_PATH notify-send \
        -a "TPot.G" \
        -u "$urgency" \
        -t "$expire_ms" \
        ${ICON_PATH:+-i "$ICON_PATH"} \
        "$title" "$message" 2>/dev/null; then
        return 0
    fi

    # Fallback directly to Freedesktop D-Bus interface
    local dbus_urgency=1
    if [ "$urgency" = "critical" ]; then
        dbus_urgency=2
    elif [ "$urgency" = "low" ]; then
        dbus_urgency=0
    fi

    gdbus call --session \
        --dest org.freedesktop.Notifications \
        --object-path /org/freedesktop/Notifications \
        --method org.freedesktop.Notifications.Notify \
        "TPot.G" 0 "${ICON_PATH:-dialog-information}" "$title" "$message" '[]' "{\"urgency\": <${dbus_urgency}>}" "$expire_ms" >/dev/null 2>&1 || true
}

# ------------------------------------------------------------------------------
# Process Discovery & Health Verification
# ------------------------------------------------------------------------------
get_running_pid() {
    if [ -f "$PID_FILE" ]; then
        local pid
        pid=$(cat "$PID_FILE" 2>/dev/null | tr -d '[:space:]')
        if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
            echo "$pid"
            return 0
        fi
    fi

    local proc_pid
    proc_pid=$(TARGET="$BACKEND_RUN" "$VENV_PYTHON" -c "
import os, pathlib
target = os.path.realpath(os.environ['TARGET'])
skip = {os.getpid(), os.getppid()}
for p in pathlib.Path('/proc').iterdir():
    if not p.name.isdigit() or int(p.name) in skip:
        continue
    try:
        args = [x.decode('utf-8', 'ignore') for x in (p / 'cmdline').read_bytes().split(b'\x00') if x]
        if len(args) >= 2 and os.path.basename(args[0]).startswith('python') and os.path.realpath(args[1]) == target:
            if not any(s in args[2:] for s in ('stop', 'status', 'logs')):
                print(p.name)
                break
    except Exception:
        pass
" 2>/dev/null || true)
    if [ -n "$proc_pid" ] && kill -0 "$proc_pid" 2>/dev/null; then
        echo "$proc_pid"
        return 0
    fi

    if command -v systemctl >/dev/null 2>&1; then
        local sys_pid
        sys_pid=$(systemctl --user show --property MainPID --value tg-power-suite.service 2>/dev/null || true)
        if [ -n "$sys_pid" ] && [ "$sys_pid" -gt 0 ] 2>/dev/null && kill -0 "$sys_pid" 2>/dev/null; then
            echo "$sys_pid"
            return 0
        fi
    fi

    return 1
}

is_healthy() {
    curl -s -f -m 1 "$HEALTH_URL" >/dev/null 2>&1
}

do_start() {
    local current_pid
    current_pid=$(get_running_pid || true)

    if [ -n "$current_pid" ]; then
        echo "✅ TPot.G is already running (PID: $current_pid)"
        send_notification \
            "TPot.G" \
            "Application is already running in background (PID: $current_pid)\nDashboard: http://localhost:$PORT" \
            "normal"
        return 0
    fi

    echo "🚀 Starting TPot.G in background (Headless)..."

    "$VENV_PYTHON" "$BACKEND_RUN" start --daemon

    local ready=0
    for _ in {1..30}; do
        sleep 0.5
        current_pid=$(get_running_pid || true)
        if [ -n "$current_pid" ] && is_healthy; then
            ready=1
            break
        fi
    done

    if [ "$ready" -eq 1 ]; then
        echo "✅ Started successfully (PID: $current_pid) — listening on http://localhost:$PORT"
        send_notification \
            "TPot.G" \
            "Server started in background (Headless)\nWeb Dashboard: http://localhost:$PORT (PID: $current_pid)" \
            "normal"
        return 0
    else
        current_pid=$(get_running_pid || true)
        if [ -n "$current_pid" ]; then
            echo "⚠️ Server started with PID $current_pid, still warming up."
            send_notification \
                "TPot.G" \
                "Server started (PID: $current_pid), warming up...\nWeb Dashboard: http://localhost:$PORT" \
                "normal"
            return 0
        else
            echo "❌ Failed to start TPot.G. Check logs: $LOG_FILE"
            send_notification \
                "TPot.G" \
                "Failed to start headless server. Check backend logs." \
                "critical"
            return 1
        fi
    fi
}

do_stop() {
    local current_pid
    current_pid=$(get_running_pid || true)

    echo "🛑 Stopping TPot.G..."

    if command -v systemctl >/dev/null 2>&1; then
        systemctl --user stop tg-power-suite.service tg-rust-core.service 2>/dev/null || true
    fi

    if [ -f "$VENV_PYTHON" ] && [ -f "$BACKEND_RUN" ]; then
        "$VENV_PYTHON" "$BACKEND_RUN" stop 2>/dev/null || true
    fi

    if [ -n "$current_pid" ] && kill -0 "$current_pid" 2>/dev/null; then
        kill -15 "$current_pid" 2>/dev/null || true
        sleep 0.5
        kill -9 "$current_pid" 2>/dev/null || true
    fi

    if [ -f "$APP_DIR/scripts/tray_app.py" ]; then
        TRAY_TARGET="$APP_DIR/scripts/tray_app.py"
        if command -v "$VENV_PYTHON" >/dev/null 2>&1; then
            TRAY_TARGET="$TRAY_TARGET" "$VENV_PYTHON" -c "
import os, pathlib, signal
t = os.path.realpath(os.environ['TRAY_TARGET'])
for p in pathlib.Path('/proc').iterdir():
    if not p.name.isdigit():
        continue
    try:
        args = [x.decode('utf-8', 'ignore') for x in (p / 'cmdline').read_bytes().split(b'\x00') if x]
        if len(args) >= 2 and os.path.realpath(args[1]) == t:
            os.kill(int(p.name), signal.SIGTERM)
    except Exception:
        pass
" 2>/dev/null || true
        fi
    fi

    rm -f "$PID_FILE"

    echo "✅ TPot.G stopped."
    send_notification \
        "TPot.G" \
        "Background server stopped." \
        "normal"
}

do_restart() {
    echo "🔄 Restarting TPot.G..."
    do_stop
    sleep 1
    do_start
}

do_status() {
    local current_pid
    current_pid=$(get_running_pid || true)

    if [ -n "$current_pid" ]; then
        local health_status="Offline probe"
        if is_healthy; then
            health_status="Healthy & Responsive"
        fi
        echo "✅ TPot.G is running (PID: $current_pid) — $health_status"
        echo "   • Dashboard: http://localhost:$PORT"
        echo "   • Log File:  $LOG_FILE"
        send_notification \
            "TPot.G Status" \
            "Status: Running (PID: $current_pid)\nState: $health_status\nDashboard: http://localhost:$PORT" \
            "normal"
    else
        echo "⭕ TPot.G is stopped."
        send_notification \
            "TPot.G Status" \
            "Status: Stopped (Not Running)" \
            "low"
    fi
}

do_toggle() {
    local current_pid
    current_pid=$(get_running_pid || true)

    if [ -n "$current_pid" ]; then
        do_stop
    else
        do_start
    fi
}

do_open() {
    echo "🌐 Opening Web Dashboard at http://localhost:$PORT..."
    if ! get_running_pid >/dev/null 2>&1; then
        do_start
    fi
    xdg-open "http://localhost:$PORT" 2>/dev/null || true
}

# ------------------------------------------------------------------------------
# Command Dispatch
# ------------------------------------------------------------------------------
case "${1:-start}" in
    start)
        do_start
        ;;
    stop)
        do_stop
        ;;
    restart)
        do_restart
        ;;
    status)
        do_status
        ;;
    toggle)
        do_toggle
        ;;
    open)
        do_open
        ;;
    -h|--help|help)
        echo "Usage: $(basename "$0") [start|stop|restart|status|toggle|open]"
        echo ""
        echo "Commands:"
        echo "  start    Start server manually in background without GUI (default)"
        echo "  stop     Stop running server"
        echo "  restart  Restart background server"
        echo "  status   Check health status and send notification"
        echo "  toggle   Toggle running state (start if stopped, stop if running)"
        echo "  open     Ensure server is running and open browser dashboard"
        ;;
    *)
        echo "Unknown command: $1"
        echo "Usage: $(basename "$0") [start|stop|restart|status|toggle|open]"
        exit 1
        ;;
esac
