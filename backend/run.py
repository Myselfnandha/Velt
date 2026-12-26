#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TPot.G — Unified High-Speed Telegram MTProto Toolkit
Includes Turbo Uploader, FDM HTTP Streaming Proxy, Channel Sniffer, Remote Downloader, Web UI & Tray.
"""

import io
import os
import sys
import json
import time
import atexit
import socket
import signal
import logging
import logging.handlers
import uvicorn
import argparse
import threading
import subprocess
import webbrowser
import faulthandler
import urllib.error
import urllib.request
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

from app.config import HOST, PORT, DATA_DIR, ROOT_DIR
from app.services.tray_service import start_tray_service, stop_tray_service

PID_FILE = DATA_DIR / "tg_power_suite.pid"
INSTANCE_META_FILE = DATA_DIR / "tg_power_suite.instance.json"
LOG_FILE = DATA_DIR / "tg_power_suite.log"

logger = logging.getLogger("tpotg.launch")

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

def _atomic_write_text(path: Path, text: str) -> None:
    """Atomically write UTF-8 text via temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{time.monotonic_ns()}.tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
        raise


def _read_instance_meta() -> dict | None:
    try:
        if INSTANCE_META_FILE.exists():
            data = json.loads(INSTANCE_META_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return None


def _is_port_bound(port: int | None = None, timeout: float = 0.5) -> bool:
    eff_port = PORT if port is None else int(port)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        return sock.connect_ex(("127.0.0.1", eff_port)) == 0
    except OSError:
        return False
    finally:
        sock.close()


def get_dashboard_url(port: int | None = None) -> str:
    eff_port = PORT if port is None else int(port)
    return f"http://localhost:{eff_port}"


def probe_instance_health(port: int | None = None, timeout: float = 2.0) -> tuple[bool, str]:
    """Probe the local server health endpoint and return (is_healthy, reason)."""
    eff_port = PORT if port is None else int(port)
    url = f"http://127.0.0.1:{eff_port}/api/system/health"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", None)
            if status is None:
                status = resp.getcode()
            if status != 200:
                return False, f"HTTP {status}"
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                return False, "invalid JSON from health endpoint"
            if isinstance(payload, dict) and payload.get("status") == "ok":
                return True, "ok"
            return False, f"unexpected health payload: {payload!r}"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except Exception as e:
        return False, str(e) or e.__class__.__name__


def cleanup_stale_pid_files() -> None:
    for path in (PID_FILE, INSTANCE_META_FILE):
        try:
            path.unlink(missing_ok=True)
        except Exception:
            pass


def terminate_process(pid: int, graceful_timeout: float = 4.0) -> bool:
    """Gracefully terminate a process, escalating to force kill if it does not exit."""
    if not isinstance(pid, int) or pid <= 0 or pid == os.getpid():
        return False
    if not is_pid_alive(pid):
        return True

    try:
        if sys.platform != "win32":
            os.kill(pid, signal.SIGTERM)
        else:
            subprocess.run(["taskkill", "/PID", str(pid)], capture_output=True)
    except ProcessLookupError:
        return True
    except Exception as e:
        logger.warning(f"Failed sending graceful terminate to PID {pid}: {e}")

    deadline = time.monotonic() + max(0.2, graceful_timeout)
    while time.monotonic() < deadline:
        if not is_pid_alive(pid):
            return True
        time.sleep(0.2)

    try:
        if sys.platform != "win32":
            os.kill(pid, signal.SIGKILL)
        else:
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    except ProcessLookupError:
        return True
    except Exception as e:
        logger.warning(f"Failed force-killing PID {pid}: {e}")

    kill_deadline = time.monotonic() + 1.5
    while time.monotonic() < kill_deadline:
        if not is_pid_alive(pid):
            return True
        time.sleep(0.1)
    return not is_pid_alive(pid)


def _wait_for_port_release(port: int, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + max(0.1, timeout)
    while time.monotonic() < deadline:
        if not _is_port_bound(port=port, timeout=0.25):
            return True
        time.sleep(0.2)
    return not _is_port_bound(port=port, timeout=0.25)


def acquire_pid_lock():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    pid = get_running_pid()
    if pid and pid != os.getpid():
        is_port_bound = _is_port_bound(PORT, timeout=0.5)
        # ignore stale pid files when nothing is actually listening on the port
        if not is_port_bound:
            cleanup_stale_pid_files()
        else:
            return False, pid
    try:
        my_pid = os.getpid()
        _atomic_write_text(PID_FILE, str(my_pid))
        meta = {
            "pid": my_pid,
            "host": HOST,
            "port": PORT,
            "started_at": time.time(),
        }
        _atomic_write_text(INSTANCE_META_FILE, json.dumps(meta))
        return True, my_pid
    except Exception:
        return True, os.getpid()

def release_pid_lock():
    my_pid = os.getpid()
    try:
        if PID_FILE.exists():
            if PID_FILE.read_text(encoding="utf-8", errors="replace").strip() == str(my_pid):
                PID_FILE.unlink(missing_ok=True)
    except Exception:
        pass
    try:
        if INSTANCE_META_FILE.exists():
            meta = _read_instance_meta()
            if meta is None or meta.get("pid") == my_pid:
                INSTANCE_META_FILE.unlink(missing_ok=True)
    except Exception:
        pass


def open_dashboard_browser(url: str) -> bool:
    try:
        return bool(webbrowser.open(url, new=2))
    except Exception as e:
        logger.warning(f"Could not open browser for {url}: {e}")
        return False


def should_open_browser(
    argv: list[str] | None = None,
    env: Mapping[str, str] | None = None,
    platform: str | None = None,
) -> bool:
    """Open the web dashboard in the default browser on GUI launches unless disabled."""
    args_list = sys.argv[1:] if argv is None else argv
    env_map = os.environ if env is None else env
    plat = sys.platform if platform is None else platform

    if "--no-browser" in args_list:
        return False
    if "--open-browser" in args_list or "--browser" in args_list:
        return True

    for key in ("AUTO_OPEN_BROWSER", "OPEN_BROWSER"):
        raw = env_map.get(key, "").strip().lower()
        if raw in ("0", "false", "no", "off"):
            return False
        if raw in ("1", "true", "yes", "on"):
            return True

    if env_map.get("TG_TEST_MODE") == "1":
        return False

    if env_map.get("CI", "").strip().lower() in ("1", "true", "yes"):
        return False

    if plat in ("win32", "darwin"):
        return True

    return bool(env_map.get("DISPLAY") or env_map.get("WAYLAND_DISPLAY"))


def wait_for_health_and_open_browser(
    url: str,
    port: int | None = None,
    timeout: float = 30.0,
    interval: float = 0.35,
    stop_event: threading.Event | None = None,
) -> bool:
    """Poll the local health endpoint until ready, then open the dashboard URL."""
    eff_port = PORT if port is None else int(port)
    deadline = time.monotonic() + max(0.1, timeout)
    while time.monotonic() < deadline:
        if stop_event is not None and stop_event.is_set():
            return False
        healthy, _ = probe_instance_health(port=eff_port, timeout=1.5)
        if healthy:
            if stop_event is not None and stop_event.is_set():
                return False
            return open_dashboard_browser(url)
        if stop_event is not None:
            if stop_event.wait(interval):
                return False
        else:
            time.sleep(interval)
    logger.warning(f"Dashboard auto-open timed out waiting for health on port {eff_port}.")
    return False


def ensure_single_instance_or_restart(
    port: int | None = None,
    open_browser: bool = False,
) -> tuple[bool, int]:
    """Ensure only one healthy server instance runs; restart unhealthy/stale instances cleanly."""
    eff_port = PORT if port is None else int(port)
    dashboard_url = get_dashboard_url(eff_port)
    existing_pid = get_running_pid()
    if existing_pid == os.getpid():
        existing_pid = None

    if existing_pid:
        healthy, reason = probe_instance_health(port=eff_port, timeout=2.0)
        if healthy:
            msg = f"TPot.G is already running and healthy (PID: {existing_pid}) at {dashboard_url}."
            logger.info(msg)
            print(f"\n  ✅ {msg}")
            if open_browser:
                print(f"  🌐 Opening web dashboard: {dashboard_url}")
                open_dashboard_browser(dashboard_url)
            print()
            return False, existing_pid

        warn = f"Existing TPot.G instance (PID: {existing_pid}) is unhealthy ({reason}); terminating and restarting fresh."
        logger.warning(warn)
        print(f"\n  ⚠️  {warn}")
        terminate_process(existing_pid)
        _terminate_matching_repo_processes()
        cleanup_stale_pid_files()
        _wait_for_port_release(eff_port, timeout=3.0)
    elif _is_port_bound(eff_port, timeout=0.5):
        healthy, reason = probe_instance_health(port=eff_port, timeout=2.0)
        if healthy:
            msg = f"TPot.G is already running and healthy at {dashboard_url}."
            logger.info(msg)
            print(f"\n  ✅ {msg}")
            if open_browser:
                print(f"  🌐 Opening web dashboard: {dashboard_url}")
                open_dashboard_browser(dashboard_url)
            print()
            return False, 0

        warn = f"Port {eff_port} is bound but health check failed ({reason}); cleaning up stale processes and restarting fresh."
        logger.warning(warn)
        print(f"\n  ⚠️  {warn}")
        _terminate_matching_repo_processes()
        cleanup_stale_pid_files()
        _wait_for_port_release(eff_port, timeout=3.0)

    return acquire_pid_lock()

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
                print("\n  ✅ TPot.G is RUNNING via systemd")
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

    cleanup_stale_pid_files()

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

def run_server(enable_tray: bool | None = None, open_browser: bool | None = None):
    if enable_tray is None:
        enable_tray = should_enable_tray()
    if open_browser is None:
        open_browser = should_open_browser()

    setup_file_logging()

    if os.getenv("TG_TEST_MODE") == "1":
        ok, active_pid = acquire_pid_lock()
    else:
        ok, active_pid = ensure_single_instance_or_restart(port=PORT, open_browser=open_browser)

    if not ok:
        if os.getenv("TG_TEST_MODE") == "1":
            print(f"\n❌ Error: TPot.G is already running with PID {active_pid}!")
            sys.exit(1)
        # healthy existing instance was detected and dashboard opened if enabled
        sys.exit(0)

    atexit.register(release_pid_lock)

    dashboard_url = get_dashboard_url(PORT)
    tray_started = start_tray_service(port=PORT) if enable_tray else False
    tray_status = "Enabled" if tray_started else ("Unavailable" if enable_tray else "Disabled")

    print("\n" + "=" * 60)
    print("  🚀 TPot.G — Starting High-Speed Server")
    print("=" * 60)
    print(f"  • Web UI Dashboard : {dashboard_url}")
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

    browser_stop = threading.Event()
    if open_browser:
        browser_thread = threading.Thread(
            target=wait_for_health_and_open_browser,
            kwargs={
                "url": dashboard_url,
                "port": PORT,
                "timeout": 30.0,
                "interval": 0.35,
                "stop_event": browser_stop,
            },
            name="tpotg-browser-opener",
            daemon=True,
        )
        browser_thread.start()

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
        browser_stop.set()
        if tray_started:
            stop_tray_service()
        release_pid_lock()
        try:
            atexit.unregister(release_pid_lock)
        except Exception:
            pass

def main():
    parser = argparse.ArgumentParser(description="TPot.G CLI")
    parser.add_argument("--foreground", action="store_true", help="Run in foreground")
    parser.add_argument("--tray", action="store_true", help="Enable system tray icon")
    parser.add_argument("--no-tray", action="store_true", help="Disable system tray icon")
    parser.add_argument("--open-browser", action="store_true", help="Auto-open web dashboard on launch")
    parser.add_argument("--no-browser", action="store_true", help="Disable auto-opening web dashboard on launch")
    subparsers = parser.add_subparsers(dest="command")

    p_start = subparsers.add_parser("start", help="Start TPot.G server")
    p_start.add_argument("--tray", action="store_true", help="Enable system tray icon")
    p_start.add_argument("--no-tray", action="store_true", help="Disable system tray icon")
    p_start.add_argument("--open-browser", action="store_true", help="Auto-open web dashboard on launch")
    p_start.add_argument("--no-browser", action="store_true", help="Disable auto-opening web dashboard on launch")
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
        browser_flag = should_open_browser()
        foreground_flag = getattr(args, "foreground", False) or ("--foreground" in sys.argv)
        daemon_flag = (getattr(args, "daemon", False) or ("--daemon" in sys.argv)) and not foreground_flag

        if daemon_flag:
            cmd = [sys.executable, str(Path(__file__).resolve())]
            cmd.append("--tray" if tray_flag else "--no-tray")
            cmd.append("--open-browser" if browser_flag else "--no-browser")
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            print("  🚀 TPot.G started in background.")
            return

        run_server(enable_tray=tray_flag, open_browser=browser_flag)
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
