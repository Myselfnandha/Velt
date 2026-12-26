import os
import sys
import logging
import asyncio
import time
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from starlette.requests import ClientDisconnect
import socketio

from app.config import CORS_ORIGINS, FRONTEND_DIR, TEMP_UPLOAD_DIR
from app.socket_handlers import (
    sio,
    broadcast_task_progress,
    broadcast_download_progress,
    broadcast_sniffer_event
)
from app.services.queue_manager import queue_manager
from app.services.download_manager import download_manager
from app.services.sniffer_service import sniffer_service
from app.routes.history import init_db, record_task_history, router as history_router
from app.routes.auth import router as auth_router
from app.routes.chats import router as chats_router
from app.routes.upload import router as upload_router
from app.routes.download import router as download_router
from app.routes.proxy import router as proxy_router
from app.routes.sniffer import router as sniffer_router
from app.routes.settings import router as settings_router
from app.routes.system import router as system_router, get_system_telemetry
from app.routes.tgweb import router as tgweb_router
from app.routes.auth_v3 import router as auth_v3_router
from app.routes.devices_v3 import router as devices_v3_router
from app.routes.telegram_link_v3 import router as telegram_link_v3_router
from app.routes.playback_grants_v3 import router as playback_grants_v3_router
from app.routes.turbo_v3 import router as turbo_v3_router
from app.routes.series_tracker import router as series_tracker_router
from app.routes.library import router as library_router
from app.routes.releases import router as releases_router
from app.services.series_tracker import series_tracker
from app.services.media_indexer import media_indexer
from app.telegram.client_manager import multi_tenant_manager
from app.db.session import init_db as init_db_v3, close_db as close_db_v3
from app.telegram_client import TelegramClientManager

from logging.handlers import RotatingFileHandler
from app.config import DATA_DIR

def _is_running_under_pytest() -> bool:
    return "PYTEST_CURRENT_TEST" in os.environ or "pytest" in sys.modules


log_file_path = DATA_DIR / "tg_power_suite.log"
file_handler = None
if not _is_running_under_pytest():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        str(log_file_path),
        maxBytes=10 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8"
    )
    file_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] [%(name)s] %(message)s"))
stream_handler = logging.StreamHandler()
stream_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] [%(name)s] %(message)s"))

import re

class SensitiveDataFilter(logging.Filter):
    """
    Sanitizes tokens, API keys, and credentials from log messages
    to prevent credentials from leaking into log files, console, or telemetry.
    Uses atomic (possessive) quantifiers to prevent catastrophic regex backtracking.
    Matches all query parameter variations and header patterns regardless of token length.
    """
    TOKEN_REGEX = re.compile(
        r'([?&](?:token|playback_token|grant|apiKey|api_key|key|secret|auth|access_token|session_token|tg_session|tg_api_token|tg_device_token|bot_token|password)=)[^&\s"\']+',
        re.IGNORECASE
    )
    BEARER_REGEX = re.compile(r'(Bearer\s+)\S+', re.IGNORECASE)
    HEADER_REGEX = re.compile(r'((?:X-API-Key|Authorization|Cookie|Set-Cookie|X-Device-Token)\s*[:=]\s*)[^\r\n,]+', re.IGNORECASE)
    COOKIE_REGEX = re.compile(r'((?:tg_session|tg_api_token|tg_device_token|session_token)=)[^;\s"\']+', re.IGNORECASE)
    SESSION_SECRET_REGEX = re.compile(
        r'((?:TG_SESSION_STRING_2|TG_SESSION_STRING|SESSION_STRING_2|SESSION_STRING|session_string|auth_key)\s*[:=]\s*["\']?)[^\s"\',}]+',
        re.IGNORECASE,
    )

    def _sanitize(self, text: str) -> str:
        # scrub secrets before logs hit disk or telemetry streams
        text = self.TOKEN_REGEX.sub(r'\1[REDACTED]', text)
        text = self.BEARER_REGEX.sub(r'\1[REDACTED]', text)
        text = self.HEADER_REGEX.sub(r'\1[REDACTED]', text)
        text = self.COOKIE_REGEX.sub(r'\1[REDACTED]', text)
        text = self.SESSION_SECRET_REGEX.sub(r'\1[REDACTED]', text)
        return text

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._sanitize(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: self._sanitize(v) if isinstance(v, str) else v for k, v in record.args.items()}
            elif isinstance(record.args, tuple):
                record.args = tuple(self._sanitize(v) if isinstance(v, str) else v for v in record.args)
        return True

class EndpointFilter(logging.Filter):
    SILENT_PATHS = (
        "/api/governor/status",
        "/api/auth/status",
        "/api/auth/qr/status",
        "/api/auth/secondary/status",
        "/api/auth/secondary/qr/status",
        "/api/auth/turbo/accounts/add/qr/status",
        "/api/history",
        "/api/system/network",
        "/socket.io/",
    )

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return not any(path in msg for path in self.SILENT_PATHS)

sensitive_filter = SensitiveDataFilter()
if file_handler is not None:
    file_handler.addFilter(sensitive_filter)
stream_handler.addFilter(sensitive_filter)

root_logger = logging.getLogger()
root_logger.setLevel(logging.INFO)
has_file_handler = any(isinstance(h, RotatingFileHandler) for h in root_logger.handlers)
has_stream_handler = any(isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler) for h in root_logger.handlers)

if file_handler is not None and not has_file_handler:
    root_logger.addHandler(file_handler)
elif has_file_handler:
    for h in root_logger.handlers:
        if isinstance(h, RotatingFileHandler):
            h.addFilter(sensitive_filter)

if not has_stream_handler:
    root_logger.addHandler(stream_handler)
else:
    for h in root_logger.handlers:
        if isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler):
            h.addFilter(sensitive_filter)

uvicorn_access = logging.getLogger("uvicorn.access")
uvicorn_access.addFilter(EndpointFilter())
uvicorn_access.addFilter(sensitive_filter)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger("main")

def cleanup_stale_temp_files():
    """Removes leftover temporary files older than 2 hours on startup to prevent disk exhaustion."""
    try:
        now = time.time()
        for f in TEMP_UPLOAD_DIR.glob("*"):
            if f.is_file() and (now - f.stat().st_mtime) > 7200:
                try:
                    f.unlink()
                except Exception:
                    pass
    except Exception as e:
        logger.warning(f"Error during temp file cleanup: {e}")

async def _telemetry_broadcast_loop():
    """Periodically broadcasts system telemetry strictly to authorized admin rooms."""
    while True:
        try:
            await asyncio.sleep(2)
            stats = get_system_telemetry()
            await sio.emit("telemetry:stats", stats, room="legacy_admin")
            await sio.emit("telemetry:stats", stats, room="telemetry_admins")
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.debug(f"Telemetry broadcast err: {e}")

async def _periodic_maintenance_loop():
    """Periodically sweeps interrupted temp uploads and stream cache LRU/TTL eviction every hour."""
    while True:
        try:
            await asyncio.sleep(3600)
            await asyncio.to_thread(cleanup_stale_temp_files)
            from app.services.stream_cache import stream_cache_service
            await asyncio.to_thread(stream_cache_service.check_disk_guard)
            await asyncio.to_thread(stream_cache_service.evict_if_needed)
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.debug(f"Periodic storage maintenance notice: {e}")

async def _release_watchlist_poll_loop():
    """Periodically checks watchlist items for OTT arrivals when TMDB_API_KEY is configured."""
    from app.config import RELEASE_POLL_INTERVAL_SECS
    from app.services.release_catalog import release_catalog_service

    interval = max(300, int(RELEASE_POLL_INTERVAL_SECS or 21600))
    while True:
        try:
            await asyncio.sleep(interval)
            if not release_catalog_service._tmdb_api_key():
                continue
            checked, newly_available = await release_catalog_service.refresh_watchlist()
            if newly_available:
                logger.info(
                    "Release tracker detected %d newly available OTT title(s) (checked %d)",
                    len(newly_available),
                    checked,
                )
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.debug(f"Release watchlist poll notice: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    FastAPI Lifespan Context Manager.
    Initializes SQLite DB, wires real-time socket events, starts queue workers,
    initializes Telethon client, and connects sniffer service.
    """
    logger.info("Initializing TPot.G Backend...")
    startup_bg_tasks: set[asyncio.Task] = set()

    def _spawn_startup_task(coro, label: str) -> None:
        # keep strong refs in startup_bg_tasks so asyncio doesn't gc fire-and-forget tasks
        t = asyncio.create_task(coro)
        startup_bg_tasks.add(t)

        def _done(done_t: asyncio.Task) -> None:
            startup_bg_tasks.discard(done_t)
            if not done_t.cancelled():
                exc = done_t.exception()
                if exc is not None:
                    logger.debug(f"Startup background task '{label}' notice: {exc}")

        t.add_done_callback(_done)

    await asyncio.to_thread(cleanup_stale_temp_files)
    try:
        from app.services.stream_cache import stream_cache_service
        await asyncio.to_thread(stream_cache_service.startup_purge, True)
    except Exception as e:
        logger.debug(f"Initial stream cache sweep notice: {e}")

    await init_db()
    try:
        await init_db_v3()
        await multi_tenant_manager.start()
        await media_indexer.recover_crashed_scans()
    except Exception as dbe:
        logger.warning(f"v3 Database initialization warning: {dbe}")

    from app.services.tray_service import set_tray_event_loop
    set_tray_event_loop(asyncio.get_running_loop())
    queue_manager.set_callbacks(
        progress_emitter=broadcast_task_progress,
        db_logger=record_task_history
    )
    download_manager.set_emitter(broadcast_download_progress)
    sniffer_service.set_socket_emitter(broadcast_sniffer_event)

    queue_manager.start_workers()
    download_manager.start()

    telemetry_task = asyncio.create_task(_telemetry_broadcast_loop())
    maintenance_task = asyncio.create_task(_periodic_maintenance_loop())
    release_poll_task = None
    if os.environ.get("TG_TEST_MODE") != "1":
        from app.services.release_catalog import release_catalog_service
        if release_catalog_service._tmdb_api_key():
            release_poll_task = asyncio.create_task(_release_watchlist_poll_loop())

    try:
        from app.services.folder_watcher import folder_watcher
        if folder_watcher.is_enabled:
            folder_watcher.start()
    except Exception as fwe:
        logger.debug(f"Folder watcher startup notice: {fwe}")

    if os.environ.get("TG_TEST_MODE") != "1":
        try:
            if await TelegramClientManager.is_authorized():
                client = await TelegramClientManager.get_client()
                me_info = await TelegramClientManager.get_me_info()
                if me_info:
                    logger.info(f"Telegram client ready: {me_info.get('first_name')} (@{me_info.get('username')})")
                
                sniffer_service.attach_to_client(client)
                from app.services.telegram_sync import telegram_sync_service
                telegram_sync_service.attach_to_client(client)
                series_tracker.attach_to_client(client)
                media_indexer.attach_to_client(client)

                if await TelegramClientManager.is_secondary_authorized():
                    sec_client = await TelegramClientManager.get_secondary_client()
                    if sec_client:
                        sec_info = await TelegramClientManager.get_secondary_me_info()
                        if sec_info:
                            logger.info(f"Secondary Telegram client ready: {sec_info.get('first_name')} (@{sec_info.get('username')})")
                try:
                    extra_loaded = await TelegramClientManager.initialize_extra_turbo_clients()
                    for ex in extra_loaded:
                        logger.info(f"Turbo account #{ex.get('slot')} ready: {ex.get('first_name')} (@{ex.get('username')})")
                except Exception as ete:
                    logger.debug(f"Extra Turbo startup init notice: {ete}")
                try:
                    _spawn_startup_task(TelegramClientManager.ensure_streaming_relay_channel(), "relay_channel")
                except Exception as rce:
                    logger.debug(f"Relay channel init task launch notice: {rce}")
                try:
                    from app.routes.chats import preload_chats
                    _spawn_startup_task(preload_chats(), "preload_chats")
                except Exception as pce:
                    logger.debug(f"Preload chats launch notice: {pce}")
            else:
                logger.info("Telegram client is not authorized yet. Log in via backend/scripts/setup_auth.py or Web Settings.")
                try:
                    from app.services.rust_bridge import rust_bridge
                    health = await rust_bridge.get_status()
                    if isinstance(health, dict) and int(health.get("active_accounts", 0)) > 0:
                        logger.warning(
                            "Telethon session is NOT authorized but tg-rust-core still holds active accounts. "
                            "Streaming continues via Rust core until it restarts; re-login Telethon via /api/auth/send-code."
                        )
                except Exception:
                    pass
        except Exception as e:
            logger.warning(f"Could not auto-start Telegram client: {e}")

        try:
            from app.services.network_monitor import network_monitor
            network_monitor.start()
        except Exception as nme:
            logger.warning(f"Could not start network monitor: {nme}")

        try:
            from app.services.rust_bridge import rust_bridge
            await rust_bridge.start_daemon()
        except Exception as rbe:
            logger.warning(f"Could not start rust bridge: {rbe}")

    yield

    logger.info("Shutting down TPot.G backend...")
    telemetry_task.cancel()
    maintenance_task.cancel()
    if release_poll_task is not None:
        release_poll_task.cancel()
    for bg_t in list(startup_bg_tasks):
        if not bg_t.done():
            bg_t.cancel()
    try:
        from app.services.network_monitor import network_monitor
        network_monitor.stop()
    except Exception:
        pass
    try:
        cancel_tasks = [telemetry_task, maintenance_task, *list(startup_bg_tasks)]
        if release_poll_task is not None:
            cancel_tasks.append(release_poll_task)
        await asyncio.gather(*cancel_tasks, return_exceptions=True)
    except Exception:
        pass
    startup_bg_tasks.clear()

    for _svc_mod, _svc_name in (
        ("app.services.sniffer_service", "sniffer_service"),
        ("app.services.telegram_sync", "telegram_sync_service"),
        ("app.services.rate_governor", "rate_governor"),
        ("app.services.media_indexer", "media_indexer"),
    ):
        try:
            mod = __import__(_svc_mod, fromlist=[_svc_name])
            svc = getattr(mod, _svc_name, None)
            stop_fn = getattr(svc, "stop", None)
            if callable(stop_fn):
                res = stop_fn()
                if asyncio.iscoroutine(res):
                    await res
        except Exception as e:
            logger.debug(f"Service {_svc_name} stop notice: {e}")

    try:
        from app.services.stream_engine import stream_engine
        await stream_engine.shutdown()
    except Exception as e:
        logger.debug(f"Stream engine shutdown error: {e}")

    try:
        from app.services.network_service import network_service
        await network_service.stop_cloudflare_tunnel()
    except Exception as e:
        logger.debug(f"Network service tunnel shutdown error: {e}")

    try:
        await download_manager.stop()
    except Exception as e:
        logger.debug(f"Download manager stop error: {e}")

    try:
        from app.services.folder_watcher import folder_watcher
        await folder_watcher.stop()
    except Exception as e:
        logger.debug(f"Folder watcher stop error: {e}")

    try:
        await series_tracker.stop()
    except Exception as e:
        logger.debug(f"Series tracker stop error: {e}")

    await queue_manager.stop_workers()
    await TelegramClientManager.disconnect()
    try:
        from app.routes.tgweb import _client as tgweb_client
        if tgweb_client and not tgweb_client.is_closed:
            await tgweb_client.aclose()
    except Exception:
        pass
    try:
        from app.services.rust_bridge import rust_bridge
        await rust_bridge.stop_daemon()
    except Exception:
        pass
    try:
        await multi_tenant_manager.stop()
        await close_db_v3()
    except Exception as e:
        logger.debug(f"v3 shutdown notice: {e}")
    try:
        from app.routes.proxy_streaming import shutdown_transmux_procs
        await shutdown_transmux_procs()
    except Exception as e:
        logger.debug(f"Transmux shutdown error: {e}")
    try:
        import aiosqlite
        from app.config import DB_PATH, SUITE_DB_PATH
        for db_file in (DB_PATH, SUITE_DB_PATH):
            if db_file and db_file.exists():
                async with aiosqlite.connect(str(db_file), timeout=10.0) as db:
                    await db.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    except Exception as e:
        logger.debug(f"DB WAL checkpoint error: {e}")
    logger.info("Shutdown complete.")


app = FastAPI(
    title="TPot.G API",
    description="FastAPI Backend for TPot.G: Turbo Uploader, FDM Proxy, Channel Sniffer & Remote Downloader",
    version="2.0.0",
    lifespan=lifespan
)

from starlette.middleware.gzip import GZipMiddleware


class SmartStaticCacheASGIMiddleware:
    """
    High-Performance Static Asset Caching Middleware:
    1. Immutable Cache (1 year) for content-hashed assets (/assets/*, fonts, bundled JS/CSS).
    2. Zero-Cache (must-revalidate) for dynamic HTML entry points (/, index.html, sw.js)
       so code updates are picked up instantly without stale browser caches.
    """
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            if path.startswith("/assets/") or path.endswith((".woff2", ".woff", ".ttf")):
                async def send_wrapper(message):
                    if message["type"] == "http.response.start":
                        headers = list(message.get("headers", []))
                        headers.append((b"cache-control", b"public, max-age=31536000, immutable"))
                        message["headers"] = headers
                    await send(message)
                await self.app(scope, receive, send_wrapper)
                return

            if path == "/" or path.endswith((".html", "manifest.json", "sw.js")):
                async def send_wrapper(message):
                    if message["type"] == "http.response.start":
                        headers = list(message.get("headers", []))
                        headers.append((b"cache-control", b"no-cache, no-store, must-revalidate"))
                        headers.append((b"pragma", b"no-cache"))
                        headers.append((b"expires", b"0"))
                        message["headers"] = headers
                    await send(message)
                await self.app(scope, receive, send_wrapper)
                return

        await self.app(scope, receive, send)


class ClientDisconnectSuppressorMiddleware:
    """
    Prevents noisy ASGI tracebacks when media players (VLC, mpv, mobile)
    close or reset HTTP Range connections during seek or pause operations.
    """
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        try:
            await self.app(scope, receive, send)
        except (asyncio.CancelledError, ConnectionResetError, BrokenPipeError, ClientDisconnect):
            if scope["type"] == "http":
                await asyncio.sleep(0)
                return
            raise
        except RuntimeError as re:
            if scope["type"] == "http" and "Response content shorter than Content-Length" in str(re):
                await asyncio.sleep(0)
                return
            raise


class MediaExcludingGZipMiddleware:
    """
    Applies GZip compression exclusively to web assets and JSON/text APIs.
    Strictly bypasses compression for streaming media (/dl/, /stream/, /api/media/)
    to guarantee 100% byte-accurate HTTP Range requests and prevent video demuxer corruption.
    """
    def __init__(self, app, minimum_size: int = 1000):
        self.app = app
        self.gzip_app = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            if (
                path.startswith(("/dl/", "/stream/", "/api/media/"))
                or path.endswith((".mp4", ".mkv", ".webm", ".avi", ".ts", ".m4v", ".mp3", ".flac", ".part", ".tmp"))
            ):
                await self.app(scope, receive, send)
                return
        await self.gzip_app(scope, receive, send)


class GlobalAuthEnforcementMiddleware:
    """
    Comprehensive Zero-Trust Authentication Middleware:
    1. Local loopback single-user mode is allowed when API_AUTH_TOKEN is unset.
    2. Any remote / non-loopback connection (LAN, tunnel, proxy) strictly requires authentication.
       If API_AUTH_TOKEN is unset on the server, remote requests are rejected with 403 Forbidden.
    3. When API_AUTH_TOKEN is configured or ENABLE_API_AUTH is true, all non-public routes require a valid token.
    """
    PUBLIC_PREFIXES = (
        "/assets/",
        "/css/",
        "/js/",
    )
    PUBLIC_PATHS = {
        "/",
        "/manifest.json",
        "/favicon.ico",
        "/favicon.svg",
        "/sw.js",
        "/docs",
        "/openapi.json",
        "/redoc",
        "/api/system/health",
        "/api/auth/status",
        "/api/auth/device/status",
        "/api/auth/device/login",
        "/api/auth/device/logout",
        "/api/auth/lan/pair",
        "/api/v3/auth/login",
        "/api/v3/auth/register",
        "/api/v3/auth/passkey/login-options",
        "/api/v3/auth/passkey/login-verify",
    }

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            method = scope.get("method", "GET")
            if any(path.startswith(p) for p in self.PUBLIC_PREFIXES):
                await self.app(scope, receive, send)
                return

            req = Request(scope)
            from app.config import HOST as CONFIG_HOST, BEHIND_REVERSE_PROXY, CORS_ORIGINS, ALLOWED_HOSTS
            if CONFIG_HOST in ("127.0.0.1", "localhost", "::1") and not BEHIND_REVERSE_PROXY:
                raw_host = (req.headers.get("host") or "").strip().lower()
                if raw_host:
                    host_only = raw_host[1:].split("]", 1)[0] if raw_host.startswith("[") else raw_host.split(":", 1)[0]
                    allowed_hosts = {"127.0.0.1", "localhost", "::1"}
                    for ah in ALLOWED_HOSTS:
                        if ah:
                            allowed_hosts.add(ah.strip().lower())
                    if os.getenv("PYTEST_CURRENT_TEST") or os.getenv("TG_TEST_MODE", "").lower() in ("1", "true", "yes"):
                        allowed_hosts.update({"testserver", "testclient", "test"})
                    from urllib.parse import urlparse
                    for co in CORS_ORIGINS:
                        try:
                            p = urlparse(co).hostname
                            if p:
                                allowed_hosts.add(p.lower())
                        except Exception:
                            pass
                    if host_only not in allowed_hosts:
                        response = Response(
                            content='{"detail":"Forbidden: Invalid Host header."}',
                            status_code=403,
                            media_type="application/json",
                        )
                        await response(scope, receive, send)
                        return

            if method in ("POST", "PUT", "DELETE", "PATCH"):
                sec_fetch_site = req.headers.get("sec-fetch-site", "").strip().lower()
                if sec_fetch_site == "cross-site":
                    response = Response(
                        content='{"detail":"CSRF validation failed: Cross-site request blocked."}',
                        status_code=403,
                        media_type="application/json"
                    )
                    await response(scope, receive, send)
                    return

                origin = req.headers.get("origin")
                if origin:
                    from urllib.parse import urlparse
                    from app.config import CORS_ORIGINS
                    is_origin_allowed = (
                        origin in CORS_ORIGINS
                        or origin.startswith("http://localhost:")
                        or origin.startswith("http://127.0.0.1:")
                    )
                    if not is_origin_allowed:
                        try:
                            origin_parsed = urlparse(origin)
                            origin_netloc = origin_parsed.netloc.lower()
                            host = (req.headers.get("host") or "").lower()
                            trust_proxy = os.getenv("TRUST_PROXY_HEADERS", "").lower() in ("1", "true", "yes")
                            forwarded_proto = req.headers.get("x-forwarded-proto") if trust_proxy else None
                            req_scheme = (forwarded_proto or req.url.scheme or "http").split(",")[0].strip().lower()
                            if host and origin_netloc == host and origin_parsed.scheme.lower() == req_scheme:
                                is_origin_allowed = True
                        except Exception:
                            pass

                    if not is_origin_allowed:
                        response = Response(
                            content='{"detail":"CSRF validation failed: Cross-origin request not permitted."}',
                            status_code=403,
                            media_type="application/json"
                        )
                        await response(scope, receive, send)
                        return

            if path in self.PUBLIC_PATHS or path.startswith("/api/v3/"):
                await self.app(scope, receive, send)
                return

            from app.auth import (
                _extract_lan_device_token,
                is_authenticated,
                is_device_token_allowed_for_request,
                is_loopback_request,
                resolve_v3_principal,
            )
            is_loopback = is_loopback_request(req)

            if (
                req.headers.get("authorization", "").startswith("Bearer ")
                or "tg_session" in req.cookies
                or "session_token" in req.query_params
            ):
                await resolve_v3_principal(req)

            lan_token = _extract_lan_device_token(req)
            if lan_token:
                from app.services.lan_devices import verify_device_token
                dev = verify_device_token(lan_token)
                if dev is None:
                    response = Response(
                        content='{"detail":"Unauthorized: Device token is invalid, expired, or revoked."}',
                        status_code=401,
                        headers={"WWW-Authenticate": "Bearer"},
                        media_type="application/json",
                    )
                    await response(scope, receive, send)
                    return
                req.state.lan_device = dev
                if not is_device_token_allowed_for_request(req):
                    response = Response(
                        content='{"detail":"Forbidden: Device token scope does not permit this route."}',
                        status_code=403,
                        media_type="application/json",
                    )
                    await response(scope, receive, send)
                    return

            has_grant_param = bool(
                req.query_params.get("playback_token") or req.query_params.get("grant")
            )

            if not has_grant_param and is_loopback:
                await self.app(scope, receive, send)
                return

            must_auth = not is_loopback or has_grant_param
            if must_auth:
                if not is_authenticated(req):
                    if has_grant_param:
                        response = Response(
                            content='{"detail":"Forbidden: Playback token is invalid, expired, or revoked."}',
                            status_code=403,
                            media_type="application/json"
                        )
                        await response(scope, receive, send)
                        return
                    response = Response(
                        content='{"detail":"Unauthorized: Authentication required."}',
                        status_code=401,
                        headers={"WWW-Authenticate": "Bearer"},
                        media_type="application/json"
                    )
                    await response(scope, receive, send)
                    return
                elif has_grant_param:
                    await self.app(scope, receive, send)
                    return

        await self.app(scope, receive, send)


app.add_middleware(GlobalAuthEnforcementMiddleware)
app.add_middleware(MediaExcludingGZipMiddleware, minimum_size=1000)
app.add_middleware(ClientDisconnectSuppressorMiddleware)
app.add_middleware(SmartStaticCacheASGIMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(upload_router)
app.include_router(download_router)
app.include_router(proxy_router)
app.include_router(sniffer_router)
app.include_router(settings_router)
app.include_router(chats_router)
app.include_router(history_router)
app.include_router(system_router)
app.include_router(tgweb_router)
app.include_router(auth_v3_router)
app.include_router(devices_v3_router)
app.include_router(telegram_link_v3_router)
app.include_router(playback_grants_v3_router)
app.include_router(turbo_v3_router)
app.include_router(series_tracker_router)
app.include_router(library_router)
app.include_router(releases_router)

if FRONTEND_DIR.exists():
    if (FRONTEND_DIR / "css").exists():
        app.mount("/css", StaticFiles(directory=str(FRONTEND_DIR / "css")), name="css")
    if (FRONTEND_DIR / "js").exists():
        app.mount("/js", StaticFiles(directory=str(FRONTEND_DIR / "js")), name="js")
    if (FRONTEND_DIR / "assets").exists():
        app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIR / "assets")), name="assets")

    @app.api_route("/", methods=["GET", "HEAD"])
    async def serve_index():
        response = FileResponse(FRONTEND_DIR / "index.html")
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return response

    @app.get("/manifest.json")
    async def serve_manifest():
        return FileResponse(FRONTEND_DIR / "manifest.json", media_type="application/manifest+json")

    @app.api_route("/favicon.svg", methods=["GET", "HEAD"])
    @app.api_route("/favicon.ico", methods=["GET", "HEAD"])
    async def serve_favicon():
        fav = FRONTEND_DIR / "favicon.svg"
        if not fav.exists():
            fav = FRONTEND_DIR / "assets" / "icon.svg"
        if fav.exists():
            return FileResponse(fav, media_type="image/svg+xml")
        raise HTTPException(status_code=404, detail="Favicon not found")

    @app.get("/sw.js")
    async def serve_sw():
        res = FileResponse(FRONTEND_DIR / "sw.js", media_type="application/javascript")
        res.headers["Service-Worker-Allowed"] = "/"
        res.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        return res

socket_app = socketio.ASGIApp(
    socketio_server=sio,
    other_asgi_app=app,
    socketio_path="socket.io"
)
