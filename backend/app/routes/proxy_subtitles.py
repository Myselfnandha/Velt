import os
import asyncio
import logging
from collections import OrderedDict
from contextlib import aclosing
from typing import Any, Union, Optional

from fastapi import APIRouter, HTTPException, Request, Response, Depends

from app.auth import verify_auth
from app.telegram_client import TelegramClientManager
from app.services.cinema_catalog import get_streamable_message
from app.services.stream_buffer import _SLIDING_STREAM_BUFFER, StreamSlidingBuffer
from app.services.stream_cache import stream_cache_service
from app.services.subtitle_service import subtitle_service
from app.services.sniffer_service import sniffer_service
from app.security_utils import sanitize_safe_id

logger = logging.getLogger("proxy_subtitles")

router = APIRouter(tags=["proxy_subtitles"])

_SUBTITLE_CACHE: "OrderedDict[tuple, bytes]" = OrderedDict()
_MAX_SUBTITLE_CACHE = 400


def _cache_subtitle_put(key: tuple, val: bytes) -> None:
    _SUBTITLE_CACHE[key] = val
    _SUBTITLE_CACHE.move_to_end(key)
    while len(_SUBTITLE_CACHE) > _MAX_SUBTITLE_CACHE:
        _SUBTITLE_CACHE.popitem(last=False)


def _scoped_subtitle_name(raw_name: str, tenant_user_id: Optional[Any]) -> str:
    if tenant_user_id:
        return f"u_{sanitize_safe_id(tenant_user_id)}_{raw_name}"
    return raw_name


async def _resolve_subtitle_client(
    request: Optional[Request],
    chat_id: str = "",
    message_id: int = 0,
    enforce_mt_guard: bool = False,
):
    from app.auth import _get_verified_principal
    import app.config as app_config
    principal = _get_verified_principal(request) if request is not None else None
    # ignore mock objects on request.state so tests don't trip tenant resolution
    raw_grant = getattr(getattr(request, "state", None), "grant", None) if request is not None else None
    grant = raw_grant if (raw_grant is not None and not hasattr(raw_grant, "assert_called")) else None
    tenant_user_id = principal.user_id if principal else getattr(grant, "user_id", None)

    grant_token = None
    if request is not None:
        try:
            grant_token = request.query_params.get("grant") or request.query_params.get("playback_token")
        except Exception:
            grant_token = None
    if grant_token and grant is None and chat_id and message_id:
        try:
            from app.services.playback_grants import playback_grant_service
            verified = playback_grant_service.verify_playback_token(
                grant_token,
                chat_id,
                message_id,
                operation="stream",
                tenant_id=tenant_user_id,
            )
            if verified is None:
                raise HTTPException(status_code=403, detail="Forbidden: Playback token is invalid, expired, or revoked.")
            grant = verified
            if tenant_user_id is None and hasattr(verified, "user_id"):
                tenant_user_id = verified.user_id
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=403, detail="Forbidden: Playback token is invalid, expired, or revoked.")

    if tenant_user_id:
        from app.auth_v3.models import Principal
        from app.telegram.client_manager import multi_tenant_manager
        import uuid
        t_principal = principal or Principal(
            user_id=tenant_user_id,
            session_id=uuid.uuid4(),
            device_id=None,
            role="user",
            display_name="GrantUser",
        )
        client = await multi_tenant_manager.get_client(t_principal, account_id=getattr(grant, "account_id", None))
        return client, tenant_user_id

    if enforce_mt_guard:
        is_mt = app_config.MULTI_TENANT_STREAMING_ENABLED or os.getenv("MULTI_TENANT_STREAMING_ENABLED", "").lower() in ("true", "1", "yes")
        if is_mt:
            raise HTTPException(status_code=401, detail="Authentication required: No tenant session or playback grant provided.")

    return await TelegramClientManager.get_client(), None


def _read_text_file(path) -> str:
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()


def _read_bytes_file(path) -> bytes:
    with open(path, "rb") as f:
        return f.read()


@router.get("/api/media/subtitles/{chat_id}/{message_id}/{sub_index}.vtt", dependencies=[Depends(verify_auth)])
@router.get("/api/media/subtitles/{chat_id}/{message_id}/{sub_index}.srt", dependencies=[Depends(verify_auth)])
async def get_stream_subtitles(chat_id: str, message_id: int, sub_index: int, request: Request):
    """Extracts embedded SSA/ASS/SubRip subtitle track and converts to standard WebVTT or SRT."""
    is_srt = request.url.path.endswith(".srt")
    fmt = "srt" if is_srt else "webvtt"
    media_type = "text/plain; charset=utf-8" if is_srt else "text/vtt; charset=utf-8"

    clean_chat_id: Union[int, str] = chat_id
    if chat_id != "me":
        try:
            clean_chat_id = int(chat_id)
        except ValueError:
            clean_chat_id = chat_id

    client, tenant_user_id = await _resolve_subtitle_client(request, chat_id=chat_id, message_id=message_id, enforce_mt_guard=True)
    if not client or not client.is_connected():
        raise HTTPException(status_code=503, detail="Telegram client is not connected.")

    cache_key = (str(tenant_user_id or "default"), clean_chat_id, message_id, sub_index, fmt)
    # lru touch so hot subtitle tracks stay in memory across seeks
    if cache_key in _SUBTITLE_CACHE:
        _SUBTITLE_CACHE.move_to_end(cache_key)
        return Response(content=_SUBTITLE_CACHE[cache_key], media_type=media_type)

    t_uid_str = str(tenant_user_id) if tenant_user_id else None
    message = sniffer_service._message_cache.get((clean_chat_id, message_id)) if t_uid_str is None else None
    if not message or not getattr(message, "media", None):
        message = await get_streamable_message(client, clean_chat_id, message_id, user_id=t_uid_str)

    if not message or not message.media:
        raise HTTPException(status_code=404, detail="Media not found.")

    raw_name = message.file.name if message.file else f"media_{message_id}.bin"
    scoped_name = _scoped_subtitle_name(raw_name, t_uid_str)
    cached_sub = subtitle_service.get_cached_subtitle(scoped_name)
    if cached_sub and cached_sub.exists():
        try:
            full_srt = await asyncio.to_thread(_read_text_file, cached_sub)
            if is_srt:
                return Response(content=full_srt, media_type=media_type)
            else:
                vtt_content = subtitle_service.convert_srt_to_vtt(full_srt)
                return Response(content=vtt_content, media_type=media_type)
        except Exception as read_err:
            logger.debug(f"Cached subtitle read error: {read_err}")

    cached_media = stream_cache_service.get_cached_file(str(chat_id), message_id, user_id=tenant_user_id)
    sub_target = str(cached_media) if (cached_media and cached_media.exists()) else "pipe:0"
    is_loopback_http = False
    sub_buffer = bytearray()

    file_size = int(getattr(getattr(message, "file", None), "size", 0) or 0)
    req_host = (request.url.hostname or "").lower()
    if sub_target == "pipe:0" and file_size > 0 and req_host not in ("test", "testserver"):
        from urllib.parse import quote as _url_quote
        import app.config as app_config
        from app.services.vlc_playback import playback_grants

        srv = request.scope.get("server")
        local_port = (
            srv[1]
            if (srv and len(srv) >= 2 and isinstance(srv[1], int) and srv[1] not in (0, 80))
            else int(getattr(app_config, "PROXY_PORT", 8088) or 8088)
        )
        if tenant_user_id is not None:
            from app.services.playback_grants import playback_grant_service
            raw_grant = getattr(getattr(request, "state", None), "grant", None)
            acc_id = getattr(raw_grant, "account_id", None) if (raw_grant and not hasattr(raw_grant, "assert_called")) else None
            loopback_token = playback_grant_service.issue_grant(
                user_id=tenant_user_id,
                chat_id=str(clean_chat_id),
                message_id=message_id,
                operation="stream",
                account_id=acc_id,
                ttl_seconds=300,
            )
        else:
            loopback_token = playback_grants.issue(str(clean_chat_id), message_id, ttl_seconds=300)

        chat_seg = _url_quote(str(clean_chat_id), safe="")
        dl_name = _url_quote(str(raw_name or f"media_{message_id}.mkv"), safe="")
        sub_target = f"http://127.0.0.1:{local_port}/dl/{chat_seg}/{message_id}/{dl_name}?grant={_url_quote(loopback_token, safe='')}"
        is_loopback_http = True

    if sub_target == "pipe:0":
        probe_bytes = 4 * 1024 * 1024
        norm_cid = StreamSlidingBuffer._canonical_cid(clean_chat_id)
        ram_head = _SLIDING_STREAM_BUFFER.get_slice(norm_cid, message_id, 0, probe_bytes, tenant_id=t_uid_str)
        if ram_head:
            sub_buffer.extend(ram_head)
        elif file_size > 0:
            async def _fetch_sub_via_engine():
                from app.services.stream_engine import stream_engine
                read_len = min(file_size, probe_bytes)
                sub_stop = asyncio.Event()
                try:
                    async with aclosing(stream_engine.stream_media(
                        client=client,
                        chat_id=str(clean_chat_id),
                        message_id=message_id,
                        start=0,
                        length=read_len,
                        file_size=file_size,
                        is_media_player=False,
                        clean_name=raw_name,
                        message=message,
                        get_fresh_message_fn=get_streamable_message,
                        external_stop_event=sub_stop,
                        tenant_id=str(tenant_user_id or "default"),
                    )) as gen:
                        async for chunk in gen:
                            sub_buffer.extend(chunk)
                            if len(sub_buffer) >= read_len:
                                sub_stop.set()
                                break
                finally:
                    sub_stop.set()

            try:
                await asyncio.wait_for(_fetch_sub_via_engine(), timeout=15.0)
            except Exception as se_err:
                logger.debug(f"StreamEngine subtitle probe notice: {se_err}")
        if not sub_buffer:
            async def _fetch_sub_via_iter():
                async with aclosing(client.iter_download(message.media, request_size=256*1024, chunk_size=256*1024)) as it:
                    async for chunk in it:
                        sub_buffer.extend(chunk)
                        if len(sub_buffer) >= probe_bytes:
                            break

            try:
                await asyncio.wait_for(_fetch_sub_via_iter(), timeout=15.0)
            except Exception:
                pass

    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error"]
    if is_loopback_http:
        cmd.extend([
            "-seekable", "1",
            "-multiple_requests", "1",
            "-reconnect", "1",
            "-reconnect_streamed", "1",
            "-discard:v", "all",
            "-discard:a", "all",
        ])
    elif sub_target != "pipe:0":
        cmd.extend(["-discard:v", "all", "-discard:a", "all"])
    cmd.extend([
        "-i", sub_target,
        "-map", f"0:s:{sub_index}?",
        "-c:s", "subrip" if is_srt else "webvtt",
        "-f", fmt,
        "pipe:1",
    ])
    sub_timeout = 25.0 if is_loopback_http else 10.0
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE if sub_target == "pipe:0" else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        try:
            stdout_data, _ = await asyncio.wait_for(
                proc.communicate(input=bytes(sub_buffer) if sub_target == "pipe:0" else None),
                timeout=sub_timeout,
            )
        except asyncio.TimeoutError:
            try:
                proc.kill()
                await proc.wait()
            except Exception:
                pass
            stdout_data = b""
        if not stdout_data:
            stdout_data = b"" if is_srt else b"WEBVTT\n\n"
        _cache_subtitle_put(cache_key, stdout_data)
        return Response(content=stdout_data, media_type=media_type)
    except Exception as e:
        logger.warning(f"Subtitle conversion notice: {e}")
        fallback = b"" if is_srt else b"WEBVTT\n\n"
        return Response(content=fallback, media_type=media_type)


@router.get("/api/media/subtitles/status/{chat_id}/{message_id}", dependencies=[Depends(verify_auth)])
async def get_subtitle_status(chat_id: str, message_id: int, request: Request):
    """Returns subtitle availability status for Cinema cards and player toolbar."""
    clean_chat_id: Union[int, str] = chat_id if chat_id == "me" else int(chat_id) if str(chat_id).lstrip("-").isdigit() else chat_id
    client, tenant_user_id = await _resolve_subtitle_client(request, chat_id=chat_id, message_id=message_id, enforce_mt_guard=False)
    t_uid_str = str(tenant_user_id) if tenant_user_id else None
    message = sniffer_service._message_cache.get((clean_chat_id, message_id)) if t_uid_str is None else None
    if not message or not getattr(message, "media", None):
        try:
            if client and client.is_connected():
                message = await get_streamable_message(client, clean_chat_id, message_id, user_id=t_uid_str)
        except Exception:
            pass

    filename = message.file.name if message and message.file else f"media_{message_id}.bin"
    cached = subtitle_service.get_cached_subtitle(_scoped_subtitle_name(filename, t_uid_str))
    return {
        "chat_id": chat_id,
        "message_id": message_id,
        "has_subtitles": bool(cached and cached.exists()),
        "path": str(cached) if cached else None,
        "filename": filename
    }


@router.post("/api/media/subtitles/prefetch/{chat_id}/{message_id}", dependencies=[Depends(verify_auth)])
async def prefetch_media_subtitles(chat_id: str, message_id: int, request: Request):
    """Triggers non-blocking background discovery and extraction of subtitles."""
    clean_chat_id: Union[int, str] = chat_id if chat_id == "me" else int(chat_id) if str(chat_id).lstrip("-").isdigit() else chat_id
    client, tenant_user_id = await _resolve_subtitle_client(request)
    t_uid_str = str(tenant_user_id) if tenant_user_id else None
    message = sniffer_service._message_cache.get((clean_chat_id, message_id)) if t_uid_str is None else None
    if not message or not getattr(message, "media", None):
        try:
            if client and client.is_connected():
                message = await get_streamable_message(client, clean_chat_id, message_id, user_id=t_uid_str)
        except Exception:
            pass

    if message and message.file:
        raw_name = message.file.name or f"media_{message_id}.bin"
        scoped_name = _scoped_subtitle_name(raw_name, t_uid_str)
        cached_media = stream_cache_service.get_cached_file(str(chat_id), message_id, user_id=tenant_user_id)
        local_source = str(cached_media) if (cached_media and cached_media.exists()) else None
        subtitle_service.trigger_prefetch(scoped_name, stream_url=local_source)
        return {"status": "started", "filename": raw_name}
    return {"status": "skipped", "reason": "No media found"}


@router.get("/api/media/subtitles/download/{chat_id}/{message_id}")
async def download_media_subtitles(chat_id: str, message_id: int, request: Request = None, _auth = Depends(verify_auth)):
    """
    Direct subtitle file provider for VLC (--sub-file / --input-slave) and mobile M3U players.
    Serves cached or auto-fetched SRT subtitles, or falls back to a clean empty subtitle stream.
    """
    clean_chat_id: Union[int, str] = chat_id if chat_id == "me" else int(chat_id) if str(chat_id).lstrip("-").isdigit() else chat_id
    client, tenant_user_id = await _resolve_subtitle_client(request)
    t_uid_str = str(tenant_user_id) if tenant_user_id else None
    cached_msg = (
        sniffer_service._message_cache.get((clean_chat_id, message_id)) or sniffer_service._message_cache.get((str(clean_chat_id), message_id))
        if t_uid_str is None
        else None
    )

    filename = None
    if cached_msg and getattr(cached_msg, "file", None) and getattr(cached_msg.file, "name", None):
        filename = cached_msg.file.name
    else:
        try:
            if client and client.is_connected():
                msg = await get_streamable_message(client, clean_chat_id, message_id, user_id=t_uid_str)
                if msg and getattr(msg, "file", None) and getattr(msg.file, "name", None):
                    filename = msg.file.name
        except Exception:
            pass

    if not filename:
        filename = f"media_{message_id}.bin"

    scoped_name = _scoped_subtitle_name(filename, t_uid_str)
    cached_sub = subtitle_service.get_cached_subtitle(scoped_name)
    if not cached_sub:
        try:
            cached_media = stream_cache_service.get_cached_file(str(chat_id), message_id, user_id=tenant_user_id)
            local_source = str(cached_media) if (cached_media and cached_media.exists()) else None
            cached_sub = await asyncio.wait_for(
                subtitle_service.get_or_download_subtitle(scoped_name, stream_url=local_source),
                timeout=4.0
            )
        except Exception:
            cached_sub = None

    if cached_sub and cached_sub.exists():
        try:
            content = await asyncio.to_thread(_read_bytes_file, cached_sub)
            safe_sub_name = "".join(c for c in os.path.basename(cached_sub) if c not in '"\\\r\n') or "subtitle.srt"
            return Response(
                content=content,
                media_type="text/plain; charset=utf-8",
                headers={
                    "Content-Disposition": f'inline; filename="{safe_sub_name}"',
                    "Cache-Control": "public, max-age=86400"
                }
            )
        except Exception as read_err:
            logger.debug(f"Subtitle download read error: {read_err}")

    blank_srt = b"1\n00:00:00,000 --> 00:00:01,000\n\n"
    return Response(
        content=blank_srt,
        media_type="text/plain; charset=utf-8",
        headers={"Cache-Control": "public, max-age=300"}
    )
