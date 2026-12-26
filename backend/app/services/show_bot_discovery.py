"""
Show Tracking Bot Discovery & Auto-Join service.

Given a tracked show rule from `SeriesTrackerService`:
1. Persists a user-scoped list of configured Telegram search bot dialogs.
2. Auto-detects bot dialogs from the user's Telegram client so the UI can pre-list them.
3. Sends the show title to each configured bot as plain text, waits up to ~15s for replies,
   and extracts `t.me` invite/username links and inline-button URLs.
4. For private invites (`t.me/+hash`, `t.me/joinchat/hash`):
   - Calls `CheckChatInviteRequest(hash)` first; skips if `request_needed` is True.
   - Otherwise calls `ImportChatInviteRequest(hash)`, inspects recent messages immediately,
     and calls `LeaveChannelRequest` if no matching video/file for the show is found.
5. For public `@username` / `t.me/<username>` chats:
   - Inspects recent messages BEFORE joining.
   - Calls `JoinChannelRequest` ONLY if a matching video/file for the show is found.
6. Stops early when EITHER:
   - a matching release meets the show's preferred/target quality (default >= 1080p), OR
   - 3 matching chats containing the show's files have been joined.
7. Tracks per-show discovery state & logs in SQLite, supports one-time discovery for
   undiscovered shows, and periodic re-discovery when no new files have been posted for
   a configurable threshold (default 5 days, clamped to 5-7 days).
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple, Union

import aiosqlite
from telethon import errors as telethon_errors
from telethon.tl.functions.channels import JoinChannelRequest, LeaveChannelRequest
from telethon.tl.functions.messages import CheckChatInviteRequest, ImportChatInviteRequest

from app.config import SUITE_DB_PATH
from app.services.series_tracker import (
    _extract_video_metadata,
    _match_show_tokens,
    parse_episode_release,
)

logger = logging.getLogger("show_bot_discovery")

DEFAULT_REPLY_WAIT_SECS = 15.0
DEFAULT_TARGET_QUALITY = 1080
DEFAULT_MAX_JOINED_CHATS = 3
DEFAULT_STALE_DAYS = 5
MIN_STALE_DAYS = 5
MAX_STALE_DAYS = 7
DEFAULT_INSPECT_LIMIT = 40

DEFAULT_MAX_JOINS_PER_DAY = 8
DEFAULT_MAX_JOINS_PER_HOUR = 3
DEFAULT_MAX_LEAVES_PER_DAY = 5
DEFAULT_MAX_PRIVATE_TRIALS = 2
DEFAULT_REJECTED_TTL_DAYS = 30

BOT_DELAY_RANGE = (10.0, 25.0)
CHECK_INVITE_DELAY_RANGE = (3.0, 8.0)
JOIN_DELAY_RANGE = (20.0, 60.0)
BEFORE_LEAVE_DELAY_RANGE = (15.0, 30.0)
FLOOD_WAIT_BUFFER_RANGE = (30.0, 120.0)

_RESERVED_TME_PATHS: Set[str] = {
    "s",
    "c",
    "addstickers",
    "addemoji",
    "addtheme",
    "setlanguage",
    "share",
    "iv",
    "proxy",
    "socks",
    "login",
    "joinchat",
    "contact",
    "confirmphone",
    "boost",
    "giftcode",
    "nft",
    "bg",
    "addlist",
}

_PRIVATE_INVITE_RE = re.compile(
    r"(?:https?://)?(?:t\.me|telegram\.me)/(?:\+|joinchat/)([A-Za-z0-9_-]+)",
    re.IGNORECASE,
)
_PUBLIC_TME_RE = re.compile(
    r"(?:https?://)?(?:t\.me|telegram\.me)/([A-Za-z][A-Za-z0-9_]{3,31})(?:/\d+)?(?=[/?#\s\"'<>),.]|$)",
    re.IGNORECASE,
)
_AT_USERNAME_RE = re.compile(r"(?<![A-Za-z0-9_])@([A-Za-z][A-Za-z0-9_]{3,31})\b")


@dataclass(frozen=True)
class DiscoveryCandidate:
    """A chat/invite link extracted from a search bot's reply."""

    kind: str
    value: str
    raw_url: str
    source_bot: str = ""


def extract_tme_candidates(
    text: str,
    buttons: Optional[Sequence[Any]] = None,
    source_bot: str = "",
) -> List[DiscoveryCandidate]:
    """Extract deduplicated t.me private invite hashes and public usernames from text + inline buttons."""
    blobs: List[str] = []
    if text:
        blobs.append(text)
    if buttons:
        for row in buttons:
            items = row if isinstance(row, (list, tuple)) else [row]
            for btn in items:
                url = getattr(btn, "url", None)
                if not url and isinstance(btn, dict):
                    url = btn.get("url")
                if url:
                    blobs.append(str(url))

    seen: Set[Tuple[str, str]] = set()
    results: List[DiscoveryCandidate] = []

    for blob in blobs:
        for m in _PRIVATE_INVITE_RE.finditer(blob):
            inv_hash = m.group(1)
            key = ("private_invite", inv_hash)
            if key not in seen:
                seen.add(key)
                results.append(
                    DiscoveryCandidate(
                        kind="private_invite",
                        value=inv_hash,
                        raw_url=m.group(0),
                        source_bot=source_bot,
                    )
                )

        # skip t.me system paths like /joinchat, /addstickers, /share
        for m in _PUBLIC_TME_RE.finditer(blob):
            username = m.group(1).lower()
            if username in _RESERVED_TME_PATHS:
                continue
            key = ("public_username", username)
            if key not in seen:
                seen.add(key)
                results.append(
                    DiscoveryCandidate(
                        kind="public_username",
                        value=username,
                        raw_url=m.group(0),
                        source_bot=source_bot,
                    )
                )

        for m in _AT_USERNAME_RE.finditer(blob):
            username = m.group(1).lower()
            if username in _RESERVED_TME_PATHS:
                continue
            key = ("public_username", username)
            if key not in seen:
                seen.add(key)
                results.append(
                    DiscoveryCandidate(
                        kind="public_username",
                        value=username,
                        raw_url=f"@{m.group(1)}",
                        source_bot=source_bot,
                    )
                )

    return results


def _clamp_stale_days(days: int) -> int:
    try:
        val = int(days)
    except (TypeError, ValueError):
        return DEFAULT_STALE_DAYS
    return max(MIN_STALE_DAYS, min(MAX_STALE_DAYS, val))


def _target_quality_for_rule(rule: Dict[str, Any]) -> int:
    pref = int(rule.get("preferred_quality") or 0)
    if pref > 0:
        return pref
    min_q = int(rule.get("min_quality") or 0)
    if min_q >= DEFAULT_TARGET_QUALITY:
        return min_q
    return DEFAULT_TARGET_QUALITY


def _inspect_messages_for_show(
    messages: Sequence[Any],
    rule_title: str,
    aliases: List[str],
) -> Tuple[int, int, Optional[Dict[str, Any]]]:
    """Inspect a sequence of Telethon messages for matching video/files of a tracked show.

    Returns `(match_count, best_resolution, best_sample_dict_or_none)`.
    """
    match_count = 0
    best_res = 0
    best_score = -1
    best_sample: Optional[Dict[str, Any]] = None

    for msg in messages or []:
        is_vid, fname, size, width, height, duration, caption = _extract_video_metadata(msg)
        if not is_vid:
            continue
        parsed = parse_episode_release(
            fname,
            file_size=size,
            video_width=width,
            video_height=height,
            caption=caption,
            duration=duration,
        )
        if not _match_show_tokens(parsed, rule_title, aliases):
            continue
        match_count += 1
        if parsed.resolution > best_res or (
            parsed.resolution == best_res and parsed.quality_score > best_score
        ):
            best_res = parsed.resolution
            best_score = parsed.quality_score
            best_sample = {
                "filename": fname,
                "episode_label": parsed.episode_label,
                "resolution": parsed.resolution,
                "quality_label": parsed.quality_label,
                "file_size": parsed.file_size,
                "message_id": getattr(msg, "id", None),
            }

    return match_count, best_res, best_sample


class ShowBotDiscoveryService:
    """Manages search bot configuration, bot-based show discovery, and auto-join logs."""

    def __init__(self, db_path: Optional[Path] = None, delay_scale: float = 1.0):
        self.db_path: Path = Path(db_path) if db_path else SUITE_DB_PATH
        self.delay_scale: float = max(0.0, float(delay_scale))
        self._init_schema_sync()
        self._serial_lock = asyncio.Lock()
        self._running_rules: Set[Tuple[str, str]] = set()
        self._background_tasks: Dict[Tuple[str, str], asyncio.Task] = {}

    async def _jitter_sleep(self, low: float, high: float) -> None:
        if self.delay_scale <= 0.0:
            return
        delay = random.uniform(low, high) * self.delay_scale
        if delay > 0:
            await asyncio.sleep(delay)

    def _init_schema_sync(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(str(self.db_path), timeout=10.0) as conn:
            conn.execute("PRAGMA busy_timeout=10000;")
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS show_discovery_config (
                    user_id TEXT PRIMARY KEY,
                    bot_ids_json TEXT NOT NULL DEFAULT '[]',
                    stale_days INTEGER NOT NULL DEFAULT 5,
                    public_only INTEGER NOT NULL DEFAULT 0,
                    paused_until REAL NOT NULL DEFAULT 0,
                    paused_reason TEXT DEFAULT NULL,
                    updated_at REAL NOT NULL
                );
                """
            )
            for col_name, col_def in (
                ("public_only", "INTEGER NOT NULL DEFAULT 0"),
                ("paused_until", "REAL NOT NULL DEFAULT 0"),
                ("paused_reason", "TEXT DEFAULT NULL"),
            ):
                try:
                    conn.execute(f"ALTER TABLE show_discovery_config ADD COLUMN {col_name} {col_def};")
                except sqlite3.OperationalError:
                    pass
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS show_discovery_seen_candidates (
                    user_id TEXT NOT NULL DEFAULT 'default',
                    kind TEXT NOT NULL,
                    value TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reason TEXT DEFAULT '',
                    checked_at REAL NOT NULL,
                    PRIMARY KEY (user_id, kind, value)
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS show_discovery_actions (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    action_type TEXT NOT NULL,
                    rule_id TEXT DEFAULT '',
                    created_at REAL NOT NULL
                );
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_discovery_actions_user ON show_discovery_actions(user_id, action_type, created_at DESC);"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS show_discovery_state (
                    rule_id TEXT NOT NULL,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    status TEXT NOT NULL DEFAULT 'idle',
                    last_discovered_at REAL NOT NULL DEFAULT 0,
                    last_reason TEXT DEFAULT '',
                    joined_count INTEGER NOT NULL DEFAULT 0,
                    best_resolution INTEGER NOT NULL DEFAULT 0,
                    target_quality INTEGER NOT NULL DEFAULT 1080,
                    met_target_quality INTEGER NOT NULL DEFAULT 0,
                    joined_chats_json TEXT NOT NULL DEFAULT '[]',
                    last_error TEXT DEFAULT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (rule_id, user_id)
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS show_discovery_logs (
                    id TEXT PRIMARY KEY,
                    rule_id TEXT NOT NULL,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    bot_ref TEXT DEFAULT '',
                    candidate TEXT DEFAULT '',
                    candidate_kind TEXT DEFAULT '',
                    action TEXT NOT NULL,
                    detail TEXT DEFAULT '',
                    resolution INTEGER NOT NULL DEFAULT 0,
                    match_count INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                );
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_discovery_logs_rule ON show_discovery_logs(rule_id, user_id, created_at DESC);"
            )
            conn.commit()


    async def get_config(self, user_id: str = "default") -> Dict[str, Any]:
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            db.row_factory = sqlite3.Row
            cur = await db.execute(
                "SELECT * FROM show_discovery_config WHERE user_id = ?;",
                (user_id,),
            )
            row = await cur.fetchone()
        if not row:
            return {
                "user_id": user_id,
                "bot_ids": [],
                "stale_days": DEFAULT_STALE_DAYS,
                "public_only": False,
                "paused_until": 0.0,
                "paused_reason": None,
                "updated_at": 0.0,
            }
        keys = row.keys()
        return {
            "user_id": row["user_id"],
            "bot_ids": json.loads(row["bot_ids_json"] or "[]"),
            "stale_days": _clamp_stale_days(row["stale_days"]),
            "public_only": bool(row["public_only"]) if "public_only" in keys else False,
            "paused_until": float(row["paused_until"] or 0.0) if "paused_until" in keys else 0.0,
            "paused_reason": row["paused_reason"] if "paused_reason" in keys else None,
            "updated_at": float(row["updated_at"] or 0.0),
        }

    async def update_config(
        self,
        user_id: str = "default",
        bot_ids: Optional[Sequence[Union[str, int]]] = None,
        stale_days: Optional[int] = None,
        public_only: Optional[bool] = None,
        clear_pause: bool = False,
    ) -> Dict[str, Any]:
        current = await self.get_config(user_id=user_id)
        if bot_ids is not None:
            cleaned: List[str] = []
            seen: Set[str] = set()
            for b in bot_ids:
                s = str(b).strip()
                if not s:
                    continue
                if s.lower() not in seen:
                    seen.add(s.lower())
                    cleaned.append(s)
            new_bot_ids = cleaned
        else:
            new_bot_ids = current["bot_ids"]

        new_stale_days = (
            _clamp_stale_days(stale_days)
            if stale_days is not None
            else current["stale_days"]
        )
        new_public_only = (
            bool(public_only)
            if public_only is not None
            else bool(current.get("public_only", False))
        )
        new_paused_until = 0.0 if clear_pause else float(current.get("paused_until") or 0.0)
        new_paused_reason = None if clear_pause else current.get("paused_reason")
        now = time.time()
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            await db.execute(
                """
                INSERT INTO show_discovery_config (user_id, bot_ids_json, stale_days, public_only, paused_until, paused_reason, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    bot_ids_json = excluded.bot_ids_json,
                    stale_days = excluded.stale_days,
                    public_only = excluded.public_only,
                    paused_until = excluded.paused_until,
                    paused_reason = excluded.paused_reason,
                    updated_at = excluded.updated_at;
                """,
                (
                    user_id,
                    json.dumps(new_bot_ids),
                    new_stale_days,
                    1 if new_public_only else 0,
                    new_paused_until,
                    new_paused_reason,
                    now,
                ),
            )
            await db.commit()
        return {
            "user_id": user_id,
            "bot_ids": new_bot_ids,
            "stale_days": new_stale_days,
            "public_only": new_public_only,
            "paused_until": new_paused_until,
            "paused_reason": new_paused_reason,
            "updated_at": now,
        }


    async def _set_pause(
        self,
        user_id: str,
        paused_until: float = 0.0,
        paused_reason: Optional[str] = None,
    ) -> None:
        current = await self.get_config(user_id=user_id)
        now = time.time()
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            await db.execute(
                """
                INSERT INTO show_discovery_config (user_id, bot_ids_json, stale_days, public_only, paused_until, paused_reason, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    paused_until = excluded.paused_until,
                    paused_reason = excluded.paused_reason,
                    updated_at = excluded.updated_at;
                """,
                (
                    user_id,
                    json.dumps(current["bot_ids"]),
                    current["stale_days"],
                    1 if current.get("public_only") else 0,
                    float(paused_until),
                    paused_reason,
                    now,
                ),
            )
            await db.commit()

    async def _record_action(self, user_id: str, action_type: str, rule_id: str = "") -> None:
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            await db.execute(
                """
                INSERT INTO show_discovery_actions (id, user_id, action_type, rule_id, created_at)
                VALUES (?, ?, ?, ?, ?);
                """,
                (uuid.uuid4().hex[:16], user_id, action_type, rule_id, time.time()),
            )
            await db.commit()

    async def _count_recent_actions(self, user_id: str, action_type: str, window_secs: float) -> int:
        cutoff = time.time() - window_secs
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            cur = await db.execute(
                """
                SELECT COUNT(*) FROM show_discovery_actions
                WHERE user_id = ? AND action_type = ? AND created_at >= ?;
                """,
                (user_id, action_type, cutoff),
            )
            row = await cur.fetchone()
        return int(row[0] or 0) if row else 0

    async def _is_candidate_recently_rejected(
        self,
        user_id: str,
        kind: str,
        value: str,
        ttl_days: int = DEFAULT_REJECTED_TTL_DAYS,
    ) -> bool:
        cutoff = time.time() - (ttl_days * 86400.0)
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            cur = await db.execute(
                """
                SELECT status, checked_at FROM show_discovery_seen_candidates
                WHERE user_id = ? AND kind = ? AND value = ?;
                """,
                (user_id, kind, value),
            )
            row = await cur.fetchone()
        if not row:
            return False
        status, checked_at = str(row[0]), float(row[1] or 0.0)
        return status.startswith("rejected") and checked_at >= cutoff

    async def _mark_seen_candidate(
        self,
        user_id: str,
        kind: str,
        value: str,
        status: str,
        reason: str = "",
    ) -> None:
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            await db.execute(
                """
                INSERT INTO show_discovery_seen_candidates (user_id, kind, value, status, reason, checked_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, kind, value) DO UPDATE SET
                    status = excluded.status,
                    reason = excluded.reason,
                    checked_at = excluded.checked_at;
                """,
                (user_id, kind, value, status, reason, time.time()),
            )
            await db.commit()


    async def list_bot_dialogs(self, client: Any, limit: int = 200) -> List[Dict[str, Any]]:
        """Auto-detect bot dialogs from the user's Telegram client."""
        if client is None:
            return []
        bots: List[Dict[str, Any]] = []
        async for dialog in client.iter_dialogs(limit=limit):
            entity = getattr(dialog, "entity", None)
            if not getattr(entity, "bot", False):
                continue
            chat_id = str(getattr(dialog, "id", getattr(entity, "id", "")))
            username = getattr(entity, "username", None)
            title = (
                getattr(dialog, "name", None)
                or getattr(dialog, "title", None)
                or getattr(entity, "first_name", None)
                or username
                or chat_id
            )
            bots.append(
                {
                    "id": chat_id,
                    "username": username,
                    "title": str(title),
                }
            )
        return bots


    async def _append_log(
        self,
        rule_id: str,
        user_id: str,
        action: str,
        detail: str = "",
        bot_ref: str = "",
        candidate: str = "",
        candidate_kind: str = "",
        resolution: int = 0,
        match_count: int = 0,
    ) -> None:
        now = time.time()
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            await db.execute(
                """
                INSERT INTO show_discovery_logs
                (id, rule_id, user_id, bot_ref, candidate, candidate_kind, action, detail, resolution, match_count, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    uuid.uuid4().hex[:16],
                    rule_id,
                    user_id,
                    bot_ref,
                    candidate,
                    candidate_kind,
                    action,
                    detail,
                    int(resolution or 0),
                    int(match_count or 0),
                    now,
                ),
            )
            await db.commit()

    async def _upsert_state(
        self,
        rule_id: str,
        user_id: str,
        status: str,
        last_discovered_at: Optional[float] = None,
        last_reason: str = "",
        joined_count: int = 0,
        best_resolution: int = 0,
        target_quality: int = DEFAULT_TARGET_QUALITY,
        met_target_quality: bool = False,
        joined_chats: Optional[List[Dict[str, Any]]] = None,
        last_error: Optional[str] = None,
    ) -> None:
        now = time.time()
        existing = await self.get_rule_status(rule_id=rule_id, user_id=user_id, include_logs=False)
        disc_at = (
            float(last_discovered_at)
            if last_discovered_at is not None
            else float(existing.get("last_discovered_at") or 0.0)
        )
        chats_json = json.dumps(joined_chats if joined_chats is not None else existing.get("joined_chats", []))
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            await db.execute(
                """
                INSERT INTO show_discovery_state (
                    rule_id, user_id, status, last_discovered_at, last_reason,
                    joined_count, best_resolution, target_quality, met_target_quality,
                    joined_chats_json, last_error, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rule_id, user_id) DO UPDATE SET
                    status = excluded.status,
                    last_discovered_at = excluded.last_discovered_at,
                    last_reason = excluded.last_reason,
                    joined_count = excluded.joined_count,
                    best_resolution = excluded.best_resolution,
                    target_quality = excluded.target_quality,
                    met_target_quality = excluded.met_target_quality,
                    joined_chats_json = excluded.joined_chats_json,
                    last_error = excluded.last_error,
                    updated_at = excluded.updated_at;
                """,
                (
                    rule_id,
                    user_id,
                    status,
                    disc_at,
                    last_reason,
                    int(joined_count),
                    int(best_resolution),
                    int(target_quality),
                    1 if met_target_quality else 0,
                    chats_json,
                    last_error,
                    now,
                ),
            )
            await db.commit()

    async def get_rule_status(
        self,
        rule_id: str,
        user_id: str = "default",
        include_logs: bool = True,
        log_limit: int = 50,
    ) -> Dict[str, Any]:
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            db.row_factory = sqlite3.Row
            cur = await db.execute(
                "SELECT * FROM show_discovery_state WHERE rule_id = ? AND user_id = ?;",
                (rule_id, user_id),
            )
            row = await cur.fetchone()
            logs: List[Dict[str, Any]] = []
            if include_logs:
                lcur = await db.execute(
                    """
                    SELECT * FROM show_discovery_logs
                    WHERE rule_id = ? AND user_id = ?
                    ORDER BY created_at DESC LIMIT ?;
                    """,
                    (rule_id, user_id, max(1, min(int(log_limit), 200))),
                )
                lrows = await lcur.fetchall()
                logs = [
                    {
                        "id": lr["id"],
                        "bot_ref": lr["bot_ref"],
                        "candidate": lr["candidate"],
                        "candidate_kind": lr["candidate_kind"],
                        "action": lr["action"],
                        "detail": lr["detail"],
                        "resolution": int(lr["resolution"] or 0),
                        "match_count": int(lr["match_count"] or 0),
                        "created_at": float(lr["created_at"] or 0.0),
                    }
                    for lr in lrows
                ]

        if not row:
            result: Dict[str, Any] = {
                "rule_id": rule_id,
                "user_id": user_id,
                "status": "idle",
                "last_discovered_at": 0.0,
                "last_reason": "",
                "joined_count": 0,
                "best_resolution": 0,
                "target_quality": DEFAULT_TARGET_QUALITY,
                "met_target_quality": False,
                "joined_chats": [],
                "last_error": None,
                "updated_at": 0.0,
            }
        else:
            result = {
                "rule_id": row["rule_id"],
                "user_id": row["user_id"],
                "status": row["status"],
                "last_discovered_at": float(row["last_discovered_at"] or 0.0),
                "last_reason": row["last_reason"] or "",
                "joined_count": int(row["joined_count"] or 0),
                "best_resolution": int(row["best_resolution"] or 0),
                "target_quality": int(row["target_quality"] or DEFAULT_TARGET_QUALITY),
                "met_target_quality": bool(row["met_target_quality"]),
                "joined_chats": json.loads(row["joined_chats_json"] or "[]"),
                "last_error": row["last_error"],
                "updated_at": float(row["updated_at"] or 0.0),
            }
        if include_logs:
            result["logs"] = logs
        return result


    async def _collect_bot_replies(
        self,
        client: Any,
        bot_peer: Any,
        sent_msg_id: int,
        wait_secs: float = DEFAULT_REPLY_WAIT_SECS,
        poll_interval: float = 1.0,
    ) -> List[Any]:
        """Poll recent messages from a bot after `sent_msg_id` for up to `wait_secs`."""
        deadline = time.monotonic() + max(0.0, float(wait_secs))
        replies_by_id: Dict[int, Any] = {}
        while True:
            try:
                async for msg in client.iter_messages(bot_peer, limit=15, min_id=sent_msg_id):
                    mid = int(getattr(msg, "id", 0) or 0)
                    if mid <= sent_msg_id:
                        continue
                    if getattr(msg, "out", False):
                        continue
                    replies_by_id[mid] = msg
            except Exception as exc:
                logger.debug("Error polling replies from bot %s: %s", bot_peer, exc)
                break

            if replies_by_id:
                if time.monotonic() >= deadline:
                    break
                await asyncio.sleep(min(poll_interval, max(0.0, deadline - time.monotonic())))
                try:
                    async for msg in client.iter_messages(bot_peer, limit=15, min_id=sent_msg_id):
                        mid = int(getattr(msg, "id", 0) or 0)
                        if mid > sent_msg_id and not getattr(msg, "out", False):
                            replies_by_id[mid] = msg
                except Exception:
                    pass
                break

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            await asyncio.sleep(min(poll_interval, remaining))

        return list(replies_by_id.values())

    async def _resolve_bot_peer(self, client: Any, bot_ref: str) -> Any:
        ref: Union[int, str] = bot_ref
        if isinstance(bot_ref, str) and re.fullmatch(r"-?\d+", bot_ref.strip()):
            ref = int(bot_ref.strip())
        if hasattr(client, "get_entity"):
            return await client.get_entity(ref)
        return ref

    async def _extract_chat_from_import_result(self, result: Any) -> Any:
        chats = getattr(result, "chats", None) or []
        if chats:
            return chats[0]
        return result

    async def discover_for_rule(
        self,
        rule: Dict[str, Any],
        client: Any,
        user_id: str = "default",
        reason: str = "manual",
        reply_wait_secs: float = DEFAULT_REPLY_WAIT_SECS,
        max_joined: int = DEFAULT_MAX_JOINED_CHATS,
        inspect_limit: int = DEFAULT_INSPECT_LIMIT,
        max_joins_per_day: int = DEFAULT_MAX_JOINS_PER_DAY,
        max_joins_per_hour: int = DEFAULT_MAX_JOINS_PER_HOUR,
        max_leaves_per_day: int = DEFAULT_MAX_LEAVES_PER_DAY,
        max_private_trials: int = DEFAULT_MAX_PRIVATE_TRIALS,
    ) -> Dict[str, Any]:
        """Run serial, rate-limited bot-based discovery and conditional auto-join for one rule."""
        async with self._serial_lock:
            return await self._discover_for_rule_locked(
                rule=rule,
                client=client,
                user_id=user_id,
                reason=reason,
                reply_wait_secs=reply_wait_secs,
                max_joined=max_joined,
                inspect_limit=inspect_limit,
                max_joins_per_day=max_joins_per_day,
                max_joins_per_hour=max_joins_per_hour,
                max_leaves_per_day=max_leaves_per_day,
                max_private_trials=max_private_trials,
            )

    async def _discover_for_rule_locked(
        self,
        rule: Dict[str, Any],
        client: Any,
        user_id: str = "default",
        reason: str = "manual",
        reply_wait_secs: float = DEFAULT_REPLY_WAIT_SECS,
        max_joined: int = DEFAULT_MAX_JOINED_CHATS,
        inspect_limit: int = DEFAULT_INSPECT_LIMIT,
        max_joins_per_day: int = DEFAULT_MAX_JOINS_PER_DAY,
        max_joins_per_hour: int = DEFAULT_MAX_JOINS_PER_HOUR,
        max_leaves_per_day: int = DEFAULT_MAX_LEAVES_PER_DAY,
        max_private_trials: int = DEFAULT_MAX_PRIVATE_TRIALS,
    ) -> Dict[str, Any]:
        rule_id = str(rule["id"])
        rule_title = str(rule["title"])
        aliases = list(rule.get("aliases") or [])
        target_quality = _target_quality_for_rule(rule)
        key = (user_id, rule_id)

        if key in self._running_rules:
            return {
                "rule_id": rule_id,
                "status": "already_running",
                "joined_count": 0,
                "best_resolution": 0,
                "target_quality": target_quality,
                "met_target_quality": False,
                "joined_chats": [],
            }

        config = await self.get_config(user_id=user_id)
        bot_ids: List[str] = list(config.get("bot_ids") or [])
        public_only: bool = bool(config.get("public_only", False))
        paused_until = float(config.get("paused_until") or 0.0)
        paused_reason = config.get("paused_reason")
        now = time.time()

        if paused_reason and paused_until <= 0.0:
            msg = f"Discovery paused: {paused_reason}"
            await self._upsert_state(
                rule_id=rule_id,
                user_id=user_id,
                status="paused",
                last_reason=reason,
                target_quality=target_quality,
                last_error=msg,
            )
            await self._append_log(rule_id, user_id, "paused", detail=msg)
            return await self.get_rule_status(rule_id=rule_id, user_id=user_id)

        if paused_until > now:
            rem = int(paused_until - now)
            msg = f"Discovery paused for {rem}s ({paused_reason or 'flood_wait'})"
            await self._upsert_state(
                rule_id=rule_id,
                user_id=user_id,
                status="paused",
                last_reason=reason,
                target_quality=target_quality,
                last_error=msg,
            )
            await self._append_log(rule_id, user_id, "paused", detail=msg)
            return await self.get_rule_status(rule_id=rule_id, user_id=user_id)

        if client is None:
            await self._upsert_state(
                rule_id=rule_id,
                user_id=user_id,
                status="skipped",
                last_discovered_at=now,
                last_reason=reason,
                target_quality=target_quality,
                last_error="Telegram client is not connected",
            )
            await self._append_log(rule_id, user_id, "skipped", detail="Telegram client is not connected")
            return await self.get_rule_status(rule_id=rule_id, user_id=user_id)

        if not bot_ids:
            await self._upsert_state(
                rule_id=rule_id,
                user_id=user_id,
                status="skipped",
                last_discovered_at=now,
                last_reason=reason,
                target_quality=target_quality,
                last_error="No search bots configured",
            )
            await self._append_log(rule_id, user_id, "skipped", detail="No search bots configured")
            return await self.get_rule_status(rule_id=rule_id, user_id=user_id)

        self._running_rules.add(key)
        joined_chats: List[Dict[str, Any]] = []
        best_resolution = 0
        met_target = False
        seen_candidates: Set[Tuple[str, str]] = set()
        last_error: Optional[str] = None
        private_trials_used = 0
        circuit_tripped = False
        bot_queries_sent = 0
        invite_checks_done = 0
        joins_done_this_run = 0

        await self._upsert_state(
            rule_id=rule_id,
            user_id=user_id,
            status="running",
            last_reason=reason,
            target_quality=target_quality,
            joined_chats=[],
            last_error=None,
        )
        await self._append_log(
            rule_id,
            user_id,
            "started",
            detail=f"reason={reason}, target_quality={target_quality}p, bots={len(bot_ids)}, public_only={public_only}",
        )

        fatal_errors = tuple(
            cls
            for cls in (
                getattr(telethon_errors, "PeerFloodError", None),
                getattr(telethon_errors, "UserRestrictedError", None),
                getattr(telethon_errors, "ChannelsTooMuchError", None),
            )
            if cls is not None
        )
        flood_wait_cls = getattr(telethon_errors, "FloodWaitError", None)

        async def _handle_safety_error(exc: Exception, bot_ref: str = "", cand_url: str = "") -> bool:
            """Return True if the circuit breaker tripped and the queue must stop."""
            nonlocal last_error, circuit_tripped
            if flood_wait_cls is not None and isinstance(exc, flood_wait_cls):
                wait_s = float(getattr(exc, "seconds", 60) or 60)
                buf_s = random.uniform(*FLOOD_WAIT_BUFFER_RANGE) if self.delay_scale > 0 else 0.0
                until = time.time() + wait_s + buf_s
                msg = f"FloodWaitError({int(wait_s)}s) - pausing queue until +{int(wait_s + buf_s)}s"
                last_error = msg
                circuit_tripped = True
                await self._set_pause(user_id=user_id, paused_until=until, paused_reason="flood_wait")
                await self._append_log(rule_id, user_id, "flood_wait_pause", detail=msg, bot_ref=bot_ref, candidate=cand_url)
                return True
            if fatal_errors and isinstance(exc, fatal_errors):
                err_name = type(exc).__name__
                msg = f"{err_name}: auto-discovery paused"
                last_error = msg
                circuit_tripped = True
                await self._set_pause(user_id=user_id, paused_until=0.0, paused_reason=err_name)
                await self._append_log(rule_id, user_id, "circuit_breaker_pause", detail=msg, bot_ref=bot_ref, candidate=cand_url)
                return True
            return False

        try:
            for bot_ref in bot_ids:
                if circuit_tripped or met_target or len(joined_chats) >= max_joined:
                    break
                if bot_queries_sent > 0:
                    await self._jitter_sleep(*BOT_DELAY_RANGE)
                try:
                    bot_peer = await self._resolve_bot_peer(client, bot_ref)
                    sent = await client.send_message(bot_peer, rule_title)
                    bot_queries_sent += 1
                    sent_id = int(getattr(sent, "id", 0) or 0)
                    await self._append_log(
                        rule_id,
                        user_id,
                        "bot_queried",
                        detail=f"Sent '{rule_title}'",
                        bot_ref=str(bot_ref),
                    )
                    replies = await self._collect_bot_replies(
                        client,
                        bot_peer,
                        sent_id,
                        wait_secs=reply_wait_secs,
                    )
                except Exception as exc:
                    if await _handle_safety_error(exc, bot_ref=str(bot_ref)):
                        break
                    last_error = str(exc)
                    await self._append_log(
                        rule_id,
                        user_id,
                        "bot_error",
                        detail=str(exc),
                        bot_ref=str(bot_ref),
                    )
                    continue

                candidates: List[DiscoveryCandidate] = []
                for reply in replies:
                    text = getattr(reply, "raw_text", None) or getattr(reply, "message", None) or ""
                    buttons = getattr(reply, "buttons", None)
                    candidates.extend(extract_tme_candidates(text, buttons=buttons, source_bot=str(bot_ref)))

                if not candidates:
                    await self._append_log(
                        rule_id,
                        user_id,
                        "bot_no_links",
                        detail=f"replies={len(replies)}",
                        bot_ref=str(bot_ref),
                    )
                    continue

                candidates.sort(key=lambda c: 0 if c.kind == "public_username" else 1)

                for cand in candidates:
                    if circuit_tripped or met_target or len(joined_chats) >= max_joined:
                        break
                    ckey = (cand.kind, cand.value)
                    if ckey in seen_candidates:
                        continue
                    seen_candidates.add(ckey)

                    if await self._is_candidate_recently_rejected(user_id, cand.kind, cand.value):
                        await self._append_log(
                            rule_id,
                            user_id,
                            "skipped_recently_rejected",
                            detail=f"Rejected within last {DEFAULT_REJECTED_TTL_DAYS}d",
                            bot_ref=str(bot_ref),
                            candidate=cand.raw_url,
                            candidate_kind=cand.kind,
                        )
                        continue

                    if cand.kind == "private_invite":
                        if public_only:
                            await self._append_log(
                                rule_id,
                                user_id,
                                "skipped_public_only",
                                detail="public_only enabled; skipping private invite",
                                bot_ref=str(bot_ref),
                                candidate=cand.raw_url,
                                candidate_kind=cand.kind,
                            )
                            continue
                        if private_trials_used >= max_private_trials:
                            await self._append_log(
                                rule_id,
                                user_id,
                                "skipped_private_cap",
                                detail=f"Reached private trial cap ({max_private_trials}/run)",
                                bot_ref=str(bot_ref),
                                candidate=cand.raw_url,
                                candidate_kind=cand.kind,
                            )
                            continue

                    try:
                        joins_day = await self._count_recent_actions(user_id, "join", 86400.0)
                        joins_hour = await self._count_recent_actions(user_id, "join", 3600.0)
                        if joins_day >= max_joins_per_day or joins_hour >= max_joins_per_hour:
                            await self._append_log(
                                rule_id,
                                user_id,
                                "join_budget_reached",
                                detail=f"day={joins_day}/{max_joins_per_day}, hour={joins_hour}/{max_joins_per_hour}",
                                bot_ref=str(bot_ref),
                                candidate=cand.raw_url,
                                candidate_kind=cand.kind,
                            )
                            break

                        if cand.kind == "private_invite":
                            if invite_checks_done > 0:
                                await self._jitter_sleep(*CHECK_INVITE_DELAY_RANGE)
                            invite_checks_done += 1
                            invite_info = await client(CheckChatInviteRequest(cand.value))
                            if getattr(invite_info, "request_needed", False):
                                await self._mark_seen_candidate(user_id, cand.kind, cand.value, "rejected_request_needed", "requires admin approval")
                                await self._append_log(
                                    rule_id,
                                    user_id,
                                    "skipped_request_needed",
                                    detail="Private invite requires admin approval",
                                    bot_ref=str(bot_ref),
                                    candidate=cand.raw_url,
                                    candidate_kind=cand.kind,
                                )
                                continue

                            if joins_done_this_run > 0:
                                await self._jitter_sleep(*JOIN_DELAY_RANGE)
                            private_trials_used += 1
                            import_res = await client(ImportChatInviteRequest(cand.value))
                            joins_done_this_run += 1
                            await self._record_action(user_id, "join", rule_id)
                            chat_entity = await self._extract_chat_from_import_result(import_res)
                            chat_title = (
                                getattr(chat_entity, "title", None)
                                or getattr(invite_info, "title", None)
                                or cand.raw_url
                            )
                            msgs = [m async for m in client.iter_messages(chat_entity, limit=inspect_limit)]
                            match_count, cand_res, sample = _inspect_messages_for_show(msgs, rule_title, aliases)
                            if match_count == 0:
                                await self._mark_seen_candidate(user_id, cand.kind, cand.value, "rejected_no_match", f"0 matches in {len(msgs)} msgs")
                                leaves_day = await self._count_recent_actions(user_id, "leave", 86400.0)
                                if leaves_day < max_leaves_per_day:
                                    await self._jitter_sleep(*BEFORE_LEAVE_DELAY_RANGE)
                                    try:
                                        await client(LeaveChannelRequest(chat_entity))
                                        await self._record_action(user_id, "leave", rule_id)
                                    except Exception as leave_exc:
                                        if await _handle_safety_error(leave_exc, bot_ref=str(bot_ref), cand_url=cand.raw_url):
                                            break
                                        logger.warning("Failed to leave non-matching chat %s: %s", chat_title, leave_exc)
                                    await self._append_log(
                                        rule_id,
                                        user_id,
                                        "left_no_match",
                                        detail=f"Inspected {len(msgs)} msgs in '{chat_title}', no match",
                                        bot_ref=str(bot_ref),
                                        candidate=cand.raw_url,
                                        candidate_kind=cand.kind,
                                    )
                                else:
                                    await self._append_log(
                                        rule_id,
                                        user_id,
                                        "leave_budget_reached",
                                        detail=f"Kept '{chat_title}' (no match, leaves_day={leaves_day}/{max_leaves_per_day})",
                                        bot_ref=str(bot_ref),
                                        candidate=cand.raw_url,
                                        candidate_kind=cand.kind,
                                    )
                                continue

                            await self._mark_seen_candidate(user_id, cand.kind, cand.value, "joined", f"{match_count} matches")
                            joined_chats.append(
                                {
                                    "id": str(getattr(chat_entity, "id", "")),
                                    "title": str(chat_title),
                                    "candidate": cand.raw_url,
                                    "kind": cand.kind,
                                    "match_count": match_count,
                                    "best_resolution": cand_res,
                                    "sample": sample,
                                }
                            )
                            if cand_res > best_resolution:
                                best_resolution = cand_res
                            if cand_res >= target_quality:
                                met_target = True
                            await self._append_log(
                                rule_id,
                                user_id,
                                "joined_match",
                                detail=f"Kept '{chat_title}' ({match_count} match(es), best={cand_res}p)",
                                bot_ref=str(bot_ref),
                                candidate=cand.raw_url,
                                candidate_kind=cand.kind,
                                resolution=cand_res,
                                match_count=match_count,
                            )

                        else:
                            chat_entity = await client.get_entity(cand.value)
                            chat_title = (
                                getattr(chat_entity, "title", None)
                                or getattr(chat_entity, "username", None)
                                or cand.value
                            )
                            msgs = [m async for m in client.iter_messages(chat_entity, limit=inspect_limit)]
                            match_count, cand_res, sample = _inspect_messages_for_show(msgs, rule_title, aliases)
                            if match_count == 0:
                                await self._mark_seen_candidate(user_id, cand.kind, cand.value, "rejected_no_match", f"0 matches in {len(msgs)} msgs")
                                await self._append_log(
                                    rule_id,
                                    user_id,
                                    "skipped_no_match",
                                    detail=f"Inspected {len(msgs)} msgs in '{chat_title}' before join, no match",
                                    bot_ref=str(bot_ref),
                                    candidate=cand.raw_url,
                                    candidate_kind=cand.kind,
                                )
                                continue

                            if joins_done_this_run > 0:
                                await self._jitter_sleep(*JOIN_DELAY_RANGE)
                            await client(JoinChannelRequest(chat_entity))
                            joins_done_this_run += 1
                            await self._record_action(user_id, "join", rule_id)
                            await self._mark_seen_candidate(user_id, cand.kind, cand.value, "joined", f"{match_count} matches")
                            joined_chats.append(
                                {
                                    "id": str(getattr(chat_entity, "id", "")),
                                    "title": str(chat_title),
                                    "candidate": cand.raw_url,
                                    "kind": cand.kind,
                                    "match_count": match_count,
                                    "best_resolution": cand_res,
                                    "sample": sample,
                                }
                            )
                            if cand_res > best_resolution:
                                best_resolution = cand_res
                            if cand_res >= target_quality:
                                met_target = True
                            await self._append_log(
                                rule_id,
                                user_id,
                                "joined_match",
                                detail=f"Joined '{chat_title}' ({match_count} match(es), best={cand_res}p)",
                                bot_ref=str(bot_ref),
                                candidate=cand.raw_url,
                                candidate_kind=cand.kind,
                                resolution=cand_res,
                                match_count=match_count,
                            )
                    except Exception as exc:
                        if await _handle_safety_error(exc, bot_ref=str(bot_ref), cand_url=cand.raw_url):
                            break
                        last_error = str(exc)
                        await self._append_log(
                            rule_id,
                            user_id,
                            "candidate_error",
                            detail=str(exc),
                            bot_ref=str(bot_ref),
                            candidate=cand.raw_url,
                            candidate_kind=cand.kind,
                        )

            stop_reason = (
                "circuit_breaker_paused"
                if circuit_tripped
                else (
                    "target_quality_met"
                    if met_target
                    else ("max_joined_reached" if len(joined_chats) >= max_joined else "candidates_exhausted")
                )
            )
            final_status = "paused" if circuit_tripped else "completed"
            await self._upsert_state(
                rule_id=rule_id,
                user_id=user_id,
                status=final_status,
                last_discovered_at=time.time(),
                last_reason=f"{reason}:{stop_reason}",
                joined_count=len(joined_chats),
                best_resolution=best_resolution,
                target_quality=target_quality,
                met_target_quality=met_target,
                joined_chats=joined_chats,
                last_error=last_error,
            )
            await self._append_log(
                rule_id,
                user_id,
                final_status,
                detail=f"stop={stop_reason}, joined={len(joined_chats)}, best={best_resolution}p",
                resolution=best_resolution,
                match_count=sum(c.get("match_count", 0) for c in joined_chats),
            )
        except Exception as exc:
            last_error = str(exc)
            await self._upsert_state(
                rule_id=rule_id,
                user_id=user_id,
                status="error",
                last_discovered_at=time.time(),
                last_reason=reason,
                joined_count=len(joined_chats),
                best_resolution=best_resolution,
                target_quality=target_quality,
                met_target_quality=met_target,
                joined_chats=joined_chats,
                last_error=last_error,
            )
            await self._append_log(rule_id, user_id, "error", detail=last_error)
        finally:
            self._running_rules.discard(key)

        return await self.get_rule_status(rule_id=rule_id, user_id=user_id)

    def schedule_discovery(
        self,
        rule: Dict[str, Any],
        client: Any,
        user_id: str = "default",
        reason: str = "auto_new_show",
    ) -> Optional[asyncio.Task]:
        """Fire-and-forget background discovery task for a rule."""
        if client is None:
            return None
        rule_id = str(rule["id"])
        key = (user_id, rule_id)
        existing = self._background_tasks.get(key)
        if existing and not existing.done():
            return existing

        async def _runner() -> None:
            try:
                await self.discover_for_rule(rule=rule, client=client, user_id=user_id, reason=reason)
            finally:
                self._background_tasks.pop(key, None)

        task = asyncio.create_task(_runner())
        self._background_tasks[key] = task
        return task


    async def get_undiscovered_rules(
        self,
        rules: Sequence[Dict[str, Any]],
        user_id: str = "default",
    ) -> List[Dict[str, Any]]:
        """Return enabled rules that have never completed a discovery run."""
        undiscovered: List[Dict[str, Any]] = []
        for rule in rules:
            if not rule.get("enabled", True):
                continue
            state = await self.get_rule_status(rule_id=str(rule["id"]), user_id=user_id, include_logs=False)
            if float(state.get("last_discovered_at") or 0.0) <= 0.0:
                undiscovered.append(rule)
        return undiscovered

    async def run_one_time_discovery(
        self,
        rules: Sequence[Dict[str, Any]],
        client: Any,
        user_id: str = "default",
    ) -> List[Dict[str, Any]]:
        """Run discovery once for every enabled tracked show that has not been discovered yet."""
        targets = await self.get_undiscovered_rules(rules, user_id=user_id)
        results: List[Dict[str, Any]] = []
        for rule in targets:
            res = await self.discover_for_rule(
                rule=rule,
                client=client,
                user_id=user_id,
                reason="one_time_backfill",
            )
            results.append(res)
        return results

    async def get_latest_posted_at_for_rule(self, rule_id: str, user_id: str = "default") -> float:
        """Return the latest file `posted_at` (or `detected_at`) timestamp for a rule."""
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            cur = await db.execute(
                """
                SELECT MAX(COALESCE(NULLIF(posted_at, 0), detected_at))
                FROM tracked_episode_releases
                WHERE rule_id = ? AND user_id = ?;
                """,
                (rule_id, user_id),
            )
            row = await cur.fetchone()
        return float(row[0] or 0.0) if row and row[0] else 0.0

    async def check_and_rediscover_stale(
        self,
        rules: Sequence[Dict[str, Any]],
        client: Any,
        user_id: str = "default",
        now: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """Re-run discovery for enabled rules with no new files after `stale_days` (default 5, range 5-7)."""
        config = await self.get_config(user_id=user_id)
        if not config.get("bot_ids"):
            return []
        stale_secs = _clamp_stale_days(config.get("stale_days", DEFAULT_STALE_DAYS)) * 86400.0
        current_ts = float(now if now is not None else time.time())
        results: List[Dict[str, Any]] = []

        for rule in rules:
            if not rule.get("enabled", True):
                continue
            rule_id = str(rule["id"])
            state = await self.get_rule_status(rule_id=rule_id, user_id=user_id, include_logs=False)
            last_disc = float(state.get("last_discovered_at") or 0.0)
            if last_disc > 0 and (current_ts - last_disc) < stale_secs:
                continue

            last_posted = await self.get_latest_posted_at_for_rule(rule_id=rule_id, user_id=user_id)
            reference_ts = max(last_posted, float(rule.get("created_at") or 0.0))
            if reference_ts > 0 and (current_ts - reference_ts) < stale_secs:
                continue

            res = await self.discover_for_rule(
                rule=rule,
                client=client,
                user_id=user_id,
                reason="periodic_stale_rediscovery",
            )
            results.append(res)
        return results


show_bot_discovery = ShowBotDiscoveryService()
