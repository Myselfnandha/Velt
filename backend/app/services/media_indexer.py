"""
Persistent Media Indexer Service (Phase 1).

Provides:
- Resumable two-pass per-chat indexing into `media_index` / `media_index_cursors`:
  - Pass 1 (forward catch-up): `min_id=last_msg_id` with `reverse=True`
  - Pass 2 (backward backfill): `offset_id=oldest_msg_id` without `reverse=True`
- Account-wide `flood_until` gate checked before every Telethon page across `asyncio.Semaphore(2)`.
- `guessit`-powered metadata extraction (`parser_version = 1`) with regex fallback.
- Live `NewMessage` upsert + weekly `get_messages(..., ids=[...100])` deletion reconcile.
- Single lazy, rate-capped, disk-cached thumbnail worker (`DATA_DIR / "thumbs"`).
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from telethon import events
from telethon.errors import FloodWaitError
from telethon.tl.types import (
    DocumentAttributeFilename,
    DocumentAttributeVideo,
    InputMessagesFilterDocument,
    InputMessagesFilterVideo,
    MessageEmpty,
)

from app.config import DATA_DIR
from app.db.models.media_index import MediaIndex, MediaIndexCursor
from app.db.session import get_sessionmaker
from app.security_utils import sanitize_safe_id

try:
    import guessit as _guessit_mod
except ImportError:  # pragma: no cover - fallback when guessit is absent
    _guessit_mod = None

logger = logging.getLogger("media_indexer")

PARSER_VERSION = 1
BATCH_SIZE = 100
RECONCILE_INTERVAL_SECONDS = 7 * 24 * 3600
SCAN_THROTTLE_SECONDS = 60.0
THUMB_CACHE_DIR = DATA_DIR / "thumbs"

VIDEO_EXTENSIONS = (
    ".mp4", ".mkv", ".avi", ".mov", ".webm", ".ts",
    ".flv", ".wmv", ".m4v", ".3gp", ".vob", ".mpg", ".mpeg",
)


def _first_int(val: Any) -> Optional[int]:
    if val is None:
        return None
    if isinstance(val, (list, tuple)):
        for item in val:
            if isinstance(item, int):
                return item
            try:
                return int(item)
            except (TypeError, ValueError):
                continue
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def make_show_key(series_name: Optional[str]) -> Optional[str]:
    if not series_name:
        return None
    slug = re.sub(r"[^a-z0-9]+", "-", series_name.lower()).strip("-")
    return slug or None


def parse_media_metadata(filename: str) -> Dict[str, Any]:
    """
    Parses movie/series metadata from a filename using `guessit` (with regex fallback).
    Always stamps `parser_version = PARSER_VERSION`.
    """
    clean_input = os.path.splitext(filename or "")[0]
    title: Optional[str] = None
    is_series = False
    series_name: Optional[str] = None
    season: Optional[int] = None
    episode: Optional[int] = None
    year: Optional[int] = None
    resolution: Optional[str] = None

    if _guessit_mod is not None and filename:
        try:
            g = _guessit_mod.guessit(filename)
            raw_title = g.get("title")
            if isinstance(raw_title, list):
                raw_title = " ".join(str(x) for x in raw_title)
            title = str(raw_title).strip() if raw_title else None
            season = _first_int(g.get("season"))
            episode = _first_int(g.get("episode"))
            year = _first_int(g.get("year"))
            screen = g.get("screen_size")
            if screen:
                resolution = str(screen).lower()
            is_series = (g.get("type") == "episode") or (season is not None) or (episode is not None)
            if is_series and title:
                series_name = title
        except Exception as e:
            logger.debug(f"guessit parse fallback for '{filename}': {e}")

    if not title:
        # Regex fallback
        se_match = re.search(r"(?i)\bS(\d{1,2})[\s._-]*E(\d{1,3})\b", clean_input)
        if se_match:
            is_series = True
            season = season if season is not None else int(se_match.group(1))
            episode = episode if episode is not None else int(se_match.group(2))
            stem = clean_input[:se_match.start()].strip(" ._-")
            title = re.sub(r"[._]+", " ", stem).strip() or clean_input
            series_name = title
        else:
            title = re.sub(r"[._]+", " ", clean_input).strip() or filename

    if not resolution:
        res_m = re.search(r"\b(2160p|4k|1080p|720p|480p|360p)\b", filename or "", re.I)
        if res_m:
            matched = res_m.group(1).lower()
            resolution = "2160p" if matched == "4k" else matched

    return {
        "title": title,
        "is_series": bool(is_series),
        "series_name": series_name if is_series else None,
        "show_key": make_show_key(series_name) if is_series else None,
        "season": season,
        "episode": episode,
        "year": year,
        "resolution": resolution,
        "parser_version": PARSER_VERSION,
    }


def extract_video_row(
    msg: Any,
    chat_id: Union[int, str],
    *,
    user_id: str = "default",
    chat_title: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Converts a Telethon Message into a `MediaIndex` upsert dictionary, or None if not video media.
    Never stores `stream_url` or `download_url`.
    """
    if not msg or not getattr(msg, "media", None):
        return None

    file_obj = getattr(msg, "file", None)
    media = msg.media
    doc = getattr(media, "document", None)

    filename = getattr(file_obj, "name", None) if file_obj else None
    duration = 0
    width = 0
    height = 0
    has_video_attr = False

    if doc is not None:
        for attr in getattr(doc, "attributes", []) or []:
            if isinstance(attr, DocumentAttributeVideo):
                has_video_attr = True
                duration = int(getattr(attr, "duration", 0) or 0)
                width = int(getattr(attr, "w", 0) or 0)
                height = int(getattr(attr, "h", 0) or 0)
            elif isinstance(attr, DocumentAttributeFilename):
                if getattr(attr, "file_name", None):
                    filename = attr.file_name

    if not filename:
        filename = f"video_{msg.id}.mp4"

    mime = (getattr(file_obj, "mime_type", None) or getattr(doc, "mime_type", None) or "").lower()
    if mime.startswith("image/") and not has_video_attr:
        return None

    is_video_media = (
        getattr(msg, "video", None) is not None
        or has_video_attr
        or mime.startswith("video/")
        or any(filename.lower().endswith(ext) for ext in VIDEO_EXTENSIONS)
    )
    if not is_video_media:
        return None

    file_size = int(getattr(file_obj, "size", None) or getattr(doc, "size", 0) or 0)
    doc_id = getattr(doc, "id", None)
    document_id = str(doc_id) if doc_id is not None else None

    has_thumb = bool(
        (doc is not None and getattr(doc, "thumbs", None))
        or getattr(media, "photo", None) is not None
    )

    ext = os.path.splitext(filename)[1].lower()
    is_mkv = ext in (".mkv", ".avi", ".ts", ".flv", ".wmv", ".vob")

    parsed = parse_media_metadata(filename)
    resolution = f"{height}p" if height else parsed["resolution"]

    msg_date = getattr(msg, "date", None)
    date_ts = int(msg_date.timestamp()) if hasattr(msg_date, "timestamp") else int(msg_date or 0)
    now = time.time()

    return {
        "user_id": str(user_id or "default"),
        "chat_id": str(chat_id),
        "chat_title": chat_title,
        "message_id": int(msg.id),
        "document_id": document_id,
        "filename": filename,
        "title": parsed["title"],
        "file_size": file_size,
        "duration": duration,
        "width": width,
        "height": height,
        "resolution": resolution,
        "mime_type": mime or "video/mp4",
        "is_series": parsed["is_series"],
        "series_name": parsed["series_name"],
        "show_key": parsed["show_key"],
        "season": parsed["season"],
        "episode": parsed["episode"],
        "year": parsed["year"],
        "date": date_ts,
        "has_thumb": has_thumb,
        "is_mkv": is_mkv,
        "parser_version": PARSER_VERSION,
        "created_at": now,
        "updated_at": now,
    }


async def upsert_media_rows(session: Any, rows: Sequence[Dict[str, Any]]) -> int:
    """
    Idempotently upserts `MediaIndex` rows using SQLite `INSERT ... ON CONFLICT DO UPDATE`
    on `(user_id, chat_id, message_id)`.
    """
    if not rows:
        return 0

    # Deduplicate within the batch by (user_id, chat_id, message_id) so a single INSERT statement
    # never hits two identical conflict keys from overlapping Video + Document filters.
    deduped: Dict[Tuple[str, str, int], Dict[str, Any]] = {}
    for row in rows:
        key = (str(row["user_id"]), str(row["chat_id"]), int(row["message_id"]))
        deduped[key] = row

    values = list(deduped.values())
    stmt = sqlite_insert(MediaIndex).values(values)
    update_cols = {
        "chat_title": stmt.excluded.chat_title,
        "document_id": stmt.excluded.document_id,
        "filename": stmt.excluded.filename,
        "title": stmt.excluded.title,
        "file_size": stmt.excluded.file_size,
        "duration": stmt.excluded.duration,
        "width": stmt.excluded.width,
        "height": stmt.excluded.height,
        "resolution": stmt.excluded.resolution,
        "mime_type": stmt.excluded.mime_type,
        "is_series": stmt.excluded.is_series,
        "series_name": stmt.excluded.series_name,
        "show_key": stmt.excluded.show_key,
        "season": stmt.excluded.season,
        "episode": stmt.excluded.episode,
        "year": stmt.excluded.year,
        "date": stmt.excluded.date,
        "has_thumb": stmt.excluded.has_thumb,
        "is_mkv": stmt.excluded.is_mkv,
        "parser_version": stmt.excluded.parser_version,
        "updated_at": stmt.excluded.updated_at,
    }
    stmt = stmt.on_conflict_do_update(
        index_elements=["user_id", "chat_id", "message_id"],
        set_=update_cols,
    )
    await session.execute(stmt)
    return len(values)


class MediaIndexerService:
    """Background persistent media indexer with flood-wait gating and lazy thumbnail worker."""

    def __init__(self, thumb_dir: Optional[Path] = None, thumb_rate_delay: float = 0.25):
        self._scan_semaphore = asyncio.Semaphore(2)
        self._db_write_lock = asyncio.Lock()
        self._flood_until: Dict[str, float] = {}
        self._chat_fail_counts: Dict[Tuple[str, str], int] = {}
        self._flood_lock = asyncio.Lock()
        self._active_scans: Dict[str, asyncio.Task] = {}
        self._last_scan_finished_at: Dict[str, float] = {}
        self._attached_clients: set[int] = set()
        self._thumb_dir = thumb_dir or THUMB_CACHE_DIR
        self._thumb_rate_delay = thumb_rate_delay
        self._thumb_queue: Optional[asyncio.Queue] = None
        self._thumb_worker_task: Optional[asyncio.Task] = None
        self._thumb_inflight: Dict[Tuple[str, str, int], asyncio.Future] = {}
        self._live_stats: Dict[str, Dict[str, Any]] = {}
        self._pause_events: Dict[str, asyncio.Event] = {}

    def _get_pause_event(self, user_id: str = "default") -> asyncio.Event:
        uid = str(user_id or "default")
        ev = self._pause_events.get(uid)
        if ev is None:
            ev = asyncio.Event()
            ev.set()
            self._pause_events[uid] = ev
        return ev

    def is_paused(self, user_id: str = "default") -> bool:
        """Returns True if background indexing/syncing is currently paused for `user_id`."""
        uid = str(user_id or "default")
        ev = self._pause_events.get(uid)
        return ev is not None and not ev.is_set()

    def is_scanning(self, user_id: str = "default") -> bool:
        """Returns True if a background scan task is currently active for `user_id`."""
        task = self._active_scans.get(str(user_id or "default"))
        return task is not None and not task.done()

    async def wait_if_paused(self, user_id: str = "default") -> None:
        """Suspends cleanly while `user_id` is paused, resuming from exact cursor when unpaused."""
        ev = self._get_pause_event(user_id)
        if not ev.is_set():
            await ev.wait()

    async def pause_sync(self, user_id: str = "default") -> Dict[str, Any]:
        """Idempotently pauses background media indexing for `user_id` without losing progress."""
        uid = str(user_id or "default")
        ev = self._get_pause_event(uid)
        was_paused = not ev.is_set()
        ev.clear()
        scanning = self.is_scanning(uid)
        if not was_paused:
            prev = dict(self._live_stats.get(uid) or {})
            await self._emit_progress(
                uid,
                {
                    "status": "paused",
                    "paused": True,
                    "chats_done": prev.get("chats_done", 0),
                    "chats_total": prev.get("chats_total", 0),
                    "total_indexed": prev.get("total_indexed", 0),
                },
            )
        return {"paused": True, "scanning": scanning}

    async def resume_sync(
        self,
        user_id: str = "default",
        *,
        client: Any = None,
        account_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Idempotently resumes background media indexing for `user_id` from where it left off."""
        uid = str(user_id or "default")
        ev = self._get_pause_event(uid)
        ev.set()
        scanning = self.is_scanning(uid)
        if not scanning and client is not None:
            res = self.trigger_scan(client, user_id=uid, account_key=account_key or uid, force=False)
            scanning = bool(res.get("started")) or self.is_scanning(uid)
        prev = dict(self._live_stats.get(uid) or {})
        await self._emit_progress(
            uid,
            {
                "status": "scanning" if scanning else "idle",
                "paused": False,
                "chats_done": prev.get("chats_done", 0),
                "chats_total": prev.get("chats_total", 0),
                "total_indexed": prev.get("total_indexed", 0),
            },
        )
        return {"paused": False, "scanning": scanning}

    def _ensure_thumb_dir(self) -> Path:
        self._thumb_dir.mkdir(parents=True, exist_ok=True)
        return self._thumb_dir

    def _thumb_paths(self, user_id: str, chat_id: Union[int, str], msg_id: int) -> Tuple[Path, Path]:
        base_dir = self._ensure_thumb_dir()
        safe_u = sanitize_safe_id(str(user_id or "default"))
        safe_c = sanitize_safe_id(str(chat_id))
        prefix = f"{safe_u}_{safe_c}_{int(msg_id)}"
        return base_dir / f"{prefix}.jpg", base_dir / f"{prefix}.nothumb"

    async def wait_for_flood_gate(self, account_key: str = "default") -> None:
        """Sleeps if an account-wide FloodWait cooldown is active."""
        while True:
            async with self._flood_lock:
                until = self._flood_until.get(str(account_key), 0.0)
            remaining = until - time.time()
            if remaining <= 0:
                return
            await asyncio.sleep(remaining)

    async def record_flood_wait(self, account_key: str, seconds: float) -> float:
        """Sets the account-wide `flood_until` timestamp and returns it."""
        target = time.time() + max(0.0, float(seconds))
        async with self._flood_lock:
            prev = self._flood_until.get(str(account_key), 0.0)
            new_until = max(prev, target)
            self._flood_until[str(account_key)] = new_until
        return new_until

    def get_flood_until(self, account_key: str = "default") -> float:
        return self._flood_until.get(str(account_key), 0.0)

    async def recover_crashed_scans(self) -> int:
        """Resets any `status='scanning'` cursors left behind by an unclean shutdown to `'idle'`."""
        session_maker = get_sessionmaker()
        async with session_maker() as session:
            result = await session.execute(
                update(MediaIndexCursor)
                .where(MediaIndexCursor.status == "scanning")
                .values(status="idle", updated_at=time.time())
            )
            await session.commit()
            count = int(result.rowcount or 0)
            if count:
                logger.info(f"Recovered {count} interrupted media_index_cursors from 'scanning' -> 'idle'")
            return count

    async def _get_or_create_cursor(
        self,
        session: Any,
        user_id: str,
        chat_id: str,
        chat_title: Optional[str] = None,
    ) -> MediaIndexCursor:
        res = await session.execute(
            select(MediaIndexCursor).where(
                MediaIndexCursor.user_id == user_id,
                MediaIndexCursor.chat_id == chat_id,
            )
        )
        cursor = res.scalar_one_or_none()
        if cursor is None:
            cursor = MediaIndexCursor(
                user_id=user_id,
                chat_id=chat_id,
                chat_title=chat_title,
                last_msg_id=0,
                oldest_msg_id=0,
                backfill_done=False,
                excluded=False,
                status="idle",
                updated_at=time.time(),
            )
            session.add(cursor)
            await session.flush()
        elif chat_title and cursor.chat_title != chat_title:
            cursor.chat_title = chat_title
        return cursor

    async def _fetch_filter_page(
        self,
        client: Any,
        entity: Any,
        *,
        account_key: str,
        user_id: str = "default",
        msg_filter: Any,
        limit: int,
        offset_id: int = 0,
        min_id: int = 0,
        reverse: bool = False,
    ) -> List[Any]:
        """Fetches a single page of messages, honouring pause and global `flood_until` gates."""
        while True:
            await self.wait_if_paused(user_id)
            await self.wait_for_flood_gate(account_key)
            if hasattr(client, "is_connected") and callable(client.is_connected):
                waited = 0.0
                while not client.is_connected() and waited < 30.0:
                    await asyncio.sleep(2.0)
                    waited += 2.0
                if not client.is_connected():
                    raise ConnectionError("Telethon client disconnected while waiting for media_indexer gate")
            kwargs: Dict[str, Any] = {
                "limit": limit,
                "filter": msg_filter,
                "wait_time": 2,
            }
            if offset_id:
                kwargs["offset_id"] = offset_id
            if min_id:
                kwargs["min_id"] = min_id
            if reverse:
                kwargs["reverse"] = True

            try:
                msgs: List[Any] = []
                async for msg in client.iter_messages(entity, **kwargs):
                    msgs.append(msg)
                return msgs
            except FloodWaitError as fwe:
                wait_s = float(getattr(fwe, "seconds", 1) or 1)
                logger.warning(f"FloodWaitError ({wait_s}s) for account={account_key}; pausing all scan tasks")
                await self.record_flood_wait(account_key, wait_s)
                continue

    async def scan_chat(
        self,
        client: Any,
        chat_entity_or_id: Any,
        *,
        user_id: str = "default",
        account_key: str = "default",
        chat_id: Optional[Union[int, str]] = None,
        chat_title: Optional[str] = None,
        batch_size: int = BATCH_SIZE,
    ) -> Dict[str, Any]:
        """
        Runs the two-pass resumable scan for a single chat under `asyncio.Semaphore(2)`:
        - Pass 1 (forward catch-up): `min_id=last_msg_id`, `reverse=True`
        - Pass 2 (backward backfill): `offset_id=oldest_msg_id`, no `reverse`
        """
        async with self._scan_semaphore:
            cid_str = str(chat_id if chat_id is not None else getattr(chat_entity_or_id, "id", chat_entity_or_id))
            title = chat_title or getattr(chat_entity_or_id, "title", None) or getattr(chat_entity_or_id, "username", None)
            session_maker = get_sessionmaker()

            async with session_maker() as session:
                cursor = await self._get_or_create_cursor(session, user_id, cid_str, title)
                if cursor.excluded:
                    return {"chat_id": cid_str, "status": "excluded", "upserted": 0}
                if cursor.flood_wait_until and cursor.flood_wait_until > time.time():
                    return {"chat_id": cid_str, "status": "cooldown", "upserted": 0}
                cursor.status = "scanning"
                cursor.last_error = None
                cursor.updated_at = time.time()
                await session.commit()
                last_msg_id = int(cursor.last_msg_id or 0)
                oldest_msg_id = int(cursor.oldest_msg_id or 0)
                backfill_done = bool(cursor.backfill_done)

            total_upserted = 0
            try:
                # Pass 1: Forward catch-up (only when we already have a last_msg_id)
                if last_msg_id > 0:
                    v_offset = 0
                    d_offset = 0
                    v_done = False
                    d_done = False
                    catchup_max_id = last_msg_id

                    while not (v_done and d_done):
                        await self.wait_if_paused(user_id)
                        v_msgs: List[Any] = []
                        d_msgs: List[Any] = []
                        if not v_done:
                            v_msgs = await self._fetch_filter_page(
                                client,
                                chat_entity_or_id,
                                account_key=account_key,
                                user_id=user_id,
                                msg_filter=InputMessagesFilterVideo(),
                                limit=batch_size,
                                min_id=last_msg_id,
                                offset_id=v_offset,
                                reverse=True,
                            )
                            if len(v_msgs) < batch_size:
                                v_done = True
                            if v_msgs:
                                v_offset = max(int(m.id) for m in v_msgs)
                                catchup_max_id = max(catchup_max_id, v_offset)
                        if not d_done:
                            d_msgs = await self._fetch_filter_page(
                                client,
                                chat_entity_or_id,
                                account_key=account_key,
                                user_id=user_id,
                                msg_filter=InputMessagesFilterDocument(),
                                limit=batch_size,
                                min_id=last_msg_id,
                                offset_id=d_offset,
                                reverse=True,
                            )
                            if len(d_msgs) < batch_size:
                                d_done = True
                            if d_msgs:
                                d_offset = max(int(m.id) for m in d_msgs)
                                catchup_max_id = max(catchup_max_id, d_offset)

                        rows = []
                        for m in v_msgs + d_msgs:
                            row = extract_video_row(m, cid_str, user_id=user_id, chat_title=title)
                            if row is not None:
                                rows.append(row)

                        if rows:
                            async with session_maker() as session:
                                total_upserted += await upsert_media_rows(session, rows)
                                await session.commit()

                    if catchup_max_id > last_msg_id:
                        last_msg_id = catchup_max_id
                        async with session_maker() as session:
                            await session.execute(
                                update(MediaIndexCursor)
                                .where(MediaIndexCursor.user_id == user_id, MediaIndexCursor.chat_id == cid_str)
                                .values(last_msg_id=last_msg_id, updated_at=time.time())
                            )
                            await session.commit()

                # Pass 2: Backward backfill (`offset_id=oldest_msg_id`, newest -> oldest, no reverse)
                if not backfill_done:
                    while True:
                        await self.wait_if_paused(user_id)
                        v_msgs = await self._fetch_filter_page(
                            client,
                            chat_entity_or_id,
                            account_key=account_key,
                            user_id=user_id,
                            msg_filter=InputMessagesFilterVideo(),
                            limit=batch_size,
                            offset_id=oldest_msg_id,
                            reverse=False,
                        )
                        d_msgs = await self._fetch_filter_page(
                            client,
                            chat_entity_or_id,
                            account_key=account_key,
                            user_id=user_id,
                            msg_filter=InputMessagesFilterDocument(),
                            limit=batch_size,
                            offset_id=oldest_msg_id,
                            reverse=False,
                        )

                        if not v_msgs and not d_msgs:
                            backfill_done = True
                            async with session_maker() as session:
                                await session.execute(
                                    update(MediaIndexCursor)
                                    .where(MediaIndexCursor.user_id == user_id, MediaIndexCursor.chat_id == cid_str)
                                    .values(
                                        backfill_done=True,
                                        status="complete",
                                        updated_at=time.time(),
                                    )
                                )
                                await session.commit()
                            break

                        rows = []
                        all_ids: List[int] = []
                        for m in v_msgs + d_msgs:
                            all_ids.append(int(m.id))
                            row = extract_video_row(m, cid_str, user_id=user_id, chat_title=title)
                            if row is not None:
                                rows.append(row)

                        v_min = min(int(m.id) for m in v_msgs) if v_msgs else None
                        d_min = min(int(m.id) for m in d_msgs) if d_msgs else None
                        if v_min is not None and d_min is not None:
                            new_oldest = max(v_min, d_min)
                        else:
                            new_oldest = v_min if v_min is not None else int(d_min)  # type: ignore[arg-type]

                        if oldest_msg_id > 0 and new_oldest >= oldest_msg_id:
                            # Defensive guard against non-advancing cursor
                            new_oldest = min(all_ids)

                        max_seen = max(all_ids)
                        if max_seen > last_msg_id:
                            last_msg_id = max_seen
                        oldest_msg_id = new_oldest

                        async with self._db_write_lock:
                            async with session_maker() as session:
                                if rows:
                                    total_upserted += await upsert_media_rows(session, rows)
                                await session.execute(
                                    update(MediaIndexCursor)
                                    .where(MediaIndexCursor.user_id == user_id, MediaIndexCursor.chat_id == cid_str)
                                    .values(
                                        last_msg_id=last_msg_id,
                                        oldest_msg_id=oldest_msg_id,
                                        updated_at=time.time(),
                                    )
                                )
                                await session.commit()
                else:
                    async with self._db_write_lock:
                        async with session_maker() as session:
                            await session.execute(
                                update(MediaIndexCursor)
                                .where(MediaIndexCursor.user_id == user_id, MediaIndexCursor.chat_id == cid_str)
                                .values(status="complete", updated_at=time.time())
                            )
                            await session.commit()

                # Weekly deletion reconcile if due
                await self.reconcile_chat_deletions(client, chat_entity_or_id, user_id=user_id, account_key=account_key, chat_id=cid_str)
                self._chat_fail_counts.pop((user_id, cid_str), None)

                return {"chat_id": cid_str, "status": "complete" if backfill_done else "idle", "upserted": total_upserted}

            except Exception as exc:
                fail_count = self._chat_fail_counts.get((user_id, cid_str), 0) + 1
                self._chat_fail_counts[(user_id, cid_str)] = fail_count
                backoff_s = min(1800.0, 60.0 * (5 ** (fail_count - 1)))  # 60s -> 5m -> 30m cap
                retry_at = time.time() + backoff_s
                logger.warning(
                    f"Media scan transient error for chat={cid_str} "
                    f"(fail_count={fail_count}, backoff={int(backoff_s)}s, retry_at={retry_at:.0f}): {exc}"
                )
                async with self._db_write_lock:
                    async with session_maker() as session:
                        await session.execute(
                            update(MediaIndexCursor)
                            .where(MediaIndexCursor.user_id == user_id, MediaIndexCursor.chat_id == cid_str)
                            .values(
                                status="idle",
                                flood_wait_until=retry_at,
                                last_error=str(exc)[:500],
                                updated_at=time.time(),
                            )
                        )
                        await session.commit()
                raise

    async def reconcile_chat_deletions(
        self,
        client: Any,
        chat_entity_or_id: Any,
        *,
        user_id: str = "default",
        account_key: str = "default",
        chat_id: Optional[Union[int, str]] = None,
        force: bool = False,
    ) -> int:
        """
        Weekly deletion reconcile: calls `get_messages(chat, ids=[...100])` and deletes rows
        whose Telegram message is `None` or `MessageEmpty`.
        """
        cid_str = str(chat_id if chat_id is not None else getattr(chat_entity_or_id, "id", chat_entity_or_id))
        session_maker = get_sessionmaker()
        now = time.time()

        async with session_maker() as session:
            res = await session.execute(
                select(MediaIndexCursor).where(
                    MediaIndexCursor.user_id == user_id,
                    MediaIndexCursor.chat_id == cid_str,
                )
            )
            cursor = res.scalar_one_or_none()
            if not force and cursor and cursor.last_reconciled_at and (now - cursor.last_reconciled_at) < RECONCILE_INTERVAL_SECONDS:
                return 0

            id_res = await session.execute(
                select(MediaIndex.message_id).where(
                    MediaIndex.user_id == user_id,
                    MediaIndex.chat_id == cid_str,
                )
            )
            msg_ids = [int(r[0]) for r in id_res.all()]

        deleted_total = 0
        for idx in range(0, len(msg_ids), BATCH_SIZE):
            chunk = msg_ids[idx : idx + BATCH_SIZE]
            await self.wait_if_paused(user_id)
            await self.wait_for_flood_gate(account_key)
            try:
                fetched = await client.get_messages(chat_entity_or_id, ids=chunk)
            except FloodWaitError as fwe:
                await self.record_flood_wait(account_key, float(getattr(fwe, "seconds", 1) or 1))
                continue
            except Exception as e:
                logger.debug(f"Reconcile get_messages failed for chat={cid_str}: {e}")
                return deleted_total

            if not isinstance(fetched, list):
                fetched = [fetched]

            missing_ids: List[int] = []
            for req_id, msg_obj in zip(chunk, fetched):
                if msg_obj is None or isinstance(msg_obj, MessageEmpty):
                    missing_ids.append(req_id)

            if missing_ids:
                async with session_maker() as session:
                    del_res = await session.execute(
                        delete(MediaIndex).where(
                            MediaIndex.user_id == user_id,
                            MediaIndex.chat_id == cid_str,
                            MediaIndex.message_id.in_(missing_ids),
                        )
                    )
                    await session.commit()
                    deleted_total += int(del_res.rowcount or 0)

        async with session_maker() as session:
            await session.execute(
                update(MediaIndexCursor)
                .where(MediaIndexCursor.user_id == user_id, MediaIndexCursor.chat_id == cid_str)
                .values(last_reconciled_at=time.time(), updated_at=time.time())
            )
            await session.commit()

        return deleted_total

    async def handle_new_message(
        self,
        msg: Any,
        *,
        chat_id: Union[int, str],
        user_id: str = "default",
        chat_title: Optional[str] = None,
    ) -> bool:
        """Live `NewMessage` handler: upserts video row and advances `last_msg_id` if non-excluded."""
        cid_str = str(chat_id)
        row = extract_video_row(msg, cid_str, user_id=user_id, chat_title=chat_title)
        if row is None:
            return False

        session_maker = get_sessionmaker()
        async with session_maker() as session:
            cur_res = await session.execute(
                select(MediaIndexCursor).where(
                    MediaIndexCursor.user_id == user_id,
                    MediaIndexCursor.chat_id == cid_str,
                )
            )
            cursor = cur_res.scalar_one_or_none()
            if cursor is not None and cursor.excluded:
                return False

            await upsert_media_rows(session, [row])
            if cursor is not None and int(msg.id) > int(cursor.last_msg_id or 0):
                cursor.last_msg_id = int(msg.id)
                cursor.updated_at = time.time()
            await session.commit()
        return True

    def attach_to_client(self, client: Any, *, user_id: str = "default") -> None:
        """Registers live `NewMessage` handler on a Telethon client (idempotent)."""
        if client is None:
            return
        if getattr(client, "_download_only", False) or getattr(client, "_turbo_role", None) == "turbo":
            return
        cid = id(client)
        if cid in self._attached_clients:
            return
        self._attached_clients.add(cid)

        @client.on(events.NewMessage)
        async def _on_new_media_msg(event: Any) -> None:
            try:
                msg = getattr(event, "message", None)
                if msg is None:
                    return
                chat_id = getattr(event, "chat_id", None)
                if chat_id is None:
                    return
                chat_obj = getattr(event, "chat", None)
                title = getattr(chat_obj, "title", None) or getattr(chat_obj, "username", None)
                await self.handle_new_message(msg, chat_id=chat_id, user_id=user_id, chat_title=title)
            except Exception as exc:
                logger.debug(f"Live NewMessage media index notice: {exc}")

    async def _emit_progress(self, user_id: str, payload: Dict[str, Any]) -> None:
        enriched = {"paused": self.is_paused(user_id), **payload}
        self._live_stats[user_id] = enriched
        try:
            from app.socket_handlers import sio
            await sio.emit("media_index:progress", enriched)
        except Exception:
            pass

    async def run_scan(
        self,
        client: Any,
        *,
        user_id: str = "default",
        account_key: str = "default",
        dialogs: Optional[Sequence[Any]] = None,
    ) -> Dict[str, Any]:
        """Discovers non-excluded dialogs (newest/active first) and scans them concurrently."""
        if dialogs is None:
            dialogs = await client.get_dialogs()

        # Skip bots and private DMs (except Saved Messages / self) unless INDEX_PRIVATE_DMS=true
        index_private = os.getenv("INDEX_PRIVATE_DMS", "false").lower() in ("1", "true", "yes")
        filtered_dialogs: List[Any] = []
        for d in dialogs:
            entity = getattr(d, "entity", d)
            is_user = bool(getattr(d, "is_user", False) or entity.__class__.__name__ == "User")
            is_bot = bool(getattr(entity, "bot", False))
            is_self = bool(getattr(entity, "is_self", False))
            if not index_private and (is_bot or (is_user and not is_self)):
                continue
            filtered_dialogs.append(d)

        # Order newest/active first
        def _dialog_sort_key(d: Any) -> float:
            dt = getattr(d, "date", None)
            if hasattr(dt, "timestamp"):
                return float(dt.timestamp())
            return float(dt or 0)

        ordered = sorted(filtered_dialogs, key=_dialog_sort_key, reverse=True)
        total_chats = len(ordered)
        completed_chats = 0

        await self._emit_progress(
            user_id,
            {
                "status": "scanning",
                "chats_done": 0,
                "chats_total": total_chats,
                "total_indexed": await self.get_total_indexed(user_id),
            },
        )

        async def _scan_one(d: Any) -> None:
            nonlocal completed_chats
            await self.wait_if_paused(user_id)
            entity = getattr(d, "entity", d)
            cid = getattr(d, "id", None) or getattr(entity, "id", None)
            title = getattr(d, "name", None) or getattr(entity, "title", None) or getattr(entity, "username", None)
            try:
                await self.scan_chat(
                    client,
                    entity,
                    user_id=user_id,
                    account_key=account_key,
                    chat_id=cid,
                    chat_title=title,
                )
            except Exception:
                pass
            finally:
                completed_chats += 1
                await self._emit_progress(
                    user_id,
                    {
                        "status": "scanning",
                        "chats_done": completed_chats,
                        "chats_total": total_chats,
                        "total_indexed": await self.get_total_indexed(user_id),
                    },
                )

        await asyncio.gather(*(_scan_one(d) for d in ordered))
        self._last_scan_finished_at[user_id] = time.time()
        total_indexed = await self.get_total_indexed(user_id)
        summary = {
            "status": "idle",
            "chats_done": completed_chats,
            "chats_total": total_chats,
            "total_indexed": total_indexed,
        }
        await self._emit_progress(user_id, summary)
        return summary

    def trigger_scan(
        self,
        client: Any,
        *,
        user_id: str = "default",
        account_key: str = "default",
        force: bool = False,
    ) -> Dict[str, Any]:
        """Single-flight guarded background scan trigger. `force=True` skips throttle only."""
        if self.is_paused(user_id) and not force:
            return {"started": False, "reason": "paused"}

        existing = self._active_scans.get(user_id)
        if existing is not None and not existing.done():
            return {"started": False, "reason": "already_running"}

        last_done = self._last_scan_finished_at.get(user_id, 0.0)
        if not force and (time.time() - last_done) < SCAN_THROTTLE_SECONDS:
            return {"started": False, "reason": "throttled"}

        task = asyncio.create_task(
            self.run_scan(client, user_id=user_id, account_key=account_key)
        )
        self._active_scans[user_id] = task

        def _cleanup(done_t: asyncio.Task) -> None:
            if self._active_scans.get(user_id) is done_t:
                self._active_scans.pop(user_id, None)
            if not done_t.cancelled():
                exc = done_t.exception()
                if exc is not None:
                    logger.debug(f"Media scan task error for user={user_id}: {exc}")

        task.add_done_callback(_cleanup)
        return {"started": True, "reason": "started"}

    async def get_total_indexed(self, user_id: str = "default") -> int:
        session_maker = get_sessionmaker()
        async with session_maker() as session:
            res = await session.execute(
                select(func.count(MediaIndex.id)).where(MediaIndex.user_id == user_id)
            )
            return int(res.scalar_one() or 0)

    def _ensure_thumb_worker(self) -> None:
        if self._thumb_queue is None:
            self._thumb_queue = asyncio.Queue()
        if self._thumb_worker_task is None or self._thumb_worker_task.done():
            self._thumb_worker_task = asyncio.create_task(self._thumb_worker_loop())

    async def _thumb_worker_loop(self) -> None:
        assert self._thumb_queue is not None
        while True:
            try:
                job = await self._thumb_queue.get()
            except asyncio.CancelledError:
                break

            user_id, chat_id, msg_id, client, account_key, fut = job
            jpg_path, nothumb_path = self._thumb_paths(user_id, chat_id, msg_id)
            key = (user_id, str(chat_id), int(msg_id))
            try:
                # Re-check cache in case another job populated it
                if jpg_path.exists():
                    if not fut.done():
                        fut.set_result(jpg_path.read_bytes())
                    continue
                if nothumb_path.exists():
                    if not fut.done():
                        fut.set_result(None)
                    continue

                if client is None:
                    if not fut.done():
                        fut.set_result(None)
                    continue

                await self.wait_for_flood_gate(account_key)
                target_chat: Union[int, str] = int(chat_id) if str(chat_id).lstrip("-").isdigit() else str(chat_id)
                msg = await client.get_messages(target_chat, ids=int(msg_id))
                payload: Optional[bytes] = None
                if msg is not None:
                    raw = await client.download_media(msg, file=bytes, thumb=-1)
                    if isinstance(raw, (bytes, bytearray)) and len(raw) > 0:
                        payload = bytes(raw)

                if payload:
                    jpg_path.write_bytes(payload)
                else:
                    nothumb_path.write_bytes(b"")

                if not fut.done():
                    fut.set_result(payload)

                if self._thumb_rate_delay > 0:
                    await asyncio.sleep(self._thumb_rate_delay)
            except FloodWaitError as fwe:
                await self.record_flood_wait(account_key, float(getattr(fwe, "seconds", 1) or 1))
                if not fut.done():
                    fut.set_result(None)
            except Exception as exc:
                logger.debug(f"Thumbnail worker notice for {chat_id}/{msg_id}: {exc}")
                if not fut.done():
                    fut.set_result(None)
            finally:
                self._thumb_inflight.pop(key, None)
                self._thumb_queue.task_done()

    async def get_thumbnail(
        self,
        chat_id: Union[int, str],
        msg_id: int,
        *,
        user_id: str = "default",
        account_key: str = "default",
        client: Any = None,
    ) -> Optional[bytes]:
        """
        Returns cached thumbnail bytes if present, `None` immediately if negative-cached,
        or queues a single on-demand fetch via the rate-capped background worker.
        """
        jpg_path, nothumb_path = self._thumb_paths(user_id, chat_id, msg_id)
        if jpg_path.exists():
            return jpg_path.read_bytes()
        if nothumb_path.exists():
            return None

        key = (str(user_id), str(chat_id), int(msg_id))
        existing_fut = self._thumb_inflight.get(key)
        if existing_fut is not None and not existing_fut.done():
            return await existing_fut

        self._ensure_thumb_worker()
        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()
        self._thumb_inflight[key] = fut
        assert self._thumb_queue is not None
        await self._thumb_queue.put((str(user_id), str(chat_id), int(msg_id), client, account_key, fut))
        return await fut

    async def stop(self) -> None:
        for ev in self._pause_events.values():
            ev.set()
        for t in list(self._active_scans.values()):
            if not t.done():
                t.cancel()
        self._active_scans.clear()
        if self._thumb_worker_task and not self._thumb_worker_task.done():
            self._thumb_worker_task.cancel()
            try:
                await self._thumb_worker_task
            except asyncio.CancelledError:
                pass


media_indexer = MediaIndexerService()
