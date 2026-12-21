import os
import hashlib
import re
import time
import uuid
import inspect
import logging
import asyncio
import email.utils
from contextlib import aclosing
from collections import defaultdict
from typing import Optional, Dict, Any, Union, Tuple, Set, DefaultDict

from fastapi import APIRouter, HTTPException, Request, Response, Depends
from fastapi.responses import StreamingResponse
from starlette.requests import ClientDisconnect
from telethon import errors, utils
from telethon.tl.functions.upload import GetFileRequest

from app.auth import verify_auth
import app.config as app_config
from app.telegram_client import TelegramClientManager, sender_pool
from app.services.sniffer_service import auto_rename, sniffer_service
from app.services.manager_detector import trigger_manager, detect_managers
from app.services.cinema_catalog import cinema_catalog, get_streamable_message
from app.services.rate_governor import rate_governor
from app.services.stream_cache import stream_cache_service
from app.services.subtitle_service import subtitle_service
from app.services.vlc_playback import playback_grants
from app.services.stream_buffer import stream_buffer, _SLIDING_STREAM_BUFFER, StreamSlidingBuffer
from app.services.stream_engine import stream_engine
from app.routes.proxy_thumbnails import get_media_thumbnail

logger = logging.getLogger("proxy_streaming")

router = APIRouter(tags=["proxy_streaming"])

FILE_REF_ERRORS = (
    errors.FileReferenceExpiredError,
    errors.FileReferenceInvalidError,
    errors.FileReferenceEmptyError,
    errors.FilerefUpgradeNeededError,
)

_STREAM_MESSAGE_CACHE = cinema_catalog._message_cache
_ACTIVE_STREAM_TASKS: Dict[Any, Tuple[asyncio.Task, int]] = {}
_ACTIVE_MEDIA_CONNS: DefaultDict[Tuple[str, int], Set[asyncio.Task]] = defaultdict(set)
_ACTIVE_STREAM_ITERS: Dict[Any, Any] = {}
_ACTIVE_PREFETCH_TASKS: Dict[Tuple[str, int], asyncio.Task] = {}
_PREBORROW_ACTIVE_DCS = set()
_PREBORROW_LOCK = asyncio.Lock()
from collections import OrderedDict as _OrderedDict
_STREAM_PROBE_CACHE: "_OrderedDict[Tuple[Any, ...], Dict[str, Any]]" = _OrderedDict()
_MAX_STREAM_PROBE_CACHE = 512
_PROBE_INFLIGHT: Dict[Tuple[Any, ...], asyncio.Future] = {}


_ACTIVE_TRANSMUX_PROCS: Dict[tuple, Any] = {}


async def shutdown_transmux_procs() -> None:
    """Drain and reap all active ffmpeg transmux processes during application shutdown."""
    entries = list(_ACTIVE_TRANSMUX_PROCS.values())
    _ACTIVE_TRANSMUX_PROCS.clear()
    for entry in entries:
        try:
            await _cleanup_transmux_entry(entry)
        except Exception as e:
            logger.debug(f"Transmux shutdown cleanup error: {e}")


async def _cleanup_transmux_entry(entry: Any) -> None:
    """Stop feeder/stderr tasks and kill+reap an ffmpeg transmux process without leaving zombies."""
    if entry is None:
        return
    if isinstance(entry, tuple) and len(entry) == 4:
        proc, stop_ev, f_task, s_task = entry
    else:
        proc, stop_ev, f_task, s_task = entry, None, None, None
    if stop_ev is not None:
        stop_ev.set()
    for t in (f_task, s_task):
        if t is not None and not t.done():
            t.cancel()
            try:
                await asyncio.wait_for(asyncio.shield(t), timeout=1.0)
            except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
                pass
    if proc is not None:
        if getattr(proc, "returncode", None) is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            except Exception:
                pass
        try:
            await asyncio.wait_for(asyncio.shield(proc.wait()), timeout=2.0)
        except (asyncio.TimeoutError, ProcessLookupError, Exception):
            pass


class StreamIteratorHandle:
    """Atomic cancellation handle for pipelined MTProto streamer & fallback iterators."""
    def __init__(
        self,
        stop_event: asyncio.Event,
        task: Optional[asyncio.Task] = None,
        it: Optional[Any] = None,
        req_id: str = "",
        start: int = 0,
        length: int = 0,
        is_playback_stream: bool = False,
        is_probe: bool = False
    ):
        self.stop_event = stop_event
        self.task = task
        self.it = it
        self.req_id = req_id
        self.start = start
        self.length = length
        self.is_playback_stream = is_playback_stream
        self.is_probe = is_probe

    async def close(self):
        self.stop_event.set()
        if self.task and not self.task.done():
            self.task.cancel()
            try:
                await asyncio.wait_for(asyncio.shield(self.task), timeout=1.5)
            except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
                pass
        if self.it is not None and hasattr(self.it, "aclose"):
            try:
                if inspect.getasyncgenstate(self.it) in (inspect.AGEN_CREATED, inspect.AGEN_SUSPENDED):
                    await self.it.aclose()
            except Exception:
                pass


async def _resolve_streaming_client(
    request: Optional[Request],
    chat_id: str = "",
    message_id: int = 0,
    enforce_mt_guard: bool = False,
):
    """Resolve the Telegram client for single-tenant or v3 multi-tenant streaming."""
    from app.auth import _get_verified_principal
    principal = _get_verified_principal(request) if request is not None else None
    raw_grant = getattr(getattr(request, "state", None), "grant", None) if request is not None else None
    grant = raw_grant if (raw_grant is not None and isinstance(getattr(raw_grant, "user_id", None), (str, uuid.UUID))) else None
    tenant_user_id = principal.user_id if principal else (grant.user_id if grant else None)

    grant_token = None
    try:
        grant_token = request.query_params.get("grant") or request.query_params.get("playback_token")
    except Exception:
        pass
    if grant_token:
        is_token_valid = grant is not None
        if not is_token_valid:
            try:
                from app.services.playback_grants import playback_grant_service
                verified = playback_grant_service.verify_playback_token(
                    grant_token,
                    chat_id,
                    message_id,
                    operation="stream",
                    tenant_id=tenant_user_id,
                )
                is_token_valid = verified is not None
                if verified is not None and hasattr(verified, "user_id"):
                    grant = verified
                    if tenant_user_id is None:
                        tenant_user_id = verified.user_id
            except Exception:
                is_token_valid = False
        if not is_token_valid:
            raise HTTPException(status_code=403, detail="Forbidden: Playback token is invalid, expired, or revoked.")

    if tenant_user_id:
        from app.telegram.client_manager import multi_tenant_manager
        from app.auth_v3.session_service import Principal
        t_principal = principal or Principal(
            user_id=grant.user_id,
            session_id=uuid.uuid4(),
            device_id=None,
            role="user",
            display_name="GrantUser"
        )
        client = await multi_tenant_manager.get_client(t_principal, account_id=getattr(grant, "account_id", None))
        if not client or not client.is_connected():
            raise HTTPException(status_code=503, detail="Telegram client is not connected.")
        return client, principal, grant, tenant_user_id

    if enforce_mt_guard:
        from app.config import MULTI_TENANT_STREAMING_ENABLED
        is_mt = MULTI_TENANT_STREAMING_ENABLED or os.getenv("MULTI_TENANT_STREAMING_ENABLED", "").lower() in ("true", "1", "yes")
        if is_mt:
            raise HTTPException(status_code=401, detail="Authentication required: No tenant session or playback grant provided.")

    client = await TelegramClientManager.get_client()
    if not client or not client.is_connected():
        raise HTTPException(status_code=503, detail="Telegram client is not connected.")
    return client, principal, grant, None


async def _safe_drain_task(t: asyncio.Task):
    try:
        await asyncio.wait_for(asyncio.shield(t), timeout=2.0)
    except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
        pass


def parse_http_range(range_header: str, file_size: int) -> Tuple[int, int, int, Optional[Response]]:
    """
    Parses HTTP Range header per RFC 9110 / RFC 7233.
    Returns: (start, end, status_code, error_response)
    - If no Range header and file_size <= 0: (0, 0, 200, None)
    - If Range header on empty file (file_size <= 0): 416 Range Not Satisfiable (Content-Range: bytes */0)
    - If no Range header: (0, file_size - 1, 200, None)
    - If valid single range: (start, end, 206, None)
    - If valid multi-range (RFC 9110 Section 14.2): ignore Range header and return full representation (0, file_size - 1, 200, None)
    - If unsatisfiable / malformed: returns 416 Range Not Satisfiable response (Content-Range: bytes */{file_size})
    """
    if not range_header:
        if file_size <= 0:
            return 0, -1, 200, None
        return 0, file_size - 1, 200, None

    if file_size <= 0:
        # RFC 9110 Section 14.1.2: Any range on a 0-length representation is unsatisfiable
        return 0, 0, 416, Response(
            status_code=416,
            headers={
                "Content-Range": "bytes */0",
                "Accept-Ranges": "bytes"
            }
        )

    range_str = range_header.strip()
    if not range_str.lower().startswith("bytes="):
        return 0, file_size - 1, 416, Response(
            status_code=416,
            headers={
                "Content-Range": f"bytes */{file_size}",
                "Accept-Ranges": "bytes"
            }
        )

    ranges_spec = range_str[6:].strip()
    if not ranges_spec:
        return 0, file_size - 1, 416, Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"}
        )

    # Multi-range handling per RFC 9110 Section 14.2:
    # If the server does not support multipart/byteranges, it MAY ignore the Range header
    # and serve the full content with HTTP 200 OK, provided at least one requested range is satisfiable.
    # If ALL requested ranges are unsatisfiable or malformed, return 416 Range Not Satisfiable.
    if "," in ranges_spec:
        parts = [p.strip() for p in ranges_spec.split(",") if p.strip()]
        if not parts:
            return 0, file_size - 1, 416, Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"}
            )

        has_satisfiable = False
        for part in parts:
            suffix_m = re.fullmatch(r"-(\d+)", part)
            if suffix_m:
                suffix_len = int(suffix_m.group(1))
                if suffix_len > 0:
                    has_satisfiable = True
                    break
                continue
            std_m = re.fullmatch(r"(\d+)-(\d*)", part)
            if std_m:
                p_start = int(std_m.group(1))
                p_end_str = std_m.group(2)
                if p_start < file_size:
                    if p_end_str:
                        p_end = int(p_end_str)
                        if p_end >= p_start:
                            has_satisfiable = True
                            break
                    else:
                        has_satisfiable = True
                        break

        if has_satisfiable:
            # Ignore Range header for multi-range and return full representation (200 OK)
            return 0, file_size - 1, 200, None
        else:
            return 0, file_size - 1, 416, Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"}
            )

    # Single range handling
    # Case 1: Suffix range bytes=-500 (last 500 bytes of the file)
    suffix_match = re.fullmatch(r"-(\d+)", ranges_spec)
    if suffix_match:
        suffix_len = int(suffix_match.group(1))
        if suffix_len <= 0:
            return 0, file_size - 1, 416, Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"}
            )
        start = max(0, file_size - suffix_len)
        end = file_size - 1
        return start, end, 206, None

    # Case 2: Standard range bytes=start-end or bytes=start-
    std_match = re.fullmatch(r"(\d+)-(\d*)", ranges_spec)
    if not std_match:
        return 0, file_size - 1, 416, Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"}
        )

    start = int(std_match.group(1))
    end_str = std_match.group(2)

    # Unsatisfiable if start is past EOF
    if start >= file_size:
        return 0, file_size - 1, 416, Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"}
        )

    if end_str:
        end = int(end_str)
        if end < start:
            return 0, file_size - 1, 416, Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"}
            )
        end = min(end, file_size - 1)
    else:
        end = file_size - 1

    return start, end, 206, None


async def _prefetch_non_watched_blocks(client, message, chat_id: str, message_id: int, file_size: int, filename: str, start_block: int = 0):
    pass


async def prewarm_media_stream(client, chat_id: Union[str, int], message_id: int, message: Any):
    """
    Prewarms keyframe and metadata buffers for high-speed streaming playback.
    """
    try:
        clean_chat_id: Union[int, str] = chat_id
        if clean_chat_id != "me":
            try:
                clean_chat_id = int(chat_id)
            except ValueError:
                pass

        if not message or not getattr(message, "file", None):
            return

        file_size = int(getattr(message.file, "size", 0))
        if file_size <= 0:
            return

        raw_t_uid = getattr(client, "_tenant_user_id", None)
        t_uid = str(raw_t_uid).strip() if isinstance(raw_t_uid, (str, uuid.UUID)) and str(raw_t_uid).strip() not in ("", "default", "None") else None
        norm_chat_id = StreamSlidingBuffer._canonical_cid(clean_chat_id)
        media_key = (str(t_uid or "default"), norm_chat_id, message_id)

        # 0. Prewarm Rust foreign-DC auth immediately (fire-and-forget)
        try:
            f_info = utils._get_file_info(message.media) if hasattr(message, "media") else None
            media_dc_id = getattr(f_info, "dc_id", None)
            if media_dc_id:
                from app.services.rust_bridge import rust_bridge
                from app.task_utils import spawn_background_task
                acc_idx = max(0, (getattr(client, "_turbo_slot", 1) or 1) - 1)
                if t_uid is None or app_config.RUST_MULTI_TENANT_ENABLED:
                    async def _prewarm_rust_dc():
                        if await rust_bridge.is_healthy():
                            await rust_bridge.ensure_dc_authed(int(media_dc_id), account_idx=acc_idx, tenant_id=t_uid)
                    spawn_background_task(_prewarm_rust_dc(), name=f"prewarm_dc_{media_dc_id}", task_logger=logger)
        except Exception:
            pass

        # 1. Prewarm head buffer (first 1MB) + tail (handled inside stream_buffer.prewarm_media)
        existing_prewarm = _ACTIVE_PREFETCH_TASKS.get(media_key)
        if existing_prewarm and not existing_prewarm.done():
            return
        if not _SLIDING_STREAM_BUFFER.get_slice(norm_chat_id, message_id, 0, 1024 * 1024, tenant_id=t_uid):
            from app.task_utils import spawn_background_task
            head_task = spawn_background_task(
                stream_buffer.prewarm_media(client, clean_chat_id, message_id, file_size, tenant_id=t_uid),
                name=f"prewarm_head_{norm_chat_id}_{message_id}",
                task_logger=logger,
            )
            if head_task is not None:
                _ACTIVE_PREFETCH_TASKS[media_key] = head_task
                head_task.add_done_callback(
                    lambda _t: _ACTIVE_PREFETCH_TASKS.pop(media_key, None)
                    if _ACTIVE_PREFETCH_TASKS.get(media_key) is _t
                    else None
                )
        elif file_size > 2 * 1024 * 1024 and not _SLIDING_STREAM_BUFFER.get_tail_entry(clean_chat_id, message_id, tenant_id=t_uid):
            from app.task_utils import spawn_background_task
            tail_task = spawn_background_task(
                _SLIDING_STREAM_BUFFER.prewarm_tail(client, clean_chat_id, message_id, message, file_size, tenant_id=t_uid),
                name=f"prewarm_tail_{norm_chat_id}_{message_id}",
                task_logger=logger,
            )
            if tail_task is not None:
                _ACTIVE_PREFETCH_TASKS[media_key] = tail_task
                tail_task.add_done_callback(
                    lambda _t: _ACTIVE_PREFETCH_TASKS.pop(media_key, None)
                    if _ACTIVE_PREFETCH_TASKS.get(media_key) is _t
                    else None
                )
    except Exception as e:
        logger.debug(f"Prewarm notice for {chat_id}/{message_id}: {e}")


def compute_dynamic_align_unit(file_size: int, start: int, length: int, user_agent: str = "") -> int:
    """
    Adaptive MTProto chunk alignment strategy:
    - 128 KB for header probing / tiny seeks (<50ms response)
    - 256 KB for fast-forward scrubbing & mid-stream seeks
    - 512 KB for standard continuous video streaming
    - 1024 KB for large multi-part download manager requests
    """
    ua = user_agent.lower()
    is_download_manager = any(dm in ua for dm in ("fdm", "aria2", "idm", "wget", "curl", "freedownloadmanager", "libcurl", "persepolis", "kget", "neatdm"))

    if length <= 2 * 1024 * 1024:
        return 128 * 1024  # 128 KB for ultra-fast <50ms header/keyframe response

    if start > 0 and not is_download_manager:
        if length <= 8 * 1024 * 1024:
            return 256 * 1024  # 256 KB for instant keyframe scrubbing
        return 512 * 1024

    if is_download_manager and length > 16 * 1024 * 1024:
        return 512 * 1024  # Capped at 512 KB to avoid 1 MiB MessageContainer panic

    return 512 * 1024


@router.api_route("/dl/{chat_id}/{message_id}", methods=["GET", "HEAD"])
@router.api_route("/dl/{chat_id}/{message_id}/{filename}", methods=["GET", "HEAD"])
@router.api_route("/dl/{chat_id}/{message_id}/{filename:path}", methods=["GET", "HEAD"])
async def handle_proxy_download(
    chat_id: str,
    message_id: int,
    request: Request,
    filename: Optional[str] = None,
    _auth = Depends(verify_auth)
):
    if filename == "thumb":
        return await get_media_thumbnail(chat_id, message_id, request=request)

    t_admission = time.monotonic()

    # Resolve Tenant Context if v3 session or Playback Grant is present
    from app.auth import _get_verified_principal
    principal = _get_verified_principal(request)
    raw_grant = getattr(getattr(request, "state", None), "grant", None)
    grant = raw_grant if (raw_grant is not None and isinstance(getattr(raw_grant, "user_id", None), (str, uuid.UUID))) else None
    tenant_user_id = principal.user_id if principal else (grant.user_id if grant else None)

    # Defense-in-depth: enforce playback token validity even if middleware was bypassed
    grant_token = None
    try:
        grant_token = request.query_params.get("grant") or request.query_params.get("playback_token")
    except Exception:
        pass
    if grant_token:
        is_token_valid = False
        if grant is not None:
            is_token_valid = True
        else:
            try:
                from app.services.playback_grants import playback_grant_service
                verified = playback_grant_service.verify_playback_token(
                    grant_token,
                    chat_id,
                    message_id,
                    operation="download",
                    tenant_id=tenant_user_id,
                    allow_stream_fallback=not bool(request.query_params.get("download")),
                )
                is_token_valid = verified is not None
                if verified is not None and hasattr(verified, "user_id"):
                    grant = verified
                    if tenant_user_id is None:
                        tenant_user_id = verified.user_id
            except Exception:
                is_token_valid = False
        if not is_token_valid:
            raise HTTPException(status_code=403, detail="Forbidden: Playback token is invalid, expired, or revoked.")

    try:
        if tenant_user_id:
            from app.telegram.client_manager import multi_tenant_manager
            from app.auth_v3.session_service import Principal
            t_principal = principal or Principal(
                user_id=grant.user_id,
                session_id=uuid.uuid4(),
                device_id=None,
                role="user",
                display_name="GrantUser"
            )
            client = await multi_tenant_manager.get_client(t_principal, account_id=getattr(grant, "account_id", None))
            is_auth = await client.is_user_authorized()
            if not is_auth:
                raise HTTPException(status_code=401, detail="Telegram account not authorized.")
        else:
            from app.config import MULTI_TENANT_STREAMING_ENABLED
            is_mt = MULTI_TENANT_STREAMING_ENABLED or os.getenv("MULTI_TENANT_STREAMING_ENABLED", "").lower() in ("true", "1", "yes")
            if is_mt:
                raise HTTPException(status_code=401, detail="Authentication required: No tenant session or playback grant provided.")
            # Give client up to 10s to reconnect if network interface is switching (e.g. WiFi to Hotspot/Cellular)
            connected = await TelegramClientManager.ensure_connected(timeout=10.0)
            client = await TelegramClientManager.get_client()
            is_auth = await client.is_user_authorized() if (client and hasattr(client, "is_user_authorized")) else await TelegramClientManager.is_authorized()
            if not is_auth:
                raise HTTPException(status_code=401, detail="Telegram client not authorized.")
            if not connected or not client or not client.is_connected():
                raise HTTPException(status_code=503, detail="Telegram network connection temporarily unavailable. Please retry.")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Could not get Telegram client: {e}")
        raise HTTPException(status_code=500, detail=f"Telegram client error: {str(e)}")

    clean_chat_id: Union[int, str] = chat_id
    from app.services.peer_identity import resolve_authorized_account_id
    my_id = await resolve_authorized_account_id(client, allow_rpc=False)
    if not my_id and tenant_user_id is None:
        my_info = TelegramClientManager.get_cached_me() or {}
        my_id = my_info.get("id")
    if chat_id == "me" or (my_id and str(chat_id) in (str(my_id), f"-100{my_id}")):
        clean_chat_id = "me"
    else:
        try:
            clean_chat_id = int(chat_id)
        except ValueError:
            clean_chat_id = chat_id

    t_uid_str = str(tenant_user_id) if tenant_user_id else None
    message = await get_streamable_message(client, clean_chat_id, message_id, user_id=t_uid_str)
    if not message or not message.media or not hasattr(message, "file") or not message.file:
        message = await get_streamable_message(client, clean_chat_id, message_id, force_refresh=True, user_id=t_uid_str)
    if not message or not message.media or not hasattr(message, "file") or not message.file:
        clean_str = str(clean_chat_id).strip()
        alt_ids = []
        if not clean_str.startswith("-") and clean_str.isdigit():
            alt_ids.append(int(f"-100{clean_str}"))
        elif clean_str.startswith("-100"):
            alt_ids.append(int(clean_str[4:]))
        for alt_id in alt_ids:
            try:
                message = await get_streamable_message(client, alt_id, message_id, force_refresh=True, user_id=t_uid_str)
                if message and getattr(message, "media", None) and getattr(message, "file", None):
                    clean_chat_id = alt_id
                    break
            except Exception:
                pass
    if not message or not message.media or not hasattr(message, "file") or not message.file:
        if not client.is_connected():
            raise HTTPException(status_code=503, detail="Telegram connection temporarily unavailable. Please retry.", headers={"Retry-After": "3"})
        raise HTTPException(status_code=404, detail="Message not found or contains no media.")

    file_size = int(message.file.size)
    file_info = utils._get_file_info(message.media) if hasattr(message, "media") else None
    media_dc_id = getattr(file_info, "dc_id", None)
    session_dc = getattr(getattr(client, "session", None), "dc_id", None)
    if media_dc_id and session_dc and media_dc_id != session_dc and hasattr(client, "_borrow_exported_sender"):
        borrowed = getattr(client, "_borrowed_senders", {}).get(media_dc_id)
        if not borrowed or not borrowed[1] or not borrowed[1].is_connected():
            async def _safe_preborrow(dc: int):
                async with _PREBORROW_LOCK:
                    if dc in _PREBORROW_ACTIVE_DCS or rate_governor.is_cooling_down or rate_governor.is_client_cooling_down(client):
                        return
                    _PREBORROW_ACTIVE_DCS.add(dc)
                try:
                    b = getattr(client, "_borrowed_senders", {}).get(dc)
                    if not b or not b[1] or not b[1].is_connected():
                        await client._borrow_exported_sender(dc)
                except errors.FloodWaitError as fwe:
                    rate_governor.report_flood_wait(fwe.seconds, reason=f"ExportAuth DC {dc}", client=client)
                except Exception:
                    pass
                finally:
                    async with _PREBORROW_LOCK:
                        _PREBORROW_ACTIVE_DCS.discard(dc)
            from app.task_utils import spawn_background_task
            spawn_background_task(_safe_preborrow(media_dc_id), name=f"preborrow_dc_{media_dc_id}", task_logger=logger)

    raw_name = message.file.name if message.file.name else f"tg_media_{message_id}.bin"
    raw_name = "".join([c for c in raw_name if (c.isalnum() or c in " .-_()")]).strip()
    import urllib.parse
    real_name = auto_rename(raw_name)
    if filename and filename != "thumb" and not filename.startswith("tg_media_") and not filename.startswith("video_"):
        clean_name = urllib.parse.unquote(filename)
    else:
        clean_name = real_name

    range_header = request.headers.get("Range", "")
    start, end, status_code, err_resp = parse_http_range(range_header, file_size)
    if err_resp:
        return err_resp

    length = max(0, int(end - start + 1))
    norm_chat_id = StreamSlidingBuffer._canonical_cid(clean_chat_id)
    media_key = (str(tenant_user_id or "default"), norm_chat_id, message_id)
    user_agent = request.headers.get("User-Agent", "")
    ua_lower = user_agent.lower()

    try:
        query_params = request.query_params
    except Exception:
        query_params = {}
    has_dm_query = query_params.get("dm") in ("1", "true") or query_params.get("download") in ("1", "true")
    is_fdm_ua = any(dm in ua_lower for dm in ("fdm", "freedownloadmanager"))
    is_known_dm_ua = is_fdm_ua or any(dm in ua_lower for dm in ("aria2", "idm", "wget", "curl", "libcurl", "persepolis", "kget", "neatdm"))
    pragma_no_cache = "no-cache" in request.headers.get("pragma", "").lower()
    cc_no_cache = "no-cache" in request.headers.get("cache-control", "").lower()
    has_keepalive = request.headers.get("connection", "").lower() == "keep-alive"
    no_sec_fetch = "sec-fetch-dest" not in request.headers

    player_names = ("vlc", "mpv", "lavf", "libvlc", "quicktime", "exoplayer", "iina", "clapper")
    is_dedicated_player = any(p in ua_lower for p in player_names)
    sec_fetch_dest = request.headers.get("sec-fetch-dest", "").lower()
    is_browser_media = sec_fetch_dest in ("video", "audio")

    has_playback_auth = bool(grant_token or grant or request.headers.get("X-Playback-Session-Id"))
    if has_dm_query or is_known_dm_ua:
        is_media_player = False
        is_dm = True
    elif is_dedicated_player or is_browser_media or has_playback_auth:
        is_media_player = True
        is_dm = False
    else:
        is_spoofed_dm = (pragma_no_cache or cc_no_cache) and has_keepalive and no_sec_fetch
        is_multi_conn = len(_ACTIVE_MEDIA_CONNS.get(media_key, ())) > 1
        is_dm = is_spoofed_dm and is_multi_conn
        is_media_player = not is_dm

    ext = os.path.splitext(clean_name)[1].lower()
    content_type = "application/octet-stream"
    if ext in (".mp4", ".m4v", ".mov"):
        content_type = "video/mp4"
    elif ext == ".webm":
        content_type = "video/webm"
    elif ext in (".mkv", ".matroska"):
        content_type = "video/x-matroska"
    elif ext in (".mp3", ".m4a", ".aac", ".flac", ".ogg", ".wav"):
        content_type = f"audio/{ext.lstrip('.')}"
    elif hasattr(message.file, "mime_type") and message.file.mime_type:
        content_type = message.file.mime_type

    # RFC 5987 / 6266 standard content disposition: ASCII fallback + UTF-8 percent-encoded filename
    safe_ascii = re.sub(r'[^\x20-\x7E]', '_', clean_name).replace('"', '\\"')
    safe_utf8 = urllib.parse.quote(clean_name, encoding="utf-8")
    content_disp = f'inline; filename="{safe_ascii}"; filename*=UTF-8\'\'{safe_utf8}'

    headers = {
        "Content-Type": content_type,
        "Content-Disposition": content_disp,
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
        "ETag": f'"{str(tenant_user_id or "default")}_{norm_chat_id}_{message_id}_{file_size}"',
        "X-Accel-Buffering": "no",
        "X-Content-Type-Options": "nosniff",
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Expose-Headers": "Content-Range, Content-Length, Accept-Ranges, Content-Disposition, ETag",
        "Cache-Control": "private, no-store",
        "Connection": "keep-alive",
        "Keep-Alive": "timeout=60, max=1000",
    }

    if status_code == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"

    if hasattr(message, "date") and message.date:
        headers["Last-Modified"] = email.utils.formatdate(timeval=message.date.timestamp(), usegmt=True)

    if_none_match = request.headers.get("If-None-Match", "").strip()
    if if_none_match:
        etag_val = headers["ETag"].strip('"')
        req_tags = [t.strip().strip('"') for t in if_none_match.split(",")]
        if "*" in req_tags or etag_val in req_tags or headers["ETag"] in if_none_match:
            return Response(status_code=304, headers=headers)

    if_range = request.headers.get("If-Range", "").strip()
    if if_range:
        etag_val = headers["ETag"].strip('"')
        clean_if_range = if_range.strip('"')
        etag_match = (clean_if_range == etag_val or clean_if_range == headers.get("ETag", ""))
        date_match = False
        if not etag_match and "Last-Modified" in headers:
            try:
                req_dt = email.utils.parsedate_to_datetime(if_range)
                cur_dt = email.utils.parsedate_to_datetime(headers["Last-Modified"])
                date_match = int(req_dt.timestamp()) == int(cur_dt.timestamp())
            except Exception:
                date_match = False
        if not (etag_match or date_match):
            start = 0
            end = file_size - 1 if file_size > 0 else -1
            length = max(0, file_size)
            status_code = 200
            headers["Content-Length"] = str(length)
            headers.pop("Content-Range", None)

    if request.method == "HEAD":
        return Response(status_code=status_code, headers=headers)

    if file_size <= 0:
        return Response(content=b"", status_code=status_code, headers=headers)

    from app.services.playback_diagnostics import playback_diagnostics
    _diag_key = playback_diagnostics.make_key(norm_chat_id, message_id)
    _diag_sess = playback_diagnostics._sessions.get(_diag_key)
    _diag_has_first_req = bool(_diag_sess and (_diag_sess.get("summary") or {}).get("first_request_mono") is not None)
    _is_diag_seek = bool(_diag_has_first_req and start > 0)
    if not _diag_has_first_req:
        playback_diagnostics.record(
            norm_chat_id,
            message_id,
            "first_http_request",
            t_admission_mono=t_admission,
            filename=clean_name,
        )
    elif _is_diag_seek:
        playback_diagnostics.record(
            norm_chat_id,
            message_id,
            "seek_request",
            t_admission_mono=t_admission,
            range_start=start,
        )

    # 1. Check if complete media file is in local cache -> Instant <1ms serve
    cached_file = stream_cache_service.get_cached_file(str(chat_id), message_id, user_id=tenant_user_id)
    if cached_file and cached_file.exists() and cached_file.stat().st_size == file_size:
        logger.info(f"STREAM [{clean_name}] Local disk cache hit: {cached_file.name} (serving {length:,}B from offset {start:,})")
        playback_diagnostics.record(
            norm_chat_id,
            message_id,
            "seek_first_byte" if _is_diag_seek else "first_response_byte",
            t_admission_mono=t_admission,
            source="cache",
            range_start=start,
        )
        async def cached_streamer():
            with open(cached_file, "rb") as f:
                f.seek(start)
                rem = length
                while rem > 0:
                    read_sz = min(rem, 1024 * 1024)
                    chunk = f.read(read_sz)
                    if not chunk:
                        raise RuntimeError(f"Cached file {cached_file.name} truncated mid-stream ({rem} bytes remaining)")
                    yield chunk
                    rem -= len(chunk)
                    await asyncio.sleep(0)

        return StreamingResponse(
            cached_streamer(),
            status_code=status_code,
            headers=headers
        )

    # Pure Direct Zero-Disk Stream Pipeline (Zero background downloads, zero disk writes)
    client_name = user_agent.split()[0] if user_agent else "Client"
    logger.info(
        f"STREAM [{clean_name}] Incoming stream request from {client_name}: "
        f"Range={range_header or 'Full'} (start={start:,}, length={length:,}B, total={file_size:,}B)"
    )

    t_uid_str = str(tenant_user_id) if tenant_user_id else None
    cached_slice = _SLIDING_STREAM_BUFFER.get_slice(norm_chat_id, message_id, start, length, tenant_id=t_uid_str)
    if cached_slice and len(cached_slice) == length:
        logger.info(f"STREAM [{clean_name}] Instant RAM hit: 100% served from RAM buffer ({len(cached_slice):,}B, offset {start:,}) in 0.000s")
        playback_diagnostics.record(
            norm_chat_id,
            message_id,
            "seek_first_byte" if _is_diag_seek else "first_response_byte",
            t_admission_mono=t_admission,
            source="cache",
            range_start=start,
        )
        async def ram_streamer():
            yield cached_slice
        return StreamingResponse(ram_streamer(), status_code=status_code, headers=headers)

    if file_size > 0 and start >= (file_size - 4 * 1024 * 1024):
        tail_entry = _SLIDING_STREAM_BUFFER.get_tail_entry(norm_chat_id, message_id, tenant_id=t_uid_str) or _SLIDING_STREAM_BUFFER.get_tail_entry(str(chat_id), message_id, tenant_id=t_uid_str)
        if tail_entry:
            tail_offset = tail_entry.get("start", tail_entry.get("offset", 0))
            tail_data = tail_entry.get("data", b"")
            if tail_offset <= start < (tail_offset + len(tail_data)):
                slice_offset = start - tail_offset
                avail = len(tail_data) - slice_offset
                slice_len = min(length, avail)
                if slice_len == length:
                    probe_slice = bytes(tail_data[slice_offset:slice_offset + slice_len])
                    logger.info(f"STREAM [{clean_name}] Direct tail RAM hit: {len(probe_slice):,}B at offset {start:,} (0ms TTFB)")
                    return Response(content=probe_slice, status_code=status_code, headers=headers)

    is_tail_probe = (file_size > 0 and start >= max(0, file_size - 4 * 1024 * 1024))
    is_head_element_probe = (start > 0 and start < 1024 * 1024)
    is_bounded_probe = (length <= 2 * 1024 * 1024)
    is_probe_request = is_bounded_probe or is_tail_probe or is_head_element_probe
    is_playback_stream = not is_probe_request

    if is_probe_request and length <= 512 * 1024:
        chunk_size = 512 * 1024
        aligned_offset = (start // chunk_size) * chunk_size
        disk_probe = stream_cache_service.get_slice(norm_chat_id, message_id, start, length, user_id=t_uid_str)
        if not disk_probe:
            disk_probe = stream_cache_service.get_slice(str(chat_id), message_id, start, length, user_id=t_uid_str)
        if disk_probe and len(disk_probe) == length:
            _SLIDING_STREAM_BUFFER.push(norm_chat_id, message_id, start, disk_probe, tenant_id=t_uid_str)
            logger.info(f"STREAM [{clean_name}] Instant Disk probe hit: {len(disk_probe):,}B at offset {start:,}")
            return Response(content=disk_probe, status_code=status_code, headers=headers)

        dc_id = media_dc_id or getattr(getattr(client, "session", None), "dc_id", 5)
        file_loc = getattr(file_info, "location", None) if file_info else None
        if file_loc:
            # Join an already in-flight aligned fetch from StreamEngine if present for this slice
            joined_slice = await stream_engine.try_join_inflight_slice(
                norm_chat_id, message_id, aligned_offset, start, length, tenant_id=str(tenant_user_id or "default")
            )
            if joined_slice and len(joined_slice) == length:
                logger.info(f"STREAM [{clean_name}] Coalesced probe hit: {len(joined_slice):,}B at offset {start:,}")
                return Response(content=joined_slice, status_code=status_code, headers=headers)

            doc_id = getattr(file_loc, "id", None)
            access_hash = getattr(file_loc, "access_hash", None)
            file_ref = getattr(file_loc, "file_reference", None)
            if doc_id and access_hash and file_ref:
                is_non_default_tenant = bool(t_uid_str and str(t_uid_str).strip() not in ("", "default", "None"))
                rust_allowed = (not is_non_default_tenant) or bool(app_config.RUST_MULTI_TENANT_ENABLED)
                if rust_allowed:
                    try:
                        from app.services.rust_bridge import rust_bridge
                        if await rust_bridge.is_healthy():
                            slot = getattr(client, "_turbo_slot", None)
                            default_acc = (slot - 1) if isinstance(slot, int) and slot >= 1 else 0
                            probe_acc = default_acc
                            if (
                                default_acc == 0
                                and rate_governor.is_client_cooling_down(client)
                                and app_config.ENABLE_MULTI_ACCOUNT_TURBO
                            ):
                                has_second_account = False
                                if is_non_default_tenant:
                                    try:
                                        from app.telegram.turbo_pool import turbo_pool_manager
                                        pool = await turbo_pool_manager.get_pool(
                                            tenant_user_id if isinstance(tenant_user_id, uuid.UUID) else uuid.UUID(str(t_uid_str))
                                        )
                                        has_second_account = len([w for w in pool.workers.values() if getattr(w, "client", None)]) > 1
                                    except Exception:
                                        has_second_account = False
                                else:
                                    try:
                                        active_clients = await TelegramClientManager.get_active_streaming_clients()
                                        has_second_account = len(active_clients) > 1
                                    except Exception:
                                        has_second_account = False
                                if has_second_account:
                                    probe_acc = 1

                            auth_ok = True
                            if dc_id and not rust_bridge.is_dc_authed(t_uid_str, probe_acc, dc_id):
                                auth_ok = await rust_bridge.ensure_dc_authed(
                                    dc_id=int(dc_id),
                                    account_idx=probe_acc,
                                    tenant_id=t_uid_str,
                                    timeout=30.0,
                                )

                            if auth_ok:
                                rust_chunk = await rust_bridge.stream_chunk(
                                    dc_id=dc_id,
                                    doc_id=doc_id,
                                    access_hash=access_hash,
                                    file_reference=file_ref,
                                    offset=aligned_offset,
                                    limit=chunk_size,
                                    priority="high",
                                    account_idx=probe_acc,
                                    tenant_id=t_uid_str,
                                )
                                if rust_chunk and len(rust_chunk) > 0:
                                    _SLIDING_STREAM_BUFFER.push(norm_chat_id, message_id, aligned_offset, rust_chunk, tenant_id=t_uid_str)
                                    stream_cache_service.put_slice_async(norm_chat_id, message_id, aligned_offset, rust_chunk, user_id=t_uid_str)
                                    if file_size > 0 and aligned_offset >= (file_size - 4 * 1024 * 1024):
                                        _SLIDING_STREAM_BUFFER.push_tail(norm_chat_id, message_id, aligned_offset, rust_chunk, tenant_id=t_uid_str)
                                    slice_offset = start - aligned_offset
                                    probe_slice = rust_chunk[slice_offset:slice_offset + length]
                                    if len(probe_slice) == length:
                                        return Response(content=probe_slice, status_code=status_code, headers=headers)
                    except Exception as r_probe_err:
                        logger.debug(f"Rust direct probe fallback: {r_probe_err}")

            try:
                if rate_governor.is_client_cooling_down(client):
                    await rate_governor.wait_if_cooling_down(client=client)
                await rate_governor.acquire_chunk_slot(chunk_size, is_seek=True, client=client)
                req = GetFileRequest(file_loc, offset=aligned_offset, limit=chunk_size)
                res = None
                try:
                    async with sender_pool.borrow(client, dc_id, priority=is_media_player) as s:
                        res = await asyncio.wait_for(client._call(s, req, flood_sleep_threshold=0), timeout=8.0)
                except Exception as p_err:
                    if type(p_err).__name__ == "FloodWaitError" or "FloodWait" in str(p_err):
                        secs = int(getattr(p_err, "seconds", 5) or 5)
                        rate_governor.report_flood_wait(secs, f"Probe DC {dc_id}", client=client)
                        raise
                    res = await asyncio.wait_for(client(req, flood_sleep_threshold=0), timeout=8.0)

                data = getattr(res, "bytes", None) or (bytes(res) if isinstance(res, (bytes, bytearray)) else b"")
                if data:
                    _SLIDING_STREAM_BUFFER.push(norm_chat_id, message_id, aligned_offset, data, tenant_id=t_uid_str)
                    if file_size > 0 and aligned_offset >= (file_size - 4 * 1024 * 1024):
                        _SLIDING_STREAM_BUFFER.push_tail(norm_chat_id, message_id, aligned_offset, data, tenant_id=t_uid_str)

                    slice_offset = start - aligned_offset
                    probe_slice = data[slice_offset:slice_offset + length]
                    if len(probe_slice) == length:
                        logger.info(f"STREAM [{clean_name}] Direct probe delivered: {len(probe_slice):,}B at offset {start:,} (instant single shot)")
                        return Response(content=probe_slice, status_code=status_code, headers=headers)
            except Exception as probe_err:
                logger.debug(f"Direct probe fallback: {probe_err}")

    cached_prefix = None
    if cached_slice and len(cached_slice) > 0 and len(cached_slice) < length:
        cached_prefix = cached_slice

    if start == 0 and file_size > 2 * 1024 * 1024 and not _SLIDING_STREAM_BUFFER.get_tail_entry(norm_chat_id, message_id, tenant_id=t_uid_str):
        from app.task_utils import spawn_background_task
        scoped_mk = (str(tenant_user_id or "default"), norm_chat_id, message_id)
        pt = spawn_background_task(
            _SLIDING_STREAM_BUFFER.prewarm_tail(client, clean_chat_id, message_id, message, file_size, tenant_id=t_uid_str),
            name=f"prewarm_tail_{norm_chat_id}_{message_id}",
            task_logger=logger,
        )
        if pt is not None:
            _ACTIVE_PREFETCH_TASKS[scoped_mk] = pt
            pt.add_done_callback(lambda _t: _ACTIVE_PREFETCH_TASKS.pop(scoped_mk, None) if _ACTIVE_PREFETCH_TASKS.get(scoped_mk) is _t else None)

    tenant_id = str(tenant_user_id or "default")
    account_id = str(getattr(grant, "account_id", None) or "default")
    playback_session_id = request.headers.get("X-Playback-Session-Id") or request.cookies.get("tg_playback_session")
    if not playback_session_id:
        req_client_host = getattr(getattr(request, "client", None), "host", "127.0.0.1") or "127.0.0.1"
        norm_client_host = "127.0.0.1" if req_client_host in ("::1", "localhost", "testclient", "testserver") else req_client_host
        grant_scope = hashlib.sha256(grant_token.encode("utf-8")).hexdigest()[:8] if grant_token else ""
        ua_fingerprint = hashlib.sha256(f"{user_agent}_{norm_client_host}_{tenant_id}_{grant_scope}".encode("utf-8")).hexdigest()[:16]
        playback_session_id = f"sess_{ua_fingerprint}"

    req_id = f"req_{uuid.uuid4().hex[:8]}"
    curr_task = asyncio.current_task()
    session_key = (tenant_id, account_id, norm_chat_id, message_id, playback_session_id, req_id)

    stop_event = asyncio.Event()
    handle = StreamIteratorHandle(
        stop_event=stop_event,
        req_id=req_id,
        start=start,
        length=length,
        is_playback_stream=is_playback_stream,
        is_probe=is_probe_request
    )

    if curr_task and is_media_player and is_playback_stream:
        # RC-001: Only cancel genuinely superseded PLAYBACK streams within this tenant/account/session.
        # Concurrent metadata probes and independent players must coexist independently.
        superseded_any = False
        for sk, old_h in list(_ACTIVE_STREAM_ITERS.items()):
            if (
                len(sk) >= 6
                and sk[0] == tenant_id
                and sk[1] == account_id
                and sk[2] == norm_chat_id
                and sk[3] == message_id
                and sk[4] == playback_session_id
                and sk[5] != req_id
            ):
                if getattr(old_h, "is_playback_stream", False):
                    superseded_any = True
                    logger.info(
                        f"STREAM [{clean_name}] Cancelling superseded playback stream at offset {getattr(old_h, 'start', 0):,} "
                        f"(superseded by request at {start:,}, tenant={tenant_id}, session={playback_session_id}, req={req_id})"
                    )
                    _ACTIVE_STREAM_ITERS.pop(sk, None)
                    old_h.stop_event.set()
                    if old_h.task and not old_h.task.done():
                        old_h.task.cancel()
                        from app.task_utils import spawn_background_task
                        spawn_background_task(_safe_drain_task(old_h.task), name="drain_superseded_stream", task_logger=logger)
                    _ACTIVE_STREAM_TASKS.pop(sk, None)
        if start > 0 or superseded_any:
            stream_engine.advance_seek_generation(
                norm_chat_id, message_id, start,
                tenant_id=tenant_id, account_id=account_id, session_id=playback_session_id
            )

    if is_playback_stream:
        pref_t = _ACTIVE_PREFETCH_TASKS.pop((tenant_id, norm_chat_id, message_id), None) or _ACTIVE_PREFETCH_TASKS.pop(media_key, None)
        if pref_t and not pref_t.done():
            pref_t.cancel()

    _ACTIVE_STREAM_ITERS[session_key] = handle

    async def stream_wrapper():
        # RC-007: Store actual StreamingResponse iteration task, NOT the exited route handler task
        streaming_task = asyncio.current_task()
        handle.task = streaming_task
        if is_playback_stream:
            _ACTIVE_STREAM_TASKS[session_key] = (streaming_task, start)
        _ACTIVE_MEDIA_CONNS[media_key].add(streaming_task)

        if stop_event.is_set():
            return

        gen = None
        from app.config import ADAPTIVE_MULTI_TURBO_ENABLED
        if ADAPTIVE_MULTI_TURBO_ENABLED and tenant_user_id and not is_media_player and not is_fdm_ua:
            try:
                from app.telegram.turbo_pool import turbo_pool_manager
                pool = await turbo_pool_manager.get_pool(tenant_user_id)
                gen = pool.stream_byte_range(chat_id, message_id, start, start + length - 1)
            except Exception as turbo_err:
                logger.debug(f"Multi-turbo init fallback to stream_engine: {turbo_err}")
                gen = None

        used_turbo_pool = gen is not None
        turbo_accounts_serving = 1
        if used_turbo_pool:
            try:
                turbo_accounts_serving = max(
                    1,
                    sum(1 for w in pool.workers.values() if w.is_eligible and not w.is_cooling_down),
                )
            except Exception:
                turbo_accounts_serving = 1
        if gen is None:
            gen = stream_engine.stream_media(
                client=client,
                chat_id=chat_id,
                message_id=message_id,
                start=start,
                length=length,
                file_size=file_size,
                is_media_player=is_media_player,
                clean_name=clean_name,
                cached_prefix=cached_prefix,
                message=message,
                get_fresh_message_fn=get_streamable_message,
                external_stop_event=stop_event,
                request_id=req_id,
                tenant_id=tenant_id,
                account_id=account_id,
                session_id=playback_session_id,
                t_admission=t_admission
            )
        handle.it = gen

        bytes_yielded = 0
        try:
            async for chunk in gen:
                if stop_event.is_set():
                    break
                if bytes_yielded == 0:
                    playback_diagnostics.record(
                        norm_chat_id,
                        message_id,
                        "seek_first_byte" if _is_diag_seek else "first_response_byte",
                        t_admission_mono=t_admission,
                        source="telegram",
                        range_start=start,
                        accounts_serving=turbo_accounts_serving,
                    )
                bytes_yielded += len(chunk)
                yield chunk
        except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError, ClientDisconnect):
            return
        except Exception as e:
            if used_turbo_pool and not stop_event.is_set() and bytes_yielded < length:
                logger.warning(
                    f"Multi-turbo stream interrupted for {clean_name} at {bytes_yielded}/{length} ({e}); falling back to stream_engine."
                )
                fallback_gen = stream_engine.stream_media(
                    client=client,
                    chat_id=chat_id,
                    message_id=message_id,
                    start=start + bytes_yielded,
                    length=length - bytes_yielded,
                    file_size=file_size,
                    is_media_player=is_media_player,
                    clean_name=clean_name,
                    cached_prefix=cached_prefix if bytes_yielded == 0 else None,
                    message=message,
                    get_fresh_message_fn=get_streamable_message,
                    external_stop_event=stop_event,
                    request_id=req_id,
                    tenant_id=tenant_id,
                    account_id=account_id,
                    session_id=playback_session_id,
                    t_admission=t_admission,
                )
                handle.it = fallback_gen
                try:
                    async for chunk in fallback_gen:
                        if stop_event.is_set():
                            break
                        yield chunk
                except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError, ClientDisconnect):
                    return
                except Exception as fb_err:
                    logger.debug(f"Fallback stream wrapper notice for {clean_name}: {fb_err}")
                return
            logger.debug(f"Stream wrapper notice for {clean_name}: {e}")
            return
        finally:
            stop_event.set()
            # RC-004 Safe & Complete Teardown:
            # - AGEN_CREATED: instantiated but never entered
            # - AGEN_SUSPENDED: suspended at yield (e.g. after loop break or external task cancellation)
            # Both must be explicitly aclosed to run the generator's finally blocks immediately.
            # Never aclose if AGEN_RUNNING to avoid concurrent invocation collisions.
            for active_gen in (gen, handle.it):
                if active_gen is not None and hasattr(active_gen, "aclose"):
                    try:
                        state = inspect.getasyncgenstate(active_gen)
                        if state in (inspect.AGEN_CREATED, inspect.AGEN_SUSPENDED):
                            await active_gen.aclose()
                    except Exception as ce:
                        logger.debug(f"Generator aclose notice for {clean_name}: {ce}")

            if _ACTIVE_STREAM_ITERS.get(session_key) is handle:
                _ACTIVE_STREAM_ITERS.pop(session_key, None)
            entry = _ACTIVE_STREAM_TASKS.get(session_key)
            if entry and entry[0] is streaming_task:
                _ACTIVE_STREAM_TASKS.pop(session_key, None)
            if streaming_task:
                _ACTIVE_MEDIA_CONNS[media_key].discard(streaming_task)
            if not _ACTIVE_MEDIA_CONNS[media_key]:
                _ACTIVE_MEDIA_CONNS.pop(media_key, None)

    return StreamingResponse(
        stream_wrapper(),
        status_code=status_code,
        headers=headers
    )


@router.api_route("/stream/{chat_id}/{message_id}", methods=["GET", "HEAD"])
@router.api_route("/stream/{chat_id}/{message_id}/{filename}", methods=["GET", "HEAD"])
@router.api_route("/stream/{chat_id}/{message_id}/{filename:path}", methods=["GET", "HEAD"])
async def handle_transmux_stream(
    chat_id: str,
    message_id: int,
    request: Request,
    filename: Optional[str] = None,
    audio: int = 0,
    ss: float = 0.0,
    _auth = Depends(verify_auth)
):
    if filename == "thumb":
        return await get_media_thumbnail(chat_id, message_id, request=request)

    t_admission = time.monotonic()

    """
    Real-Time Zero-Disk FFmpeg Chunk-Based Transmuxing Stream with Local Cache Acceleration.
    Remuxes MKV, AVI, TS, and AC3/DTS containers into fragmented MP4 chunks.
    If cached on local disk, runs FFmpeg directly against local file (<10ms start & instant seeks).
    """
    # Resolve Tenant Context if v3 session or Playback Grant is present
    client, principal, grant, tenant_user_id = await _resolve_streaming_client(request, chat_id, message_id, enforce_mt_guard=True)
    t_uid_str = str(tenant_user_id) if tenant_user_id else None

    clean_chat_id: Union[int, str] = chat_id
    if chat_id != "me":
        try:
            clean_chat_id = int(chat_id)
        except ValueError:
            clean_chat_id = chat_id

    message = await get_streamable_message(client, clean_chat_id, message_id, user_id=t_uid_str)
    if not message or not message.media or not hasattr(message, "file") or not message.file:
        message = await get_streamable_message(client, clean_chat_id, message_id, force_refresh=True, user_id=t_uid_str)
    if not message or not message.media or not hasattr(message, "file") or not message.file:
        clean_str = str(clean_chat_id).strip()
        alt_ids = []
        if not clean_str.startswith("-") and clean_str.isdigit():
            alt_ids.append(int(f"-100{clean_str}"))
        elif clean_str.startswith("-100"):
            alt_ids.append(int(clean_str[4:]))
        for alt_id in alt_ids:
            try:
                message = await get_streamable_message(client, alt_id, message_id, force_refresh=True, user_id=t_uid_str)
                if message and getattr(message, "media", None) and getattr(message, "file", None):
                    clean_chat_id = alt_id
                    break
            except Exception:
                pass
    if not message or not message.media or not hasattr(message, "file") or not message.file:
        from app.task_utils import spawn_background_task
        spawn_background_task(cinema_catalog.remove_deleted_video(clean_chat_id, message_id, user_id=t_uid_str), name="transmux_rm_deleted", task_logger=logger)
        raise HTTPException(status_code=404, detail="Message not found or contains no media. It may have been deleted from Telegram.")

    raw_name = message.file.name if message.file.name else f"stream_{message_id}.mp4"
    file_size = int(message.file.size) if hasattr(message.file, "size") else 0
    import urllib.parse
    clean_name = urllib.parse.unquote(filename) if filename else auto_rename(raw_name)
    base_name = os.path.splitext(clean_name)[0] + ".mp4"
    safe_base_name = "".join(c for c in base_name if c not in '"\\\r\n') or f"stream_{message_id}.mp4"

    if request.method == "HEAD":
        return Response(status_code=200, headers={
            "Content-Type": "video/mp4",
            "Content-Disposition": f'inline; filename="{safe_base_name}"',
            "Accept-Ranges": "none",
        })

    # Check local cache
    cached_file = stream_cache_service.get_cached_file(str(chat_id), message_id, user_id=tenant_user_id)
    has_valid_cache = bool(cached_file and cached_file.exists() and (file_size <= 0 or cached_file.stat().st_size == file_size))
    input_target = str(cached_file) if has_valid_cache else "pipe:0"
    logged_target = input_target

    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel", "error",
        "-threads", "2",
        "-fflags", "+genpts",
    ]
    if input_target != "pipe:0":
        if ss > 0:
            cmd.extend(["-ss", str(ss), "-accurate_seek"])
        cmd.extend(["-i", input_target])
    elif ss > 0 and file_size > 0 and (request.url.hostname or "").lower() not in ("test", "testserver"):
        from urllib.parse import quote as _url_quote
        srv = request.scope.get("server")
        local_port = (
            srv[1]
            if (srv and len(srv) >= 2 and isinstance(srv[1], int) and srv[1] not in (0, 80))
            else int(getattr(app_config, "PROXY_PORT", 8088) or 8088)
        )
        if tenant_user_id is not None:
            from app.services.playback_grants import playback_grant_service
            loopback_token = playback_grant_service.issue_grant(
                user_id=tenant_user_id,
                chat_id=str(clean_chat_id),
                message_id=message_id,
                operation="stream",
                account_id=getattr(grant, "account_id", None),
                ttl_seconds=1800,
            )
        else:
            loopback_token = playback_grants.issue(str(clean_chat_id), message_id, ttl_seconds=1800)

        chat_seg = _url_quote(str(clean_chat_id), safe="")
        raw_name_str = raw_name if isinstance(raw_name, str) and raw_name.strip() else clean_name
        dl_name = _url_quote(str(raw_name_str or f"media_{message_id}.mkv"), safe="")
        base_dl_url = f"http://127.0.0.1:{local_port}/dl/{chat_seg}/{message_id}/{dl_name}"
        input_target = f"{base_dl_url}?grant={_url_quote(loopback_token, safe='')}"
        logged_target = f"{base_dl_url}?grant=[REDACTED]"
        transmux_sess_id = f"transmux_{uuid.uuid4().hex[:12]}"
        cmd.extend([
            "-seekable", "1",
            "-multiple_requests", "1",
            "-headers", f"X-Playback-Session-Id: {transmux_sess_id}\r\n",
            "-ss", str(ss),
            "-accurate_seek",
            "-i", input_target,
        ])
    else:
        cmd.extend(["-i", "pipe:0"])
        if ss > 0:
            cmd.extend(["-ss", str(ss)])

    cmd.extend([
        "-map", "0:v:0?",
        "-map", f"0:a:{audio}?",
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ac", "2",
        "-avoid_negative_ts", "make_zero",
        "-max_muxing_queue_size", "1024",
        "-movflags", "frag_keyframe+empty_moov+default_base_moof",
        "-frag_duration", "500000",
        "-f", "mp4",
        "pipe:1"
    ])

    logger.info(f"Transmux starting: target={logged_target} ss={ss} audio={audio}")
    transmux_sess_id = request.headers.get("X-Playback-Session-Id") or request.cookies.get("tg_playback_session") or getattr(getattr(request, "client", None), "host", "127.0.0.1") or "default"
    transmux_key = (str(tenant_user_id or "default"), StreamSlidingBuffer._canonical_cid(clean_chat_id), message_id, str(transmux_sess_id))
    prev_entry = _ACTIVE_TRANSMUX_PROCS.pop(transmux_key, None)
    if prev_entry is not None:
        await _cleanup_transmux_entry(prev_entry)
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE if input_target == "pipe:0" else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except Exception as e:
        logger.error(f"Failed to start FFmpeg process: {e}")
        raise HTTPException(status_code=500, detail="FFmpeg is not available on the server.")

    async def log_stderr():
        if not proc.stderr:
            return
        try:
            while True:
                err_data = await proc.stderr.read(8192)
                if not err_data:
                    break
                msg = err_data.decode(errors="ignore").strip()
                if msg:
                    logger.warning(f"FFmpeg stderr: {msg}")
        except asyncio.CancelledError:
            pass
        except Exception:
            pass

    stderr_task = asyncio.create_task(log_stderr())
    transmux_stop_event = asyncio.Event()
    tenant_id = str(tenant_user_id or "default")
    account_id = str(getattr(grant, "account_id", None) or "default")

    # Feeder task: streams from Telegram via SFASE/Rust engine with media-player priority and pipes to proc.stdin
    async def feed_stdin():
        if input_target != "pipe:0" or not proc.stdin:
            return
        gen = None
        try:
            total_fed = 0
            total_file_size = file_size if file_size else 0
            gen = stream_engine.stream_media(
                client=client,
                chat_id=str(clean_chat_id),
                message_id=message_id,
                start=0,
                length=total_file_size,
                file_size=total_file_size,
                is_media_player=True,
                clean_name=clean_name,
                message=message,
                get_fresh_message_fn=get_streamable_message,
                external_stop_event=transmux_stop_event,
                tenant_id=tenant_id,
                account_id=account_id,
                t_admission=t_admission,
            )
            async for chunk in gen:
                if not chunk or transmux_stop_event.is_set() or proc.returncode is not None:
                    break
                if proc.stdin and not proc.stdin.is_closing():
                    proc.stdin.write(chunk)
                    await proc.stdin.drain()
                    total_fed += len(chunk)
                    await asyncio.sleep(0)
                else:
                    break
            logger.info(f"Feed stdin finished, total bytes fed to FFmpeg: {total_fed}")
        except (ConnectionResetError, ConnectionAbortedError, asyncio.CancelledError, BrokenPipeError) as be:
            logger.debug(f"Feed stdin pipe notice: {be}")
        except Exception as e:
            logger.warning(f"Feed stdin error: {e}")
        finally:
            import inspect
            if gen is not None and hasattr(gen, "aclose"):
                try:
                    if inspect.getasyncgenstate(gen) in (inspect.AGEN_CREATED, inspect.AGEN_SUSPENDED):
                        await gen.aclose()
                except Exception:
                    pass
            try:
                if proc.stdin and not proc.stdin.is_closing():
                    proc.stdin.close()
            except Exception:
                pass

    feeder_task = asyncio.create_task(feed_stdin())
    transmux_entry = (proc, transmux_stop_event, feeder_task, stderr_task)
    _ACTIVE_TRANSMUX_PROCS[transmux_key] = transmux_entry

    async def stream_output():
        if not proc.stdout:
            return
        total_out = 0
        try:
            while True:
                data = await proc.stdout.read(64 * 1024)
                if not data:
                    logger.info(f"Stream output EOF reached. Total out: {total_out}, returncode: {proc.returncode}")
                    break
                total_out += len(data)
                yield data
        except (ConnectionResetError, ConnectionAbortedError, asyncio.CancelledError, GeneratorExit):
            logger.debug("Transmux stream client disconnected or cancelled")
        finally:
            if _ACTIVE_TRANSMUX_PROCS.get(transmux_key) is transmux_entry:
                _ACTIVE_TRANSMUX_PROCS.pop(transmux_key, None)
            await _cleanup_transmux_entry(transmux_entry)

    headers = {
        "Content-Type": "video/mp4",
        "Content-Disposition": f'inline; filename="{safe_base_name}"',
        "Accept-Ranges": "none",
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0"
    }

    return StreamingResponse(
        stream_output(),
        media_type="video/mp4",
        headers=headers
    )


@router.get("/api/media/streams/{chat_id}/{message_id}", dependencies=[Depends(verify_auth)])
async def probe_media_streams(chat_id: str, message_id: int, request: Request):
    """
    Probes audio languages, video codecs, and embedded subtitle tracks for the player toolbar.
    Cached in memory for instant responses.
    """
    clean_chat_id: Union[int, str] = chat_id
    if chat_id != "me":
        try:
            clean_chat_id = int(chat_id)
        except ValueError:
            clean_chat_id = chat_id

    client, principal, grant, tenant_user_id = await _resolve_streaming_client(request, chat_id, message_id, enforce_mt_guard=True)
    cache_key = (str(tenant_user_id or "default"), clean_chat_id, message_id)
    if cache_key in _STREAM_PROBE_CACHE:
        _STREAM_PROBE_CACHE.move_to_end(cache_key)
        return _STREAM_PROBE_CACHE[cache_key]

    inflight_fut = _PROBE_INFLIGHT.get(cache_key)
    if inflight_fut is not None and not inflight_fut.done():
        return await asyncio.shield(inflight_fut)

    loop = asyncio.get_running_loop()
    my_probe_fut = loop.create_future()
    _PROBE_INFLIGHT[cache_key] = my_probe_fut
    try:
        res_payload = await _probe_media_streams_impl(
            chat_id, clean_chat_id, message_id, client, grant, tenant_user_id, cache_key
        )
        if not my_probe_fut.done():
            my_probe_fut.set_result(res_payload)
        return res_payload
    except BaseException as exc:
        if not my_probe_fut.done():
            my_probe_fut.set_exception(exc)
        raise
    finally:
        if _PROBE_INFLIGHT.get(cache_key) is my_probe_fut:
            _PROBE_INFLIGHT.pop(cache_key, None)


async def _probe_media_streams_impl(
    chat_id: str,
    clean_chat_id: Union[int, str],
    message_id: int,
    client: Any,
    grant: Any,
    tenant_user_id: Optional[Any],
    cache_key: Tuple[Any, ...],
):

    t_uid_str = str(tenant_user_id) if tenant_user_id else None
    message = sniffer_service._message_cache.get((clean_chat_id, message_id)) if t_uid_str is None else None
    if not message or not getattr(message, "media", None):
        message = await get_streamable_message(client, clean_chat_id, message_id, user_id=t_uid_str)
    if not message or not getattr(message, "media", None):
        clean_str = str(clean_chat_id).strip()
        alt_ids = []
        if not clean_str.startswith("-") and clean_str.isdigit():
            alt_ids.append(int(f"-100{clean_str}"))
        elif clean_str.startswith("-100"):
            alt_ids.append(int(clean_str[4:]))
        for alt_id in alt_ids:
            try:
                message = await get_streamable_message(client, alt_id, message_id, user_id=t_uid_str)
                if message and getattr(message, "media", None):
                    clean_chat_id = alt_id
                    break
            except Exception:
                pass

    if not message or not message.media:
        raise HTTPException(status_code=404, detail="Media not found.")

    # Check local disk cache -> RAM sliding buffer -> stream_engine before raw iter_download
    file_size = int(getattr(getattr(message, "file", None), "size", 0) or 0)
    norm_chat_id = StreamSlidingBuffer._canonical_cid(clean_chat_id)
    cached_file = stream_cache_service.get_cached_file(str(chat_id), message_id, user_id=tenant_user_id)
    probe_limit = min(file_size, 2000 * 1024) if file_size > 0 else 2000 * 1024

    probe_target = "pipe:0"
    probe_buffer = bytearray()

    if cached_file and cached_file.exists() and (file_size <= 0 or cached_file.stat().st_size == file_size):
        probe_target = str(cached_file)
    else:
        ram_head = _SLIDING_STREAM_BUFFER.get_slice(norm_chat_id, message_id, 0, min(probe_limit, 1500 * 1024), tenant_id=t_uid_str)
        if ram_head:
            probe_buffer.extend(ram_head)
        else:
            async def _fetch_probe_via_engine():
                probe_stop = asyncio.Event()
                try:
                    async with aclosing(stream_engine.stream_media(
                        client=client,
                        chat_id=str(clean_chat_id),
                        message_id=message_id,
                        start=0,
                        length=probe_limit,
                        file_size=file_size,
                        is_media_player=True,
                        clean_name=getattr(getattr(message, "file", None), "name", f"probe_{message_id}") or f"probe_{message_id}",
                        message=message,
                        external_stop_event=probe_stop,
                        tenant_id=str(tenant_user_id or "default"),
                        account_id=str(getattr(grant, "account_id", None) or "default"),
                    )) as gen:
                        async for chunk in gen:
                            probe_buffer.extend(chunk)
                            if len(probe_buffer) >= probe_limit:
                                probe_stop.set()
                                break
                finally:
                    probe_stop.set()

            try:
                await asyncio.wait_for(_fetch_probe_via_engine(), timeout=20.0)
            except Exception as e:
                logger.debug(f"Probe stream_engine notice: {e}")

            if not probe_buffer:
                async def _fetch_probe_via_iter():
                    async with aclosing(client.iter_download(message.media, request_size=512*1024, chunk_size=512*1024)) as it:
                        async for chunk in it:
                            probe_buffer.extend(chunk)
                            if len(probe_buffer) >= probe_limit:
                                break

                try:
                    await asyncio.wait_for(_fetch_probe_via_iter(), timeout=15.0)
                except Exception as e:
                    logger.debug(f"Probe buffer notice: {e}")

    if probe_target == "pipe:0" and not probe_buffer:
        raise HTTPException(status_code=404, detail="Could not read stream headers.")

    try:
        ffprobe_cmd = [
            "ffprobe",
            "-v", "quiet",
            "-print_format", "json",
            "-show_streams",
            "-show_format",
            probe_target
        ]
        proc = await asyncio.create_subprocess_exec(
            *ffprobe_cmd,
            stdin=asyncio.subprocess.PIPE if probe_target == "pipe:0" else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        try:
            stdout_data, _ = await asyncio.wait_for(
                proc.communicate(input=bytes(probe_buffer) if probe_target == "pipe:0" else None),
                timeout=20.0,
            )
        except asyncio.TimeoutError:
            try:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            except Exception:
                pass
            raise HTTPException(status_code=504, detail="Media stream probe timed out.")
        import json
        raw_probe_out = stdout_data.decode("utf-8", errors="ignore").strip()
        if not raw_probe_out:
            raise HTTPException(status_code=502, detail="Media stream probe returned empty output.")
        try:
            probe_json = json.loads(raw_probe_out)
        except json.JSONDecodeError as je:
            logger.warning(f"ffprobe invalid JSON for {chat_id}/{message_id}: {je}")
            raise HTTPException(status_code=502, detail="Failed to parse media stream probe output.")

        ISO_LANG_NAMES = {
            "tam": "Tamil", "tel": "Telugu", "hin": "Hindi", "eng": "English",
            "mal": "Malayalam", "kan": "Kannada", "spa": "Spanish", "fre": "French",
            "fra": "French", "ger": "German", "deu": "German", "ita": "Italian",
            "rus": "Russian", "jpn": "Japanese", "kor": "Korean", "chi": "Chinese",
            "zho": "Chinese", "ara": "Arabic", "por": "Portuguese", "ben": "Bengali"
        }

        audio_tracks = []
        subtitle_tracks = []
        audio_idx = 0
        sub_idx = 0

        for st in probe_json.get("streams", []):
            ctype = st.get("codec_type")
            tags = st.get("tags", {}) or {}
            lang = (tags.get("language") or tags.get("lang") or "").lower()
            lang_name = ISO_LANG_NAMES.get(lang, lang.upper() if lang else "")
            title = tags.get("title") or ""
            codec = (st.get("codec_name") or "").upper()
            channels = st.get("channels", 2)
            ch_str = "5.1" if channels == 6 else ("7.1" if channels == 8 else f"{channels}.0")

            if ctype == "audio":
                if lang_name:
                    track_label = f"{lang_name} ({codec} {ch_str})"
                elif title and not title.lower().startswith("telegram"):
                    track_label = f"{title} ({codec})"
                else:
                    track_label = f"Audio {audio_idx + 1} ({codec} {ch_str})"

                audio_tracks.append({
                    "index": audio_idx,
                    "stream_index": st.get("index", audio_idx),
                    "language": lang,
                    "title": track_label,
                    "codec": codec,
                    "channels": channels
                })
                audio_idx += 1
            elif ctype == "subtitle":
                if lang_name:
                    sub_label = f"{lang_name} Subtitles"
                elif title and not title.lower().startswith("telegram"):
                    sub_label = title
                else:
                    sub_label = f"Subtitle {sub_idx + 1} ({codec})"

                subtitle_tracks.append({
                    "index": sub_idx,
                    "stream_index": st.get("index", sub_idx),
                    "language": lang,
                    "title": sub_label,
                    "codec": codec,
                    "vtt_url": f"/api/media/subtitles/{chat_id}/{message_id}/{sub_idx}.vtt"
                })
                sub_idx += 1

        from app.services.thumbnail import parse_ffprobe_metadata_json
        probed_duration, probed_w, probed_h = parse_ffprobe_metadata_json(probe_json)
        if probed_duration > 0:
            try:
                from app.services.cinema_catalog import cinema_catalog
                await cinema_catalog.update_video_duration(
                    chat_id,
                    message_id,
                    probed_duration,
                    width=probed_w,
                    height=probed_h,
                    user_id=t_uid_str,
                )
            except Exception:
                pass

        res = {
            "chat_id": str(chat_id),
            "message_id": message_id,
            "duration": probed_duration,
            "audio_tracks": audio_tracks,
            "subtitle_tracks": subtitle_tracks
        }
        _STREAM_PROBE_CACHE[cache_key] = res
        _STREAM_PROBE_CACHE.move_to_end(cache_key)
        while len(_STREAM_PROBE_CACHE) > _MAX_STREAM_PROBE_CACHE:
            _STREAM_PROBE_CACHE.popitem(last=False)
        return res
    except Exception as err:
        logger.warning(f"ffprobe stream probe error: {err}")
        return {
            "chat_id": str(chat_id),
            "message_id": message_id,
            "audio_tracks": [{"index": 0, "title": "Default Audio", "language": "def"}],
            "subtitle_tracks": []
        }


@router.get("/api/media/videos/{chat_id}", dependencies=[Depends(verify_auth)])
async def get_chat_videos(chat_id: str, request: Request, limit: int = 250, offset_id: int = 0, force_refresh: bool = False):
    """
    Fetches video archives from a Telegram channel, group, or Saved Messages for the Cinema tab.
    Delegates to CinemaCatalog deep module with Stale-While-Revalidate caching.
    """
    from app.auth import _get_verified_principal
    principal = _get_verified_principal(request) if request is not None else None
    if principal is not None:
        from app.telegram.client_manager import multi_tenant_manager
        client = await multi_tenant_manager.get_client(principal)
        tenant_uid = str(principal.user_id)
    else:
        client = await TelegramClientManager.get_client()
        tenant_uid = None
    return await cinema_catalog.get_videos(client, chat_id, limit, offset_id, force_refresh, user_id=tenant_uid)


@router.post("/api/proxy/trigger", dependencies=[Depends(verify_auth)])
async def trigger_proxy_download(
    request: Request,
    chat_id: Optional[Union[int, str]] = None,
    message_id: Optional[int] = None,
    manager: Optional[str] = "auto",
):
    from urllib.parse import urlparse, quote
    from app.auth import _get_verified_principal
    from app.config import PROXY_HOST, PROXY_PORT

    principal = _get_verified_principal(request)
    scope_uid = str(principal.user_id) if principal is not None else None

    body_data = {}
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        try:
            body_data = await request.json()
        except Exception:
            body_data = {}

    target_chat_id = chat_id if chat_id is not None else body_data.get("chat_id")
    target_msg_id = message_id if message_id is not None else body_data.get("message_id")
    target_manager = manager if (manager and manager != "auto") else body_data.get("manager", "auto")
    provided_url = body_data.get("url")

    def _extract_media_ref(url_path: str) -> Optional[Tuple[str, int]]:
        parts = [p for p in url_path.split("/") if p]
        if len(parts) >= 3 and parts[0] in ("dl", "stream") and parts[2].isdigit():
            return parts[1], int(parts[2])
        return None

    media_ref: Optional[Tuple[str, int]] = None
    if provided_url:
        raw_p = str(provided_url).strip()
        if raw_p.startswith("http://") or raw_p.startswith("https://"):
            parsed_u = urlparse(raw_p)
            allowed_hosts = {"127.0.0.1", "localhost", str(PROXY_HOST).lower()}
            host_ok = (parsed_u.hostname or "").lower() in allowed_hosts
            allowed_ports = {None, int(PROXY_PORT), 80, 443}
            port_ok = parsed_u.port in allowed_ports
            path_ok = parsed_u.path.startswith(("/dl/", "/stream/"))
            if not (host_ok and port_ok and path_ok):
                raise HTTPException(status_code=400, detail="Only local /dl/ or /stream/ media URLs may be triggered.")
            media_ref = _extract_media_ref(parsed_u.path)
            url = raw_p
        else:
            rel = raw_p if raw_p.startswith("/") else "/" + raw_p
            parsed_rel = urlparse(rel)
            if not parsed_rel.path.startswith(("/dl/", "/stream/")):
                raise HTTPException(status_code=400, detail="Only /dl/ or /stream/ paths may be triggered.")
            media_ref = _extract_media_ref(parsed_rel.path)
            url = f"http://{PROXY_HOST}:{PROXY_PORT}{rel}"
    elif target_chat_id is not None and target_msg_id is not None:
        media_ref = (str(target_chat_id), int(target_msg_id))
        url = f"http://{PROXY_HOST}:{PROXY_PORT}/dl/{quote(str(target_chat_id), safe='')}/{int(target_msg_id)}"
    else:
        raise HTTPException(status_code=400, detail="Missing chat_id/message_id or download URL")

    if media_ref and "playback_token=" not in url and "grant=" not in url:
        grant_token = playback_grants.issue(
            media_ref[0],
            media_ref[1],
            tenant_id=scope_uid,
            ttl_seconds=int(playback_grants.ttl_seconds or 14400),
        )
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}playback_token={quote(grant_token)}"

    installed = await asyncio.to_thread(detect_managers)
    if target_manager == "auto" or not target_manager:
        target_manager = "fdm" if "fdm" in installed else ("aria2" if "aria2" in installed else "neat")

    if "?" in url:
        if "dm=" not in url:
            url = f"{url}&dm=1"
    else:
        url = f"{url}?dm=1"

    ok = await trigger_manager(target_manager, url, installed)
    return {
        "success": ok,
        "manager": target_manager,
        "url": url,
    }


@router.get("/api/media/cache/status", dependencies=[Depends(verify_auth)])
@router.get("/api/media/cache_status", dependencies=[Depends(verify_auth)])
async def get_stream_cache_status(request: Request = None):
    """Returns local stream cache usage statistics (tenant-scoped for non-admin v3 users)."""
    from app.auth import _get_verified_principal
    principal = _get_verified_principal(request) if request is not None else None
    scope_uid = None if (principal is None or principal.is_admin) else str(principal.user_id)
    return stream_cache_service.get_cache_stats(user_id=scope_uid)


@router.post("/api/media/cache/clear", dependencies=[Depends(verify_auth)])
@router.post("/api/media/cache_clear", dependencies=[Depends(verify_auth)])
async def clear_stream_cache(request: Request = None):
    """Clears local cached media chunks scoped to caller tenant (or all for admin/single-tenant)."""
    from app.auth import _get_verified_principal
    principal = _get_verified_principal(request) if request is not None else None
    scope_uid = None if (principal is None or principal.is_admin) else str(principal.user_id)
    cleared = stream_cache_service.clear_cache(user_id=scope_uid)
    return {"success": True, "cleared_files": cleared}


@router.get("/api/media/buffer/stats", dependencies=[Depends(verify_auth)])
async def get_stream_buffer_stats(request: Request = None):
    """Returns real-time RAM sliding buffer telemetry."""
    return _SLIDING_STREAM_BUFFER.get_stats()


@router.get("/api/media/mobile_info/{chat_id}/{message_id}", dependencies=[Depends(verify_auth)])
async def get_mobile_playback_info(chat_id: str, message_id: int, request: Request, filename: Optional[str] = None):
    """Returns scoped, expiring playback URLs and an embedded QR image for VLC/mobile clients."""
    from app.config import PROXY_PORT
    from app.security_utils import sanitize_safe_id
    client, _principal, _grant, tenant_user_id = await _resolve_streaming_client(request, chat_id, message_id, enforce_mt_guard=True)
    t_uid_str = str(tenant_user_id) if tenant_user_id else None
    host = request.headers.get("host", f"127.0.0.1:{PROXY_PORT}")
    scheme = request.url.scheme or "http"
    clean_fn = filename or f"video_{message_id}.mp4"
    if clean_fn in ("thumb", "video.mp4") or clean_fn.startswith("tg_media_") or clean_fn.startswith("video_"):
        clean_cid = int(chat_id) if str(chat_id).lstrip("-").isdigit() else chat_id
        cached_msg = (
            sniffer_service._message_cache.get((clean_cid, message_id)) or sniffer_service._message_cache.get((str(clean_cid), message_id))
            if t_uid_str is None
            else None
        )
        if not cached_msg:
            try:
                if client and client.is_connected():
                    cached_msg = await get_streamable_message(client, clean_cid, message_id, user_id=t_uid_str)
            except Exception:
                pass
        if cached_msg and getattr(cached_msg, "file", None) and getattr(cached_msg.file, "name", None):
            clean_fn = auto_rename(cached_msg.file.name)

    import urllib.parse
    import base64
    ttl_sec = int(playback_grants.ttl_seconds or 14400)
    enc_name = urllib.parse.quote(clean_fn)
    playback_token = playback_grants.issue(chat_id, message_id, ttl_seconds=ttl_sec, tenant_id=t_uid_str)
    token_query = urllib.parse.urlencode({"playback_token": playback_token})
    stream_url = f"{scheme}://{host}/dl/{urllib.parse.quote(str(chat_id), safe='')}/{message_id}/{enc_name}?{token_query}"
    local_stream_url = f"http://127.0.0.1:{PROXY_PORT}/dl/{urllib.parse.quote(str(chat_id), safe='')}/{message_id}/{enc_name}?{token_query}"
    scoped_sub_name = f"u_{sanitize_safe_id(t_uid_str)}_{clean_fn}" if t_uid_str else clean_fn
    sub_file = subtitle_service.get_cached_subtitle(scoped_sub_name)

    from app.services.network_service import network_service
    lan_ip = network_service.get_lan_ip()
    lan_stream_url = f"http://{lan_ip}:{PROXY_PORT}/dl/{urllib.parse.quote(str(chat_id), safe='')}/{message_id}/{enc_name}?{token_query}"
    qr_bytes = network_service.generate_qr(lan_stream_url)
    qr_data_url = "data:image/png;base64," + base64.b64encode(qr_bytes).decode("ascii")
    lan_qrcode_url = f"/api/system/qrcode?text={urllib.parse.quote(lan_stream_url)}"

    local_subtitle_url = f"http://127.0.0.1:{PROXY_PORT}/api/media/subtitles/download/{urllib.parse.quote(str(chat_id), safe='')}/{message_id}?{token_query}"
    lan_subtitle_url = f"http://{lan_ip}:{PROXY_PORT}/api/media/subtitles/download/{urllib.parse.quote(str(chat_id), safe='')}/{message_id}?{token_query}"

    return {
        "chat_id": str(chat_id),
        "message_id": message_id,
        "filename": clean_fn,
        "stream_url": stream_url,
        "local_stream_url": local_stream_url,
        "has_subtitles": bool(sub_file and sub_file.exists()),
        "subtitles_url": local_subtitle_url if (sub_file and sub_file.exists()) else None,
        "lan_subtitles_url": lan_subtitle_url,
        "host": host,
        "lan_ip": lan_ip,
        "lan_stream_url": lan_stream_url,
        "lan_qrcode_url": lan_qrcode_url,
        "lan_qrcode_data_url": qr_data_url,
        "playback_token_expires_in_seconds": ttl_sec,
    }


@router.get("/api/media/prewarm/{chat_id}/{message_id}", dependencies=[Depends(verify_auth)])
@router.post("/api/media/prewarm/{chat_id}/{message_id}", dependencies=[Depends(verify_auth)])
async def prewarm_media_endpoint(chat_id: str, message_id: int, request: Request):
    client, _principal, _grant, tenant_user_id = await _resolve_streaming_client(request, chat_id, message_id, enforce_mt_guard=True)
    t_uid_str = str(tenant_user_id) if tenant_user_id else None
    clean_chat_id: Union[int, str] = chat_id
    if clean_chat_id != "me":
        try:
            clean_chat_id = int(chat_id)
        except ValueError:
            pass
    msg = await get_streamable_message(client, clean_chat_id, message_id, user_id=t_uid_str)
    if msg:
        from app.task_utils import spawn_background_task
        spawn_background_task(prewarm_media_stream(client, clean_chat_id, message_id, msg), name=f"prewarm_api_{message_id}", task_logger=logger)
        return {"status": "ok", "prewarming": True, "chat_id": str(clean_chat_id), "message_id": message_id}
    return {"status": "not_found", "prewarming": False, "chat_id": str(clean_chat_id), "message_id": message_id}
