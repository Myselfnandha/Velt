import asyncio
import logging
import os
import shutil
import signal
import subprocess
import sys
import threading
import webbrowser
from typing import Optional
from PIL import Image, ImageDraw
from app.config import ASSETS_DIR, PORT

logger = logging.getLogger("tray_service")

_tray_icon = None
_tray_thread = None
_main_loop: Optional[asyncio.AbstractEventLoop] = None


def set_tray_event_loop(loop: Optional[asyncio.AbstractEventLoop]) -> None:
    """Register the main asyncio event loop so tray actions can dispatch async tasks."""
    global _main_loop
    _main_loop = loop


def _is_systemd_service() -> bool:
    return sys.platform != "win32" and bool(os.environ.get("INVOCATION_ID"))


def _notify(title: str, message: str) -> None:
    if sys.platform != "win32" and shutil.which("notify-send"):
        try:
            subprocess.Popen(
                ["notify-send", "-a", "Velt", title, message],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception:
            pass


def _clean_browser_env() -> dict[str, str]:
    """Strip in-process GTK/loader overrides so child browsers don't crash on startup."""
    env = dict(os.environ)
    for key in ("LD_PRELOAD", "GTK_PATH", "GTK2_RC_FILES", "GIO_MODULE_DIR"):
        env.pop(key, None)
    return env


def _spawn_browser_cmd(cmd: list[str], env: Optional[dict[str, str]] = None) -> bool:
    try:
        subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env or _clean_browser_env(),
            start_new_session=True,
        )
        return True
    except Exception as exc:
        logger.warning(f"Browser launch failed ({cmd[0]}): {exc}")
        return False


_BROWSER_SPECS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("chrome",), ("google-chrome-stable", "google-chrome", "com.google.Chrome")),
    (("chromium", "chromium-browser"), ("chromium", "chromium-browser", "org.chromium.Chromium")),
    (("brave", "brave-browser"), ("brave-browser", "brave", "com.brave.Browser")),
    (("msedge", "microsoft-edge"), ("microsoft-edge-stable", "microsoft-edge", "com.microsoft.Edge")),
    (("vivaldi-bin", "vivaldi"), ("vivaldi-stable", "vivaldi")),
    (("opera",), ("opera",)),
    (("zen-bin", "zen", "zen-browser"), ("zen-browser", "zen", "app.zen_browser.zen")),
    (("librewolf",), ("librewolf", "io.gitlab.librewolf-community")),
    (("floorp",), ("floorp", "one.ablaze.floorp")),
    (("waterfox",), ("waterfox",)),
    (("firefox", "firefox-bin"), ("firefox", "org.mozilla.firefox")),
    (("firefox-developer-edition",), ("firefox-developer-edition",)),
    (("epiphany",), ("epiphany",)),
    (("falkon",), ("falkon",)),
    (("midori",), ("midori",)),
)


def _running_process_names() -> set[str]:
    """Return lowercase process/executable basenames currently running for this user."""
    names: set[str] = set()
    proc_root = "/proc"
    if os.path.isdir(proc_root):
        try:
            uid = os.getuid() if hasattr(os, "getuid") else None
            for entry in os.listdir(proc_root):
                if not entry.isdigit():
                    continue
                pdir = os.path.join(proc_root, entry)
                try:
                    if uid is not None and os.stat(pdir).st_uid != uid:
                        continue
                    with open(os.path.join(pdir, "comm"), "r", encoding="utf-8", errors="ignore") as f:
                        comm = f.read().strip().lower()
                        if comm:
                            names.add(comm)
                    exe = os.readlink(os.path.join(pdir, "exe"))
                    if exe:
                        names.add(os.path.basename(exe).lower())
                except Exception:
                    continue
            return names
        except Exception:
            pass
    return names


def _is_process_running(proc_name: str) -> bool:
    target = proc_name.lower()
    if target in _running_process_names() or target[:15] in _running_process_names():
        return True
    if shutil.which("pgrep"):
        try:
            res = subprocess.run(
                ["pgrep", "-x", proc_name[:15]],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1.0,
            )
            return res.returncode == 0
        except Exception:
            return False
    return False


def _open_url_nonblocking(url: str) -> None:
    """Open URL in the user's default desktop browser without blocking the tray loop."""
    if sys.platform != "win32":
        clean_env = _clean_browser_env()

        # 1. Respect explicit BROWSER env var if configured
        browser_env = os.environ.get("BROWSER", "").strip()
        if browser_env:
            browser_bin = shutil.which(browser_env)
            if browser_bin and _spawn_browser_cmd([browser_bin, url], clean_env):
                return

        # 2. Prefer an already-running browser so tabs open in the user's active session
        running = _running_process_names()
        for proc_names, binaries in _BROWSER_SPECS:
            if any(p in running or p[:15] in running or _is_process_running(p) for p in proc_names):
                for bin_name in binaries:
                    resolved = shutil.which(bin_name)
                    if resolved and _spawn_browser_cmd([resolved, url], clean_env):
                        return

        # 3. Direct browser binary fallback (avoids XFCE exo-open I/O error and Firefox/GTK crash)
        for _, binaries in _BROWSER_SPECS:
            for candidate in binaries:
                resolved = shutil.which(candidate)
                if resolved and _spawn_browser_cmd([resolved, url], clean_env):
                    return

        # 4. gtk-launch with concrete default-web-browser .desktop (skipping broken xfce4-web-browser)
        if shutil.which("xdg-settings") and shutil.which("gtk-launch"):
            try:
                desktop_id = subprocess.check_output(
                    ["xdg-settings", "get", "default-web-browser"],
                    stderr=subprocess.DEVNULL,
                    text=True,
                    timeout=1.5,
                ).strip()
                if desktop_id and desktop_id.endswith(".desktop") and desktop_id != "xfce4-web-browser.desktop":
                    if _spawn_browser_cmd(["gtk-launch", desktop_id, url], clean_env):
                        return
            except Exception as exc:
                logger.debug(f"gtk-launch default browser lookup skipped: {exc}")

        if shutil.which("xdg-open") and _spawn_browser_cmd(["xdg-open", url], clean_env):
            return

    threading.Thread(target=lambda: webbrowser.open(url), daemon=True).start()


def _copy_text_to_clipboard(text: str) -> bool:
    """Copy text using available OS clipboard utility without blocking."""
    candidates: list[list[str]] = []
    if sys.platform == "darwin":
        candidates.append(["pbcopy"])
    elif sys.platform == "win32":
        candidates.append(["clip"])
    else:
        if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
            candidates.append(["wl-copy"])
        if shutil.which("xclip"):
            candidates.append(["xclip", "-selection", "clipboard"])
        if shutil.which("xsel"):
            candidates.append(["xsel", "--clipboard", "--input"])

    for cmd in candidates:
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            proc.communicate(input=text.encode("utf-8"), timeout=2.0)
            if proc.returncode == 0:
                return True
        except Exception:
            continue
    return False


def _create_fallback_icon_image(size: int = 128) -> Image.Image:
    """Create a high quality procedural tray icon if asset is not found."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((4, 4, size - 4, size - 4), fill="#6c5ce7", outline="#00cec9", width=max(2, size // 32))
    draw.rectangle((size * 0.25, size * 0.25, size * 0.75, size * 0.38), fill="#ffffff")
    draw.rectangle((size * 0.44, size * 0.35, size * 0.56, size * 0.75), fill="#ffffff")
    return img


def get_tray_icon_image() -> Image.Image:
    """Loads tray icon image from assets or creates procedural fallback."""
    icon_paths = [
        ASSETS_DIR / "tg-power-suite.png",
        ASSETS_DIR / "icon-192.png",
        ASSETS_DIR / "tray_icon.png",
        ASSETS_DIR / "tg-fdm-proxy.png",
    ]
    for p in icon_paths:
        if p.exists():
            try:
                return Image.open(str(p)).convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
            except Exception:
                pass
    return _create_fallback_icon_image(64)


def _schedule_series_scan() -> None:
    if _main_loop is None or _main_loop.is_closed():
        _notify("Velt", "Server loop is still starting up.")
        return

    async def _run_scan():
        try:
            from app.services.series_tracker import series_tracker
            res = await series_tracker.scan_now()
            matched = int(res.get("matched", 0) or 0)
            chats = int(res.get("scanned_chats", 0) or 0)
            _notify(
                "Series Scan Complete",
                f"Matched {matched} episode(s) across {chats} chat(s)." if matched else f"Scanned {chats} chat(s). No new episodes.",
            )
        except Exception as exc:
            logger.warning(f"Tray series scan failed: {exc}")
            _notify("Series Scan Failed", str(exc))

    _notify("Velt", "Scanning Telegram for tracked series...")
    asyncio.run_coroutine_threadsafe(_run_scan(), _main_loop)


def _pause_uploads() -> None:
    try:
        from app.services.upload_queue import queue_manager
        count = queue_manager.pause_all_tasks()
        _notify("Uploads Paused", f"Paused {count} queued/active upload(s)." if count else "No active uploads to pause.")
    except Exception as exc:
        logger.warning(f"Tray pause uploads failed: {exc}")


def _resume_uploads() -> None:
    try:
        from app.services.upload_queue import queue_manager
        count = queue_manager.resume_all_tasks()
        _notify("Uploads Resumed", f"Resumed {count} upload(s)." if count else "No paused uploads to resume.")
    except Exception as exc:
        logger.warning(f"Tray resume uploads failed: {exc}")


def _restart_server() -> None:
    _notify("Velt", "Restarting server...")
    if _is_systemd_service() and shutil.which("systemctl"):
        subprocess.Popen(
            ["systemctl", "--user", "restart", "tg-power-suite.service"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return
    os.kill(os.getpid(), signal.SIGTERM if sys.platform != "win32" else signal.SIGINT)


def _quit_server(icon) -> None:
    logger.info("Tray quit server triggered.")
    try:
        icon.stop()
    except Exception:
        pass
    if _is_systemd_service() and shutil.which("systemctl"):
        subprocess.Popen(
            ["systemctl", "--user", "stop", "tg-power-suite.service"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return
    os.kill(os.getpid(), signal.SIGTERM if sys.platform != "win32" else signal.SIGINT)


def start_tray_service(port: int = PORT) -> bool:
    """Starts the system tray icon in a daemon thread."""
    global _tray_icon, _tray_thread
    try:
        import pystray

        base_url = f"http://127.0.0.1:{port}"

        def open_tab(tab: str):
            return lambda icon, item: _open_url_nonblocking(f"{base_url}/?tab={tab}")

        def on_copy_url(icon, item):
            if _copy_text_to_clipboard(base_url):
                _notify("Velt", f"Copied {base_url} to clipboard.")
            else:
                _notify("Velt", f"Local URL: {base_url}")

        def on_hide_tray(icon, item):
            logger.info("Tray icon hidden by user; server continues running.")
            stop_tray_service()

        menu = pystray.Menu(
            pystray.MenuItem(f"Velt • Running (:{port})", None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Open Cinema", open_tab("cinema"), default=True),
            pystray.MenuItem("Open Sniffer", open_tab("sniffer")),
            pystray.MenuItem("Open Uploader", open_tab("uploader")),
            pystray.MenuItem("Open History", open_tab("history")),
            pystray.MenuItem("Settings & Auth", open_tab("settings")),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Scan Series Watchlist", lambda icon, item: _schedule_series_scan()),
            pystray.MenuItem("Pause All Uploads", lambda icon, item: _pause_uploads()),
            pystray.MenuItem("Resume All Uploads", lambda icon, item: _resume_uploads()),
            pystray.MenuItem("Copy Local URL", on_copy_url),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Restart Server", lambda icon, item: _restart_server()),
            pystray.MenuItem("Hide Tray Icon", on_hide_tray),
            pystray.MenuItem("Stop Server & Quit", lambda icon, item: _quit_server(icon)),
        )

        image = get_tray_icon_image()
        _tray_icon = pystray.Icon(
            "tpot_g",
            image,
            f"Velt (:{port})",
            menu,
        )

        def _run():
            try:
                _tray_icon.run()
            except Exception as e:
                logger.warning(f"System tray run error: {e}")

        _tray_thread = threading.Thread(target=_run, daemon=True)
        _tray_thread.start()
        logger.info("System Tray service started.")
        return True
    except Exception as e:
        logger.warning(f"Could not initialize system tray: {e}")
        return False


def stop_tray_service():
    """Stops system tray icon."""
    global _tray_icon
    if _tray_icon:
        try:
            _tray_icon.stop()
        except Exception:
            pass
        _tray_icon = None
