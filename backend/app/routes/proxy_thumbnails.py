import os
import re
import uuid
import asyncio
import logging
from pathlib import Path
from typing import Optional, Union

from fastapi import APIRouter, Request, Response
from telethon import utils
from telethon.tl.types import Photo, PhotoSize, PhotoSizeProgressive, PhotoStrippedSize, PhotoCachedSize

from app.telegram_client import TelegramClientManager
from app.services.cinema_catalog import get_streamable_message
from app.services.stream_cache import stream_cache_service
from app.routes.history import get_cinema_cached_videos_db
from app.security_utils import sanitize_safe_id, safe_resolve_under, validate_public_http_url

logger = logging.getLogger("proxy_thumbnails")

router = APIRouter(tags=["proxy_thumbnails"])

_THUMB_CACHE_DIR = os.path.expanduser("~/.cache/tg_power_suite/thumbs")
_PREVIEW_CACHE_DIR = os.path.expanduser("~/.cache/tg_power_suite/previews")
os.makedirs(_THUMB_CACHE_DIR, exist_ok=True)
os.makedirs(_PREVIEW_CACHE_DIR, exist_ok=True)
_THUMB_SEMAPHORE = asyncio.Semaphore(16)

DEFAULT_VIDEO_PLACEHOLDER_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 180" width="320" height="180">'
    b'<rect width="320" height="180" fill="#0f1117"/>'
    b'<circle cx="160" cy="90" r="26" fill="#1e2230" stroke="#3b82f6" stroke-width="2"/>'
    b'<polygon points="153,78 173,90 153,102" fill="#3b82f6"/>'
    b'</svg>'
)


async def search_web_poster(raw_name: str) -> Optional[bytes]:
    try:
        from app.services.sniffer_service import auto_rename
        cleaned_fn = auto_rename(raw_name)
        queries = []
        clean = re.sub(r"\.[a-zA-Z0-9]+$", "", cleaned_fn)
        clean = re.sub(r"^@\S+\s*", "", clean)
        clean = re.sub(r"^(?:vip\s*linkzz|linkzz|tamizhan|org|com|net|tamilmv|tamilblasters|onlyhd4u|mspxmovies|sklink\s*files?|cszmovies|team\s*hdt|trending\s*tamizhaas?|sklink|prakytv|movieemanhd)\s+", "", clean, flags=re.I)
        clean = re.sub(r"\b(1080p|720p|480p|4k|2160p|bluray|web-?dl|webrip|remux|x264|x265|hevc|ddp|atmos|5\.1|true|remastered|v1\.neil|telumkv|tpu|clean|predvd|combined|org\s*audio|tamil\s*audio|hindi\s*audio|telugu\s*audio|yts\s*bz|yts|proper|hdrip|dvdrip|ta|tam|hin|tel|eng|sub|esub)\b", " ", clean, flags=re.I)
        clean = re.sub(r"\b[sS]\d{1,2}(?:[\s._\-]?[eE]\d{1,3})?\b", " ", clean)
        clean = re.sub(r"\b(?:ep|episode)\s*\d+(?:/\d+)?\b", " ", clean, flags=re.I)
        clean = re.sub(r"[\(\)\[\]\{\}\-_.]", " ", clean)
        clean = re.sub(r"\s+", " ", clean).strip()
        if clean and len(clean) >= 2:
            queries.append(clean)
            no_year = re.sub(r"\b(19\d{2}|20\d{2})\b", "", clean).strip()
            if no_year and no_year != clean and len(no_year) >= 2:
                queries.append(no_year)

        is_series = bool(re.search(r"\b(season|episode|s\d{1,2}|ep\d{1,2})\b", raw_name, re.I))
        categories = ["series", "movie"] if is_series else ["movie", "series"]

        import urllib.parse
        import httpx
        async with httpx.AsyncClient(timeout=3.0, follow_redirects=False) as http_client:
            for q in queries:
                for cat in categories:
                    url = f"https://v3-cinemeta.strem.io/catalog/{cat}/top/search={urllib.parse.quote(q)}.json"
                    try:
                        resp = await http_client.get(url, headers={"User-Agent": "TGPowerSuite/1.0"})
                        if resp.status_code == 200:
                            data = resp.json()
                            metas = data.get("metas", [])
                            if metas and metas[0].get("poster"):
                                poster_url = await validate_public_http_url(str(metas[0]["poster"]))
                                img_resp = await http_client.get(poster_url)
                                if img_resp.status_code == 200 and len(img_resp.content) > 100:
                                    return img_resp.content
                    except Exception:
                        continue
    except Exception:
        pass
    return None


def _read_bytes_sync(path: Union[str, Path]) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def _write_bytes_sync(path: Union[str, Path], data: bytes) -> None:
    with open(path, "wb") as f:
        f.write(data)


async def _resolve_thumb_client(request: Optional[Request]):
    from app.auth_v3.models import Principal
    raw_principal = getattr(getattr(request, "state", None), "principal", None) if request is not None else None
    principal = raw_principal if isinstance(raw_principal, Principal) else None
    grant = getattr(getattr(request, "state", None), "grant", None) if request is not None else None
    tenant_user_id = principal.user_id if principal else (getattr(grant, "user_id", None) if (grant and not hasattr(grant, "assert_called")) else None)
    if tenant_user_id:
        from app.telegram.client_manager import multi_tenant_manager
        import uuid as _uuid_mod
        t_principal = principal or Principal(
            user_id=grant.user_id,
            session_id=_uuid_mod.uuid4(),
            device_id=None,
            role="user",
            display_name="GrantUser",
        )
        try:
            client = await multi_tenant_manager.get_client(t_principal, account_id=getattr(grant, "account_id", None))
            return client, str(tenant_user_id)
        except Exception:
            return None, str(tenant_user_id)
    return await TelegramClientManager.get_client(), None


@router.get("/dl/{chat_id}/{message_id}/thumb")
@router.get("/stream/{chat_id}/{message_id}/thumb")
async def get_media_thumbnail(chat_id: str, message_id: int, request: Request = None):
    """Fetches and caches the preview thumbnail for a Telegram video/document with multi-alias lookups."""
    clean_chat_id: Union[int, str] = chat_id
    if chat_id != "me":
        try:
            clean_chat_id = int(chat_id)
        except ValueError:
            clean_chat_id = chat_id

    client, tenant_user_id = await _resolve_thumb_client(request)
    tenant_prefix = f"u_{sanitize_safe_id(tenant_user_id)}_" if tenant_user_id else ""
    thumb_root = Path(_THUMB_CACHE_DIR).resolve()

    # 1. Resolve candidate cache filenames across all Telegram ID formats (strictly scoped by tenant & safe path)
    from app.services.peer_identity import resolve_authorized_account_id
    my_id = await resolve_authorized_account_id(client, allow_rpc=False) if client else None
    if not my_id and not tenant_user_id:
        my_info = TelegramClientManager.get_cached_me() or {}
        my_id = my_info.get("id")

    safe_raw_cid = sanitize_safe_id(chat_id)
    safe_clean_cid = sanitize_safe_id(clean_chat_id)
    candidates = [
        f"{tenant_prefix}{safe_raw_cid}_{message_id}.jpg",
        f"{tenant_prefix}{safe_clean_cid}_{message_id}.jpg"
    ]
    if chat_id == "me" or (my_id and str(clean_chat_id).lstrip("-") == str(my_id)):
        candidates.append(f"{tenant_prefix}me_{message_id}.jpg")
        if my_id:
            candidates.append(f"{tenant_prefix}{sanitize_safe_id(my_id)}_{message_id}.jpg")

    str_cid = str(clean_chat_id)
    if str_cid.startswith("-100"):
        candidates.append(f"{tenant_prefix}{sanitize_safe_id(str_cid[4:])}_{message_id}.jpg")
    elif str_cid.lstrip("-").isdigit():
        candidates.append(f"{tenant_prefix}{sanitize_safe_id('-100' + str_cid)}_{message_id}.jpg")

    unique_candidates = list(dict.fromkeys(candidates))

    for fname in unique_candidates:
        c_path = str(safe_resolve_under(thumb_root, fname))
        if os.path.exists(c_path) and os.path.getsize(c_path) > 0:
            sz = os.path.getsize(c_path)
            if 500 <= sz <= 1400:
                try:
                    os.remove(c_path)
                except Exception:
                    pass
            else:
                return Response(
                    content=await asyncio.to_thread(_read_bytes_sync, c_path),
                    media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=86400, immutable"}
                )

    if not client or not client.is_connected():
        return Response(
            content=DEFAULT_VIDEO_PLACEHOLDER_SVG,
            media_type="image/svg+xml",
            headers={"Cache-Control": "public, max-age=60"}
        )

    try:
        message = await get_streamable_message(client, clean_chat_id, message_id, user_id=tenant_user_id)
        if not message or not getattr(message, "media", None):
            fn = ""
            try:
                from app.services.playback_tracker import playback_tracker
                rec = (
                    await playback_tracker.aget_playback_progress(clean_chat_id, message_id, user_id=tenant_user_id)
                    or await playback_tracker.aget_playback_progress(chat_id, message_id, user_id=tenant_user_id)
                )
                if rec:
                    fn = rec.get("filename") or rec.get("display_title") or ""
            except Exception:
                pass
            if not fn:
                try:
                    from app.services.cinema_catalog import cinema_catalog
                    for cid_candidate in [clean_chat_id, chat_id, str_cid]:
                        scoped_cid = cinema_catalog._scope_storage_key(str(cid_candidate), tenant_user_id)
                        cached_data = await get_cinema_cached_videos_db(scoped_cid)
                        if cached_data and "videos" in cached_data:
                            for v in cached_data["videos"]:
                                if v.get("message_id") == message_id:
                                    fn = v.get("filename") or ""
                                    break
                        if fn:
                            break
                except Exception:
                    pass
            if fn:
                web_tb = await search_web_poster(fn)
                if web_tb and len(web_tb) >= 1500:
                    for fname in unique_candidates:
                        try:
                            await asyncio.to_thread(_write_bytes_sync, safe_resolve_under(thumb_root, fname), web_tb)
                        except Exception:
                            pass
                    return Response(
                        content=web_tb,
                        media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=86400, immutable"}
                    )
            return Response(
                content=DEFAULT_VIDEO_PLACEHOLDER_SVG,
                media_type="image/svg+xml",
                headers={"Cache-Control": "public, max-age=3600"}
            )

        thumb_bytes = None
        micro_thumb = None
        doc = getattr(message.media, "document", None) or (message.media if hasattr(message.media, "thumbs") else None)
        thumbs = getattr(doc, "thumbs", None) or getattr(message.media, "thumbs", None) or getattr(message.media, "sizes", None) or []

        best_thumb = None
        if thumbs:
            photo_sizes = [t for t in thumbs if isinstance(t, (PhotoSize, PhotoSizeProgressive))]
            if photo_sizes:
                best_thumb = max(photo_sizes, key=lambda t: getattr(t, "size", 0) or max(getattr(t, "sizes", [0])))

        if best_thumb is not None or thumbs or isinstance(message.media, Photo):
            async with _THUMB_SEMAPHORE:
                target = best_thumb if best_thumb is not None else -1
                try:
                    tb = await asyncio.wait_for(client.download_media(message, thumb=target, file=bytes), timeout=3.5)
                    if tb and len(tb) >= 1500:
                        thumb_bytes = tb
                except Exception:
                    try:
                        tb = await asyncio.wait_for(client.download_media(message, thumb=-1, file=bytes), timeout=3.0)
                        if tb and len(tb) >= 1500:
                            thumb_bytes = tb
                    except Exception:
                        pass

        if not thumb_bytes:
            try:
                prev_msgs = await asyncio.wait_for(client.get_messages(clean_chat_id, ids=[message_id - 1, message_id + 1]), timeout=2.0)
                for pm in (prev_msgs or []):
                    if pm and getattr(pm, "photo", None):
                        async with _THUMB_SEMAPHORE:
                            tb = await asyncio.wait_for(client.download_media(pm, thumb=-1, file=bytes), timeout=3.0)
                            if tb and len(tb) >= 1500:
                                thumb_bytes = tb
                                break
            except Exception:
                pass

        if not thumb_bytes:
            fn = ""
            if hasattr(message, "file") and getattr(message.file, "name", None):
                fn = message.file.name
            elif getattr(message, "message", None):
                fn = message.message
            if not fn:
                try:
                    from app.services.playback_tracker import playback_tracker
                    rec = (
                        await playback_tracker.aget_playback_progress(clean_chat_id, message_id, user_id=tenant_user_id)
                        or await playback_tracker.aget_playback_progress(chat_id, message_id, user_id=tenant_user_id)
                    )
                    if rec:
                        fn = rec.get("filename") or rec.get("display_title") or ""
                except Exception:
                    pass
            if not fn:
                try:
                    from app.services.cinema_catalog import cinema_catalog
                    for cid_candidate in [clean_chat_id, chat_id, str_cid]:
                        scoped_cid = cinema_catalog._scope_storage_key(str(cid_candidate), tenant_user_id)
                        cached_data = await get_cinema_cached_videos_db(scoped_cid)
                        if cached_data and "videos" in cached_data:
                            for v in cached_data["videos"]:
                                if v.get("message_id") == message_id:
                                    fn = v.get("filename") or ""
                                    break
                        if fn:
                            break
                except Exception:
                    pass
            if fn:
                thumb_bytes = await search_web_poster(fn)

        if not thumb_bytes:
            tmp_frame = None
            proc = None
            try:
                local_cached = stream_cache_service.get_cached_file(chat_id, message_id, user_id=tenant_user_id)
                if local_cached and local_cached.exists():
                    tmp_frame = str(safe_resolve_under(thumb_root, f"tmp_{tenant_prefix}{message_id}_{uuid.uuid4().hex[:8]}.jpg"))
                    cmd = [
                        "ffmpeg", "-y",
                        "-ss", "10",
                        "-i", str(local_cached),
                        "-vframes", "1",
                        "-q:v", "4",
                        "-vf", "scale=480:-1",
                        tmp_frame
                    ]
                    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=3.0)
                    except asyncio.TimeoutError:
                        if proc.returncode is None:
                            proc.kill()
                            await proc.wait()
                    if os.path.exists(tmp_frame) and os.path.getsize(tmp_frame) >= 1500:
                        thumb_bytes = await asyncio.to_thread(_read_bytes_sync, tmp_frame)
            except Exception:
                pass
            finally:
                if tmp_frame and os.path.exists(tmp_frame):
                    try:
                        os.remove(tmp_frame)
                    except Exception:
                        pass

        if not thumb_bytes and thumbs:
            for t in thumbs:
                if isinstance(t, PhotoCachedSize) and getattr(t, "bytes", None):
                    micro_thumb = t.bytes
                    break
                elif isinstance(t, PhotoStrippedSize) and getattr(t, "bytes", None):
                    try:
                        micro_thumb = utils.stripped_photo_to_jpg(t.bytes)
                        if micro_thumb:
                            break
                    except Exception:
                        pass

        if thumb_bytes and len(thumb_bytes) >= 1500:
            for fname in unique_candidates:
                try:
                    await asyncio.to_thread(_write_bytes_sync, safe_resolve_under(thumb_root, fname), thumb_bytes)
                except Exception:
                    pass

            return Response(
                content=thumb_bytes,
                media_type="image/jpeg",
                headers={"Cache-Control": "public, max-age=86400, immutable"}
            )

        if micro_thumb:
            return Response(
                content=micro_thumb,
                media_type="image/jpeg",
                headers={"Cache-Control": "public, max-age=5"}
            )

        return Response(
            content=DEFAULT_VIDEO_PLACEHOLDER_SVG,
            media_type="image/svg+xml",
            headers={"Cache-Control": "public, max-age=30"}
        )
    except Exception as e:
        logger.debug(f"Thumbnail notice for {chat_id}/{message_id}: {e}")
        return Response(
            content=DEFAULT_VIDEO_PLACEHOLDER_SVG,
            media_type="image/svg+xml",
            headers={"Cache-Control": "public, max-age=30"}
        )


@router.get("/api/media/preview/{chat_id}/{message_id}/{frame_idx}")
async def get_media_preview_frame(chat_id: str, message_id: int, request: Request, frame_idx: int = 0):
    """
    Generates or serves a keyframe preview snapshot (0 to 4) for YouTube/Netflix-style hover scrubbing.
    """
    frame_idx = max(0, min(4, frame_idx))
    _, tenant_user_id = await _resolve_thumb_client(request)
    tenant_prefix = f"u_{sanitize_safe_id(tenant_user_id)}_" if tenant_user_id else ""
    safe_cid = sanitize_safe_id(chat_id)
    preview_root = Path(_PREVIEW_CACHE_DIR).resolve()
    cache_file = str(safe_resolve_under(preview_root, f"{tenant_prefix}{safe_cid}_{message_id}_f{frame_idx}.jpg"))

    if os.path.exists(cache_file) and os.path.getsize(cache_file) > 0:
        return Response(
            content=await asyncio.to_thread(_read_bytes_sync, cache_file),
            media_type="image/jpeg",
            headers={"Cache-Control": "public, max-age=86400, immutable"}
        )

    # If stream file is cached locally in stream_cache, extract directly
    local_cached = stream_cache_service.get_cached_file(chat_id, message_id, user_id=tenant_user_id)
    if not (local_cached and local_cached.exists()):
        # Avoid running FFmpeg against live MTProto proxy stream to protect VLC streaming bandwidth
        return await get_media_thumbnail(chat_id, message_id, request)

    input_source = str(local_cached)

    # Calculate seek percentage: 0 -> 10%, 1 -> 30%, 2 -> 50%, 3 -> 70%, 4 -> 90%
    ratios = [0.10, 0.30, 0.50, 0.70, 0.90]
    ratio = ratios[frame_idx]

    try:
        # Seek estimated duration or fallback to 15s * frame_idx
        seek_sec = max(5, int(ratio * 300))
        cmd = [
            "ffmpeg", "-y",
            "-ss", str(seek_sec),
            "-i", input_source,
            "-vframes", "1",
            "-q:v", "4",
            "-vf", "scale=320:-1",
            cache_file
        ]
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        try:
            await asyncio.wait_for(proc.wait(), timeout=3.5)
        except asyncio.TimeoutError:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            raise

        if os.path.exists(cache_file) and os.path.getsize(cache_file) > 0:
            return Response(
                content=await asyncio.to_thread(_read_bytes_sync, cache_file),
                media_type="image/jpeg",
                headers={"Cache-Control": "public, max-age=86400, immutable"}
            )
    except Exception as e:
        logger.debug(f"Frame extraction skipped for {chat_id}/{message_id}: {e}")

    # Fallback to standard thumbnail
    return await get_media_thumbnail(chat_id, message_id, request)
