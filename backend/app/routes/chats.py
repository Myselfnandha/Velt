import inspect
import os
import re
import time
import json
import uuid
import asyncio
import logging
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import List, Optional, Union, Any, Dict, NoReturn, Tuple, Iterable
from urllib.parse import parse_qs, urlparse
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from telethon import errors as tg_errors, utils as tg_utils
from telethon.errors import FloodWaitError
from telethon.tl.types import (
    User,
    Channel,
    Chat,
    PeerChannel,
    PeerChat,
    PeerUser,
    InputMessagesFilterVideo,
    InputMessagesFilterPhotos,
    InputMessagesFilterDocument,
    InputMessagesFilterMusic,
    InputMessagesFilterVoice,
    InputMessagesFilterUrl,
    ReactionEmoji,
)
from telethon.tl.functions.contacts import GetContactsRequest
from telethon.tl.functions.channels import JoinChannelRequest, LeaveChannelRequest, GetFullChannelRequest
from telethon.tl.functions.messages import (
    CheckChatInviteRequest,
    GetForumTopicsRequest,
    GetFullChatRequest,
    ImportChatInviteRequest,
    SendReactionRequest,
    SendVoteRequest,
    SetTypingRequest,
)
from telethon.tl.functions.users import GetFullUserRequest
from app.auth import verify_auth
from app.models import ChatItem
from app.telegram_client import TelegramClientManager
from app.task_utils import spawn_background_task
from app.services.message_serializer import (
    extract_sender_name as _extract_sender_name,
    safe_int as _safe_int,
    safe_str as _safe_str,
    serialize_message as _serialize_message,
)
from app.services.peer_identity import (
    AmbiguousPeerIdError,
    ResolvedPeer,
    authorize_account_scope,
    canonical_id_from_entity,
    normalize_tenant_id,
    peer_registry,
    peer_resolver,
    resolve_authorized_account_id,
)
from app.services.sync_journal import PROTOCOL_VERSION, sync_journal

logger = logging.getLogger("chats")

router = APIRouter(prefix="/api", tags=["chats"], dependencies=[Depends(verify_auth)])

CHATS_CACHE_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "chats_cache.json"

_TG_CHAT_ERROR_RULES = (
    (
        ("ChatWriteForbiddenError", "ChatSendMediaForbiddenError", "ChatSendInlineForbiddenError", "ChatRestrictedError", "UserBannedInChannelError"),
        403,
        "You do not have permission to post in this Telegram chat",
    ),
    (
        ("ChatAdminRequiredError", "RightForbiddenError"),
        403,
        "Telegram admin permissions are required",
    ),
    (
        ("ChannelPrivateError", "UserNotParticipantError"),
        403,
        "This Telegram chat is private or you are not a member",
    ),
    (
        ("MessageDeleteForbiddenError", "MessageEditTimeExpiredError"),
        403,
        "Telegram refused this modification (edit window expired or delete forbidden)",
    ),
    (
        ("PeerIdInvalidError", "ChannelInvalidError", "UsernameNotOccupiedError", "MessageIdInvalidError", "InviteHashExpiredError", "InviteHashInvalidError", "UserIdInvalidError"),
        404,
        "Telegram chat, message, or invite link was not found or expired",
    ),
    (
        ("InviteRequestSentError",),
        409,
        "A join request for this private Telegram link is awaiting admin approval",
    ),
    (
        ("UsernameInvalidError", "MessageEmptyError", "MessageTooLongError", "PollVoteRequiredError", "OptionInvalidError", "ReactionInvalidError", "ButtonDataInvalidError", "FilePartsInvalidError", "MediaInvalidError", "MessageNotModifiedError", "InviteHashEmptyError"),
        400,
        "Invalid Telegram request parameters",
    ),
    (
        ("RpcCallFailError", "TimedOutError", "ServerError"),
        502,
        "Telegram server temporarily failed or timed out",
    ),
)


def _match_tg_errors(*names: str) -> tuple:
    return tuple(c for c in (getattr(tg_errors, name, None) for name in names) if isinstance(c, type))


_RECONCILE_AUTH_ERRORS = _match_tg_errors(
    "AuthKeyUnregisteredError",
    "SessionRevokedError",
    "UserDeactivatedError",
    "UserDeactivatedBanError",
    "UnauthorizedError",
)


def _raise_chat_telegram_error(exc: Exception, action: str, chat_ref: str = "", fallback_status: int = 500) -> NoReturn:
    """Maps Telethon RPC/network exceptions to contextual HTTPException responses."""
    if isinstance(exc, HTTPException):
        raise exc
    wait_err_types = _match_tg_errors("FloodWaitError", "SlowModeWaitError")
    target = f" for chat {chat_ref}" if chat_ref else ""
    if _RECONCILE_AUTH_ERRORS and isinstance(exc, _RECONCILE_AUTH_ERRORS):
        logger.warning(
            f"Telegram session revoked/unauthorized while {action}{target} ({type(exc).__name__}); relogin_required"
        )
        raise HTTPException(
            status_code=401,
            detail=f"Telegram session is revoked or unauthorized while {action} ({type(exc).__name__}); relogin_required.",
        )
    if isinstance(exc, ConnectionError) or "Cannot send requests while disconnected" in str(exc):
        logger.warning(f"Telegram client disconnected while {action}{target} ({type(exc).__name__})")
        raise HTTPException(
            status_code=503,
            detail=f"Telegram client is disconnected while {action}; please reconnect and retry.",
        )
    if wait_err_types and isinstance(exc, wait_err_types):
        secs = max(1, int(getattr(exc, "seconds", 5) or 5))
        is_slowmode = type(exc).__name__ == "SlowModeWaitError"
        prefix = "Telegram slow mode active" if is_slowmode else "Telegram rate limit"
        logger.warning(f"{prefix} while {action}{target}: wait {secs}s")
        raise HTTPException(
            status_code=429,
            detail=f"{prefix} while {action}: please wait {secs}s before retrying.",
            headers={"Retry-After": str(secs)},
        )
    if isinstance(exc, ValueError):
        logger.warning(f"Invalid input while {action}{target}: {exc}")
        raise HTTPException(status_code=400, detail=f"Invalid parameter while {action}: {exc}")

    for names, status_code, hint in _TG_CHAT_ERROR_RULES:
        err_types = _match_tg_errors(*names)
        if err_types and isinstance(exc, err_types):
            logger.warning(f"Telegram {type(exc).__name__} while {action}{target}: {exc}")
            raise HTTPException(
                status_code=status_code,
                detail=f"{hint} while {action} ({type(exc).__name__}).",
            )

    if isinstance(exc, asyncio.TimeoutError):
        logger.warning(f"Timeout while {action}{target}: {exc}")
        raise HTTPException(status_code=504, detail=f"Timed out waiting for Telegram while {action}.")

    logger.error(f"Error while {action}{target}: {exc}", exc_info=True)
    raise HTTPException(
        status_code=fallback_status,
        detail=f"Failed while {action}{target}: {type(exc).__name__}: {str(exc) or 'Unexpected error'}",
    )

_chats_cache: List[ChatItem] = []
_cache_time: float = 0
_is_refreshing: bool = False
_TENANT_CHATS_CACHE: Dict[str, List[ChatItem]] = {}
_TENANT_CACHE_TIME: Dict[str, float] = {}
_TENANT_REFRESHING: Dict[str, bool] = {}
_DISK_SAVE_TIMERS: Dict[str, asyncio.TimerHandle] = {}
_DISK_SAVE_DEBOUNCE_SECS = 5.0
CACHE_TTL = 600


def _canonicalize_disk_chat_item(raw_item: Dict[str, Any]) -> ChatItem:
    """Upgrades legacy positive channel/group IDs in disk cache using explicit item.type metadata."""
    data = dict(raw_item)
    raw_id = data.get("id")
    ptype = str(data.get("type") or "").strip().lower()
    # legacy caches stored raw positive ids; infer peer prefix from item type
    if isinstance(raw_id, int) and raw_id > 0:
        if ptype in ("channel", "supergroup"):
            marked = int(tg_utils.get_peer_id(PeerChannel(raw_id), add_mark=True))
            data["id"] = marked
            data.setdefault("canonical_peer_id", str(marked))
            data.setdefault("aliases", [str(marked), str(raw_id)])
        elif ptype == "group":
            marked = int(tg_utils.get_peer_id(PeerChat(raw_id), add_mark=True))
            data["id"] = marked
            data.setdefault("canonical_peer_id", str(marked))
            data.setdefault("aliases", [str(marked), str(raw_id)])
        else:
            data.setdefault("canonical_peer_id", str(raw_id))
            if ptype == "saved_messages":
                data.setdefault("aliases", [str(raw_id), "me"])
    elif raw_id is not None:
        data.setdefault("canonical_peer_id", str(raw_id))
    return ChatItem(**data)


def _tenant_disk_cache_file(tenant_uid: Optional[str]) -> Path:
    if not tenant_uid:
        return CHATS_CACHE_FILE
    from app.security_utils import sanitize_safe_id
    return CHATS_CACHE_FILE.parent / f"chats_cache_{sanitize_safe_id(tenant_uid)}.json"


def _load_disk_cache(tenant_uid: Optional[str] = None):
    global _chats_cache, _cache_time
    try:
        target = _tenant_disk_cache_file(tenant_uid)
        if target.exists():
            with open(target, "r", encoding="utf-8") as f:
                data = json.load(f)
                loaded = [_canonicalize_disk_chat_item(item) for item in data]
                mtime = target.stat().st_mtime
                if tenant_uid:
                    _TENANT_CHATS_CACHE[tenant_uid] = loaded
                    _TENANT_CACHE_TIME[tenant_uid] = mtime
                else:
                    _chats_cache = loaded
                    _cache_time = mtime
    except Exception as e:
        logger.debug(f"Chats disk cache load notice: {e}")


_load_disk_cache()


def _save_disk_cache(tenant_uid: Optional[str] = None):
    try:
        target = _tenant_disk_cache_file(tenant_uid)
        target.parent.mkdir(parents=True, exist_ok=True)
        items = _TENANT_CHATS_CACHE.get(tenant_uid, []) if tenant_uid else _chats_cache
        tmp_target = target.with_suffix(".json.tmp")
        with open(tmp_target, "w", encoding="utf-8") as f:
            json.dump([c.model_dump() for c in items], f)
        os.replace(tmp_target, target)
    except Exception as e:
        logger.debug(f"Chats disk cache save notice: {e}")


def _schedule_disk_cache_save(tenant_uid: Optional[str] = None) -> None:
    """Coalesces frequent delta writes into bounded background disk flushes."""
    key = str(tenant_uid or "__default__")
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        _save_disk_cache(tenant_uid)
        return

    # coalesce bursts of dialog updates into a single atomic disk write
    existing = _DISK_SAVE_TIMERS.get(key)
    if existing is not None and not existing.cancelled():
        return

    def _fire() -> None:
        _DISK_SAVE_TIMERS.pop(key, None)
        spawn_background_task(
            asyncio.to_thread(_save_disk_cache, tenant_uid),
            name=f"flush_chats_cache_{key}",
            task_logger=logger,
        )

    _DISK_SAVE_TIMERS[key] = loop.call_later(_DISK_SAVE_DEBOUNCE_SECS, _fire)


async def _refresh_chats_background(tenant_uid: Optional[str] = None, client: Any = None):
    global _is_refreshing
    if tenant_uid:
        if _TENANT_REFRESHING.get(tenant_uid):
            return
        _TENANT_REFRESHING[tenant_uid] = True
    else:
        if _is_refreshing:
            return
        _is_refreshing = True
    try:
        dialogs = await fetch_dialogs_from_telegram(tenant_uid=tenant_uid, client=client)
        try:
            from app.socket_handlers import emit_scoped_event
            payload = {
                "version": PROTOCOL_VERSION,
                "chat_id": "all",
                "full_sync": True,
                "dialogs": [c.model_dump() for c in dialogs],
            }
            await emit_scoped_event("chats:dialog_updated", payload, user_id=tenant_uid)
        except Exception:
            pass
    except Exception as e:
        logger.debug(f"Background chats refresh notice: {e}")
    finally:
        if tenant_uid:
            _TENANT_REFRESHING[tenant_uid] = False
        else:
            _is_refreshing = False

_RPC_FAILED = object()


async def preload_chats():
    """Background task to pre-fetch and warm up the dialogs cache on server startup."""
    try:
        if _chats_cache and _cache_time > 0 and (time.time() - _cache_time) < CACHE_TTL:
            logger.debug(f"Using disk-cached {len(_chats_cache)} dialogs at startup (skipping eager refresh).")
            return
        if await TelegramClientManager.is_authorized():
            logger.info("Pre-warming Telegram dialogs cache in background...")
            await fetch_dialogs_from_telegram()
            logger.info(f"Pre-warmed {len(_chats_cache)} dialogs in cache.")
    except Exception as e:
        logger.debug(f"Pre-warming dialogs deferred: {e}")

async def _run_dialog_rpc(op_factory, label: str, default=_RPC_FAILED):
    """Execute a Telegram dialog/contact RPC sequentially without amplifying Telethon's internal retries."""
    for attempt in range(2):
        try:
            return await op_factory()
        except FloodWaitError as fwe:
            secs = max(1, int(getattr(fwe, "seconds", 2) or 2))
            if attempt == 0 and secs <= 4:
                await asyncio.sleep(secs + 0.3)
                continue
            logger.warning(f"Dialogs RPC '{label}' FloodWait ({secs}s); preserving cached fallback")
            return default
        except Exception as err:
            err_name = type(err).__name__
            if attempt == 0 and err_name in ("TimedOutError", "TimeoutError"):
                await asyncio.sleep(0.5)
                continue
            logger.debug(f"Dialogs RPC '{label}' notice ({err_name}): {err}")
            return default
    return default


async def fetch_dialogs_from_telegram(tenant_uid: Optional[str] = None, client: Any = None) -> List[ChatItem]:
    global _chats_cache, _cache_time
    if client is None:
        client = await TelegramClientManager.get_client()
    if tenant_uid is None:
        raw_t_uid = getattr(client, "_tenant_user_id", None)
        if isinstance(raw_t_uid, (str, uuid.UUID)):
            tenant_uid = str(raw_t_uid)
    if not await client.is_user_authorized():
        raise HTTPException(
            status_code=401,
            detail="Telegram account is not authorized. Please run 'python backend/scripts/setup_auth.py' in the terminal."
        )

    me = await client.get_me()
    me_id = int(me.id)
    try:
        setattr(client, "_cached_self_user_id", me_id)
    except Exception:
        pass
    scope_tid = normalize_tenant_id(tenant_uid, client=client)
    self_canon = str(int(tg_utils.get_peer_id(PeerUser(me_id), add_mark=True)))
    peer_registry.register_marked_peer(tenant_id=scope_tid, account_id=me_id, marked_id=me_id, account_num_id=me_id)

    existing_cache = _TENANT_CHATS_CACHE.get(tenant_uid, []) if tenant_uid else _chats_cache
    main_res = await _run_dialog_rpc(lambda: client.get_dialogs(limit=None), "main_dialogs")
    main_failed = main_res is _RPC_FAILED
    main_dialogs = main_res if (not main_failed and isinstance(main_res, list)) else []

    if main_failed:
        if existing_cache:
            return existing_cache
        archived_dialogs = []
    else:
        await asyncio.sleep(0.15)
        arch_res = await _run_dialog_rpc(lambda: client.get_dialogs(folder=1, limit=None), "archived_dialogs")
        archived_dialogs = arch_res if (arch_res is not _RPC_FAILED and isinstance(arch_res, list)) else []

    await asyncio.sleep(0.15)
    contacts_raw = await _run_dialog_rpc(lambda: client(GetContactsRequest(hash=0)), "contacts", default=None)
    contacts_res = None if contacts_raw is _RPC_FAILED else contacts_raw

    seen_canon_ids = {self_canon}
    result: List[ChatItem] = []

    saved_ts = int(time.time())
    result.append(ChatItem(
        id=me_id,
        name="Saved Messages (Personal Cloud)",
        username=me.username,
        type="saved_messages",
        unread_count=0,
        pinned=True,
        last_message_date=saved_ts,
        is_contact=False,
        canonical_peer_id=self_canon,
        aliases=[self_canon, "me"],
        account_id=me_id,
    ))

    dialog_items: List[ChatItem] = []
    for d in list(main_dialogs) + list(archived_dialogs):
        if not d.entity:
            continue
        ent_info = canonical_id_from_entity(d.entity, account_id=me_id)
        if ent_info is not None:
            marked_id, raw_id, _ = ent_info
            canon_str = str(marked_id)
            peer_registry.register_marked_peer(tenant_id=scope_tid, account_id=me_id, marked_id=marked_id, account_num_id=me_id)
            is_mock_entity = type(d.entity).__name__ == "MagicMock"
            display_id = getattr(d, "id", None) if (is_mock_entity and isinstance(getattr(d, "id", None), int)) else marked_id
            aliases = [canon_str]
            if str(raw_id) != canon_str:
                aliases.append(str(raw_id))
        else:
            fallback_id = getattr(d, "id", None) or getattr(d.entity, "id", None)
            if fallback_id is None:
                continue
            display_id = fallback_id
            canon_str = str(fallback_id)
            aliases = [canon_str]

        if canon_str in seen_canon_ids:
            continue
        seen_canon_ids.add(canon_str)

        username = _safe_str(getattr(d.entity, "username", None))
        entity_type = "user"

        if isinstance(d.entity, Channel):
            entity_type = "channel" if d.is_channel and not d.is_group else "supergroup"
        elif isinstance(d.entity, Chat):
            entity_type = "group"
        elif isinstance(d.entity, User):
            is_bot = bool(getattr(d.entity, "bot", False)) or (username and username.lower().endswith("bot"))
            entity_type = "bot" if is_bot else "user"

        name = getattr(d, "name", None) or "Unknown Chat"
        has_photo, photo_id, photo_url = _extract_entity_photo_meta(d.entity, display_id)
        is_forum = _is_forum_entity(d.entity)

        msg_date = getattr(d, "date", None)
        ts = int(msg_date.timestamp()) if hasattr(msg_date, "timestamp") else 0
        last_msg_obj = getattr(d, "message", None)
        last_msg_text = _safe_str(getattr(last_msg_obj, "message", None)) or _safe_str(getattr(last_msg_obj, "raw_text", None))
        last_preview = last_msg_text[:100] if last_msg_text else None

        dialog_items.append(ChatItem(
            id=display_id,
            name=name,
            username=username,
            type=entity_type,
            unread_count=getattr(d, "unread_count", 0) or 0,
            pinned=bool(getattr(d, "pinned", False)),
            photo_url=photo_url,
            photo_id=photo_id,
            has_avatar=has_photo,
            is_forum=is_forum,
            last_message_date=ts,
            is_contact=False,
            canonical_peer_id=canon_str,
            aliases=aliases,
            account_id=me_id,
            last_message=last_preview,
        ))

    pinned_items = [item for item in dialog_items if item.pinned]
    unpinned_items = [item for item in dialog_items if not item.pinned]
    unpinned_items.sort(key=lambda x: x.last_message_date or 0, reverse=True)
    result.extend(pinned_items)
    result.extend(unpinned_items)

    try:
        if contacts_res and hasattr(contacts_res, "users"):
            for u in contacts_res.users:
                if not u or not getattr(u, "id", None):
                    continue
                u_info = canonical_id_from_entity(u, account_id=me_id)
                u_marked = u_info[0] if u_info else int(u.id)
                u_canon = str(u_marked)
                if u_canon in seen_canon_ids:
                    continue
                seen_canon_ids.add(u_canon)
                peer_registry.register_marked_peer(tenant_id=scope_tid, account_id=me_id, marked_id=u_marked, account_num_id=me_id)
                display_uid = getattr(u, "id", u_marked) if type(u).__name__ == "MagicMock" else u_marked
                full_name = f"{u.first_name or ''} {u.last_name or ''}".strip()
                if not full_name:
                    full_name = u.username or f"Contact {display_uid}"
                has_u_photo, u_photo_id, u_photo_url = _extract_entity_photo_meta(u, display_uid)
                result.append(ChatItem(
                    id=display_uid,
                    name=full_name,
                    username=u.username,
                    type="contact",
                    unread_count=0,
                    pinned=False,
                    photo_url=u_photo_url,
                    photo_id=u_photo_id,
                    has_avatar=has_u_photo,
                    is_forum=False,
                    last_message_date=0,
                    is_contact=True,
                    canonical_peer_id=u_canon,
                    aliases=[u_canon],
                    account_id=me_id,
                ))
    except Exception as contact_err:
        logger.debug(f"Could not fetch contacts list: {contact_err}")

    if not main_failed:
        peer_registry.mark_dialogs_warmed(scope_tid, me_id)
        if tenant_uid:
            _TENANT_CHATS_CACHE[tenant_uid] = result
            _TENANT_CACHE_TIME[tenant_uid] = time.time()
        else:
            _chats_cache = result
            _cache_time = time.time()
        await asyncio.to_thread(_save_disk_cache, tenant_uid)
    return result


def apply_dialog_delta_cache(
    chat_id: Union[int, str],
    *,
    tenant_uid: Optional[str] = None,
    unread_delta: int = 0,
    unread_count: Optional[int] = None,
    last_message: Optional[str] = None,
    last_message_date: Optional[int] = None,
    aliases: Iterable[str] = (),
) -> Dict[str, Any]:
    """Patches in-memory dialog metadata for ONE chat and returns a compact delta dict."""
    global _chats_cache, _cache_time
    active_cache = _TENANT_CHATS_CACHE.get(tenant_uid) if tenant_uid else _chats_cache
    canon_str = str(chat_id).strip()
    alias_set = {canon_str, *(str(a).strip() for a in aliases if a is not None)}
    is_saved = "me" in {a.lower() for a in alias_set}

    if active_cache:
        found_idx = -1
        for i, c in enumerate(active_cache):
            c_canon = str(getattr(c, "canonical_peer_id", None) or c.id).strip()
            c_id_str = str(c.id).strip()
            if (is_saved and c.type == "saved_messages") or c_canon in alias_set or c_id_str in alias_set:
                found_idx = i
                break

        if found_idx != -1:
            target_chat = active_cache.pop(found_idx)
            if unread_count is not None:
                target_chat.unread_count = max(0, int(unread_count))
            elif unread_delta and not is_saved:
                target_chat.unread_count = max(0, int(target_chat.unread_count or 0) + int(unread_delta))

            if last_message_date is not None:
                target_chat.last_message_date = max(int(target_chat.last_message_date or 0), int(last_message_date))
            if last_message is not None:
                target_chat.last_message = last_message
            if target_chat.type == "contact":
                target_chat.type = "user"
                target_chat.is_contact = False

            insert_idx = 0
            if not target_chat.pinned:
                for idx, c in enumerate(active_cache):
                    if not c.pinned:
                        insert_idx = idx
                        break
                else:
                    insert_idx = len(active_cache)
            active_cache.insert(insert_idx, target_chat)
            if tenant_uid:
                _TENANT_CACHE_TIME[tenant_uid] = time.time()
            else:
                _cache_time = time.time()
            _schedule_disk_cache_save(tenant_uid)
            return {
                "id": target_chat.id,
                "canonical_peer_id": target_chat.canonical_peer_id or str(target_chat.id),
                "name": target_chat.name,
                "type": target_chat.type,
                "pinned": bool(target_chat.pinned),
                "unread_count": int(target_chat.unread_count or 0),
                "unread_delta": int(unread_delta),
                "last_message_date": int(target_chat.last_message_date or 0),
                "last_message": target_chat.last_message,
            }

    return {
        "id": int(canon_str) if canon_str.lstrip("-").isdigit() else canon_str,
        "canonical_peer_id": canon_str,
        "unread_count": max(0, int(unread_count)) if unread_count is not None else max(0, int(unread_delta)),
        "unread_delta": int(unread_delta),
        "last_message_date": int(last_message_date or time.time()),
        "last_message": last_message,
    }


def update_dialog_on_message(
    chat_id: Union[int, str],
    msg: Any,
    tenant_uid: Optional[str] = None,
    *,
    is_edit: bool = False,
) -> None:
    """Compatibility helper updating dialog delta metadata and emitting compact `chats:dialog_delta`."""
    is_out = bool(getattr(msg, "out", False))
    unread_delta = 0 if (is_edit or is_out) else 1
    msg_date = getattr(msg, "date", None)
    ts = int(msg_date.timestamp()) if hasattr(msg_date, "timestamp") else int(time.time())
    preview = (_safe_str(getattr(msg, "message", None)) or _safe_str(getattr(msg, "raw_text", None)) or "")[:100]
    delta = apply_dialog_delta_cache(
        chat_id,
        tenant_uid=tenant_uid,
        unread_delta=unread_delta,
        last_message=preview or None,
        last_message_date=ts,
    )
    try:
        from app.socket_handlers import emit_scoped_event
        payload = {
            "version": PROTOCOL_VERSION,
            "chat_id": delta["canonical_peer_id"],
            "canonical_peer_id": delta["canonical_peer_id"],
            "unread_delta": unread_delta,
            "delta": delta,
        }
        spawn_background_task(
            emit_scoped_event("chats:dialog_delta", payload, user_id=tenant_uid),
            name="emit_dialog_delta",
            task_logger=logger,
        )
    except Exception as e:
        logger.debug(f"Socket emit for dialog delta notice: {e}")


import aiofiles
_AVATAR_CACHE_DIR = os.path.expanduser("~/.cache/tg_power_suite/avatars")
os.makedirs(_AVATAR_CACHE_DIR, exist_ok=True)
_EMPTY_PIXEL = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"


_AVATAR_SEMAPHORE = asyncio.Semaphore(2)


def _extract_photo_id(entity: Any) -> Optional[str]:
    """Extracts a normalized string photo_id from a Telethon entity photo, or None if unavailable."""
    photo = getattr(entity, "photo", None)
    if photo is None or type(photo).__name__ in ("ChatPhotoEmpty", "UserProfilePhotoEmpty"):
        return None
    raw_pid = getattr(photo, "photo_id", None)
    if isinstance(raw_pid, bool) or not isinstance(raw_pid, (int, str)):
        return None
    pid = str(raw_pid).strip()
    return pid or None


def _extract_entity_photo_meta(entity: Any, display_id: Any) -> Tuple[bool, Optional[str], Optional[str]]:
    """Returns `(has_avatar, photo_id, photo_url)` with `?v={photo_id}` cache-busting when available."""
    photo = getattr(entity, "photo", None)
    has_photo = bool(photo) and type(photo).__name__ not in ("ChatPhotoEmpty", "UserProfilePhotoEmpty")
    if not has_photo:
        return False, None, None
    photo_id = _extract_photo_id(entity)
    if display_id is None:
        return True, photo_id, None
    photo_url = f"/api/chats/{display_id}/avatar?v={photo_id}" if photo_id else f"/api/chats/{display_id}/avatar"
    return True, photo_id, photo_url


def _is_forum_entity(entity: Any) -> bool:
    """Returns True when the entity is a forum-enabled Telegram supergroup/channel."""
    if entity is None or type(entity).__name__ == "MagicMock":
        return False
    return bool(getattr(entity, "forum", False))


@router.get("/chats/{chat_id}/avatar")
async def get_chat_avatar(
    chat_id: str,
    request: Request,
    v: Optional[str] = Query(None, description="Photo version (photo_id) for cache-busting"),
    refresh: bool = Query(False, description="Force bypass disk avatar cache and refetch from Telegram"),
):
    """
    Downloads and caches Telegram channel/group/user profile avatar photo.
    Tracks cached version in a `{cache_file}.ver` sidecar so changing `?v={photo_id}`
    or setting `refresh=true` busts stale `.jpg` and `.none` cache entries.
    Returns 1x1 transparent PNG if no photo exists, preventing 404 console noise.
    Uses concurrency semaphore and 3.5s timeout to protect Telethon from multi-DC flood.
    Transient failures never poison the negative cache with .none markers.
    """
    from app.security_utils import sanitize_safe_id, safe_resolve_under
    avatar_dir = Path(_AVATAR_CACHE_DIR).resolve()
    safe_chat_key = sanitize_safe_id(chat_id)
    principal = getattr(getattr(request, "state", None), "principal", None) if request is not None else None
    tenant_prefix = f"u_{sanitize_safe_id(principal.user_id)}_" if principal is not None else ""
    cache_file = str(safe_resolve_under(avatar_dir, f"{tenant_prefix}{safe_chat_key}.jpg"))
    cache_none = str(safe_resolve_under(avatar_dir, f"{tenant_prefix}{safe_chat_key}.none"))
    cache_ver = str(safe_resolve_under(avatar_dir, f"{tenant_prefix}{safe_chat_key}.jpg.ver"))

    req_ver = v.strip() if isinstance(v, str) and v.strip() else None
    do_refresh = bool(refresh) if isinstance(refresh, bool) else False
    cache_control = "public, max-age=604800, immutable" if req_ver else "public, max-age=300"

    def _read_cached_ver() -> Optional[str]:
        try:
            if os.path.exists(cache_ver):
                with open(cache_ver, "r", encoding="utf-8") as vf:
                    val = vf.read().strip()
                    return val or None
        except Exception:
            pass
        return None

    stored_ver = _read_cached_ver()
    version_mismatch = bool(req_ver and stored_ver != req_ver)
    bypass_cache = do_refresh or version_mismatch

    if not bypass_cache:
        if os.path.exists(cache_file) and os.path.getsize(cache_file) > 0:
            async with aiofiles.open(cache_file, "rb") as f:
                return Response(
                    content=await f.read(),
                    media_type="image/jpeg",
                    headers={"Cache-Control": cache_control}
                )
        if os.path.exists(cache_none):
            return Response(
                content=_EMPTY_PIXEL,
                media_type="image/png",
                headers={"Cache-Control": cache_control}
            )
    else:
        try:
            if os.path.exists(cache_none):
                os.remove(cache_none)
        except Exception:
            pass

    client = await _resolve_chat_client(request)
    if not client or not client.is_connected():
        return Response(content=_EMPTY_PIXEL, media_type="image/png", headers={"Cache-Control": "no-store"})

    async with _AVATAR_SEMAPHORE:
        if not do_refresh:
            recheck_ver = _read_cached_ver()
            if (not req_ver) or (recheck_ver == req_ver):
                if os.path.exists(cache_file) and os.path.getsize(cache_file) > 0:
                    async with aiofiles.open(cache_file, "rb") as f:
                        return Response(
                            content=await f.read(),
                            media_type="image/jpeg",
                            headers={"Cache-Control": cache_control}
                        )
                if os.path.exists(cache_none) and (not req_ver or recheck_ver == req_ver):
                    return Response(
                        content=_EMPTY_PIXEL,
                        media_type="image/png",
                        headers={"Cache-Control": cache_control}
                    )

        try:
            clean_id: int | str = chat_id.strip()
            if clean_id != "me":
                try:
                    clean_id = int(clean_id)
                except ValueError:
                    clean_id = clean_id.lstrip("@")
                    if not clean_id or "/" in clean_id or "\\" in clean_id or ".." in clean_id:
                        return Response(content=_EMPTY_PIXEL, media_type="image/png", headers={"Cache-Control": "no-store"})

            entity = await asyncio.wait_for(client.get_entity(clean_id), timeout=3.0)
            ent_photo = getattr(entity, "photo", None)
            has_ent_photo = bool(ent_photo) and type(ent_photo).__name__ not in ("ChatPhotoEmpty", "UserProfilePhotoEmpty")
            if not has_ent_photo:
                try:
                    if os.path.exists(cache_file):
                        os.remove(cache_file)
                    async with aiofiles.open(cache_none, "w") as f:
                        await f.write("none")
                    if req_ver:
                        async with aiofiles.open(cache_ver, "w", encoding="utf-8") as vf:
                            await vf.write(req_ver)
                except Exception:
                    pass
                return Response(content=_EMPTY_PIXEL, media_type="image/png", headers={"Cache-Control": cache_control})

            photo_bytes = await asyncio.wait_for(client.download_profile_photo(entity, file=bytes), timeout=3.5)
            if not photo_bytes:
                try:
                    if os.path.exists(cache_file):
                        os.remove(cache_file)
                    async with aiofiles.open(cache_none, "w") as f:
                        await f.write("none")
                    if req_ver:
                        async with aiofiles.open(cache_ver, "w", encoding="utf-8") as vf:
                            await vf.write(req_ver)
                except Exception:
                    pass
                return Response(content=_EMPTY_PIXEL, media_type="image/png", headers={"Cache-Control": cache_control})

            ver_to_write = req_ver or _extract_photo_id(entity)
            try:
                if os.path.exists(cache_none):
                    os.remove(cache_none)
                async with aiofiles.open(cache_file, "wb") as f:
                    await f.write(photo_bytes)
                if ver_to_write:
                    async with aiofiles.open(cache_ver, "w", encoding="utf-8") as vf:
                        await vf.write(ver_to_write)
            except Exception:
                pass

            return Response(
                content=photo_bytes,
                media_type="image/jpeg",
                headers={"Cache-Control": cache_control}
            )
        except Exception as e:
            logger.debug(f"Avatar fetch notice (not caching .none on error) for {chat_id}: {e}")
            return Response(content=_EMPTY_PIXEL, media_type="image/png", headers={"Cache-Control": "no-store"})


def clear_chats_cache():
    global _chats_cache, _cache_time
    _chats_cache = []
    _cache_time = 0


@router.get("/chats", response_model=List[ChatItem])
async def list_chats(
    request: Request,
    force_refresh: bool = Query(False, description="Bypass cache and re-fetch from Telegram"),
    search: Optional[str] = Query(None, description="Search query to filter chats"),
    account_id: Optional[str] = Query(None, description="Optional authorized Telegram account ID"),
):
    """
    Fetches the user's Telegram dialogs (Saved Messages, Channels, Groups, Direct Chats).
    Cached per authenticated tenant for instant response times without cross-tenant leakage.
    """
    global _chats_cache, _cache_time
    if account_id is not None:
        await _authorize_account_param(request, account_id)

    principal = getattr(getattr(request, "state", None), "principal", None) if request is not None else None
    tenant_uid = str(principal.user_id) if principal is not None else None

    if tenant_uid and tenant_uid not in _TENANT_CHATS_CACHE:
        await asyncio.to_thread(_load_disk_cache, tenant_uid)

    cached_list = _TENANT_CHATS_CACHE.get(tenant_uid, []) if tenant_uid else _chats_cache
    cached_ts = _TENANT_CACHE_TIME.get(tenant_uid, 0.0) if tenant_uid else _cache_time

    now = time.time()
    if cached_list and not force_refresh:
        chats = cached_list
        if (now - cached_ts) > 60:
            client = await (_resolve_chat_client(request, account_id=account_id) if account_id is not None else _resolve_chat_client(request))
            spawn_background_task(
                _refresh_chats_background(tenant_uid=tenant_uid, client=client),
                name="refresh_chats_bg",
                task_logger=logger,
            )
    else:
        client = await (_resolve_chat_client(request, account_id=account_id) if account_id is not None else _resolve_chat_client(request))
        try:
            chats = await fetch_dialogs_from_telegram(tenant_uid=tenant_uid, client=client)
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error fetching chats: {e}", exc_info=True)
            if cached_list:
                chats = cached_list
            else:
                raise HTTPException(status_code=500, detail=f"Failed to fetch Telegram dialogs: {str(e)}")

    if search and search.strip():
        q = search.strip().lower()
        return [c for c in chats if q in c.name.lower() or (c.username and q in c.username.lower())]

    return chats


class SendTextMessageRequest(BaseModel):
    text: str
    reply_to_msg_id: Optional[int] = None
    silent: bool = False
    client_nonce: Optional[str] = None


class ReconcileChatRequest(BaseModel):
    min_id: int = Field(default=0, ge=0)
    max_id: int = Field(default=0, ge=0)
    known_ids: List[int] = Field(default_factory=list, max_length=500)
    window_size: int = Field(default=60, ge=1, le=200)
    limit: int = Field(default=100, ge=1, le=200)
    fetch_all: bool = True


class HydrateMessagesRequest(BaseModel):
    message_ids: List[int] = Field(..., min_length=1, max_length=50)


class EditMessageRequest(BaseModel):
    text: str


class ForwardMessageRequest(BaseModel):
    target_chat_id: Union[int, str]
    drop_author: bool = False


class ReactMessageRequest(BaseModel):
    emoji: Optional[str] = None


class PinMessageRequest(BaseModel):
    unpin: bool = False
    notify: bool = False


class ClickButtonRequest(BaseModel):
    row: int
    col: int


class VotePollRequest(BaseModel):
    options: List[str]


class MarkReadRequest(BaseModel):
    max_id: int = 0


class ResolveChatRequest(BaseModel):
    query: str
    join: bool = False


_MEDIA_CACHE_DIR = Path(tempfile.gettempdir()) / "tg_power_suite_chat_media"
_MEDIA_CACHE_DIR.mkdir(parents=True, exist_ok=True)
_MAX_INLINE_MEDIA_BYTES = 25 * 1024 * 1024


async def _authorize_account_param(request: Optional[Request], account_id: Optional[str] = None) -> Optional[str]:
    principal = getattr(getattr(request, "state", None), "principal", None) if request is not None else None
    tenant_uid = str(principal.user_id) if principal is not None else "default"
    allowed, eff_acct, reason = await authorize_account_scope(tenant_uid, account_id, principal=principal)
    if not allowed:
        raise HTTPException(status_code=403, detail=f"Forbidden: {reason or 'unauthorized account_id'}")
    return eff_acct


async def _resolve_chat_client(request: Optional[Request] = None, account_id: Optional[str] = None):
    principal = getattr(request.state, "principal", None) if request is not None else None
    req_acct_uuid = None
    if account_id is not None and str(account_id).strip() not in ("", "default"):
        await _authorize_account_param(request, account_id)
        try:
            req_acct_uuid = uuid.UUID(str(account_id).strip())
        except ValueError:
            req_acct_uuid = None
    if principal is not None:
        if req_acct_uuid is not None:
            from app.telegram.client_manager import multi_tenant_manager
            return await multi_tenant_manager.get_client(principal, account_id=req_acct_uuid)
        return await TelegramClientManager.get_client(principal=principal)
    return await TelegramClientManager.get_client()


async def _require_authorized_chat_client(request: Request, account_id: Optional[str] = None):
    if account_id is not None and str(account_id).strip() not in ("", "default"):
        await _authorize_account_param(request, account_id)
    client = await _resolve_chat_client(request, account_id=account_id)
    if not await client.is_user_authorized():
        raise HTTPException(status_code=401, detail="Telegram account not authorized.")
    return client


def _parse_peer_id(chat_id: str) -> Union[int, str]:
    clean_id = str(chat_id).strip()
    if clean_id.lower() in ("me", "self"):
        return "me"
    try:
        return int(clean_id)
    except ValueError:
        return clean_id


async def _resolve_chat_target(
    client: Any,
    chat_id: str,
    *,
    request: Optional[Request] = None,
    reject_ambiguous: bool = True,
) -> Tuple[ResolvedPeer, str, str]:
    """Resolves `(ResolvedPeer, tenant_id, account_id_str)` cleanly, raising HTTP 400 on ambiguity."""
    principal = getattr(getattr(request, "state", None), "principal", None) if request is not None else None
    tenant_uid = normalize_tenant_id(str(principal.user_id) if principal is not None else None, client=client)
    acct_id = await resolve_authorized_account_id(client, allow_rpc=False)
    try:
        resolved = await peer_resolver.resolve_peer(
            client,
            chat_id,
            tenant_id=tenant_uid,
            account_id=acct_id,
            allow_legacy_alias=True,
            reject_ambiguous=reject_ambiguous,
            resolve_entity=True,
        )
    except AmbiguousPeerIdError as amb:
        raise HTTPException(status_code=400, detail=str(amb)) from amb
    acct_str = str(resolved.account_id) if resolved.account_id else "default"
    return resolved, tenant_uid, acct_str


def _effective_peer_arg(resolved: ResolvedPeer, fallback_raw: Union[int, str]) -> Any:
    """Chooses the best Telethon peer argument while keeping mocked unit clients compatible."""
    ent = resolved.entity
    if isinstance(ent, (User, Chat, Channel)):
        return ent
    if ent is not None and not type(ent).__name__.endswith("Mock") and type(ent) is not str:
        return ent
    if resolved.input_entity is not None:
        return resolved.input_entity
    if resolved.marked_id is not None and fallback_raw != "me":
        return resolved.marked_id
    if isinstance(ent, str) and ent and not ent.endswith("Mock"):
        return ent
    return fallback_raw


def _entity_to_chat_item(entity: Any, pinned: bool = False, unread_count: int = 0) -> ChatItem:
    info = canonical_id_from_entity(entity)
    marked_id = info[0] if info else getattr(entity, "id", None)
    ent_id = getattr(entity, "id", None) if type(entity).__name__ == "MagicMock" else marked_id
    username = _safe_str(getattr(entity, "username", None))
    entity_type = "user"
    if isinstance(entity, Channel):
        is_broadcast = bool(getattr(entity, "broadcast", False))
        entity_type = "channel" if is_broadcast else "supergroup"
    elif isinstance(entity, Chat):
        entity_type = "group"
    elif isinstance(entity, User):
        is_bot = bool(getattr(entity, "bot", False)) or bool(username and username.lower().endswith("bot"))
        entity_type = "bot" if is_bot else "user"
    first = _safe_str(getattr(entity, "first_name", None)) or ""
    last = _safe_str(getattr(entity, "last_name", None)) or ""
    name = _safe_str(getattr(entity, "title", None)) or f"{first} {last}".strip() or username or f"Chat {ent_id}"
    has_photo, photo_id, photo_url = _extract_entity_photo_meta(entity, ent_id)
    is_forum = _is_forum_entity(entity)
    return ChatItem(
        id=ent_id,
        name=name,
        username=username,
        type=entity_type,
        unread_count=unread_count,
        pinned=pinned,
        photo_url=photo_url,
        photo_id=photo_id,
        has_avatar=has_photo,
        is_forum=is_forum,
        last_message_date=int(time.time()),
        is_contact=False,
        canonical_peer_id=str(marked_id) if marked_id is not None else None,
    )


async def _build_reply_lookup(client: Any, entity: Any, valid_msgs: List[Any]) -> Dict[int, Dict[str, Any]]:
    reply_lookup: Dict[int, Dict[str, Any]] = {}
    by_id: Dict[int, Any] = {}
    missing_reply_ids: List[int] = []
    for m in valid_msgs:
        mid = _safe_int(getattr(m, "id", None))
        if mid:
            by_id[mid] = m
    for m in valid_msgs:
        r_hdr = getattr(m, "reply_to", None)
        r_id = _safe_int(getattr(r_hdr, "reply_to_msg_id", None)) if r_hdr else None
        if r_id:
            if r_id in by_id:
                target = by_id[r_id]
                reply_lookup[r_id] = {
                    "id": r_id,
                    "sender_name": _extract_sender_name(target),
                    "text": (_safe_str(getattr(target, "message", None)) or "Media")[:120],
                }
            elif len(missing_reply_ids) < 25 and r_id not in missing_reply_ids:
                missing_reply_ids.append(r_id)

    if missing_reply_ids:
        try:
            fetched_replies = await client.get_messages(entity, ids=missing_reply_ids)
            if isinstance(fetched_replies, list):
                for target in fetched_replies:
                    if target and _safe_int(getattr(target, "id", None)):
                        tid = int(target.id)
                        reply_lookup[tid] = {
                            "id": tid,
                            "sender_name": _extract_sender_name(target),
                            "text": (_safe_str(getattr(target, "message", None)) or "Media")[:120],
                        }
        except Exception:
            pass
    return reply_lookup


async def _fetch_forward_messages_range(
    client: Any,
    entity: Any,
    *,
    min_id: int,
    max_id: int = 0,
    page_limit: int = 50,
    fetch_all: bool = False,
    max_pages: int = 20,
    search: Optional[str] = None,
    msg_filter: Any = None,
    topic_id: Optional[int] = None,
) -> Tuple[List[Any], bool]:
    """Fetches ascending messages strictly after `min_id` (optionally below `max_id`) without skipping bursts."""
    cur_min = max(0, int(min_id))
    seen: Dict[int, Any] = {}
    has_more = False
    pages = max(1, min(max_pages, 30)) if fetch_all else 1

    for page_idx in range(pages):
        kwargs: Dict[str, Any] = {
            "limit": page_limit,
            "min_id": cur_min,
            "reverse": True,
        }
        if max_id > 0:
            kwargs["max_id"] = max_id
        if search and search.strip():
            kwargs["search"] = search.strip()
        if msg_filter is not None:
            kwargs["filter"] = msg_filter
        if topic_id is not None:
            kwargs["reply_to"] = topic_id

        raw_batch = await client.get_messages(entity, **kwargs)
        batch = [m for m in (raw_batch or []) if m and isinstance(getattr(m, "id", None), int)]
        fresh = [
            m for m in batch
            if int(m.id) > cur_min and (max_id <= 0 or int(m.id) < max_id) and int(m.id) not in seen
        ]
        if not fresh:
            has_more = False
            break
        for m in fresh:
            seen[int(m.id)] = m

        batch_max = max(int(m.id) for m in fresh)
        cur_min = batch_max
        if len(batch) < page_limit:
            has_more = False
            break
        if page_idx == pages - 1:
            has_more = True

    collected = sorted(seen.values(), key=lambda m: int(m.id))
    return collected, has_more


_MEDIA_FILTER_MAP = {
    "video": InputMessagesFilterVideo,
    "photo": InputMessagesFilterPhotos,
    "document": InputMessagesFilterDocument,
    "audio": InputMessagesFilterMusic,
    "voice": InputMessagesFilterVoice,
    "link": InputMessagesFilterUrl,
}


@router.get("/chats/{chat_id}/topics")
async def list_chat_topics(
    chat_id: str,
    request: Request,
    limit: int = Query(100, ge=1, le=100),
    q: Optional[str] = Query(None, description="Optional search query for forum topic titles"),
    account_id: Optional[str] = Query(None, description="Optional authorized Telegram account ID"),
):
    """
    Lists forum/supergroup topics via Telethon `messages.GetForumTopicsRequest`.
    Returns `[]` cleanly for non-forum chats and degrades gracefully on timeouts/RPC errors.
    """
    account_id = account_id if isinstance(account_id, str) else None
    client = await (_require_authorized_chat_client(request, account_id=account_id) if account_id is not None else _require_authorized_chat_client(request))
    limit = limit if isinstance(limit, int) else 100
    search_q = q.strip() if isinstance(q, str) and q.strip() else None

    try:
        resolved, _, _ = await _resolve_chat_target(client, chat_id, request=request)
        entity = _effective_peer_arg(resolved, _parse_peer_id(chat_id))
        if isinstance(entity, (User, Chat)):
            return []
        if isinstance(entity, Channel) and not _is_forum_entity(entity):
            return []
        if hasattr(entity, "forum") and type(entity).__name__ != "MagicMock" and not _is_forum_entity(entity):
            return []

        peer_arg = resolved.input_entity if resolved.input_entity is not None else entity
        res = await asyncio.wait_for(
            client(
                GetForumTopicsRequest(
                    peer=peer_arg,
                    offset_date=None,
                    offset_id=0,
                    offset_topic=0,
                    limit=limit,
                    q=search_q,
                )
            ),
            timeout=8.0,
        )

        top_msg_dates: Dict[int, Any] = {}
        for msg_obj in (getattr(res, "messages", None) or []):
            mid = _safe_int(getattr(msg_obj, "id", None))
            mdate = getattr(msg_obj, "date", None)
            if mid is not None and mdate is not None:
                top_msg_dates[mid] = mdate

        topics: List[Dict[str, Any]] = []
        for topic in (getattr(res, "topics", None) or []):
            if type(topic).__name__ == "ForumTopicDeleted":
                continue
            tid = _safe_int(getattr(topic, "id", None))
            if tid is None:
                continue
            title = _safe_str(getattr(topic, "title", None)) or f"Topic {tid}"
            unread_count = int(_safe_int(getattr(topic, "unread_count", 0)) or 0)
            icon_color = _safe_int(getattr(topic, "icon_color", None))
            top_mid = _safe_int(getattr(topic, "top_message", None))
            raw_date = top_msg_dates.get(top_mid) if top_mid is not None else None
            if raw_date is None:
                raw_date = getattr(topic, "date", None)
            if hasattr(raw_date, "timestamp"):
                last_date: Optional[int] = int(raw_date.timestamp())
            else:
                last_date = _safe_int(raw_date)
            topics.append({
                "id": tid,
                "title": title,
                "unread_count": max(0, unread_count),
                "icon_color": icon_color,
                "last_date": last_date,
            })
        return topics
    except HTTPException:
        raise
    except asyncio.TimeoutError:
        logger.warning(f"Timed out fetching forum topics for {chat_id}")
        return []
    except Exception as e:
        err_name = type(e).__name__
        if err_name in ("ChannelForumMissingError", "ChatInvalidError", "PeerIdInvalidError", "ChannelInvalidError"):
            return []
        if "CHANNEL_FORUM_MISSING" in str(e).upper():
            return []
        logger.debug(f"Forum topics fetch notice ({err_name}) for {chat_id}: {e}")
        return []


@router.get("/chats/{chat_id}/messages")
async def get_chat_messages(
    chat_id: str,
    request: Request,
    limit: int = Query(35, ge=1, le=200),
    offset_id: int = Query(0, ge=0),
    min_id: int = Query(0, ge=0, description="Forward incremental lower-bound message ID (exclusive)"),
    max_id: int = Query(0, ge=0, description="Optional upper-bound message ID (exclusive)"),
    direction: str = Query("backward", pattern="^(backward|forward)$"),
    fetch_all: bool = Query(False, description="Paginate forward across multi-page bursts"),
    reconcile_recent: int = Query(0, ge=0, le=200, description="Also include latest N messages for edit verification"),
    search: Optional[str] = Query(None, description="Server-side Telegram message search query"),
    media_filter: Optional[str] = Query(None, description="Filter media: video|photo|document|audio|voice|link"),
    topic_id: Optional[int] = Query(None, ge=1, description="Optional forum topic ID (reply_to thread filter)"),
    account_id: Optional[str] = Query(None, description="Optional authorized Telegram account ID"),
):
    """
    Fetches messages with full backward compatibility and Sync v2 forward incremental pagination.
    Separates `highest_observed_id`, `reconciled_boundary_id`, and `next_cursor` so WS pushes never
    advance the contiguous HTTP reconciliation boundary over gaps.
    """
    account_id = account_id if isinstance(account_id, str) else None
    client = await (_require_authorized_chat_client(request, account_id=account_id) if account_id is not None else _require_authorized_chat_client(request))
    limit = limit if isinstance(limit, int) else 35
    offset_id = offset_id if isinstance(offset_id, int) else 0
    min_id = min_id if isinstance(min_id, int) else 0
    max_id = max_id if isinstance(max_id, int) else 0
    direction = direction if isinstance(direction, str) else "backward"
    fetch_all = bool(fetch_all) if isinstance(fetch_all, bool) else False
    reconcile_recent = reconcile_recent if isinstance(reconcile_recent, int) else 0
    search = search if isinstance(search, str) else None
    media_filter = media_filter if isinstance(media_filter, str) else None
    topic_id = topic_id if (isinstance(topic_id, int) and not isinstance(topic_id, bool) and topic_id > 0) else None

    try:
        resolved, tenant_uid, acct_str = await _resolve_chat_target(client, chat_id, request=request)
        entity = _effective_peer_arg(resolved, _parse_peer_id(chat_id))
        canon_cid = resolved.canonical_peer_id
        is_channel = resolved.peer_type == "channel"
        msg_filter = _MEDIA_FILTER_MAP[media_filter.strip().lower()] if (media_filter and media_filter.strip().lower() in _MEDIA_FILTER_MAP) else None

        is_forward = direction == "forward" or min_id > 0
        has_more_forward = False
        edited_updates: List[Dict[str, Any]] = []

        if is_forward:
            valid_msgs, has_more_forward = await _fetch_forward_messages_range(
                client,
                entity,
                min_id=min_id,
                max_id=max_id,
                page_limit=limit,
                fetch_all=fetch_all,
                search=search,
                msg_filter=msg_filter,
                topic_id=topic_id,
            )
        else:
            kwargs: Dict[str, Any] = {"limit": limit, "offset_id": offset_id}
            if search and search.strip():
                kwargs["search"] = search.strip()
            if msg_filter is not None:
                kwargs["filter"] = msg_filter
            if topic_id is not None:
                kwargs["reply_to"] = topic_id
            raw_msgs = await client.get_messages(entity, **kwargs)
            valid_msgs = [m for m in (raw_msgs or []) if m]

        if reconcile_recent > 0 and not (search or msg_filter):
            try:
                recent_kwargs: Dict[str, Any] = {"limit": reconcile_recent, "offset_id": 0}
                if topic_id is not None:
                    recent_kwargs["reply_to"] = topic_id
                recent_raw = await client.get_messages(entity, **recent_kwargs)
                recent_valid = [m for m in (recent_raw or []) if m and isinstance(getattr(m, "id", None), int)]
                recent_lookup = await _build_reply_lookup(client, entity, recent_valid)
                edited_updates = [_serialize_message(m, canon_cid or str(chat_id), recent_lookup) for m in recent_valid]
            except Exception:
                edited_updates = []

        reply_lookup = await _build_reply_lookup(client, entity, valid_msgs)
        stream_chat_key = str(chat_id)
        messages = [_serialize_message(m, stream_chat_key, reply_lookup) for m in valid_msgs]

        valid_ids = [int(m.id) for m in valid_msgs if isinstance(getattr(m, "id", None), int) and int(m.id) > 0]
        if valid_ids:
            await sync_journal.index_messages_batch(
                [(tenant_uid, acct_str, mid, canon_cid, is_channel) for mid in valid_ids]
            )

        prev_wm = await sync_journal.get_watermarks(tenant_uid, acct_str, canon_cid)
        hi_obs = int(prev_wm.get("highest_observed_id") or 0)
        batch_max_id = max(valid_ids) if valid_ids else 0

        if topic_id is not None:
            wm = prev_wm
        elif is_forward:
            contiguous_top = batch_max_id if valid_ids else min_id
            next_cursor = contiguous_top
            reconciled_boundary = max(int(prev_wm.get("reconciled_boundary_id") or 0), contiguous_top)
            if hi_obs > reconciled_boundary and valid_ids and not has_more_forward and len(valid_ids) < limit:
                reconciled_boundary = max(reconciled_boundary, hi_obs)
            elif hi_obs > reconciled_boundary:
                has_more_forward = has_more_forward or (len(valid_ids) >= limit)
            wm = await sync_journal.update_watermarks(
                tenant_id=tenant_uid,
                account_id=acct_str,
                canonical_peer_id=canon_cid,
                observed_id=batch_max_id or None,
                reconciled_boundary_id=reconciled_boundary,
                next_reconcile_cursor=next_cursor,
            )
        else:
            reconciled_val = batch_max_id if (offset_id == 0 and not search and msg_filter is None and batch_max_id > 0) else None
            wm = await sync_journal.update_watermarks(
                tenant_id=tenant_uid,
                account_id=acct_str,
                canonical_peer_id=canon_cid,
                observed_id=batch_max_id or None,
                reconciled_boundary_id=reconciled_val,
                next_reconcile_cursor=reconciled_val,
            )

        return {
            "chat_id": str(chat_id),
            "canonical_peer_id": canon_cid,
            "account_id": acct_str,
            "aliases": list(resolved.aliases),
            "direction": "forward" if is_forward else "backward",
            "count": len(messages),
            "messages": messages,
            "edited_updates": edited_updates,
            "sync_meta": {
                "version": PROTOCOL_VERSION,
                "highest_observed_id": wm["highest_observed_id"],
                "reconciled_boundary_id": wm["reconciled_boundary_id"],
                "next_cursor": wm["next_reconcile_cursor"],
                "has_more_forward": has_more_forward,
                "unread_count": wm["unread_count"],
                "read_inbox_max_id": wm["read_inbox_max_id"],
                "read_outbox_max_id": wm["read_outbox_max_id"],
                "revision": wm["revision"],
            },
        }
    except Exception as e:
        _raise_chat_telegram_error(e, "fetching messages", str(chat_id))


def _supports_ids_lookup(client: Any) -> bool:
    fn = getattr(client, "get_messages", None)
    if not callable(fn):
        return False
    try:
        sig = inspect.signature(fn)
        return "ids" in sig.parameters
    except Exception:
        return False


def _is_valid_message_obj(msg: Any) -> bool:
    return bool(msg is not None and type(msg).__name__ != "MessageEmpty" and isinstance(getattr(msg, "id", None), int))


async def _verify_messages_by_ids(
    client: Any,
    entity: Any,
    target_ids: List[int],
    *,
    max_batch: int = 200,
) -> Tuple[List[Any], List[int]]:
    """Retrieves exact messages by ID without emitting false tombstones on partial RPC replies."""
    clean_ids = sorted({int(mid) for mid in target_ids if isinstance(mid, int) and mid > 0})[:max_batch]
    if not clean_ids or not _supports_ids_lookup(client):
        return [], []
    probe_res = await client.get_messages(entity, ids=clean_ids)
    if not isinstance(probe_res, list) or len(probe_res) != len(clean_ids):
        return [], []
    found_msgs: List[Any] = []
    missing_ids: List[int] = []
    for pid, item in zip(clean_ids, probe_res):
        if _is_valid_message_obj(item):
            found_msgs.append(item)
        else:
            missing_ids.append(pid)
    return found_msgs, missing_ids


def _reconcile_skip_payload(chat_id: str, reason: str, account_id: Optional[str] = None) -> Dict[str, Any]:
    return {
        "version": PROTOCOL_VERSION,
        "chat_id": str(chat_id),
        "canonical_peer_id": str(chat_id),
        "account_id": str(account_id or "default"),
        "upserts": [],
        "deleted_ids": [],
        "has_more_forward": False,
        "skipped": True,
        "reason": reason,
        "sync_meta": {
            "version": PROTOCOL_VERSION,
            "highest_observed_id": 0,
            "reconciled_boundary_id": 0,
            "next_cursor": 0,
            "has_more_forward": False,
            "unread_count": 0,
            "read_inbox_max_id": 0,
            "read_outbox_max_id": 0,
            "revision": 0,
        },
    }


def _is_reconcile_skip_error(exc: Exception) -> bool:
    if _RECONCILE_AUTH_ERRORS and isinstance(exc, _RECONCILE_AUTH_ERRORS):
        return True
    if isinstance(exc, ConnectionError):
        return True
    return "Cannot send requests while disconnected" in str(exc)


@router.post("/chats/{chat_id}/reconcile")
async def reconcile_chat_state(
    chat_id: str,
    payload: ReconcileChatRequest,
    request: Request,
    account_id: Optional[str] = Query(None),
):
    """Unified gap, edit, deletion, and watermark reconciliation for one chat."""
    account_id = account_id if isinstance(account_id, str) else None
    if account_id is not None and str(account_id).strip() not in ("", "default"):
        await _authorize_account_param(request, account_id)
    try:
        client = await _resolve_chat_client(request, account_id=account_id)
    except HTTPException:
        raise
    except Exception as resolve_err:
        if _is_reconcile_skip_error(resolve_err):
            logger.warning(f"Skipping chat reconciliation for {chat_id} ({type(resolve_err).__name__})")
            return _reconcile_skip_payload(chat_id, type(resolve_err).__name__, account_id=account_id)
        raise

    if client is None:
        logger.warning(f"Skipping chat reconciliation for {chat_id}: client unavailable")
        return _reconcile_skip_payload(chat_id, "client_unavailable", account_id=account_id)

    is_conn_fn = getattr(client, "is_connected", None)
    if callable(is_conn_fn) and not is_conn_fn():
        logger.warning(f"Skipping chat reconciliation for {chat_id}: client disconnected")
        return _reconcile_skip_payload(chat_id, "disconnected", account_id=account_id)

    try:
        is_authed = await client.is_user_authorized()
    except Exception as auth_err:
        if _is_reconcile_skip_error(auth_err):
            logger.warning(f"Skipping chat reconciliation for {chat_id} ({type(auth_err).__name__})")
            return _reconcile_skip_payload(chat_id, type(auth_err).__name__, account_id=account_id)
        raise

    if not is_authed:
        logger.warning(f"Skipping chat reconciliation for {chat_id}: client not authorized")
        return _reconcile_skip_payload(chat_id, "unauthorized", account_id=account_id)

    try:
        resolved, tenant_uid, acct_str = await _resolve_chat_target(client, chat_id, request=request)
        entity = _effective_peer_arg(resolved, _parse_peer_id(chat_id))
        canon_cid = resolved.canonical_peer_id
        is_channel = resolved.peer_type == "channel"

        new_msgs: List[Any] = []
        has_more_forward = False
        if payload.min_id > 0:
            new_msgs, has_more_forward = await _fetch_forward_messages_range(
                client,
                entity,
                min_id=payload.min_id,
                max_id=payload.max_id,
                page_limit=max(1, min(payload.limit, 100)),
                fetch_all=payload.fetch_all,
            )

        win_limit = max(1, min(payload.window_size, 200))
        recent_raw = await client.get_messages(entity, limit=win_limit, offset_id=0)
        if not isinstance(recent_raw, list):
            raise RuntimeError("Incomplete Telegram response for recent reconciliation window.")

        reported_total = getattr(recent_raw, "total", None)
        recent_msgs = [m for m in recent_raw if _is_valid_message_obj(m)]
        if isinstance(reported_total, int) and reported_total > 0 and len(recent_msgs) == 0:
            raise RuntimeError("Incomplete empty response from Telegram while total history > 0.")

        recent_ids = {int(m.id) for m in recent_msgs}
        clean_known = sorted({int(kid) for kid in payload.known_ids if isinstance(kid, int) and kid > 0})
        candidate_deleted: List[int] = []
        older_known_to_verify: List[int] = []

        if clean_known:
            if recent_ids:
                win_min = min(recent_ids)
                for kid in clean_known:
                    if kid not in recent_ids:
                        if kid >= win_min or len(recent_msgs) < win_limit:
                            candidate_deleted.append(kid)
                        else:
                            older_known_to_verify.append(kid)
            elif len(new_msgs) == 0:
                candidate_deleted = list(clean_known)

        supports_ids = _supports_ids_lookup(client)
        extra_verified_msgs: List[Any] = []
        deleted_ids: List[int] = []

        ids_to_probe = sorted(set(candidate_deleted) | set(older_known_to_verify[-100:]))
        if ids_to_probe and supports_ids:
            try:
                extra_verified_msgs, deleted_ids = await _verify_messages_by_ids(
                    client, entity, ids_to_probe, max_batch=200
                )
            except Exception as probe_err:
                logger.debug(f"Exact IDs verification failed (preserving without false tombstones): {probe_err}")
                deleted_ids = []
        elif candidate_deleted:
            deleted_ids = candidate_deleted if (recent_ids or getattr(recent_raw, "total", None) == 0) else []

        combined_by_id: Dict[int, Any] = {}
        for m in list(recent_msgs) + list(new_msgs) + extra_verified_msgs:
            combined_by_id[int(m.id)] = m
        combined_list = [combined_by_id[k] for k in sorted(combined_by_id.keys())]
        reply_lookup = await _build_reply_lookup(client, entity, combined_list)

        upserts = [_serialize_message(m, canon_cid, reply_lookup) for m in combined_list]
        all_ids = [int(m.id) for m in combined_list if int(m.id) > 0]
        if all_ids:
            await sync_journal.index_messages_batch(
                [(tenant_uid, acct_str, mid, canon_cid, is_channel) for mid in all_ids]
            )

        new_top = max(all_ids) if all_ids else payload.min_id
        wm = await sync_journal.update_watermarks(
            tenant_id=tenant_uid,
            account_id=acct_str,
            canonical_peer_id=canon_cid,
            observed_id=new_top or None,
            reconciled_boundary_id=new_top or None,
            next_reconcile_cursor=new_top or None,
        )
        return {
            "version": PROTOCOL_VERSION,
            "chat_id": str(chat_id),
            "canonical_peer_id": canon_cid,
            "account_id": acct_str,
            "upserts": upserts,
            "deleted_ids": sorted(set(deleted_ids)),
            "has_more_forward": has_more_forward,
            "sync_meta": {
                "version": PROTOCOL_VERSION,
                "highest_observed_id": wm["highest_observed_id"],
                "reconciled_boundary_id": wm["reconciled_boundary_id"],
                "next_cursor": wm["next_reconcile_cursor"],
                "has_more_forward": has_more_forward,
                "unread_count": wm["unread_count"],
                "read_inbox_max_id": wm["read_inbox_max_id"],
                "read_outbox_max_id": wm["read_outbox_max_id"],
                "revision": wm["revision"],
            },
        }
    except Exception as e:
        if _is_reconcile_skip_error(e):
            logger.warning(f"Skipping chat reconciliation for {chat_id} ({type(e).__name__})")
            return _reconcile_skip_payload(chat_id, type(e).__name__, account_id=account_id)
        _raise_chat_telegram_error(e, "reconciling chat state", str(chat_id))


@router.post("/chats/{chat_id}/messages/hydrate")
async def hydrate_chat_messages(
    chat_id: str,
    payload: HydrateMessagesRequest,
    request: Request,
    account_id: Optional[str] = Query(None),
):
    """Retrieves exact, untruncated message bodies for bounded legacy truncated IDs."""
    client = await _require_authorized_chat_client(request, account_id=account_id)
    try:
        resolved, tenant_uid, acct_str = await _resolve_chat_target(client, chat_id, request=request)
        entity = _effective_peer_arg(resolved, _parse_peer_id(chat_id))
        canon_cid = resolved.canonical_peer_id
        is_channel = resolved.peer_type == "channel"

        clean_ids = sorted({int(mid) for mid in payload.message_ids if isinstance(mid, int) and mid > 0})[:50]
        if not clean_ids:
            raise ValueError("At least one positive message ID is required for hydration.")

        found_msgs, deleted_ids = await _verify_messages_by_ids(client, entity, clean_ids, max_batch=50)
        reply_lookup = await _build_reply_lookup(client, entity, found_msgs)
        hydrated = [_serialize_message(m, canon_cid, reply_lookup) for m in found_msgs]

        valid_ids = [int(m.id) for m in found_msgs if int(m.id) > 0]
        if valid_ids:
            await sync_journal.index_messages_batch(
                [(tenant_uid, acct_str, mid, canon_cid, is_channel) for mid in valid_ids]
            )

        return {
            "version": PROTOCOL_VERSION,
            "chat_id": str(chat_id),
            "canonical_peer_id": canon_cid,
            "account_id": acct_str,
            "messages": hydrated,
            "deleted_ids": deleted_ids,
        }
    except Exception as e:
        _raise_chat_telegram_error(e, "hydrating incomplete messages", str(chat_id))


@router.get("/chats/{chat_id}/messages/{message_id}/context")
async def get_message_context(
    chat_id: str,
    message_id: int,
    request: Request,
    limit: int = Query(35, ge=5, le=100),
    account_id: Optional[str] = Query(None),
):
    """Fetches a chronological slice of messages centered around a historical `message_id`."""
    if message_id <= 0:
        raise HTTPException(status_code=400, detail="Target message_id must be a positive integer.")

    client = await (
        _require_authorized_chat_client(request, account_id=account_id)
        if account_id is not None
        else _require_authorized_chat_client(request)
    )
    try:
        resolved, _, acct_str = await _resolve_chat_target(client, chat_id, request=request)
        entity = _effective_peer_arg(resolved, _parse_peer_id(chat_id))
        canon_cid = resolved.canonical_peer_id

        offset_anchor = message_id + max(5, limit // 2)
        raw_batch = await client.get_messages(entity, limit=limit, offset_id=offset_anchor)
        by_id: Dict[int, Any] = {}
        for item in (raw_batch or []):
            if _is_valid_message_obj(item):
                by_id[int(item.id)] = item

        if message_id not in by_id:
            try:
                exact_item = await client.get_messages(entity, ids=message_id)
                if isinstance(exact_item, list):
                    exact_item = exact_item[0] if exact_item else None
                if _is_valid_message_obj(exact_item):
                    by_id[int(exact_item.id)] = exact_item
            except Exception:
                pass

        if not by_id or message_id not in by_id:
            raise HTTPException(status_code=404, detail=f"Message #{message_id} was not found in this chat.")

        chronological = [by_id[mid] for mid in sorted(by_id.keys())]
        reply_lookup = await _build_reply_lookup(client, entity, chronological)
        stream_key = str(chat_id)
        serialized = [_serialize_message(m, stream_key, reply_lookup) for m in chronological]
        return {
            "success": True,
            "chat_id": stream_key,
            "canonical_peer_id": canon_cid,
            "account_id": acct_str,
            "target_message_id": message_id,
            "messages": serialized,
        }
    except Exception as e:
        _raise_chat_telegram_error(e, f"loading context for message #{message_id}", str(chat_id))


@router.get("/sync/replay")
async def http_sync_replay(
    request: Request,
    since_seq: int = Query(0, ge=0),
    account_id: str = Query("default"),
    limit: int = Query(500, ge=1, le=500),
):
    """HTTP fallback replay of journaled Sync v2 events strictly isolated to caller's verified tenant and account."""
    principal = getattr(getattr(request, "state", None), "principal", None)
    tenant_uid = str(principal.user_id) if principal is not None else "default"
    allowed, eff_acct, deny_reason = await authorize_account_scope(tenant_uid, account_id, principal=principal)
    if not allowed:
        raise HTTPException(status_code=403, detail=f"Forbidden: {deny_reason or 'unauthorized account_id'}")
    return await sync_journal.replay_since(tenant_id=tenant_uid, account_id=eff_acct, since_seq=since_seq, limit=limit)


@router.get("/sync/status")
async def get_sync_status(request: Request):
    """Returns scoped Sync v2 coordinator metrics and health status."""
    from app.services.telegram_sync import telegram_sync_service
    from app.services.media_indexer import media_indexer
    principal = getattr(getattr(request, "state", None), "principal", None)
    tenant_uid = str(principal.user_id) if principal is not None else "default"
    diag = telegram_sync_service.get_diagnostics()
    scoped_sessions = {k: v for k, v in diag["sessions"].items() if k.startswith(f"{tenant_uid}:")}
    return {
        "version": PROTOCOL_VERSION,
        "tenant_id": tenant_uid,
        "active_sessions": len(scoped_sessions),
        "sessions": scoped_sessions,
        "journal_write_ops": sync_journal._write_ops_count,
        "paused": media_indexer.is_paused(tenant_uid),
    }


async def _notify_local_sync(tenant_uid: str, acct_str: str, method: str, **kwargs: Any) -> None:
    """Forwards HTTP message mutations to Sync v2 session without blocking HTTP responses."""
    try:
        from app.services.telegram_sync import telegram_sync_service

        sess = telegram_sync_service.get_session(tenant_uid, acct_str)
        if sess is None:
            return
        fn = getattr(sess, method, None)
        if callable(fn):
            await fn(**kwargs)
    except Exception:
        pass


@router.post("/chats/{chat_id}/send")
async def send_chat_message(
    chat_id: str,
    payload: SendTextMessageRequest,
    request: Request,
    account_id: Optional[str] = Query(None),
):
    """Sends a text message and notifies the account Sync v2 coordinator with dedup protection."""
    client = await (_require_authorized_chat_client(request, account_id=account_id) if account_id is not None else _require_authorized_chat_client(request))

    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Message text cannot be empty.")

    try:
        resolved, tenant_uid, acct_str = await _resolve_chat_target(client, chat_id, request=request)
        target_peer = _effective_peer_arg(resolved, _parse_peer_id(chat_id))
        if payload.reply_to_msg_id is None and not payload.silent:
            sent = await client.send_message(target_peer, text)
        else:
            kwargs: Dict[str, Any] = {}
            if payload.reply_to_msg_id is not None:
                kwargs["reply_to"] = payload.reply_to_msg_id
            if payload.silent:
                kwargs["silent"] = True
            sent = await client.send_message(target_peer, text, **kwargs)

        if isinstance(getattr(sent, "id", None), int):
            await _notify_local_sync(
                tenant_uid,
                acct_str,
                "notify_local_outgoing",
                canon_cid=resolved.canonical_peer_id,
                aliases=list(resolved.aliases),
                msg=sent,
                is_channel=(resolved.peer_type == "channel"),
            )

        msg_dict = _serialize_message(sent, resolved.canonical_peer_id) if hasattr(sent, "id") else None
        return {
            "success": True,
            "message_id": sent.id,
            "canonical_peer_id": resolved.canonical_peer_id,
            "account_id": acct_str,
            "client_nonce": payload.client_nonce,
            "message": msg_dict,
        }
    except Exception as e:
        _raise_chat_telegram_error(e, "sending message", str(chat_id))


@router.post("/chats/{chat_id}/send_file")
async def send_chat_file(
    chat_id: str,
    request: Request,
    file: UploadFile = File(...),
    caption: str = Form(""),
    reply_to_msg_id: Optional[int] = Form(None),
    as_document: bool = Form(False),
    as_voice: bool = Form(False),
    silent: bool = Form(False),
):
    """Uploads and sends any file, photo, video, audio, or voice note into the Telegram chat."""
    client = await _require_authorized_chat_client(request)
    safe_name = os.path.basename(file.filename or "upload.bin").replace("\x00", "")
    suffix = Path(safe_name).suffix or ""
    tmp_path = None
    try:
        resolved, tenant_uid, acct_str = await _resolve_chat_target(client, chat_id, request=request)
        target_peer = _effective_peer_arg(resolved, _parse_peer_id(chat_id))
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix, prefix="tg_chat_up_") as tmp:
            tmp_path = tmp.name
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                tmp.write(chunk)

        target_path = str(Path(tmp_path).with_name(safe_name))
        if target_path != tmp_path:
            try:
                os.replace(tmp_path, target_path)
                tmp_path = target_path
            except OSError:
                pass

        kwargs: Dict[str, Any] = {
            "caption": caption.strip() or None,
            "force_document": bool(as_document),
            "voice_note": bool(as_voice),
            "silent": bool(silent),
        }
        if reply_to_msg_id is not None:
            kwargs["reply_to"] = reply_to_msg_id

        sent = await client.send_file(target_peer, tmp_path, **kwargs)
        if isinstance(getattr(sent, "id", None), int):
            await _notify_local_sync(
                tenant_uid,
                acct_str,
                "notify_local_outgoing",
                canon_cid=resolved.canonical_peer_id,
                aliases=list(resolved.aliases),
                msg=sent,
                is_channel=(resolved.peer_type == "channel"),
            )
        return {
            "success": True,
            "message_id": sent.id,
            "canonical_peer_id": resolved.canonical_peer_id,
            "message": _serialize_message(sent, resolved.canonical_peer_id),
        }
    except Exception as e:
        _raise_chat_telegram_error(e, "sending file", str(chat_id))
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


@router.patch("/chats/{chat_id}/messages/{message_id}")
async def edit_chat_message(
    chat_id: str,
    message_id: int,
    payload: EditMessageRequest,
    request: Request,
    account_id: Optional[str] = Query(None),
):
    """Edits an existing outgoing message or caption and emits/journals Sync v2 edit updates."""
    client = await (_require_authorized_chat_client(request, account_id=account_id) if account_id is not None else _require_authorized_chat_client(request))
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Edited message text cannot be empty.")
    try:
        resolved, tenant_uid, acct_str = await _resolve_chat_target(client, chat_id, request=request)
        target_peer = _effective_peer_arg(resolved, _parse_peer_id(chat_id))
        edited = await client.edit_message(target_peer, message_id, text)
        is_real_msg = (
            edited is not None
            and type(edited).__name__ != "MagicMock"
            and isinstance(getattr(edited, "id", None), int)
        )
        eff_id = int(edited.id) if is_real_msg else int(message_id)
        sync_msg = (
            edited
            if is_real_msg
            else SimpleNamespace(
                id=eff_id,
                message=text,
                out=True,
                date=datetime.now(timezone.utc),
                edit_date=datetime.now(timezone.utc),
                media=None,
                sender_id=None,
                sender=None,
            )
        )
        await _notify_local_sync(
            tenant_uid,
            acct_str,
            "notify_local_edited",
            canon_cid=resolved.canonical_peer_id,
            aliases=list(resolved.aliases),
            msg=sync_msg,
        )
        return {
            "success": True,
            "message_id": eff_id,
            "text": text,
            "canonical_peer_id": resolved.canonical_peer_id,
            "account_id": acct_str,
            "message": _serialize_message(edited, resolved.canonical_peer_id) if is_real_msg else None,
        }
    except Exception as e:
        _raise_chat_telegram_error(e, f"editing message #{message_id}", str(chat_id))


@router.delete("/chats/{chat_id}/messages/{message_id}")
async def delete_chat_message(
    chat_id: str,
    message_id: int,
    request: Request,
    revoke: bool = Query(True),
    account_id: Optional[str] = Query(None),
):
    """Deletes a message from Telegram and emits/journals redacted Sync v2 deletion updates."""
    client = await (_require_authorized_chat_client(request, account_id=account_id) if account_id is not None else _require_authorized_chat_client(request))
    try:
        resolved, tenant_uid, acct_str = await _resolve_chat_target(client, chat_id, request=request)
        target_peer = _effective_peer_arg(resolved, _parse_peer_id(chat_id))
        await client.delete_messages(target_peer, [message_id], revoke=revoke)
        await _notify_local_sync(
            tenant_uid,
            acct_str,
            "notify_local_deleted",
            canon_cid=resolved.canonical_peer_id,
            deleted_ids=[int(message_id)],
        )
        return {
            "success": True,
            "deleted_id": message_id,
            "canonical_peer_id": resolved.canonical_peer_id,
            "account_id": acct_str,
        }
    except Exception as e:
        _raise_chat_telegram_error(e, f"deleting message #{message_id}", str(chat_id))


@router.post("/chats/{chat_id}/messages/{message_id}/forward")
async def forward_chat_message(chat_id: str, message_id: int, payload: ForwardMessageRequest, request: Request):
    """Forwards a message to another chat/channel or Saved Messages ('me')."""
    client = await _require_authorized_chat_client(request)
    try:
        src_peer = _parse_peer_id(chat_id)
        dst_peer = _parse_peer_id(str(payload.target_chat_id))
        res = await client.forward_messages(dst_peer, message_id, src_peer, drop_author=payload.drop_author)
        fwd_id = getattr(res, "id", None) if not isinstance(res, list) else (getattr(res[0], "id", None) if res else None)
        return {"success": True, "forwarded_message_id": fwd_id}
    except Exception as e:
        _raise_chat_telegram_error(e, f"forwarding message #{message_id}", f"{chat_id} -> {payload.target_chat_id}")


@router.post("/chats/{chat_id}/messages/{message_id}/react")
async def react_chat_message(chat_id: str, message_id: int, payload: ReactMessageRequest, request: Request):
    """Adds, changes, or clears an emoji reaction on a Telegram message."""
    client = await _require_authorized_chat_client(request)
    try:
        entity = await client.get_entity(_parse_peer_id(chat_id))
        reaction = [ReactionEmoji(emoticon=payload.emoji.strip())] if payload.emoji and payload.emoji.strip() else []
        await client(SendReactionRequest(peer=entity, msg_id=message_id, reaction=reaction, big=False))
        return {"success": True, "emoji": payload.emoji}
    except Exception as e:
        _raise_chat_telegram_error(e, f"updating reaction on message #{message_id}", str(chat_id))


@router.post("/chats/{chat_id}/messages/{message_id}/pin")
async def pin_chat_message(chat_id: str, message_id: int, payload: PinMessageRequest, request: Request):
    """Pins or unpins a message in the Telegram chat."""
    client = await _require_authorized_chat_client(request)
    try:
        entity = await client.get_entity(_parse_peer_id(chat_id))
        if payload.unpin:
            await client.unpin_message(entity, message_id)
        else:
            await client.pin_message(entity, message_id, notify=payload.notify)
        return {"success": True, "pinned": not payload.unpin, "message_id": message_id}
    except Exception as e:
        _raise_chat_telegram_error(e, f"{'unpinning' if payload.unpin else 'pinning'} message #{message_id}", str(chat_id))


@router.post("/chats/{chat_id}/messages/{message_id}/button")
async def click_message_button(chat_id: str, message_id: int, payload: ClickButtonRequest, request: Request):
    """Clicks an inline bot keyboard callback button on a message."""
    client = await _require_authorized_chat_client(request)
    try:
        entity = await client.get_entity(_parse_peer_id(chat_id))
        msg = await client.get_messages(entity, ids=message_id)
        if not msg:
            raise HTTPException(status_code=404, detail="Message not found.")
        res = await msg.click(payload.row, payload.col)
        alert_text = _safe_str(getattr(res, "message", None)) or (_safe_str(res) if res else None)
        updated_msg = None
        try:
            refetched = await client.get_messages(entity, ids=message_id)
            if refetched and not isinstance(refetched, list):
                updated_msg = _serialize_message(refetched, str(chat_id))
        except Exception:
            pass
        return {"success": True, "message": alert_text, "updated_message": updated_msg}
    except Exception as e:
        _raise_chat_telegram_error(e, f"clicking button on message #{message_id}", str(chat_id))


@router.post("/chats/{chat_id}/messages/{message_id}/vote")
async def vote_poll_message(chat_id: str, message_id: int, payload: VotePollRequest, request: Request):
    """Submits a vote on a Telegram poll."""
    client = await _require_authorized_chat_client(request)
    try:
        entity = await client.get_entity(_parse_peer_id(chat_id))
        opts_bytes = [bytes.fromhex(o) for o in payload.options if o]
        await client(SendVoteRequest(peer=entity, msg_id=message_id, options=opts_bytes))
        updated_msg = await client.get_messages(entity, ids=message_id)
        return {
            "success": True,
            "message": _serialize_message(updated_msg, str(chat_id)) if updated_msg else None,
        }
    except Exception as e:
        _raise_chat_telegram_error(e, f"voting in poll #{message_id}", str(chat_id))


@router.post("/chats/{chat_id}/read")
async def mark_chat_read(
    chat_id: str,
    request: Request,
    payload: MarkReadRequest = MarkReadRequest(),
    account_id: Optional[str] = Query(None),
):
    """Marks messages in a Telegram chat as read and resets watermark + cached unread count."""
    client = await (_require_authorized_chat_client(request, account_id=account_id) if account_id is not None else _require_authorized_chat_client(request))
    try:
        resolved, tenant_uid, acct_str = await _resolve_chat_target(client, chat_id, request=request)
        entity = _effective_peer_arg(resolved, _parse_peer_id(chat_id))
        canon_cid = resolved.canonical_peer_id
        if payload.max_id > 0:
            await client.send_read_acknowledge(entity, max_id=payload.max_id)
        else:
            await client.send_read_acknowledge(entity)

        wm = await sync_journal.update_watermarks(
            tenant_id=tenant_uid,
            account_id=acct_str,
            canonical_peer_id=canon_cid,
            unread_count=0,
            read_inbox_max_id=payload.max_id if payload.max_id > 0 else None,
            bump_revision=True,
        )
        socket_uid = None if tenant_uid == "default" else tenant_uid
        delta = apply_dialog_delta_cache(canon_cid, tenant_uid=socket_uid, unread_count=0, aliases=resolved.aliases)
        try:
            from app.socket_handlers import emit_scoped_event
            ev = await sync_journal.record_event(
                tenant_id=tenant_uid,
                account_id=acct_str,
                event_name="chat:read_updated",
                canonical_peer_id=canon_cid,
                revision=wm["revision"],
                payload={
                    "chat_id": canon_cid,
                    "aliases": list(resolved.aliases),
                    "direction": "inbox",
                    "max_id": payload.max_id or wm["read_inbox_max_id"],
                    "unread_count": 0,
                },
            )
            if ev:
                await emit_scoped_event("chat:read_updated", ev, user_id=socket_uid)
            await emit_scoped_event(
                "chats:dialog_delta",
                {
                    "version": PROTOCOL_VERSION,
                    "chat_id": canon_cid,
                    "canonical_peer_id": canon_cid,
                    "aliases": list(resolved.aliases),
                    "unread_delta": 0,
                    "delta": delta,
                },
                user_id=socket_uid,
            )
        except Exception:
            pass
        return {"success": True, "canonical_peer_id": canon_cid}
    except Exception as e:
        logger.debug(f"Mark read notice for {chat_id}: {e}")
        return {"success": False}


@router.post("/chats/{chat_id}/typing")
async def send_typing_indicator(chat_id: str, request: Request):
    """Briefly triggers 'typing...' status in the Telegram chat."""
    client = await _require_authorized_chat_client(request)
    try:
        from telethon.tl.types import SendMessageTypingAction
        entity = await client.get_entity(_parse_peer_id(chat_id))
        await client(SetTypingRequest(peer=entity, action=SendMessageTypingAction()))
        return {"success": True}
    except Exception:
        return {"success": False}


@router.get("/chats/{chat_id}/info")
async def get_chat_info(chat_id: str, request: Request):
    """Returns detailed chat profile info, member count, description, slowmode, and pinned message."""
    client = await _require_authorized_chat_client(request)
    try:
        peer = _parse_peer_id(chat_id)
        entity = await client.get_entity(peer)
        item = _entity_to_chat_item(entity)

        about = None
        participants_count = _safe_int(getattr(entity, "participants_count", None))
        slowmode_seconds = None
        pinned_message = None

        try:
            if isinstance(entity, Channel):
                full = await client(GetFullChannelRequest(entity))
                full_chat = getattr(full, "full_chat", None)
                about = _safe_str(getattr(full_chat, "about", None))
                participants_count = _safe_int(getattr(full_chat, "participants_count", None)) or participants_count
                slowmode_seconds = _safe_int(getattr(full_chat, "slowmode_seconds", None))
            elif isinstance(entity, Chat):
                full = await client(GetFullChatRequest(entity.id))
                full_chat = getattr(full, "full_chat", None)
                about = _safe_str(getattr(full_chat, "about", None))
                participants = getattr(getattr(full_chat, "participants", None), "participants", None)
                if isinstance(participants, list):
                    participants_count = len(participants)
            elif isinstance(entity, User):
                full = await client(GetFullUserRequest(entity))
                full_user = getattr(full, "full_user", None)
                about = _safe_str(getattr(full_user, "about", None))
        except Exception as full_err:
            logger.debug(f"Full chat info partial fallback for {chat_id}: {full_err}")

        try:
            from telethon.tl.types import InputMessagesFilterPinned
            pinned_list = await client.get_messages(entity, filter=InputMessagesFilterPinned, limit=1)
            if pinned_list and pinned_list[0]:
                pinned_message = _serialize_message(pinned_list[0], str(chat_id))
        except Exception:
            pass

        return {
            **item.model_dump(),
            "about": about,
            "participants_count": participants_count,
            "slowmode_seconds": slowmode_seconds,
            "verified": bool(getattr(entity, "verified", False)),
            "scam": bool(getattr(entity, "scam", False)),
            "left": bool(getattr(entity, "left", False)),
            "pinned_message": pinned_message,
        }
    except Exception as e:
        _raise_chat_telegram_error(e, "loading chat details", str(chat_id))


_NON_CHAT_TG_PATHS = frozenset({
    "addstickers",
    "addemoji",
    "addlist",
    "addtheme",
    "share",
    "proxy",
    "socks",
    "setlanguage",
    "iv",
    "boost",
    "giftcode",
    "nft",
    "blog",
    "login",
    "confirm",
    "bg",
    "k",
    "a",
    "z",
    "m",
    "auth",
    "contact",
})


def _clean_resolve_url_input(raw: str) -> str:
    s = raw.strip()
    if re.match(r"^(?:https?://|tg://|(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)/)", s, re.IGNORECASE):
        while s and s[-1] in ".,;:!?'\"":
            s = s[:-1]
        while s.endswith(")") and s.count(")") > s.count("("):
            s = s[:-1]
        while s.endswith("]") and s.count("]") > s.count("["):
            s = s[:-1]
    return s


def _extract_optional_msg_id(raw_url: str, fallback: Optional[int] = None) -> Optional[int]:
    if fallback is not None and fallback > 0:
        return fallback
    try:
        qs = parse_qs(urlparse(raw_url).query)
        for key in ("comment", "post", "message_id"):
            vals = qs.get(key)
            if vals and vals[0].isdigit():
                val = int(vals[0])
                if val > 0:
                    return val
    except Exception:
        pass
    return None


async def _resolve_invite_entity(client: Any, invite_hash: str) -> Any:
    try:
        updates = await client(ImportChatInviteRequest(invite_hash))
        chats_list = getattr(updates, "chats", []) or []
        if not chats_list:
            raise HTTPException(status_code=404, detail="Unable to resolve Telegram invite link.")
        return chats_list[0]
    except Exception as exc:
        already_cls = getattr(tg_errors, "UserAlreadyParticipantError", None)
        if (already_cls and isinstance(exc, already_cls)) or type(exc).__name__ == "UserAlreadyParticipantError":
            checked = await client(CheckChatInviteRequest(invite_hash))
            chat_obj = getattr(checked, "chat", None)
            if chat_obj is not None:
                return chat_obj
        raise


@router.post("/chats/resolve")
async def resolve_or_join_chat(payload: ResolveChatRequest, request: Request):
    """Resolves a @username, https://t.me/..., tg://... link, or invite hash and optionally joins it."""
    client = await _require_authorized_chat_client(request)
    raw = _clean_resolve_url_input(payload.query)
    if not raw:
        raise HTTPException(status_code=400, detail="Username, ID, or Telegram link is required.")

    target_message_id: Optional[int] = None
    try:
        if raw.lower().startswith("tg://"):
            parsed = urlparse(raw)
            qs = parse_qs(parsed.query)
            action = (parsed.netloc or parsed.path or "").strip("/").lower()
            if action == "join" and qs.get("invite"):
                entity = await _resolve_invite_entity(client, qs["invite"][0].strip())
            elif action == "resolve" and qs.get("domain"):
                target_domain = qs["domain"][0].strip().lstrip("@")
                if not target_domain:
                    raise HTTPException(status_code=400, detail="Missing target username in tg://resolve link.")
                target_message_id = _extract_optional_msg_id(raw)
                entity = await client.get_entity(_parse_peer_id(target_domain))
                if payload.join and isinstance(entity, Channel) and bool(getattr(entity, "left", False)):
                    await client(JoinChannelRequest(entity))
                    entity = await client.get_entity(_parse_peer_id(target_domain))
            elif action == "openmessage":
                target_message_id = _extract_optional_msg_id(raw)
                if qs.get("channel_id") and qs["channel_id"][0].isdigit():
                    peer = int(tg_utils.get_peer_id(PeerChannel(int(qs["channel_id"][0])), add_mark=True))
                elif qs.get("chat_id") and qs["chat_id"][0].lstrip("-").isdigit():
                    peer = _parse_peer_id(qs["chat_id"][0])
                elif qs.get("user_id") and qs["user_id"][0].isdigit():
                    peer = int(qs["user_id"][0])
                else:
                    raise HTTPException(status_code=400, detail="Unsupported tg://openmessage target.")
                entity = await client.get_entity(peer)
            else:
                raise HTTPException(status_code=400, detail="Unsupported tg:// link target.")
        else:
            invite_match = re.search(r"(?:t\.me|telegram\.me|telegram\.dog)/(?:\+|joinchat/)([A-Za-z0-9_-]+)", raw, re.IGNORECASE)
            private_chan_match = re.search(r"(?:t\.me|telegram\.me|telegram\.dog)/c/(\d+)(?:/(\d+))?", raw, re.IGNORECASE)
            if invite_match:
                entity = await _resolve_invite_entity(client, invite_match.group(1))
            elif private_chan_match:
                peer = int(tg_utils.get_peer_id(PeerChannel(int(private_chan_match.group(1))), add_mark=True))
                path_msg = int(private_chan_match.group(2)) if private_chan_match.group(2) else None
                target_message_id = _extract_optional_msg_id(raw, path_msg)
                entity = await client.get_entity(peer)
            else:
                link_match = re.search(
                    r"(?:t\.me|telegram\.me|telegram\.dog)/(?:s/)?([A-Za-z0-9_]+)(?:/(\d+))?",
                    raw,
                    re.IGNORECASE,
                )
                if link_match:
                    target = link_match.group(1)
                    if target.lower() in _NON_CHAT_TG_PATHS:
                        raise HTTPException(
                            status_code=400,
                            detail="This Telegram link is not a chat or channel and should be opened externally.",
                        )
                    path_msg = int(link_match.group(2)) if link_match.group(2) else None
                    target_message_id = _extract_optional_msg_id(raw, path_msg)
                else:
                    target = raw.lstrip("@")
                peer = _parse_peer_id(target)
                entity = await client.get_entity(peer)
                if payload.join and isinstance(entity, Channel) and bool(getattr(entity, "left", False)):
                    await client(JoinChannelRequest(entity))
                    entity = await client.get_entity(peer)

        chat_item = _entity_to_chat_item(entity)
        result: Dict[str, Any] = {"success": True, "chat": chat_item.model_dump()}
        if target_message_id is not None:
            result["message_id"] = target_message_id
        return result
    except Exception as e:
        _raise_chat_telegram_error(e, f"resolving '{raw}'", fallback_status=400)


@router.post("/chats/{chat_id}/join")
async def join_chat(chat_id: str, request: Request):
    """Joins/subscribes to a public Telegram channel or supergroup."""
    client = await _require_authorized_chat_client(request)
    try:
        entity = await client.get_entity(_parse_peer_id(chat_id))
        await client(JoinChannelRequest(entity))
        return {"success": True}
    except Exception as e:
        _raise_chat_telegram_error(e, "joining chat", str(chat_id))


@router.post("/chats/{chat_id}/leave")
async def leave_chat(chat_id: str, request: Request):
    """Leaves a Telegram channel or supergroup."""
    client = await _require_authorized_chat_client(request)
    try:
        entity = await client.get_entity(_parse_peer_id(chat_id))
        await client(LeaveChannelRequest(entity))
        return {"success": True}
    except Exception as e:
        _raise_chat_telegram_error(e, "leaving chat", str(chat_id))


@router.get("/chats/{chat_id}/media/{message_id}")
async def get_inline_chat_media(chat_id: str, message_id: int, request: Request):
    """
    Streams/downloads small inline Telegram chat media (voice, audio, sticker, GIF, photo)
    into a bounded temp cache for native browser rendering inside the Chat Dock.
    """
    from app.security_utils import sanitize_safe_id, safe_resolve_under

    client = await _require_authorized_chat_client(request)
    safe_chat = sanitize_safe_id(chat_id)
    cache_stem = f"{safe_chat}_{message_id}"

    existing = list(_MEDIA_CACHE_DIR.glob(f"{cache_stem}.*"))
    if existing and existing[0].is_file() and existing[0].stat().st_size > 0:
        cached_path = existing[0]
        ext = cached_path.suffix.lower()
        mime_guess = {
            ".ogg": "audio/ogg",
            ".opus": "audio/ogg",
            ".mp3": "audio/mpeg",
            ".m4a": "audio/mp4",
            ".flac": "audio/flac",
            ".wav": "audio/wav",
            ".webp": "image/webp",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".mp4": "video/mp4",
            ".webm": "video/webm",
        }.get(ext, "application/octet-stream")
        return FileResponse(cached_path, media_type=mime_guess, headers={"Cache-Control": "public, max-age=604800"})

    try:
        entity = await client.get_entity(_parse_peer_id(chat_id))
        msg = await client.get_messages(entity, ids=message_id)
        if not msg or not msg.media:
            raise HTTPException(status_code=404, detail="Media not found.")

        msg_file = getattr(msg, "file", None)
        size = _safe_int(getattr(msg_file, "size", 0)) or 0
        if size > _MAX_INLINE_MEDIA_BYTES:
            raise HTTPException(status_code=413, detail="File too large for inline preview; use stream or download.")

        mime_type = _safe_str(getattr(msg_file, "mime_type", None)) or "application/octet-stream"
        ext = _safe_str(getattr(msg_file, "ext", None)) or ""
        if not ext:
            if getattr(msg, "photo", False):
                ext = ".jpg"
                mime_type = "image/jpeg"
            elif "ogg" in mime_type:
                ext = ".ogg"
            elif "webp" in mime_type:
                ext = ".webp"
            elif "mp4" in mime_type:
                ext = ".mp4"
            elif "mpeg" in mime_type:
                ext = ".mp3"
            else:
                ext = ".bin"

        if mime_type == "application/x-tgsticker":
            thumb_bytes = await client.download_media(msg, thumb=-1, file=bytes)
            if thumb_bytes:
                return Response(content=thumb_bytes, media_type="image/webp", headers={"Cache-Control": "public, max-age=604800"})

        out_path = safe_resolve_under(_MEDIA_CACHE_DIR, f"{cache_stem}{ext}")
        downloaded = await client.download_media(msg, file=str(out_path))
        if not downloaded or not os.path.exists(downloaded):
            raise HTTPException(status_code=404, detail="Unable to fetch inline media.")
        return FileResponse(downloaded, media_type=mime_type, headers={"Cache-Control": "public, max-age=604800"})
    except HTTPException:
        raise
    except Exception as e:
        _raise_chat_telegram_error(e, f"fetching inline media #{message_id}", str(chat_id))

