import logging
import socketio
from typing import Dict, Any, Optional
from http.cookies import SimpleCookie
from urllib.parse import parse_qs

from app.config import CORS_ORIGINS
from app.services.queue_manager import queue_manager, UploadItem
from app.db.session import get_sessionmaker
from app.auth_v3.session_service import SessionService, Principal, COOKIE_NAME

logger = logging.getLogger("socket_handlers")

# Create Async Socket.IO Server
sio = socketio.AsyncServer(
    async_mode="asgi",
    cors_allowed_origins="*" if "*" in CORS_ORIGINS else CORS_ORIGINS,
    ping_timeout=60,
    ping_interval=25
)


def is_loopback_socket_environ(environ: dict) -> bool:
    """Checks if the WebSocket connection originates strictly from local loopback."""
    import os
    from app.config import MULTI_TENANT_STREAMING_ENABLED
    if MULTI_TENANT_STREAMING_ENABLED:
        return False

    for h in (
        "HTTP_CF_CONNECTING_IP",
        "HTTP_X_FORWARDED_FOR",
        "HTTP_X_REAL_IP",
        "HTTP_FORWARDED",
        "HTTP_VIA",
        "HTTP_TRUE_CLIENT_IP",
        "HTTP_X_CLIENT_IP",
        "HTTP_X_FORWARDED_HOST",
    ):
        if environ.get(h):
            return False
    remote_addr = environ.get("REMOTE_ADDR", "")
    is_test_env = bool(os.getenv("PYTEST_CURRENT_TEST")) or os.getenv("TG_TEST_MODE", "").lower() in ("1", "true", "yes")
    allowed_hosts = ("127.0.0.1", "::1", "localhost", "testserver", "testclient") if is_test_env else ("127.0.0.1", "::1", "localhost")
    return remote_addr in allowed_hosts


async def resolve_socket_principal(environ: dict, auth: Any = None) -> Optional[Principal]:
    """
    Attempts to resolve an authenticated Principal from WebSocket connection handshake.
    Checks:
    1. Socket auth payload: session_token or tg_session
    2. HTTP cookies: tg_session
    3. Query string: session_token or tg_session
    4. HTTP Authorization header: Bearer <session_token>
    """
    raw_token = None

    # 1. From auth payload
    if isinstance(auth, dict):
        raw_token = auth.get("session_token") or auth.get("tg_session")

    # 2. From query string
    if not raw_token:
        qs = parse_qs(environ.get("QUERY_STRING", ""))
        tokens = qs.get("session_token", []) or qs.get("tg_session", [])
        if tokens:
            raw_token = tokens[0]

    # 3. From cookies
    if not raw_token:
        cookie_str = environ.get("HTTP_COOKIE", "")
        if cookie_str:
            try:
                cookie = SimpleCookie()
                cookie.load(cookie_str)
                if COOKIE_NAME in cookie:
                    raw_token = cookie[COOKIE_NAME].value
            except Exception:
                pass

    # 4. From Bearer authorization header
    if not raw_token:
        auth_header = environ.get("HTTP_AUTHORIZATION", "")
        if auth_header.startswith("Bearer "):
            raw_token = auth_header[7:].strip()

    if not raw_token:
        return None

    try:
        import app.config as cfg
        session_maker = get_sessionmaker()
        async with session_maker() as db_session:
            principal = await SessionService.validate_session(db_session, raw_token)
            await db_session.commit()
            if principal and cfg.DEVICE_VERIFICATION_REQUIRED and not principal.is_device_verified:
                return None
            return principal
    except Exception as e:
        logger.debug(f"Failed to validate socket session token: {e}")
        return None


def verify_socket_auth(environ: dict, auth: Any = None) -> bool:
    """
    Validates legacy WebSocket connections.
    Loopback connections are always allowed; non-loopback connections require a paired LAN device token.
    """
    if is_loopback_socket_environ(environ):
        return True

    from app.services.lan_devices import verify_device_token
    if isinstance(auth, dict):
        tok = str(auth.get("token") or auth.get("apiKey") or "")
        if tok and verify_device_token(tok) is not None:
            return True

    qs = parse_qs(environ.get("QUERY_STRING", ""))
    for tok in qs.get("token", []):
        if verify_device_token(tok) is not None:
            return True

    auth_header = environ.get("HTTP_AUTHORIZATION", "")
    if auth_header.startswith("Bearer "):
        tok = auth_header[7:].strip()
        if verify_device_token(tok) is not None:
            return True
    x_key = environ.get("HTTP_X_API_KEY", "").strip()
    if x_key and verify_device_token(x_key) is not None:
        return True

    cookie_str = environ.get("HTTP_COOKIE", "")
    if cookie_str:
        try:
            cookie = SimpleCookie()
            cookie.load(cookie_str)
            if "tg_lan_device" in cookie and verify_device_token(cookie["tg_lan_device"].value) is not None:
                return True
        except Exception:
            pass

    return False


# Connect & Disconnect handlers
@sio.event
async def connect(sid, environ, auth=None):
    # Validate origin if Origin header is present and not wildcard
    origin = environ.get("HTTP_ORIGIN")
    if origin and "*" not in CORS_ORIGINS:
        if origin not in CORS_ORIGINS:
            logger.warning(f"Rejecting socket connection from unauthorized origin: {origin}")
            raise socketio.exceptions.ConnectionRefusedError("Unauthorized origin")

    principal = await resolve_socket_principal(environ, auth)
    is_legacy_authed = verify_socket_auth(environ, auth)

    if not principal and not is_legacy_authed:
        logger.warning(f"Rejecting unauthenticated WebSocket connection: {sid} from {environ.get('REMOTE_ADDR')}")
        raise socketio.exceptions.ConnectionRefusedError("Authentication required")

    logger.debug(f"Socket client connected: {sid}")

    if principal:
        user_room = f"user_{principal.user_id}"
        await sio.enter_room(sid, user_room)
        if principal.is_admin:
            await sio.enter_room(sid, "telemetry_admins")
        if principal.device_id:
            await sio.enter_room(sid, f"device_{principal.device_id}")
        await sio.save_session(sid, {
            "user_id": str(principal.user_id),
            "device_id": str(principal.device_id) if principal.device_id else None,
            "role": principal.role,
            "is_admin": principal.is_admin,
            "display_name": principal.display_name
        })
        logger.info(f"Socket {sid} authenticated as user {principal.user_id} and joined room {user_room}")
    else:
        await sio.enter_room(sid, "legacy_admin")
        await sio.enter_room(sid, "telemetry_admins")
        await sio.save_session(sid, {"role": "legacy_admin", "is_admin": True})
        logger.info(f"Socket {sid} joined legacy_admin room")

    is_admin_or_legacy = (principal is None) or principal.is_admin
    scope_uid = None if is_admin_or_legacy else str(principal.user_id)

    # Send initial snapshots strictly scoped to caller's tenant (admins/legacy see all)
    tasks = queue_manager.get_all_tasks(user_id=scope_uid)
    task_snapshots = [_item_to_state_dict(t) for t in tasks]
    await sio.emit("queue:snapshot", task_snapshots, room=sid)

    # Send current download snapshot
    from app.services.download_manager import download_manager
    await sio.emit("download:snapshot", download_manager.get_all_tasks(user_id=scope_uid), room=sid)

    # Global sniffer feed/status is admin-only
    if is_admin_or_legacy:
        from app.services.sniffer_service import sniffer_service
        await sio.emit("sniffer:status", sniffer_service.get_status(), room=sid)
        await sio.emit("sniffer:feed_snapshot", sniffer_service.recent_feed, room=sid)

    tenant_str = str(principal.user_id) if principal else "default"
    hello_acct = "default"
    try:
        from app.services.telegram_sync import telegram_sync_service

        for (s_tid, s_aid), _ in telegram_sync_service._sessions.items():
            if s_tid == tenant_str and not s_aid.startswith("pending_"):
                hello_acct = s_aid
                break
    except Exception:
        pass

    await sio.emit(
        "sync:hello",
        {
            "version": 2,
            "room": f"user_{principal.user_id}" if principal else "legacy_admin",
            "tenant_id": tenant_str,
            "account_id": hello_acct,
        },
        room=sid,
    )


async def _get_authorized_socket_session(sid: str) -> Optional[Dict[str, Any]]:
    try:
        sess = await sio.get_session(sid)
        if isinstance(sess, dict) and sess.get("role"):
            return sess
    except Exception:
        pass
    return None


@sio.event
async def sync_resume(sid, data: Any = None):
    """Server-authoritative event journal replay strictly isolated to the socket's authenticated tenant and account."""
    sess = await _get_authorized_socket_session(sid)
    if not sess:
        return {"reconcile_required": True, "reason": "unauthorized", "events": []}

    tenant_id = str(sess["user_id"]) if sess.get("user_id") else "default"
    since_seq = 0
    requested_account = "default"
    if isinstance(data, dict):
        try:
            since_seq = max(0, int(data.get("since_seq", 0) or 0))
        except (TypeError, ValueError):
            since_seq = 0
        raw_acc = data.get("account_id")
        if raw_acc is not None and str(raw_acc).strip():
            requested_account = str(raw_acc).strip()

    from app.services.peer_identity import authorize_account_scope
    from app.services.sync_journal import sync_journal

    allowed, account_id, deny_reason = await authorize_account_scope(tenant_id, requested_account)
    if not allowed:
        return {"reconcile_required": True, "reason": deny_reason or "forbidden_account", "events": []}

    replay = await sync_journal.replay_since(
        tenant_id=tenant_id,
        account_id=account_id,
        since_seq=since_seq,
    )
    replay["tenant_id"] = tenant_id
    replay["account_id"] = account_id
    await sio.emit("sync:replay_batch", replay, room=sid)
    return replay


def _can_access_task(sess: Dict[str, Any], task_user_id: Any) -> bool:
    if sess.get("is_admin") or sess.get("role") in ("admin", "legacy_admin"):
        return True
    caller_uid = sess.get("user_id")
    return bool(caller_uid and task_user_id and str(task_user_id) == str(caller_uid))

@sio.event
async def disconnect(sid):
    logger.debug(f"Socket client disconnected: {sid}")

@sio.event
async def upload_pause(sid, data: Dict[str, Any]):
    sess = await _get_authorized_socket_session(sid)
    if not sess:
        return
    task_id = data.get("id") if isinstance(data, dict) else None
    item = queue_manager.tasks.get(task_id) if task_id else None
    if item and _can_access_task(sess, getattr(item, "user_id", None)):
        queue_manager.pause_task(task_id)

@sio.event
async def upload_resume(sid, data: Dict[str, Any]):
    sess = await _get_authorized_socket_session(sid)
    if not sess:
        return
    task_id = data.get("id") if isinstance(data, dict) else None
    item = queue_manager.tasks.get(task_id) if task_id else None
    if item and _can_access_task(sess, getattr(item, "user_id", None)):
        queue_manager.resume_task(task_id)

@sio.event
async def upload_cancel(sid, data: Dict[str, Any]):
    sess = await _get_authorized_socket_session(sid)
    if not sess:
        return
    task_id = data.get("id") if isinstance(data, dict) else None
    item = queue_manager.tasks.get(task_id) if task_id else None
    if item and _can_access_task(sess, getattr(item, "user_id", None)):
        queue_manager.cancel_task(task_id)

@sio.event
async def download_pause(sid, data: Dict[str, Any]):
    sess = await _get_authorized_socket_session(sid)
    if not sess:
        return
    task_id = data.get("id") if isinstance(data, dict) else None
    if task_id:
        from app.services.download_manager import download_manager
        task = download_manager.tasks.get(task_id)
        if task and _can_access_task(sess, getattr(task, "user_id", None)):
            download_manager.pause_task(task_id)

@sio.event
async def download_resume(sid, data: Dict[str, Any]):
    sess = await _get_authorized_socket_session(sid)
    if not sess:
        return
    task_id = data.get("id") if isinstance(data, dict) else None
    if task_id:
        from app.services.download_manager import download_manager
        task = download_manager.tasks.get(task_id)
        if task and _can_access_task(sess, getattr(task, "user_id", None)):
            download_manager.resume_task(task_id)

@sio.event
async def download_cancel(sid, data: Dict[str, Any]):
    sess = await _get_authorized_socket_session(sid)
    if not sess:
        return
    task_id = data.get("id") if isinstance(data, dict) else None
    if task_id:
        from app.services.download_manager import download_manager
        task = download_manager.tasks.get(task_id)
        if task and _can_access_task(sess, getattr(task, "user_id", None)):
            download_manager.cancel_task(task_id)

@sio.event
@sio.on("queue:get")
async def queue_get(sid):
    sess = await _get_authorized_socket_session(sid)
    if not sess:
        return
    is_admin_or_legacy = bool(sess.get("is_admin") or sess.get("role") in ("admin", "legacy_admin"))
    scope_uid = None if is_admin_or_legacy else str(sess.get("user_id"))
    tasks = queue_manager.get_all_tasks(user_id=scope_uid)
    task_snapshots = [_item_to_state_dict(t) for t in tasks]
    await sio.emit("queue:snapshot", task_snapshots, room=sid)


def _item_to_state_dict(item: UploadItem) -> Dict[str, Any]:
    return {
        "id": item.id,
        "task_id": item.id,
        "user_id": getattr(item, "user_id", None),
        "filename": item.display_filename,
        "file_size": item.file_size,
        "total_bytes": item.file_size,
        "mime_type": item.mime_type,
        "chat_id": item.chat_id,
        "chat_name": item.chat_name,
        "caption": getattr(item, "caption", ""),
        "send_as": getattr(item, "send_as", "auto"),
        "silent": getattr(item, "silent", False),
        "status": item.status.value,
        "progress": item.progress,
        "uploaded_bytes": item.uploaded_bytes,
        "part_progress": getattr(item, "part_progress", 0.0),
        "part_uploaded_bytes": getattr(item, "part_uploaded_bytes", 0),
        "part_total_bytes": getattr(item, "part_total_bytes", 0),
        "speed": item.speed,
        "eta": item.eta,
        "current_part": item.current_part,
        "total_parts": item.total_parts,
        "error": item.error_message,
        "created_at": item.created_at,
        "scheduled_at": getattr(item, "scheduled_at", None)
    }


async def broadcast_task_progress(item: UploadItem, user_id: Any = None):
    """Broadcasts upload task status and progress scoped to tenant or legacy admin room."""
    target_uid = user_id if user_id is not None else getattr(item, "user_id", None)
    payload = _item_to_state_dict(item)
    await emit_scoped_event("upload:progress", payload, user_id=target_uid)


async def broadcast_queue_snapshot(user_id: Any = None):
    """Broadcasts the full queue snapshot scoped to tenant or legacy admin room."""
    scope_uid = None if (user_id is None or str(user_id) in ("", "default", "None")) else str(user_id)
    tasks = queue_manager.get_all_tasks(user_id=scope_uid)
    task_snapshots = [_item_to_state_dict(t) for t in tasks]
    await emit_scoped_event("queue:snapshot", task_snapshots, user_id=scope_uid)


_SOCKET_BG_TASKS: set = set()


def _schedule_socket_emit(coro) -> None:
    import asyncio
    try:
        loop = asyncio.get_running_loop()
        task = loop.create_task(coro)
        _SOCKET_BG_TASKS.add(task)

        def _done(t):
            _SOCKET_BG_TASKS.discard(t)
            if not t.cancelled():
                exc = t.exception()
                if exc is not None:
                    logger.debug(f"Socket emit notice: {exc}")

        task.add_done_callback(_done)
    except RuntimeError:
        pass


def broadcast_download_progress(data: dict, user_id: Any = None):
    """Broadcasts download progress scoped to tenant or legacy admin room."""
    target_uid = user_id if user_id is not None else (data.get("user_id") if isinstance(data, dict) else None)
    room = f"user_{target_uid}" if (target_uid and str(target_uid) != "default") else "legacy_admin"
    _schedule_socket_emit(sio.emit("download:progress", data, room=room))


def broadcast_sniffer_event(event_name: str, data: Any, user_id: Any = None):
    """Broadcasts sniffer feed/status events scoped to tenant or legacy admin room."""
    room = f"user_{user_id}" if (user_id and str(user_id) != "default") else "legacy_admin"
    _schedule_socket_emit(sio.emit(f"sniffer:{event_name}", data, room=room))


async def emit_scoped_event(event: str, data: Any, user_id: Any = None):
    """Emits an event to a specific tenant room, or to legacy_admin when single-tenant."""
    room = f"user_{user_id}" if (user_id and str(user_id) != "default") else "legacy_admin"
    await sio.emit(event, data, room=room)


async def emit_to_user(user_id: Any, event: str, data: Any):
    """Emits an event strictly to the designated tenant room."""
    room = f"user_{user_id}"
    await sio.emit(event, data, room=room)
