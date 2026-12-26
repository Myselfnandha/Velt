"""
Library API Routes (Phase 1).

Reads exclusively from the persistent `media_index` / `media_index_cursors` tables
and derives `stream_url` / `download_url` / `thumb_url` at response time.
"""

from __future__ import annotations

import os
import time
import urllib.parse
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.auth import _get_verified_principal, verify_auth
from app.db.models.media_index import MediaIndex, MediaIndexCursor
from app.db.session import get_sessionmaker
from app.services.media_indexer import make_show_key, media_indexer
from app.telegram_client import TelegramClientManager

router = APIRouter(prefix="/api/library", tags=["library"], dependencies=[Depends(verify_auth)])

DEFAULT_VIDEO_PLACEHOLDER_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 180" width="320" height="180">'
    b'<rect width="320" height="180" fill="#0f1117"/>'
    b'<circle cx="160" cy="90" r="26" fill="#1e2230" stroke="#3b82f6" stroke-width="2"/>'
    b'<polygon points="153,78 173,90 153,102" fill="#3b82f6"/>'
    b'</svg>'
)


def _resolve_user_id(request: Request) -> str:
    principal = _get_verified_principal(request)
    if principal is not None:
        return str(principal.user_id)
    return "default"


async def _resolve_client(user_id: str) -> Any:
    if user_id != "default":
        try:
            from app.telegram.client_manager import multi_tenant_manager
            client = await multi_tenant_manager.get_client(user_id)
            if client is not None:
                return client
        except Exception:
            pass
    try:
        if await TelegramClientManager.is_authorized():
            return await TelegramClientManager.get_client()
    except Exception:
        pass
    return None


def _derive_urls(chat_id: str, message_id: int, filename: str) -> Dict[str, str]:
    enc_chat = urllib.parse.quote(str(chat_id), safe="")
    enc_name = urllib.parse.quote(filename or f"video_{message_id}.mp4")
    base_clean = os.path.splitext(filename or f"video_{message_id}")[0]
    enc_mp4 = urllib.parse.quote(f"{base_clean}.mp4")
    return {
        "stream_url": f"/dl/{enc_chat}/{message_id}/{enc_name}",
        "download_url": f"/dl/{enc_chat}/{message_id}/{enc_name}?download=1",
        "stream_transmux_url": f"/stream/{enc_chat}/{message_id}/{enc_mp4}",
        "thumb_url": f"/api/library/thumb/{enc_chat}/{message_id}",
    }


def _serialize_row(
    row: MediaIndex,
    *,
    source_count: int = 1,
    source_chats: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    urls = _derive_urls(row.chat_id, row.message_id, row.filename)
    return {
        "id": row.id,
        "message_id": row.message_id,
        "chat_id": row.chat_id,
        "chat_title": row.chat_title or row.chat_id,
        "document_id": row.document_id,
        "filename": row.filename,
        "title": row.title,
        "file_size": row.file_size,
        "size": row.file_size,
        "duration": row.duration,
        "width": row.width,
        "height": row.height,
        "resolution": row.resolution,
        "mime_type": row.mime_type or "video/mp4",
        "is_series": bool(row.is_series),
        "series_name": row.series_name,
        "show_key": row.show_key,
        "season": row.season,
        "episode": row.episode,
        "year": row.year,
        "date": row.date,
        "has_thumb": bool(row.has_thumb),
        "is_mkv": bool(row.is_mkv),
        "parser_version": row.parser_version,
        "source_count": source_count,
        "source_chats": source_chats
        if source_chats is not None
        else [{"chat_id": row.chat_id, "chat_title": row.chat_title or row.chat_id, "message_id": row.message_id}],
        **urls,
    }


async def _excluded_chat_ids(session: Any, user_id: str) -> set[str]:
    res = await session.execute(
        select(MediaIndexCursor.chat_id).where(
            MediaIndexCursor.user_id == user_id,
            MediaIndexCursor.excluded.is_(True),
        )
    )
    return {str(r[0]) for r in res.all()}


def _collapse_rows(rows: List[MediaIndex]) -> List[Dict[str, Any]]:
    """
    Collapses duplicate documents across chats using `COALESCE(document_id, 'row:' || id)`.
    Preserves the order of the first-seen representative row for each group.
    """
    # dedupe identical telegram documents forwarded into multiple chats while keeping source provenance
    groups: Dict[str, List[MediaIndex]] = {}
    order: List[str] = []
    for r in rows:
        key = r.document_id if r.document_id else f"row:{r.id}"
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(r)

    items: List[Dict[str, Any]] = []
    for key in order:
        members = groups[key]
        primary = members[0]
        seen_chats: set[tuple[str, int]] = set()
        sources: List[Dict[str, Any]] = []
        for m in members:
            sig = (str(m.chat_id), int(m.message_id))
            if sig in seen_chats:
                continue
            seen_chats.add(sig)
            sources.append(
                {
                    "chat_id": m.chat_id,
                    "chat_title": m.chat_title or m.chat_id,
                    "message_id": m.message_id,
                }
            )
        items.append(_serialize_row(primary, source_count=len(sources), source_chats=sources))
    return items


@router.get("")
async def get_library(
    request: Request,
    scope: str = Query("all", pattern="^(all|chat)$"),
    chat_id: Optional[str] = Query(None),
    category: str = Query("all", pattern="^(all|movies|series)$"),
    show: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    sort: str = Query("date_desc"),
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
):
    user_id = _resolve_user_id(request)
    if scope == "chat" and not chat_id:
        raise HTTPException(status_code=400, detail="chat_id is required when scope='chat'")

    session_maker = get_sessionmaker()
    async with session_maker() as session:
        stmt = select(MediaIndex).where(MediaIndex.user_id == user_id)

        if scope == "chat" and chat_id:
            stmt = stmt.where(MediaIndex.chat_id == str(chat_id))
        else:
            excluded = await _excluded_chat_ids(session, user_id)
            if excluded:
                stmt = stmt.where(MediaIndex.chat_id.notin_(excluded))

        if category == "movies":
            stmt = stmt.where(MediaIndex.is_series.is_(False))
        elif category == "series":
            stmt = stmt.where(MediaIndex.is_series.is_(True))

        if show:
            show_norm = make_show_key(show) or show.lower()
            stmt = stmt.where(
                or_(
                    MediaIndex.show_key == show_norm,
                    func.lower(MediaIndex.series_name) == show.lower(),
                )
            )

        if q and q.strip():
            like_q = f"%{q.strip()}%"
            stmt = stmt.where(
                or_(
                    MediaIndex.filename.ilike(like_q),
                    MediaIndex.title.ilike(like_q),
                    MediaIndex.series_name.ilike(like_q),
                )
            )

        if sort == "date_asc":
            stmt = stmt.order_by(MediaIndex.date.asc(), MediaIndex.id.asc())
        elif sort == "title_asc":
            stmt = stmt.order_by(func.coalesce(MediaIndex.title, MediaIndex.filename).asc(), MediaIndex.id.asc())
        elif sort == "size_desc":
            stmt = stmt.order_by(MediaIndex.file_size.desc(), MediaIndex.id.desc())
        else:
            stmt = stmt.order_by(MediaIndex.date.desc(), MediaIndex.id.desc())

        res = await session.execute(stmt)
        rows = list(res.scalars().all())

    if scope == "all":
        all_items = _collapse_rows(rows)
    else:
        all_items = [_serialize_row(r) for r in rows]

    total = len(all_items)
    if category == "series":
        paged = all_items[offset:]
    else:
        paged = all_items[offset : offset + limit]

    return {
        "api_version": "1.0",
        "scope": scope,
        "category": category,
        "total": total,
        "items": paged,
        "videos": paged,
    }


@router.get("/shows")
async def get_library_shows(
    request: Request,
    scope: str = Query("all", pattern="^(all|chat)$"),
    chat_id: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    limit: int = Query(200, ge=1, le=2000),
    offset: int = Query(0, ge=0),
):
    user_id = _resolve_user_id(request)
    if scope == "chat" and not chat_id:
        raise HTTPException(status_code=400, detail="chat_id is required when scope='chat'")

    session_maker = get_sessionmaker()
    async with session_maker() as session:
        stmt = select(MediaIndex).where(
            MediaIndex.user_id == user_id,
            MediaIndex.is_series.is_(True),
        )
        if scope == "chat" and chat_id:
            stmt = stmt.where(MediaIndex.chat_id == str(chat_id))
        else:
            excluded = await _excluded_chat_ids(session, user_id)
            if excluded:
                stmt = stmt.where(MediaIndex.chat_id.notin_(excluded))

        if q and q.strip():
            like_q = f"%{q.strip()}%"
            stmt = stmt.where(
                or_(
                    MediaIndex.series_name.ilike(like_q),
                    MediaIndex.title.ilike(like_q),
                    MediaIndex.filename.ilike(like_q),
                )
            )

        stmt = stmt.order_by(MediaIndex.date.desc(), MediaIndex.id.desc())
        res = await session.execute(stmt)
        rows = list(res.scalars().all())

    by_show: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        s_key = r.show_key or make_show_key(r.series_name or r.title) or f"show-{r.id}"
        entry = by_show.get(s_key)
        if entry is None:
            urls = _derive_urls(r.chat_id, r.message_id, r.filename)
            entry = {
                "show_key": s_key,
                "series_name": r.series_name or r.title or r.filename,
                "seasons": set(),
                "ep_keys": set(),
                "latest_date": r.date,
                "thumb_url": urls["thumb_url"],
                "chat_id": r.chat_id,
                "chat_title": r.chat_title or r.chat_id,
                "chats": set(),
            }
            by_show[s_key] = entry

        if r.season is not None:
            entry["seasons"].add(r.season)
        doc_key = r.document_id if (scope == "all" and r.document_id) else f"row:{r.id}"
        entry["ep_keys"].add(doc_key)
        entry["chats"].add(r.chat_id)
        if r.date > entry["latest_date"]:
            entry["latest_date"] = r.date

    shows = [
        {
            "show_key": e["show_key"],
            "series_name": e["series_name"],
            "season_count": len(e["seasons"]) or 1,
            "episode_count": len(e["ep_keys"]),
            "latest_date": e["latest_date"],
            "thumb_url": e["thumb_url"],
            "chat_id": e["chat_id"],
            "chat_title": e["chat_title"],
            "source_count": len(e["chats"]),
        }
        for e in by_show.values()
    ]
    shows.sort(key=lambda s: s["latest_date"], reverse=True)
    total = len(shows)
    return {
        "api_version": "1.0",
        "total": total,
        "shows": shows[offset : offset + limit],
    }


@router.get("/shows/{show_key}/episodes")
async def get_library_show_episodes(
    show_key: str,
    request: Request,
    scope: str = Query("all", pattern="^(all|chat)$"),
    chat_id: Optional[str] = Query(None),
    season: Optional[int] = Query(None),
):
    user_id = _resolve_user_id(request)
    if scope == "chat" and not chat_id:
        raise HTTPException(status_code=400, detail="chat_id is required when scope='chat'")

    session_maker = get_sessionmaker()
    async with session_maker() as session:
        stmt = select(MediaIndex).where(
            MediaIndex.user_id == user_id,
            MediaIndex.is_series.is_(True),
            MediaIndex.show_key == show_key,
        )
        if scope == "chat" and chat_id:
            stmt = stmt.where(MediaIndex.chat_id == str(chat_id))
        else:
            excluded = await _excluded_chat_ids(session, user_id)
            if excluded:
                stmt = stmt.where(MediaIndex.chat_id.notin_(excluded))

        if season is not None:
            stmt = stmt.where(MediaIndex.season == season)

        stmt = stmt.order_by(
            func.coalesce(MediaIndex.season, 0).asc(),
            func.coalesce(MediaIndex.episode, 0).asc(),
            MediaIndex.date.desc(),
        )
        res = await session.execute(stmt)
        rows = list(res.scalars().all())

    episodes = _collapse_rows(rows) if scope == "all" else [_serialize_row(r) for r in rows]
    return {
        "api_version": "1.0",
        "show_key": show_key,
        "total": len(episodes),
        "episodes": episodes,
    }


@router.get("/status")
async def get_library_status(request: Request):
    user_id = _resolve_user_id(request)
    session_maker = get_sessionmaker()
    async with session_maker() as session:
        count_res = await session.execute(
            select(func.count(MediaIndex.id)).where(MediaIndex.user_id == user_id)
        )
        total_indexed = int(count_res.scalar_one() or 0)

        cur_res = await session.execute(
            select(MediaIndexCursor).where(MediaIndexCursor.user_id == user_id)
        )
        cursors = list(cur_res.scalars().all())

    non_excluded = [c for c in cursors if not c.excluded]
    chats_total = len(non_excluded)
    chats_complete = sum(1 for c in non_excluded if c.backfill_done)
    chats_scanning = sum(1 for c in non_excluded if c.status == "scanning")
    chats_excluded = sum(1 for c in cursors if c.excluded)
    flood_until = media_indexer.get_flood_until(user_id)
    active_task = media_indexer._active_scans.get(user_id)
    scanning = bool(active_task is not None and not active_task.done()) or chats_scanning > 0

    return {
        "api_version": "1.0",
        "scanning": scanning,
        "paused": media_indexer.is_paused(user_id),
        "total_indexed": total_indexed,
        "chats_total": chats_total,
        "chats_complete": chats_complete,
        "chats_scanning": chats_scanning,
        "chats_excluded": chats_excluded,
        "flood_wait_until": flood_until if flood_until > time.time() else None,
        "cursors": [
            {
                "chat_id": c.chat_id,
                "chat_title": c.chat_title,
                "last_msg_id": c.last_msg_id,
                "oldest_msg_id": c.oldest_msg_id,
                "backfill_done": bool(c.backfill_done),
                "excluded": bool(c.excluded),
                "status": c.status,
                "last_reconciled_at": c.last_reconciled_at,
            }
            for c in cursors
        ],
    }


@router.post("/scan")
async def trigger_library_scan(
    request: Request,
    force: bool = Query(False),
):
    user_id = _resolve_user_id(request)
    client = await _resolve_client(user_id)
    if client is None:
        raise HTTPException(status_code=503, detail="Telegram client is not connected or authorized")

    result = media_indexer.trigger_scan(client, user_id=user_id, account_key=user_id, force=force)
    return {"api_version": "1.0", **result}


@router.post("/sync/pause")
async def pause_library_sync(request: Request):
    """Idempotently pauses background library indexing/syncing for the current user."""
    user_id = _resolve_user_id(request)
    result = await media_indexer.pause_sync(user_id=user_id)
    return {"api_version": "1.0", **result}


@router.post("/sync/resume")
async def resume_library_sync(request: Request):
    """Idempotently resumes background library indexing/syncing for the current user."""
    user_id = _resolve_user_id(request)
    client = await _resolve_client(user_id)
    result = await media_indexer.resume_sync(user_id=user_id, client=client, account_key=user_id)
    return {"api_version": "1.0", **result}


@router.post("/chats/{chat_id}/exclude")
async def set_chat_excluded(
    chat_id: str,
    request: Request,
    excluded: Optional[bool] = Query(None),
    payload: Optional[Dict[str, Any]] = Body(None),
):
    user_id = _resolve_user_id(request)
    if excluded is None:
        excluded = bool(payload.get("excluded", True)) if isinstance(payload, dict) else True

    now = time.time()
    session_maker = get_sessionmaker()
    async with session_maker() as session:
        stmt = sqlite_insert(MediaIndexCursor).values(
            user_id=user_id,
            chat_id=str(chat_id),
            excluded=bool(excluded),
            status="idle",
            updated_at=now,
        ).on_conflict_do_update(
            index_elements=["user_id", "chat_id"],
            set_={"excluded": bool(excluded), "updated_at": now},
        )
        await session.execute(stmt)
        await session.commit()

    return {
        "api_version": "1.0",
        "chat_id": str(chat_id),
        "excluded": bool(excluded),
    }


@router.get("/thumb/{chat_id}/{msg_id}")
async def get_library_thumb(
    chat_id: int,
    msg_id: int,
    request: Request,
):
    user_id = _resolve_user_id(request)
    client = await _resolve_client(user_id)
    data = await media_indexer.get_thumbnail(
        str(chat_id),
        msg_id,
        user_id=user_id,
        account_key=user_id,
        client=client,
    )
    if data:
        return Response(
            content=data,
            media_type="image/jpeg",
            headers={"Cache-Control": "public, max-age=86400"},
        )
    return Response(
        content=DEFAULT_VIDEO_PLACEHOLDER_SVG,
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=300"},
    )
