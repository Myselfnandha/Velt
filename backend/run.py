#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TPot.G — Unified High-Speed Telegram MTProto Toolkit
Includes Turbo Uploader, FDM HTTP Streaming Proxy, Channel Sniffer, Remote Downloader, Web UI & Tray.
"""

import io
import os
import sys
import time
import signal
import logging
import logging.handlers
import uvicorn
import argparse
import subprocess
import faulthandler
from collections.abc import Mapping
from pathlib import Path

def _ensure_stdio_streams() -> None:
    """Attach safe writable streams when stdout/stderr are missing on windowed builds."""
    for stream_name in ("stdout", "stderr"):
        if getattr(sys, stream_name, None) is not None:
            continue
        # prefer devnull over StringIO so long-running gui sessions don't leak memory
        try:
            stream = open(os.devnull, "w", encoding="utf-8", errors="replace")
        except OSError:
            stream = io.StringIO()
        setattr(sys, stream_name, stream)


def _stdio_supports_colors() -> bool:
    """Return True only when stdout and stderr are both real TTYs."""
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is None or not hasattr(stream, "isatty"):
            return False
        try:
            if not stream.isatty():
                return False
        except Exception:
            return False
    return True


_ensure_stdio_streams()

for _stream_name in ("stdout", "stderr"):
    _stream = getattr(sys, _stream_name, None)
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

try:
    faulthandler.register(signal.SIGUSR1, all_threads=True)
except Exception:
    pass

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.config import HOST, PORT, DATA_DIR, BACKEND_DIR, ROOT_DIR
from app.services.tray_service import start_tray_service, stop_tray_service

PID_FILE = DATA_DIR / "tg_power_suite.pid"
LOG_FILE = DATA_DIR / "tg_power_suite.log"

class EndpointFilter(logging.Filter):
    """Silences routine UI background polling pings from cluttering terminal logs."""
    SILENT_PATHS = (
        "/api/governor/status",
        "/api/auth/status",
        "/api/auth/secondary/status",
        "/api/auth/qr/status",
        "/api/auth/secondary/qr/status",
        "/api/history",
        "/api/system/network",
        "/socket.io/",
    )

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return not any(path in msg for path in self.SILENT_PATHS)

def setup_file_logging():
    _ensure_stdio_streams()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] [%(name)s] %(message)s")

    has_file = any(isinstance(h, logging.handlers.RotatingFileHandler) for h in root_logger.handlers)
    has_stream = any(isinstance(h, logging.StreamHandler) and not isinstance(h, logging.handlers.RotatingFileHandler) for h in root_logger.handlers)

    if not has_file:
        file_handler = logging.handlers.RotatingFileHandler(
            str(LOG_FILE),
            maxBytes=10 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8"
        )
        file_handler.setFormatter(fmt)
        root_logger.addHandler(file_handler)

    if not has_stream:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(fmt)
        root_logger.addHandler(console_handler)

    logging.getLogger("uvicorn.access").addFilter(EndpointFilter())
    logging.getLogger("telethon.network").setLevel(logging.ERROR)

def is_pid_alive(pid: int) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False

        # zombies still respond to kill(0), so double-check /proc state on linux
        proc_status = Path(f"/proc/{pid}/status")
        if proc_status.exists():
            try:
                for line in proc_status.read_text().splitlines():
                    if line.startswith("State:"):
                        if "Z" in line or "zombie" in line.lower():
                            return False
                        break
            except Exception:
                pass
        return True
    else:
        try:
            import psutil
            if not psutil.pid_exists(pid):
                return False
            p = psutil.Process(pid)
            return p.status() != psutil.STATUS_ZOMBIE
        except Exception:
            return False

def get_running_pid():
    if PID_FILE.exists():
        try:
            pid = int(PID_FILE.read_text().strip())
            if pid > 0 and is_pid_alive(pid):
                return pid
        except (ValueError, OSError, ProcessLookupError):
            pass
        except Exception:
            pass

    if sys.platform != "win32":
        try:
            res = subprocess.run(
                ["systemctl", "--user", "show", "--property", "MainPID", "--value", "tg-power-suite.service"],
                capture_output=True,
                text=True
            )
            val = res.stdout.strip()
            if val and val.isdigit():
                spid = int(val)
                if spid > 0 and is_pid_alive(spid):
                    return spid
        except Exception:
            pass
    return None

def acquire_pid_lock():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    pid = get_running_pid()
    if pid and pid != os.getpid():
        import socket
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(0.5)
        is_port_bound = sock.connect_ex(("127.0.0.1", PORT)) == 0
        sock.close()
        # ignore stale pid files when nothing is actually listening on the port
        if not is_port_bound:
            try:
                PID_FILE.unlink(missing_ok=True)
            except Exception:
                pass
        else:
            return False, pid
    try:
        PID_FILE.write_text(str(os.getpid()))
        return True, os.getpid()
    except Exception:
        return True, os.getpid()

def release_pid_lock():
    try:
        if PID_FILE.exists():
            if PID_FILE.read_text().strip() == str(os.getpid()):
                PID_FILE.unlink(missing_ok=True)
    except Exception:
        pass

def cli_status():
    pid = get_running_pid()
    if pid:
        print(f"\n  ✅ TPot.G is RUNNING (PID: {pid})")
        print(f"  • Web Dashboard : http://localhost:{PORT}")
        print(f"  • Log File      : {LOG_FILE}\n")
    else:
        if sys.platform != "win32":
            res = subprocess.run(["systemctl", "--user", "is-active", "tg-power-suite.service"], capture_output=True, text=True)
            if res.stdout.strip() == "active":
                print(f"\n  ✅ TPot.G is RUNNING via systemd")
                print(f"  • Web Dashboard : http://localhost:{PORT}\n")
                return
        print("\n  ⭕ TPot.G is NOT running.\n")

def _terminate_matching_repo_processes():
    """Stop orphaned server/rust sidecar processes owned by this workspace without matching wrapper shells."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/IM", "tg-rust-core.exe"], capture_output=True)
        return

    my_pid = os.getpid()
    parent_pid = os.getppid()
    this_script = Path(__file__).resolve()
    root_str = str(ROOT_DIR.resolve())
    proc_root = Path("/proc")
    if not proc_root.exists():
        return

    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid in (my_pid, parent_pid):
            continue
        try:
            raw_cmd = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        if not raw_cmd:
            continue
        args = [part.decode("utf-8", errors="ignore") for part in raw_cmd.split(b"\x00") if part]
        if not args:
            continue

        exe_name = Path(args[0]).name
        is_rust_sidecar = exe_name == "tg-rust-core" and (
            root_str in args[0] or args[0] == "/usr/local/bin/tg-rust-core"
        )
        is_server_worker = False
        if exe_name.startswith("python") and len(args) >= 2:
            try:
                arg_script = Path(args[1]).resolve()
            except OSError:
                arg_script = None
            if arg_script == this_script and not any(
                sub in args[2:] for sub in ("stop", "status", "logs")
            ):
                is_server_worker = True

        if not (is_rust_sidecar or is_server_worker):
            continue

        try:
            os.kill(pid, signal.SIGTERM)
            for _ in range(10):
                time.sleep(0.1)
                if not is_pid_alive(pid):
                    break
            if is_pid_alive(pid):
                os.kill(pid, signal.SIGKILL)
        except Exception:
            pass


def cli_stop():
    if sys.platform != "win32" and os.environ.get("TG_TEST_MODE") != "1":
        subprocess.run(["systemctl", "--user", "stop", "tg-power-suite.service", "tg-rust-core.service"], capture_output=True)

    pid = get_running_pid()
    if pid:
        print(f"  🛑 Stopping TPot.G (PID: {pid})...")
        try:
            if sys.platform != "win32":
                os.kill(pid, signal.SIGTERM)
            else:
                subprocess.run(["taskkill", "/PID", str(pid)], capture_output=True)
            stopped = False
            for _ in range(12):
                time.sleep(0.5)
                if not is_pid_alive(pid):
                    stopped = True
                    break
            if not stopped and is_pid_alive(pid):
                if sys.platform != "win32":
                    os.kill(pid, signal.SIGKILL)
                else:
                    subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
        except Exception as e:
            print(f"  ❌ Error stopping process: {e}\n")

    _terminate_matching_repo_processes()

    try:
        PID_FILE.unlink(missing_ok=True)
    except Exception:
        pass

    print("  ✅ Successfully stopped.\n")

def should_enable_tray(
    argv: list[str] | None = None,
    env: Mapping[str, str] | None = None,
    platform: str | None = None,
) -> bool:
    """Enable desktop tray by default when a GUI display is available, unless disabled."""
    args_list = sys.argv[1:] if argv is None else argv
    env_map = os.environ if env is None else env
    plat = sys.platform if platform is None else platform

    if "--no-tray" in args_list:
        return False
    if "--tray" in args_list:
        return True

    raw = env_map.get("ENABLE_TRAY", "").strip().lower()
    if raw in ("0", "false", "no", "off"):
        return False
    if raw in ("1", "true", "yes", "on"):
        return True

    if env_map.get("TG_TEST_MODE") == "1":
        return False

    if plat in ("win32", "darwin"):
        return True

    return bool(env_map.get("DISPLAY") or env_map.get("WAYLAND_DISPLAY"))


def cli_restart(enable_tray: bool | None = None, daemon: bool = True):
    print("  🔄 Restarting TPot.G...")
    if enable_tray is None:
        enable_tray = should_enable_tray()
    cli_stop()
    time.sleep(1)
    if daemon:
        cmd = [sys.executable, str(Path(__file__).resolve()), "start", "--daemon"]
        cmd.append("--tray" if enable_tray else "--no-tray")
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        print("  🚀 TPot.G restarted in background.\n")
    else:
        run_server(enable_tray=enable_tray)

def cli_logs(follow: bool = False, lines: int = 50):
    if LOG_FILE.exists():
        if follow and sys.platform != "win32":
            try:
                subprocess.run(["tail", "-n", str(lines), "-f", str(LOG_FILE)])
            except KeyboardInterrupt:
                pass
        else:
            content = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
            for l in content[-lines:]:
                print(l)
    elif sys.platform != "win32":
        cmd = ["journalctl", "--user", "-u", "tg-power-suite.service", "-n", str(lines), "--no-pager"]
        if follow:
            cmd.append("-f")
        try:
            subprocess.run(cmd)
        except KeyboardInterrupt:
            pass
    else:
        print("  ⭕ No log file found.")

def run_server(enable_tray: bool | None = None):
    if enable_tray is None:
        enable_tray = should_enable_tray()

    ok, active_pid = acquire_pid_lock()
    if not ok:
        print(f"\n❌ Error: TPot.G is already running with PID {active_pid}!")
        sys.exit(1)

    setup_file_logging()

    tray_started = start_tray_service(port=PORT) if enable_tray else False
    tray_status = "Enabled" if tray_started else ("Unavailable" if enable_tray else "Disabled")

    print("\n" + "=" * 60)
    print("  🚀 TPot.G — Starting High-Speed Server")
    print("=" * 60)
    print(f"  • Web UI Dashboard : http://localhost:{PORT}")
    print(f"  • Host / Port      : {HOST}:{PORT}")
    print(f"  • Desktop Tray     : {tray_status}")
    print(f"  • PID File         : {PID_FILE}")
    print("=" * 60 + "\n")

    if os.getenv("TG_TEST_MODE") != "1":
        try:
            from alembic.config import Config
            from alembic import command
            from app.db.session import DATABASE_URL
            alembic_ini = ROOT_DIR / "alembic.ini"
            if alembic_ini.exists():
                cfg = Config(str(alembic_ini))
                cfg.set_main_option("sqlalchemy.url", DATABASE_URL)
                command.upgrade(cfg, "head")
                print("  🗄️  Alembic database migrations applied to head.")
        except Exception as e:
            print(f"  ⚠️  Alembic migration notice: {e}")

    try:
        _ensure_stdio_streams()
        uvicorn.run(
            "app.main:socket_app",
            host=HOST,
            port=PORT,
            log_level="info",
            access_log=True,
            reload=False,
            use_colors=_stdio_supports_colors(),
        )
    finally:
        if tray_started:
            stop_tray_service()
        release_pid_lock()

def main():
    parser = argparse.ArgumentParser(description="TPot.G CLI")
    parser.add_argument("--foreground", action="store_true", help="Run in foreground")
    parser.add_argument("--tray", action="store_true", help="Enable system tray icon")
    parser.add_argument("--no-tray", action="store_true", help="Disable system tray icon")
    subparsers = parser.add_subparsers(dest="command")

    p_start = subparsers.add_parser("start", help="Start TPot.G server")
    p_start.add_argument("--tray", action="store_true", help="Enable system tray icon")
    p_start.add_argument("--no-tray", action="store_true", help="Disable system tray icon")
    p_start.add_argument("--daemon", action="store_true", help="Run detached in background")
    p_start.add_argument("--foreground", action="store_true", help="Run in foreground")

    subparsers.add_parser("stop", help="Stop running TPot.G server")

    p_restart = subparsers.add_parser("restart", help="Restart TPot.G server")
    p_restart.add_argument("--tray", action="store_true", help="Enable system tray icon")
    p_restart.add_argument("--no-tray", action="store_true", help="Disable system tray icon")
    p_restart.add_argument("--daemon", action="store_true", default=True, help="Run detached in background")

    subparsers.add_parser("status", help="Check running status")

    p_logs = subparsers.add_parser("logs", help="View application logs")
    p_logs.add_argument("-f", "--follow", action="store_true", help="Follow live logs")
    p_logs.add_argument("-n", "--lines", type=int, default=50, help="Number of lines")

    args, unknown = parser.parse_known_args()

    if args.command == "stop":
        cli_stop()
    elif args.command == "restart":
        tray_flag = should_enable_tray()
        cli_restart(enable_tray=tray_flag, daemon=True)
    elif args.command == "status":
        cli_status()
    elif args.command == "logs":
        cli_logs(follow=args.follow, lines=args.lines)
    elif args.command == "start" or args.command is None:
        tray_flag = should_enable_tray()
        foreground_flag = getattr(args, "foreground", False) or ("--foreground" in sys.argv)
        daemon_flag = (getattr(args, "daemon", False) or ("--daemon" in sys.argv)) and not foreground_flag

        if daemon_flag:
            cmd = [sys.executable, str(Path(__file__).resolve())]
            cmd.append("--tray" if tray_flag else "--no-tray")
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            print("  🚀 TPot.G started in background.")
            return

        run_server(enable_tray=tray_flag)
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
