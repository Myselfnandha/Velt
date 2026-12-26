# -*- coding: utf-8 -*-
"""
Cinema Catalog Service (Deep Module)
Encapsulates Telegram video querying, entity resolution, SQLite persistence,
series metadata extraction, and multi-tier caching behind a clean, focused interface.
"""

import os
import time
import asyncio
import logging
from typing import Dict, Iterable, List, Any, Optional, Union, Tuple
from fastapi import HTTPException
from app.services.sniffer_service import sniffer_service, auto_rename
from app.services.subtitle_service import subtitle_service
from app.services.telegram_sync import resolve_telegram_entity
from app.services.peer_identity import (
    get_cached_account_id,
    peer_resolver,
    resolve_authorized_account_id,
)
from app.routes.history import get_cinema_cached_videos_db, save_cinema_cached_videos_db
from app.security_utils import sanitize_safe_id
from app.task_utils import spawn_background_task

logger = logging.getLogger("cinema_catalog")

_THUMB_CACHE_DIR = os.path.expanduser("~/.cache/tg_power_suite/thumbs")
os.makedirs(_THUMB_CACHE_DIR, exist_ok=True)

from telethon import errors as tg_errors, utils

_AUTH_REVOKED_ERRORS = tuple(
    c for c in (
        getattr(tg_errors, name, None)
        for name in (
            "AuthKeyUnregisteredError",
            "SessionRevokedError",
            "UserDeactivatedError",
            "UserDeactivatedBanError",
            "UnauthorizedError",
        )
    )
    if isinstance(c, type)
)

VIDEO_EXTENSIONS = (
    ".mp4", ".mkv", ".avi", ".mov", ".webm", ".ts",
    ".flv", ".wmv", ".m4v", ".3gp", ".vob", ".mpg", ".mpeg"
)


class CinemaCatalog:
    """
    Deep Module for Cinema Media Discovery and Cataloging.
    Hides all Telethon dialog scanning, entity ID resolution, multi-filter
    merging, SQLite synchronization, and background thumbnail prefetching.
    """

    MAX_MESSAGE_CACHE = 4000
    MAX_VIDEOS_CACHE = 400
    MAX_PROBE_HISTORY = 5000

    def __init__(self):
        self._message_cache: Dict[Tuple[Any, ...], Tuple[Any, float]] = {}
        self._videos_cache: Dict[str, dict] = {}
        self._in_flight_resolves: Dict[Any, asyncio.Future] = {}
        self._in_flight_lock = asyncio.Lock()
        self._peer_write_locks: Dict[Tuple[str, str, str], asyncio.Lock] = {}
        self._hydrating_keys: set[str] = set()
        self._duration_probe_attempted: set[Tuple[str, int]] = set()
        self.file_ref_max_age = 7200.0
        self.cache_ttl = 300.0

    def _get_peer_lock(self, tenant_id: str, account_id: str, canonical_id: str) -> asyncio.Lock:
        key = (str(tenant_id or "default"), str(account_id or "default"), str(canonical_id))
        # per-peer locks keep concurrent syncs from interleaving sqlite writes for the same chat
        lock = self._peer_write_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._peer_write_locks[key] = lock
        return lock

    @staticmethod
    def _tenant_uid(client: Any = None, user_id: Any = None) -> Optional[str]:
        import uuid as _uuid
        raw = user_id if isinstance(user_id, (str, _uuid.UUID)) else None
        if raw is None and client is not None:
            cand = getattr(client, "_tenant_user_id", None)
            if isinstance(cand, (str, _uuid.UUID)):
                raw = cand
        s = str(raw).strip() if raw is not None else ""
        if not s or s in ("default", "None"):
            return None
        return s

    @staticmethod
    def _scope_storage_key(key: str, tenant_uid: Optional[str]) -> str:
        if tenant_uid:
            return f"u_{sanitize_safe_id(tenant_uid)}::{key}"
        return str(key)

    def _trim_caches(self) -> None:
        while len(self._message_cache) > self.MAX_MESSAGE_CACHE:
            self._message_cache.pop(next(iter(self._message_cache)), None)
        while len(self._videos_cache) > self.MAX_VIDEOS_CACHE:
            self._videos_cache.pop(next(iter(self._videos_cache)), None)
        if len(self._duration_probe_attempted) > self.MAX_PROBE_HISTORY:
            for k in list(self._duration_probe_attempted)[: len(self._duration_probe_attempted) - self.MAX_PROBE_HISTORY]:
                self._duration_probe_attempted.discard(k)

    def parse_video_message(self, msg: Any, chat_id: Union[int, str]) -> Optional[Dict[str, Any]]:
        """
        Extracts structured video metadata from a Telegram Message object.
        """
        if not msg or not getattr(msg, "file", None) or not getattr(msg, "media", None):
            return None

        from telethon.tl.types import DocumentAttributeVideo, DocumentAttributeFilename

        filename = msg.file.name if msg.file.name else f"video_{msg.id}.mp4"
        duration = 0
        width = 0
        height = 0

        has_video_attr = False
        if hasattr(msg.media, "document") and msg.media.document:
            for attr in msg.media.document.attributes:
                if isinstance(attr, DocumentAttributeVideo):
                    has_video_attr = True
                    duration = int(getattr(attr, "duration", 0))
                    width = int(getattr(attr, "w", 0))
                    height = int(getattr(attr, "h", 0))
                elif isinstance(attr, DocumentAttributeFilename):
                    if getattr(attr, "file_name", None):
                        filename = attr.file_name

        mime = msg.file.mime_type or ""
        if mime.startswith("image/") and not has_video_attr:
            return None

        is_video_media = (
            getattr(msg, "video", None) is not None or
            has_video_attr or
            mime.startswith("video/") or
            (bool(msg.file and msg.file.name) and any(msg.file.name.lower().endswith(ext) for ext in VIDEO_EXTENSIONS))
        )

        if not is_video_media:
            return None

        raw_name = "".join([c for c in filename if (c.isalnum() or c in " .-_()")]).strip()
        clean_name = auto_rename(raw_name)

        has_thumb = False
        if hasattr(msg.media, "document") and msg.media.document and getattr(msg.media.document, "thumbs", None):
            has_thumb = True
        elif hasattr(msg.media, "photo"):
            has_thumb = True

        ext = os.path.splitext(clean_name)[1].lower()
        is_mkv = ext in (".mkv", ".avi", ".ts", ".flv", ".wmv", ".vob")

        import urllib.parse
        encoded_name = urllib.parse.quote(clean_name)
        base_clean = os.path.splitext(clean_name)[0]
        encoded_mp4 = urllib.parse.quote(f"{base_clean}.mp4")

        res_str = f"{height}p" if height else None
        if not res_str:
            import re
            m = re.search(r'\b(2160p|4k|1080p|720p|480p|360p)\b', clean_name, re.I)
            if m:
                matched = m.group(1).lower()
                res_str = "2160p" if matched == "4k" else matched
                if not height:
                    height = 2160 if res_str == "2160p" else int(res_str.rstrip("p"))
                    width = int(height * 16 / 9)

        if not res_str:
            sz = int(msg.file.size)
            if duration > 0:
                bps = (sz * 8) / duration
                if bps >= 2_200_000:
                    res_str = "1080p"
                    height, width = 1080, 1920
                elif bps >= 1_000_000:
                    res_str = "720p"
                    height, width = 720, 1280
                elif bps >= 400_000:
                    res_str = "480p"
                    height, width = 480, 854
                else:
                    res_str = "360p"
                    height, width = 360, 640
            elif sz >= 2 * 1024 * 1024 * 1024:
                res_str = "1080p"
                height, width = 1080, 1920
            elif sz >= 900 * 1024 * 1024:
                res_str = "720p"
                height, width = 720, 1280

        parsed_series = subtitle_service.parse_media_title(clean_name)
        is_series = bool(parsed_series.get("is_series", False))
        series_name = parsed_series.get("title") if is_series else None
        season_val = parsed_series.get("season")
        episode_val = parsed_series.get("episode")

        return {
            "message_id": msg.id,
            "chat_id": str(chat_id),
            "filename": clean_name,
            "file_size": int(msg.file.size),
            "size": int(msg.file.size),
            "duration": duration,
            "width": width,
            "height": height,
            "resolution": res_str,
            "is_series": is_series,
            "series_name": series_name,
            "season": season_val,
            "episode": episode_val,
            "date": int(msg.date.timestamp()) if msg.date else 0,
            "mime_type": msg.file.mime_type or "video/mp4",
            "has_thumb": has_thumb,
            "is_mkv": is_mkv,
            "stream_url": f"/dl/{chat_id}/{msg.id}/{encoded_name}",
            "stream_transmux_url": f"/stream/{chat_id}/{msg.id}/{encoded_mp4}",
            "thumb_url": f"/stream/{chat_id}/{msg.id}/thumb"
        }

    async def process_incoming_video_message(
        self,
        client: Any,
        msg: Any,
        chat_id: Union[int, str],
        user_id: Optional[str] = None,
        account_id: Optional[Union[int, str]] = None,
    ):
        """
        Parses a newly arrived video message and immediately prepends it to the canonical
        scoped in-memory and SQLite catalog, emitting a versioned Sync v2 event.
        """
        parsed = self.parse_video_message(msg, chat_id)
        if not parsed:
            return

        tenant_uid = self._tenant_uid(client, user_id)
        acct_int = int(account_id) if (account_id is not None and str(account_id).isdigit()) else await resolve_authorized_account_id(client, allow_rpc=False)
        resolved = peer_resolver.resolve_storage_key_sync(
            chat_id,
            tenant_id=tenant_uid or "default",
            account_id=acct_int,
            reject_ambiguous=False,
        )
        canonical_id = resolved.canonical_peer_id
        acct_str = str(acct_int) if acct_int else "default"
        all_keys = list(dict.fromkeys([canonical_id, str(chat_id), *resolved.aliases]))
        t_scope = tenant_uid or "default"

        async with self._get_peer_lock(t_scope, acct_str, canonical_id):
            client_id = acct_int or id(client)
            self._message_cache[(t_scope, client_id, canonical_id, msg.id)] = (msg, time.time())
            if tenant_uid is None:
                self._message_cache[(canonical_id, msg.id)] = (msg, time.time())
                sniffer_service._message_cache[(canonical_id, msg.id)] = msg
            self._trim_caches()

            existing_list: List[Dict[str, Any]] = []
            canon_sk = self._scope_storage_key(canonical_id, tenant_uid)
            for k in all_keys:
                ckey = f"{self._scope_storage_key(k, tenant_uid)}_{acct_str}_0"
                alt_ckey = f"{self._scope_storage_key(k, tenant_uid)}_0"
                cached = self._videos_cache.get(ckey) or self._videos_cache.get(alt_ckey)
                if cached:
                    existing_list = cached.get("data", {}).get("videos", [])
                    break

            if not existing_list:
                db_data = await get_cinema_cached_videos_db(canonical_id, user_id=t_scope, account_id=acct_str)
                if db_data and db_data.get("videos"):
                    existing_list = db_data["videos"]

            updated_videos = [parsed] + [v for v in existing_list if v.get("message_id") != parsed["message_id"]]
            updated_videos.sort(key=lambda x: x.get("message_id", 0), reverse=True)

            res = {
                "version": 2,
                "action": "incremental_add",
                "chat_id": canonical_id,
                "canonical_peer_id": canonical_id,
                "canonical_chat_id": canonical_id,
                "account_id": acct_str,
                "tenant_id": t_scope,
                "chat_ids": all_keys,
                "count": len(updated_videos),
                "videos": updated_videos,
                "updated_at": time.time(),
            }

            mem_entry = {"data": res, "timestamp": time.time()}
            self._videos_cache[f"{canon_sk}_{acct_str}_0"] = mem_entry
            self._videos_cache[f"{canon_sk}_0"] = mem_entry
            self._trim_caches()

            await save_cinema_cached_videos_db(
                canonical_id,
                updated_videos,
                user_id=t_scope,
                account_id=acct_str,
            )

            try:
                from app.socket_handlers import emit_scoped_event
                await emit_scoped_event("cinema:videos_updated", res, user_id=tenant_uid)
            except Exception:
                pass

    async def get_streamable_message(
        self,
        client: Any,
        clean_chat_id: Union[int, str],
        message_id: int,
        force_refresh: bool = False,
        user_id: Optional[str] = None
    ) -> Optional[Any]:
        """
        Fetch a Telegram message with guaranteed-valid file_reference.
        Automatically heals missing peer entities using resolve_telegram_entity.
        """
        tenant_uid = self._tenant_uid(client, user_id)
        scope_prefix = tenant_uid or "default"
        client_id = get_cached_account_id(client) or id(client)
        client_key = (scope_prefix, client_id, clean_chat_id, message_id)
        client_str_key = (scope_prefix, client_id, str(clean_chat_id), message_id)
        legacy_key = (clean_chat_id, message_id)
        legacy_str_key = (str(clean_chat_id), message_id)
        now = time.time()

        is_secondary = getattr(client, "_is_secondary_client", False) is True
        if not force_refresh:
            entry = self._message_cache.get(client_key) or self._message_cache.get(client_str_key)
            if not entry and not is_secondary and tenant_uid is None:
                entry = (
                    self._message_cache.get((client_id, clean_chat_id, message_id))
                    or self._message_cache.get((client_id, str(clean_chat_id), message_id))
                    or self._message_cache.get(legacy_key)
                    or self._message_cache.get(legacy_str_key)
                )
            if entry:
                msg, ts = entry
                if (now - ts) < self.file_ref_max_age and hasattr(msg, "media") and msg.media:
                    return msg

        resolve_key = (scope_prefix, client_id, str(clean_chat_id), message_id)
        async with self._in_flight_lock:
            fut = self._in_flight_resolves.get(resolve_key)
            if fut is None or fut.done():
                loop = asyncio.get_running_loop()
                fut = loop.create_future()
                self._in_flight_resolves[resolve_key] = fut
                is_leader = True
            else:
                is_leader = False

        if not is_leader:
            try:
                return await asyncio.shield(fut)
            except Exception:
                return None

        try:
            from telethon.tl.types import PeerChannel

            raw_str = str(clean_chat_id).strip()
            my_id = await resolve_authorized_account_id(client, allow_rpc=False)
            if not my_id:
                try:
                    from app.telegram_client import TelegramClientManager
                    me_info = TelegramClientManager.get_cached_me() or {}
                    my_id = me_info.get("id")
                except Exception:
                    my_id = None
            if not my_id:
                try:
                    my_id = getattr(sniffer_service, "_own_user_id", None)
                except Exception:
                    pass

            target_cid = clean_chat_id
            if raw_str.lower() in ("me", "self") or (my_id and raw_str in (str(my_id), str(utils.get_peer_id(PeerChannel(int(my_id)))))):
                target_cid = "me"
            elif raw_str.lstrip("-").isdigit():
                target_cid = int(raw_str)

            candidate_cids = [target_cid]
            clean_digits = raw_str.lstrip("-").replace("100", "", 1) if raw_str.startswith("-100") else raw_str.lstrip("-")
            if clean_digits.isdigit():
                num = int(clean_digits)
                if num not in candidate_cids:
                    candidate_cids.append(num)
                if num >= 1_000_000_000:
                    channel_num = utils.get_peer_id(PeerChannel(num))
                    if channel_num not in candidate_cids:
                        candidate_cids.append(channel_num)

            msg = None
            try:
                msg = await client.get_messages(target_cid, ids=message_id)
            except Exception as e:
                logger.debug(f"Direct fetch for message {message_id} from {clean_chat_id} notice: {e}")
                try:
                    entity = await client.get_entity(target_cid)
                    msg = await client.get_messages(entity, ids=message_id)
                except Exception:
                    try:
                        await client.get_dialogs(limit=100)
                        entity = await client.get_entity(target_cid)
                        msg = await client.get_messages(entity, ids=message_id)
                    except Exception:
                        try:
                            target_str = str(clean_chat_id).lstrip("-").replace("100", "", 1)
                            async for d in client.iter_dialogs(limit=400):
                                did_str = str(d.id).lstrip("-").replace("100", "", 1)
                                if d.id == clean_chat_id or did_str == target_str or str(d.id).endswith(str(clean_chat_id)):
                                    msg = await client.get_messages(d.entity, ids=message_id)
                                    break
                        except Exception as e2:
                            logger.debug(f"Dialog-primed fallback fetch failed for {clean_chat_id}: {e2}")

            if not msg or not getattr(msg, "media", None):
                alt_cids = [cid for cid in candidate_cids if cid != target_cid]
                for cid in alt_cids:
                    try:
                        msg = await client.get_messages(cid, ids=message_id)
                        if msg and getattr(msg, "media", None):
                            break
                    except Exception:
                        try:
                            entity = await client.get_entity(cid)
                            msg = await client.get_messages(entity, ids=message_id)
                            if msg and getattr(msg, "media", None):
                                break
                        except Exception:
                            pass

            if (not msg or not hasattr(msg, "media") or not msg.media) and is_secondary:
                try:
                    primary_client = None
                    if tenant_uid:
                        import uuid
                        from app.auth_v3.models import Principal
                        from app.telegram.client_manager import multi_tenant_manager
                        t_principal = Principal(
                            user_id=uuid.UUID(tenant_uid),
                            role="user",
                            display_name="",
                        )
                        primary_client = await multi_tenant_manager.get_client(t_principal)
                    else:
                        from app.telegram_client import TelegramClientManager
                        primary_client = await TelegramClientManager.get_client()

                    if primary_client and primary_client is not client:
                        for tid in candidate_cids:
                            try:
                                p_entity = await primary_client.get_entity(tid)
                                if p_entity and getattr(p_entity, "username", None):
                                    sec_entity = await client.get_entity(p_entity.username)
                                    msg = await client.get_messages(sec_entity, ids=message_id)
                                    if msg and hasattr(msg, "media") and msg.media:
                                        break
                            except Exception:
                                pass
                except Exception as cross_err:
                    logger.debug(f"Cross-client resolution notice for {clean_chat_id}: {cross_err}")

            if msg and hasattr(msg, "media") and msg.media:
                self._message_cache[client_key] = (msg, now)
                self._message_cache[client_str_key] = (msg, now)
                if not is_secondary and tenant_uid is None:
                    self._message_cache[legacy_key] = (msg, now)
                    self._message_cache[legacy_str_key] = (msg, now)
                    sniffer_service._message_cache[legacy_key] = msg
                    sniffer_service._message_cache[legacy_str_key] = msg
                self._trim_caches()
                if not fut.done():
                    fut.set_result(msg)
                return msg

            if not is_secondary and tenant_uid is None:
                cached = sniffer_service._message_cache.get(legacy_key) or sniffer_service._message_cache.get(legacy_str_key)
                if cached:
                    if not fut.done():
                        fut.set_result(cached)
                    return cached

            if not fut.done():
                fut.set_result(None)
            return None
        except BaseException as exc:
            if not fut.done():
                fut.set_exception(exc)
            raise
        finally:
            async with self._in_flight_lock:
                if self._in_flight_resolves.get(resolve_key) is fut:
                    self._in_flight_resolves.pop(resolve_key, None)

    async def remove_deleted_video(
        self,
        clean_chat_id: Union[int, str],
        message_ids: Union[int, Iterable[int]],
        user_id: Optional[str] = None,
        account_id: Optional[Union[int, str]] = None,
    ):
        """
        Removes deleted Telegram video(s) from scoped canonical in-memory cache and SQLite persistence,
        and broadcasts a versioned Sync v2 update to connected clients.
        """
        id_set = (
            {int(message_ids)}
            if isinstance(message_ids, int)
            else {int(m) for m in message_ids if isinstance(m, int)}
        )
        if not id_set:
            return

        tenant_uid = self._tenant_uid(user_id=user_id)
        acct_int: Optional[int] = int(account_id) if (account_id is not None and str(account_id).isdigit()) else None
        if acct_int is None and not tenant_uid:
            try:
                from app.telegram_client import TelegramClientManager
                me = TelegramClientManager.get_cached_me() or {}
                acct_int = int(me["id"]) if me.get("id") else None
            except Exception:
                pass
        acct_str = str(acct_int) if acct_int else "default"

        resolved = peer_resolver.resolve_storage_key_sync(
            clean_chat_id,
            tenant_id=tenant_uid or "default",
            account_id=acct_int,
            reject_ambiguous=False,
        )
        canonical_id = resolved.canonical_peer_id
        all_keys = list(dict.fromkeys([canonical_id, str(clean_chat_id), *resolved.aliases]))
        scoped_keys = [self._scope_storage_key(ak, tenant_uid) for ak in all_keys]
        t_scope = tenant_uid or "default"

        async with self._get_peer_lock(t_scope, acct_str, canonical_id):
            for k in list(self._videos_cache.keys()):
                if tenant_uid:
                    matches = any(k.startswith(f"{sk}_") for sk in scoped_keys)
                else:
                    matches = "::" not in k and k.split("_")[0] in all_keys
                if matches:
                    cached_data = self._videos_cache[k].get("data", {})
                    vids = cached_data.get("videos", [])
                    new_vids = [v for v in vids if v.get("message_id") not in id_set]
                    if len(new_vids) != len(vids):
                        cached_data["videos"] = new_vids
                        cached_data["count"] = len(new_vids)
                        self._videos_cache[k]["data"] = cached_data

            try:
                db_cached = await get_cinema_cached_videos_db(
                    canonical_id,
                    user_id=t_scope,
                    account_id=acct_str,
                )
                if db_cached and "videos" in db_cached:
                    vids = db_cached["videos"]
                    new_vids = [v for v in vids if v.get("message_id") not in id_set]
                    if len(new_vids) != len(vids):
                        await save_cinema_cached_videos_db(
                            canonical_id,
                            new_vids,
                            user_id=t_scope,
                            account_id=acct_str,
                        )
                        logger.info(f"Purged deleted video(s) {sorted(id_set)} from canonical cinema cache {canonical_id}")
                        try:
                            from app.socket_handlers import emit_scoped_event
                            await emit_scoped_event(
                                "cinema:videos_updated",
                                {
                                    "version": 2,
                                    "action": "deleted",
                                    "deleted_ids": sorted(id_set),
                                    "chat_id": canonical_id,
                                    "canonical_peer_id": canonical_id,
                                    "canonical_chat_id": canonical_id,
                                    "account_id": acct_str,
                                    "tenant_id": t_scope,
                                    "chat_ids": all_keys,
                                    "count": len(new_vids),
                                    "videos": new_vids,
                                    "updated_at": time.time(),
                                },
                                user_id=tenant_uid,
                            )
                        except Exception:
                            pass
            except Exception as e:
                logger.debug(f"Failed to prune deleted video from database cache: {e}")

    def _schedule_background_refresh(
        self,
        client: Any,
        chat_id: str,
        limit: int,
        offset_id: int,
        user_id: Optional[str] = None,
    ) -> None:
        """Schedules stale-while-revalidate refresh quietly without unretrieved task warnings."""
        async def _refresh_safe() -> None:
            try:
                if not client or not client.is_connected() or not await client.is_user_authorized():
                    return
                await self._fetch_and_cache(client, chat_id, limit, offset_id, user_id=user_id)
            except HTTPException:
                return
            except Exception as bg_err:
                logger.debug(f"Background cinema cache refresh notice for {chat_id}: {bg_err}")

        spawn_background_task(_refresh_safe(), name=f"cinema_swr_{chat_id}", task_logger=logger)

    async def get_videos(
        self,
        client: Any,
        chat_id: str,
        limit: int = 250,
        offset_id: int = 0,
        force_refresh: bool = False,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Retrieves video archives from a channel or Saved Messages.
        Applies Stale-While-Revalidate pattern using scoped canonical SQLite and memory caches.
        """
        tenant_uid = self._tenant_uid(client, user_id)
        acct_int = await resolve_authorized_account_id(client, allow_rpc=False)
        acct_str = str(acct_int) if acct_int else "default"
        if acct_int is None and str(chat_id).strip().lower() in ("me", "self", "saved", "saved_messages"):
            return await self._fetch_and_cache(client, chat_id, limit, offset_id, user_id=tenant_uid)
        try:
            resolved = peer_resolver.resolve_storage_key_sync(
                chat_id,
                tenant_id=tenant_uid or "default",
                account_id=acct_int,
                reject_ambiguous=False,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        canonical_id = resolved.canonical_peer_id
        all_keys = list(dict.fromkeys([canonical_id, str(chat_id), *resolved.aliases]))
        now = time.time()

        canon_sk = self._scope_storage_key(canonical_id, tenant_uid)
        if not force_refresh:
            for mem_key in (f"{canon_sk}_{acct_str}_{offset_id}", f"{canon_sk}_{offset_id}"):
                if mem_key in self._videos_cache:
                    cached_entry = self._videos_cache[mem_key]
                    if (now - cached_entry["timestamp"]) > 60:
                        self._schedule_background_refresh(client, chat_id, limit, offset_id, user_id=tenant_uid)
                    return cached_entry["data"]

        if not force_refresh and offset_id == 0:
            try:
                db_cached = await get_cinema_cached_videos_db(
                    canonical_id,
                    user_id=tenant_uid or "default",
                    account_id=acct_str,
                )
                if db_cached and db_cached.get("count", 0) > 0:
                    db_cached["chat_id"] = canonical_id
                    db_cached["canonical_peer_id"] = canonical_id
                    db_cached["canonical_chat_id"] = canonical_id
                    db_cached["account_id"] = acct_str
                    for v in db_cached.get("videos", []):
                        if "size" not in v and "file_size" in v:
                            v["size"] = v["file_size"]
                        if "file_size" not in v and "size" in v:
                            v["file_size"] = v["size"]
                        if "resolution" not in v and v.get("height"):
                            v["resolution"] = f"{v['height']}p"
                        parsed_s = subtitle_service.parse_media_title(v.get("filename", ""))
                        v["is_series"] = bool(parsed_s.get("is_series", False))
                        v["series_name"] = parsed_s.get("title") if v["is_series"] else None
                        v["season"] = parsed_s.get("season")
                        v["episode"] = parsed_s.get("episode")

                    entry = {
                        "data": db_cached,
                        "timestamp": db_cached.get("updated_at", now),
                    }
                    self._videos_cache[f"{canon_sk}_{acct_str}_{offset_id}"] = entry
                    self._videos_cache[f"{canon_sk}_{offset_id}"] = entry
                    self._trim_caches()

                    if (now - db_cached.get("updated_at", 0)) > 60:
                        self._schedule_background_refresh(client, chat_id, limit, offset_id, user_id=tenant_uid)
                    self._schedule_duration_hydration(client, canonical_id, canonical_id, all_keys, db_cached.get("videos", []), user_id=tenant_uid)
                    return db_cached
            except Exception as e:
                logger.debug(f"SQLite cache lookup notice for {canonical_id}: {e}")

        return await self._fetch_and_cache(client, chat_id, limit, offset_id, user_id=tenant_uid)

    async def _fetch_and_cache(
        self,
        client: Any,
        chat_id: str,
        limit: int = 250,
        offset_id: int = 0,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Executes full MTProto query and writes one canonical scoped catalog entry."""
        if not client or not client.is_connected() or not await client.is_user_authorized():
            raise HTTPException(status_code=401, detail="Telegram client not authorized.")

        tenant_uid = self._tenant_uid(client, user_id)
        acct_int = await resolve_authorized_account_id(client, allow_rpc=True)
        if acct_int is None and str(chat_id).strip().lower() in ("me", "self", "saved", "saved_messages"):
            try:
                ent = await resolve_telegram_entity(client, chat_id)
                if isinstance(ent, int) and ent > 0:
                    acct_int = ent
                elif isinstance(getattr(ent, "id", None), int):
                    acct_int = int(ent.id)
            except Exception:
                pass
        acct_str = str(acct_int) if acct_int else "default"

        videos: List[Dict[str, Any]] = []
        canonical_id = str(chat_id).strip()
        all_keys = [canonical_id]
        try:
            from telethon.tl.types import (
                InputMessagesFilterVideo,
                InputMessagesFilterDocument,
            )

            fetch_limit = min(max(limit, 100), 500)
            resolved_peer = await peer_resolver.resolve_peer(
                client,
                chat_id,
                tenant_id=tenant_uid or "default",
                account_id=acct_int,
                allow_legacy_alias=True,
                reject_ambiguous=True,
                resolve_entity=True,
            )
            canonical_id = resolved_peer.canonical_peer_id
            all_keys = list(dict.fromkeys([canonical_id, str(chat_id), *resolved_peer.aliases]))
            target_peer = (
                resolved_peer.entity
                if resolved_peer.entity is not None
                else (resolved_peer.input_entity or resolved_peer.marked_id or chat_id)
            )

            recent_task = client.get_messages(target_peer, limit=fetch_limit, offset_id=offset_id)
            v_task = client.get_messages(target_peer, limit=fetch_limit, offset_id=offset_id, filter=InputMessagesFilterVideo)
            d_task = client.get_messages(target_peer, limit=fetch_limit, offset_id=offset_id, filter=InputMessagesFilterDocument)

            recent_msgs, v_msgs, d_msgs = await asyncio.gather(recent_task, v_task, d_task, return_exceptions=True)
            if isinstance(recent_msgs, BaseException):
                recent_msgs = []
            if isinstance(v_msgs, BaseException):
                v_msgs = []
            if isinstance(d_msgs, BaseException):
                d_msgs = []

            seen_ids = set()
            combined_msgs = []
            for msg in list(v_msgs) + list(d_msgs) + list(recent_msgs):
                if not msg or msg.id in seen_ids or not hasattr(msg, "file") or not msg.file:
                    continue
                seen_ids.add(msg.id)
                combined_msgs.append(msg)

            combined_msgs.sort(key=lambda m: m.id, reverse=True)

            client_id = acct_int or id(client)
            for msg in combined_msgs:
                parsed = self.parse_video_message(msg, canonical_id)
                if parsed:
                    self._message_cache[(tenant_uid or "default", client_id, canonical_id, msg.id)] = (msg, time.time())
                    if tenant_uid is None:
                        sniffer_service._message_cache[(canonical_id, msg.id)] = msg
                        self._message_cache[(canonical_id, msg.id)] = (msg, time.time())
                    videos.append(parsed)
            self._trim_caches()

            thumb_prefix = f"u_{sanitize_safe_id(tenant_uid)}_" if tenant_uid else ""

            def _write_thumb_sync(path: str, payload_bytes: bytes) -> None:
                with open(path, "wb") as f:
                    f.write(payload_bytes)

            async def _prefetch(cid, msgs):
                sem = asyncio.Semaphore(4)
                try:
                    safe_cid = sanitize_safe_id(cid)
                    for m in msgs[:30]:
                        cf = os.path.join(_THUMB_CACHE_DIR, f"{thumb_prefix}{safe_cid}_{m.id}.jpg")
                        if not os.path.exists(cf) or os.path.getsize(cf) < 1500:
                            async with sem:
                                try:
                                    doc = getattr(m.media, "document", None) or (m.media if hasattr(m.media, "thumbs") else None)
                                    thumbs = getattr(doc, "thumbs", None) or getattr(m.media, "thumbs", None) or getattr(m.media, "sizes", None) or []
                                    from telethon.tl.types import PhotoSize, PhotoSizeProgressive
                                    photo_sizes = [t for t in thumbs if isinstance(t, (PhotoSize, PhotoSizeProgressive))]
                                    best = max(photo_sizes, key=lambda t: getattr(t, "size", 0) or max(getattr(t, "sizes", [0]))) if photo_sizes else None
                                    target = best if best is not None else -1
                                    tb = await asyncio.wait_for(client.download_media(m.media, thumb=target, file=bytes), timeout=4.0)
                                    if tb and len(tb) >= 1500:
                                        await asyncio.to_thread(_write_thumb_sync, cf, tb)
                                except Exception:
                                    pass
                except Exception:
                    pass

            spawn_background_task(_prefetch(canonical_id, combined_msgs), name=f"cinema_thumbs_{canonical_id}", task_logger=logger)

            new_videos_map = {
                int(v["message_id"]): v
                for v in videos
                if "message_id" in v
            }
            existing_videos_map = {}
            try:
                db_cached = await get_cinema_cached_videos_db(
                    canonical_id,
                    user_id=tenant_uid or "default",
                    account_id=acct_str,
                )
                if db_cached and "videos" in db_cached:
                    for v in db_cached["videos"]:
                        if "message_id" in v:
                            existing_videos_map[v["message_id"]] = v
            except Exception as e:
                logger.debug(f"Could not load existing db videos to merge: {e}")

            for mid, new_v in new_videos_map.items():
                prev_v = existing_videos_map.get(mid)
                if prev_v:
                    if int(new_v.get("duration") or 0) <= 0 and int(prev_v.get("duration") or 0) > 0:
                        new_v["duration"] = int(prev_v["duration"])
                    if int(new_v.get("width") or 0) <= 0 and int(prev_v.get("width") or 0) > 0:
                        new_v["width"] = int(prev_v["width"])
                    if int(new_v.get("height") or 0) <= 0 and int(prev_v.get("height") or 0) > 0:
                        new_v["height"] = int(prev_v["height"])
                        new_v["resolution"] = prev_v.get("resolution") or f"{new_v['height']}p"

            scanned_raw_ids = set(m.id for m in recent_msgs if hasattr(m, "id"))
            pruned_existing = {}
            for mid, v in existing_videos_map.items():
                if scanned_raw_ids and mid in scanned_raw_ids and mid not in new_videos_map:
                    continue
                pruned_existing[mid] = v
            merged_videos_dict = {
                mid: v
                for mid, v in {**pruned_existing, **new_videos_map}.items()
                if not str(v.get("mime_type", "")).startswith("image/")
            }

            videos = sorted(merged_videos_dict.values(), key=lambda x: x.get("message_id", 0), reverse=True)

        except HTTPException:
            raise
        except _AUTH_REVOKED_ERRORS as e:
            logger.warning(f"Skipping cinema video query for {chat_id}: session revoked/unauthorized ({type(e).__name__}); relogin_required")
            raise HTTPException(
                status_code=401,
                detail=f"Telegram session is revoked or unauthorized ({type(e).__name__}); relogin_required.",
            )
        except ConnectionError as e:
            logger.warning(f"Skipping cinema video query for {chat_id}: client disconnected ({type(e).__name__})")
            raise HTTPException(
                status_code=503,
                detail="Telegram client is disconnected; please reconnect and retry.",
            )
        except ValueError as e:
            logger.warning(f"Invalid chat target {chat_id}: {e}")
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            if "Cannot send requests while disconnected" in str(e):
                logger.warning(f"Skipping cinema video query for {chat_id}: client disconnected ({type(e).__name__})")
                raise HTTPException(
                    status_code=503,
                    detail="Telegram client is disconnected; please reconnect and retry.",
                )
            logger.error(f"Error querying videos for {chat_id}: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Failed to query videos: {str(e)}")

        res = {
            "version": 2,
            "action": "sync_refresh",
            "chat_id": canonical_id,
            "canonical_peer_id": canonical_id,
            "canonical_chat_id": canonical_id,
            "account_id": acct_str,
            "tenant_id": tenant_uid or "default",
            "chat_ids": all_keys,
            "count": len(videos),
            "videos": videos,
            "updated_at": time.time(),
        }

        canon_sk = self._scope_storage_key(canonical_id, tenant_uid)
        mem_entry = {"data": res, "timestamp": time.time()}
        self._videos_cache[f"{canon_sk}_{acct_str}_{offset_id}"] = mem_entry
        self._videos_cache[f"{canon_sk}_{offset_id}"] = mem_entry
        self._trim_caches()

        if offset_id == 0:
            spawn_background_task(
                save_cinema_cached_videos_db(
                    canonical_id,
                    videos,
                    user_id=tenant_uid or "default",
                    account_id=acct_str,
                ),
                name=f"save_cinema_{canon_sk}",
                task_logger=logger,
            )

        try:
            from app.socket_handlers import emit_scoped_event
            spawn_background_task(
                emit_scoped_event("cinema:videos_updated", res, user_id=tenant_uid),
                name="emit_cinema_updated",
                task_logger=logger,
            )
        except Exception:
            pass

        self._schedule_duration_hydration(client, canonical_id, canonical_id, all_keys, videos, user_id=tenant_uid)
        return res

    async def update_video_duration(
        self,
        chat_id: Union[int, str],
        message_id: int,
        duration: int,
        width: int = 0,
        height: int = 0,
        emit: bool = True,
        user_id: Optional[str] = None,
        account_id: Optional[Union[int, str]] = None,
    ) -> bool:
        """Persist a newly discovered video duration into canonical RAM cache and SQLite catalog."""
        if duration <= 0:
            return False

        tenant_uid = self._tenant_uid(user_id=user_id)
        acct_int: Optional[int] = int(account_id) if (account_id is not None and str(account_id).isdigit()) else None
        if acct_int is None and not tenant_uid:
            try:
                from app.telegram_client import TelegramClientManager
                me = TelegramClientManager.get_cached_me() or {}
                acct_int = int(me["id"]) if me.get("id") else None
            except Exception:
                pass
        acct_str = str(acct_int) if acct_int else "default"

        resolved = peer_resolver.resolve_storage_key_sync(
            chat_id,
            tenant_id=tenant_uid or "default",
            account_id=acct_int,
            reject_ambiguous=False,
        )
        canonical_id = resolved.canonical_peer_id
        all_keys = list(dict.fromkeys([canonical_id, str(chat_id), *resolved.aliases]))
        scoped_keys = [self._scope_storage_key(ak, tenant_uid) for ak in all_keys]
        updated_payload: Optional[Dict[str, Any]] = None

        for cache_key, entry in list(self._videos_cache.items()):
            data = entry.get("data")
            if not isinstance(data, dict):
                continue
            if tenant_uid:
                key_matches = any(cache_key.startswith(f"{sk}_") for sk in scoped_keys)
            else:
                key_matches = "::" not in cache_key and any(cache_key.startswith(f"{ak}_") for ak in all_keys)
            vids = data.get("videos") or []
            if not key_matches:
                continue
            for v in vids:
                if v.get("message_id") == message_id:
                    v["duration"] = int(duration)
                    if width > 0 and not v.get("width"):
                        v["width"] = int(width)
                    if height > 0 and not v.get("height"):
                        v["height"] = int(height)
                        v["resolution"] = v.get("resolution") or f"{int(height)}p"
                    data["updated_at"] = time.time()
                    updated_payload = data
                    break

        try:
            db_cached = await get_cinema_cached_videos_db(
                canonical_id,
                user_id=tenant_uid or "default",
                account_id=acct_str,
            )
            if db_cached and db_cached.get("videos"):
                vids = db_cached["videos"]
                changed = False
                for v in vids:
                    if v.get("message_id") == message_id and int(v.get("duration") or 0) <= 0:
                        v["duration"] = int(duration)
                        if width > 0 and not v.get("width"):
                            v["width"] = int(width)
                        if height > 0 and not v.get("height"):
                            v["height"] = int(height)
                            v["resolution"] = v.get("resolution") or f"{int(height)}p"
                        changed = True
                if changed:
                    await save_cinema_cached_videos_db(
                        canonical_id,
                        vids,
                        user_id=tenant_uid or "default",
                        account_id=acct_str,
                    )
                    if updated_payload is None:
                        updated_payload = {
                            "version": 2,
                            "action": "duration_hydrated",
                            "chat_id": canonical_id,
                            "canonical_peer_id": canonical_id,
                            "canonical_chat_id": canonical_id,
                            "account_id": acct_str,
                            "tenant_id": tenant_uid or "default",
                            "chat_ids": all_keys,
                            "count": len(vids),
                            "videos": vids,
                            "updated_at": time.time(),
                        }
        except Exception as e:
            logger.debug(f"Failed saving updated duration for {canonical_id}/{message_id}: {e}")

        if emit and updated_payload is not None:
            try:
                from app.socket_handlers import emit_scoped_event
                await emit_scoped_event("cinema:videos_updated", updated_payload, user_id=tenant_uid)
            except Exception:
                pass

        return updated_payload is not None

    def _schedule_duration_hydration(
        self,
        client: Any,
        chat_id: Union[int, str],
        canonical_id: str,
        all_keys: List[str],
        videos: List[Dict[str, Any]],
        user_id: Optional[str] = None,
    ) -> None:
        """Schedule non-blocking background duration probing for zero-duration catalog items."""
        tenant_uid = self._tenant_uid(client, user_id)
        scope_canon = self._scope_storage_key(canonical_id, tenant_uid)
        if not client or not videos or scope_canon in self._hydrating_keys:
            return
        has_missing = any(
            int(v.get("duration") or 0) <= 0
            and not str(v.get("mime_type", "")).startswith("image/")
            and (scope_canon, int(v.get("message_id") or 0)) not in self._duration_probe_attempted
            for v in videos[:40]
        )
        if not has_missing:
            return
        try:
            asyncio.get_running_loop()
            self._hydrating_keys.add(scope_canon)
            from app.task_utils import spawn_background_task
            spawn_background_task(
                self._hydrate_missing_durations(client, chat_id, canonical_id, all_keys, list(videos), user_id=tenant_uid),
                name=f"hydrate_dur_{scope_canon}",
                task_logger=logger,
            )
        except RuntimeError:
            pass

    async def _probe_single_video_duration(
        self,
        client: Any,
        chat_id: Union[int, str],
        video: Dict[str, Any],
        user_id: Optional[str] = None,
    ) -> Tuple[int, int, int]:
        """Resolve (duration, width, height) from local cache first, then a single 256 KB MTProto header chunk."""
        from app.services.thumbnail import probe_video_metadata_async, parse_mp4_mvhd_duration
        from app.services.stream_cache import stream_cache_service

        msg_id = int(video.get("message_id") or 0)
        if msg_id <= 0:
            return (0, 0, 0)

        cached_file = stream_cache_service.get_cached_file(
            chat_id, msg_id, video.get("size") or video.get("file_size"), user_id=user_id
        )
        if cached_file is not None and cached_file.exists():
            dur, w, h = await probe_video_metadata_async(file_path=cached_file)
            if dur > 0:
                return (dur, w, h)

        header_slice = stream_cache_service.get_slice(chat_id, msg_id, 0, 262144, user_id=user_id)
        if header_slice:
            dur, w, h = await probe_video_metadata_async(header_bytes=header_slice)
            if dur > 0:
                return (dur, w, h)

        if not hasattr(client, "iter_download"):
            return (0, 0, 0)

        msg = await self.get_streamable_message(client, chat_id, msg_id)
        doc = getattr(getattr(msg, "media", None), "document", None) if msg else None
        if doc is None:
            return (0, 0, 0)

        buf = bytearray()
        async for chunk in client.iter_download(doc, offset=0, limit=262144, request_size=262144):
            buf.extend(chunk)
            if len(buf) >= 262144:
                break

        if buf:
            dur, w, h = await probe_video_metadata_async(header_bytes=bytes(buf))
            if dur > 0:
                return (dur, w, h)

        file_size = int(getattr(doc, "size", 0) or video.get("size") or video.get("file_size") or 0)
        fname = str(video.get("filename", "")).lower()
        if file_size > 262144 and fname.endswith((".mp4", ".m4v", ".mov")):
            tail_offset = max(0, file_size - 262144)
            tail_buf = bytearray()
            async for chunk in client.iter_download(doc, offset=tail_offset, limit=262144, request_size=262144):
                tail_buf.extend(chunk)
                if len(tail_buf) >= 262144:
                    break
            tail_dur = parse_mp4_mvhd_duration(bytes(tail_buf))
            if tail_dur > 0:
                return (tail_dur, 0, 0)

        return (0, 0, 0)

    async def _hydrate_missing_durations(
        self,
        client: Any,
        chat_id: Union[int, str],
        canonical_id: str,
        all_keys: List[str],
        videos: List[Dict[str, Any]],
        max_items: int = 40,
        user_id: Optional[str] = None,
    ) -> None:
        """Background task that resolves real video durations without blocking catalog fetches."""
        tenant_uid = self._tenant_uid(client, user_id)
        scope_canon = self._scope_storage_key(canonical_id, tenant_uid)
        try:
            candidates = [
                v for v in videos
                if int(v.get("duration") or 0) <= 0
                and not str(v.get("mime_type", "")).startswith("image/")
                and (scope_canon, int(v.get("message_id") or 0)) not in self._duration_probe_attempted
            ][:max_items]
            if not candidates:
                return

            from telethon.errors import FloodWaitError
            sem = asyncio.Semaphore(2)
            resolved_count = 0

            async def _probe_item(v: Dict[str, Any]):
                nonlocal resolved_count
                msg_id = int(v.get("message_id") or 0)
                self._duration_probe_attempted.add((scope_canon, msg_id))
                async with sem:
                    dur, w, h = await self._probe_single_video_duration(client, chat_id, v, user_id=tenant_uid)
                    if dur > 0:
                        await self.update_video_duration(
                            chat_id,
                            msg_id,
                            dur,
                            width=w,
                            height=h,
                            emit=False,
                            user_id=tenant_uid,
                        )
                        resolved_count += 1

            for idx in range(0, len(candidates), 4):
                batch = candidates[idx:idx + 4]
                before_count = resolved_count
                results = await asyncio.gather(*[_probe_item(v) for v in batch], return_exceptions=True)
                if any(isinstance(r, FloodWaitError) for r in results):
                    logger.warning(f"FloodWaitError during background duration hydration for {canonical_id}; pausing pass.")
                    break
                if resolved_count > before_count:
                    for ak in all_keys:
                        sak = self._scope_storage_key(ak, tenant_uid)
                        cached_entry = self._videos_cache.get(f"{sak}_0")
                        if cached_entry and cached_entry.get("data"):
                            try:
                                from app.socket_handlers import emit_scoped_event
                                await emit_scoped_event("cinema:videos_updated", cached_entry["data"], user_id=tenant_uid)
                                break
                            except Exception:
                                pass
        except Exception as e:
            logger.debug(f"Background duration hydration notice for {canonical_id}: {e}")
        finally:
            self._hydrating_keys.discard(scope_canon)
            self._trim_caches()


cinema_catalog = CinemaCatalog()
get_streamable_message = cinema_catalog.get_streamable_message
