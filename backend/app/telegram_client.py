from __future__ import annotations

import copy
import sys
import time
import asyncio
import logging
import os
import struct
from typing import Optional, Dict, Any, Set, Tuple, Union
from pathlib import Path
from telethon import TelegramClient
from telethon.sessions import StringSession, SQLiteSession
from telethon.errors import (
    SessionPasswordNeededError
)
import app.config as _app_config
from app.config import (
    API_ID,
    API_HASH,
    BOT_TOKEN,
    SESSION_DIR,
    SESSION_FILE_PATH,
    update_session_string_in_env,
    SESSION_FILE_PATH_2,
    update_secondary_session_string_in_env,
    open_resilient_sqlite_session,
    _sqlite_session_has_auth_key,
)

SESSION_STRING = _app_config.SESSION_STRING
SESSION_STRING_2 = _app_config.SESSION_STRING_2
from app.services.app_settings_store import (
    save_session_string_to_sqlite,
    delete_session_sqlite_files,
)

update_session_string_2_in_env = update_secondary_session_string_in_env

import io
import base64
import secrets
import qrcode
import telethon.client.downloads as td
from telethon import events as tl_events, functions, errors, password as tg_password
from telethon.network import MTProtoSender
from telethon.tl import types as tl_types
from telethon.tl.alltlobjects import LAYER, tlobjects
from telethon.tl.types import User

class UserLayer228(User):
    CONSTRUCTOR_ID = 0xb1b8cc83
    SUBCLASS_OF_ID = 0x2da17977

    @classmethod
    def from_reader(cls, reader):
        flags = reader.read_int()
        _is_self = bool(flags & 1024)
        _contact = bool(flags & 2048)
        _mutual_contact = bool(flags & 4096)
        _deleted = bool(flags & 8192)
        _bot = bool(flags & 16384)
        _bot_chat_history = bool(flags & 32768)
        _bot_nochats = bool(flags & 65536)
        _verified = bool(flags & 131072)
        _restricted = bool(flags & 262144)
        _min = bool(flags & 1048576)
        _bot_inline_geo = bool(flags & 2097152)
        _support = bool(flags & 8388608)
        _scam = bool(flags & 16777216)
        _apply_min_photo = bool(flags & 33554432)
        _fake = bool(flags & 67108864)
        _bot_attach_menu = bool(flags & 134217728)
        _premium = bool(flags & 268435456)
        _attach_menu_enabled = bool(flags & 536870912)
        flags2 = reader.read_int()

        _bot_can_edit = bool(flags2 & 2)
        _close_friend = bool(flags2 & 4)
        _stories_hidden = bool(flags2 & 8)
        _stories_unavailable = bool(flags2 & 16)
        _contact_require_premium = bool(flags2 & 1024)
        _bot_business = bool(flags2 & 2048)
        _bot_has_main_app = bool(flags2 & 8192)
        _bot_forum_view = bool(flags2 & 65536)
        _bot_forum_can_manage_topics = bool(flags2 & 131072)
        _bot_can_manage_bots = bool(flags2 & 262144)
        _bot_guestchat = bool(flags2 & 524288)
        _bot_guard = bool(flags2 & 1048576)
        _id = reader.read_long()
        _access_hash = reader.read_long() if (flags & 1) else None
        _first_name = reader.tgread_string() if (flags & 2) else None
        _last_name = reader.tgread_string() if (flags & 4) else None
        _username = reader.tgread_string() if (flags & 8) else None
        _phone = reader.tgread_string() if (flags & 16) else None
        _photo = reader.tgread_object() if (flags & 32) else None
        _status = reader.tgread_object() if (flags & 64) else None
        _bot_info_version = reader.read_int() if (flags & 16384) else None
        if flags & 262144:
            reader.read_int()
            _restriction_reason = [reader.tgread_object() for _ in range(reader.read_int())]
        else:
            _restriction_reason = None
        _bot_inline_placeholder = reader.tgread_string() if (flags & 524288) else None
        _lang_code = reader.tgread_string() if (flags & 4194304) else None
        _emoji_status = reader.tgread_object() if (flags & 1073741824) else None
        if flags2 & 1:
            reader.read_int()
            _usernames = [reader.tgread_object() for _ in range(reader.read_int())]
        else:
            _usernames = None
        _stories_max_id = reader.tgread_object() if (flags2 & 32) else None
        _color = reader.tgread_object() if (flags2 & 256) else None
        _profile_color = reader.tgread_object() if (flags2 & 512) else None
        _bot_active_users = reader.read_int() if (flags2 & 4096) else None
        _bot_verification_icon = reader.read_long() if (flags2 & 16384) else None
        _send_paid_messages_stars = reader.read_long() if (flags2 & 32768) else None
        _linked_community_id = reader.read_long() if (flags2 & 2097152) else None

        u = cls(id=_id, is_self=_is_self, contact=_contact, mutual_contact=_mutual_contact, deleted=_deleted, bot=_bot, bot_chat_history=_bot_chat_history, bot_nochats=_bot_nochats, verified=_verified, restricted=_restricted, min=_min, bot_inline_geo=_bot_inline_geo, support=_support, scam=_scam, apply_min_photo=_apply_min_photo, fake=_fake, bot_attach_menu=_bot_attach_menu, premium=_premium, attach_menu_enabled=_attach_menu_enabled, bot_can_edit=_bot_can_edit, close_friend=_close_friend, stories_hidden=_stories_hidden, stories_unavailable=_stories_unavailable, contact_require_premium=_contact_require_premium, bot_business=_bot_business, bot_has_main_app=_bot_has_main_app, bot_forum_view=_bot_forum_view, bot_forum_can_manage_topics=_bot_forum_can_manage_topics, bot_can_manage_bots=_bot_can_manage_bots, bot_guestchat=_bot_guestchat, bot_guard=_bot_guard, access_hash=_access_hash, first_name=_first_name, last_name=_last_name, username=_username, phone=_phone, photo=_photo, status=_status, bot_info_version=_bot_info_version, restriction_reason=_restriction_reason, bot_inline_placeholder=_bot_inline_placeholder, lang_code=_lang_code, emoji_status=_emoji_status, usernames=_usernames, stories_max_id=_stories_max_id, color=_color, profile_color=_profile_color, bot_active_users=_bot_active_users, bot_verification_icon=_bot_verification_icon, send_paid_messages_stars=_send_paid_messages_stars)
        u.linked_community_id = _linked_community_id
        return u

tlobjects[0xb1b8cc83] = UserLayer228

logger = logging.getLogger("telegram_client")
logging.getLogger("telethon.network").setLevel(logging.ERROR)

SESSION_REVOKED_ERRORS = (
    getattr(errors, "AuthKeyDuplicatedError", Exception),
    getattr(errors, "AuthKeyUnregisteredError", Exception),
    getattr(errors, "SessionRevokedError", Exception),
    getattr(errors, "SessionExpiredError", Exception),
    getattr(errors, "UserDeactivatedBanError", Exception),
)

PERMANENT_REVOCATION_ERRORS = (
    getattr(errors, "AuthKeyDuplicatedError", Exception),
    getattr(errors, "AuthKeyUnregisteredError", Exception),
    getattr(errors, "UserDeactivatedBanError", Exception),
)


def _is_permanent_revocation(err: Exception) -> bool:
    """Returns True only when the error warrants wiping the stored session string."""
    return isinstance(err, PERMANENT_REVOCATION_ERRORS)


def _format_exc(err: BaseException) -> str:
    """Format an exception with its type name even when str(err) is empty (e.g. TimeoutError)."""
    msg = str(err).strip()
    return f"{type(err).__name__}: {msg}" if msg else type(err).__name__

def generate_qr_data_url(url: str) -> str:
    """Generates a high-contrast base64 Data URL PNG for a QR code."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"

td.MAX_CHUNK_SIZE = 1024 * 1024

_orig_direct_init = td._DirectDownloadIter._init

async def _custom_direct_init(self, *args, **kwargs):
    ret = await _orig_direct_init(self, *args, **kwargs)
    if hasattr(self, "_custom_sender") and self._custom_sender:
        self._sender = self._custom_sender
    return ret

td._DirectDownloadIter._init = _custom_direct_init

from telethon.network.connection.connection import Connection
from telethon.errors import InvalidChecksumError, InvalidBufferError

_TRANSPORT_429_BACKOFF_SECONDS = 1.0


def _extract_invalid_buffer_code(err: InvalidBufferError) -> Optional[int]:
    """Return the HTTP-equivalent code for InvalidBufferError, including 8-byte -429 frames."""
    code = getattr(err, "code", None)
    if code is not None:
        return code
    payload = getattr(err, "payload", None)
    # telegram sometimes sends a raw 8-byte -429 payload without setting err.code
    if isinstance(payload, (bytes, bytearray)) and len(payload) >= 4:
        try:
            raw_code = struct.unpack("<i", payload[:4])[0]
            if raw_code == -429:
                return 429
        except struct.error:
            pass
    return None


async def _safe_conn_recv_loop(self):
    """
    Patched _recv_loop that cleanly catches GeneratorExit under Python 3.12-3.14
    preventing 'RuntimeError: coroutine ignored GeneratorExit' and unclosed tasks on cancellation/GC,
    and disconnects cleanly (with backoff on HTTP 429 / -429) on InvalidBufferError.
    """
    try:
        while self._connected:
            try:
                data = await self._recv()
            except asyncio.CancelledError:
                break
            except (IOError, asyncio.IncompleteReadError) as e:
                self._log.warning('Server closed the connection: %s', e)
                await self._recv_queue.put((None, e))
                await self.disconnect()
            except InvalidChecksumError as e:
                self._log.warning('Server response had invalid checksum: %s', e)
                await self._recv_queue.put((None, e))
            except InvalidBufferError as e:
                code = _extract_invalid_buffer_code(e)
                if code == 429:
                    if getattr(e, "code", None) is None:
                        e.code = 429
                    backoff = _TRANSPORT_429_BACKOFF_SECONDS
                    self._log.warning(
                        'Server response had rate-limit buffer (HTTP 429): %s; disconnecting and backing off %.2fs',
                        e,
                        backoff,
                    )
                    await self._recv_queue.put((None, e))
                    await self.disconnect()
                    if backoff > 0:
                        try:
                            await asyncio.sleep(backoff)
                        except asyncio.CancelledError:
                            break
                    break
                self._log.warning('Server response had invalid buffer: %s', e)
                await self._recv_queue.put((None, e))
                await self.disconnect()
                break
            except Exception as e:
                self._log.exception('Unexpected exception in the receive loop')
                await self._recv_queue.put((None, e))
                await self.disconnect()
            else:
                await self._recv_queue.put((data, None))
    except GeneratorExit:
        self._connected = False
        if self._writer:
            try:
                self._writer.close()
            except Exception:
                pass
        return
    finally:
        if self._connected:
            try:
                await self.disconnect()
            except (GeneratorExit, asyncio.CancelledError, Exception):
                pass

Connection._recv_loop = _safe_conn_recv_loop

_orig_handle_gzip_packed = MTProtoSender._handle_gzip_packed

async def _safe_handle_gzip_packed(self, message):
    try:
        await _orig_handle_gzip_packed(self, message)
    except errors.TypeNotFoundError as e:
        self._log.info('Skipping unknown TLObject %08x in gzipped packet', e.invalid_constructor_id)

MTProtoSender._handle_gzip_packed = _safe_handle_gzip_packed

from telethon import helpers

async def _safe_conn_disconnect(self):
    """
    Safely disconnects without allowing _recv_task or _send_task to cancel/await itself,
    eliminating Python 3.12-3.14 'cannot reuse already awaited coroutine' errors on shutdown.
    """
    if not self._connected:
        return
    self._connected = False

    cur = asyncio.current_task()
    tasks_to_cancel = {}
    if self._send_task and self._send_task is not cur and not self._send_task.done():
        tasks_to_cancel["send_task"] = self._send_task
    if self._recv_task and self._recv_task is not cur and not self._recv_task.done():
        tasks_to_cancel["recv_task"] = self._recv_task

    if tasks_to_cancel:
        try:
            await helpers._cancel(self._log, **tasks_to_cancel)
        except Exception:
            pass

    if self._writer:
        try:
            self._writer.close()
        except Exception:
            pass
        if sys.version_info >= (3, 7):
            try:
                await asyncio.wait_for(self._writer.wait_closed(), timeout=5)
            except Exception:
                pass

Connection.disconnect = _safe_conn_disconnect

_ACTIVE_TELETHON_TASKS: set = set()

_orig_conn_connect = Connection.connect

async def _safe_conn_connect(self, *args, **kwargs):
    await _orig_conn_connect(self, *args, **kwargs)
    for attr in ("_send_task", "_recv_task"):
        task = getattr(self, attr, None)
        if task and isinstance(task, asyncio.Task):
            _ACTIVE_TELETHON_TASKS.add(task)
            task.add_done_callback(_ACTIVE_TELETHON_TASKS.discard)

Connection.connect = _safe_conn_connect

_orig_sender_connect = MTProtoSender.connect

async def _safe_sender_connect(self, *args, **kwargs):
    connection = args[0] if args else kwargs.get("connection")
    if connection is None:
        self._log.warning("Skipping MTProtoSender.connect because connection is None")
        return False
    ret = await _orig_sender_connect(self, *args, **kwargs)
    if getattr(self, "_connection", None) is None:
        self._log.warning(
            "MTProtoSender.connect completed with self._connection=None; skipping task registration"
        )
        return False
    for attr in ("_send_loop_handle", "_recv_loop_handle"):
        task = getattr(self, attr, None)
        if task and isinstance(task, asyncio.Task):
            _ACTIVE_TELETHON_TASKS.add(task)
            task.add_done_callback(_ACTIVE_TELETHON_TASKS.discard)
    return ret

MTProtoSender.connect = _safe_sender_connect


def _patched_iter_download(
    self, file, *, offset=0, stride=None, limit=None, chunk_size=None,
    request_size=td.MAX_CHUNK_SIZE, file_size=None, dc_id=None,
    msg_data=None, cdn_redirect=None
):
    info = td.utils._get_file_info(file)
    if info.dc_id is not None:
        dc_id = info.dc_id
    if file_size is None:
        file_size = info.size
    file_loc = info.location
    if chunk_size is None:
        chunk_size = request_size
    if limit is None and file_size is not None:
        limit = (file_size + chunk_size - 1) // chunk_size
    if stride is None:
        stride = chunk_size
    request_size -= request_size % td.MIN_CHUNK_SIZE
    if request_size < td.MIN_CHUNK_SIZE:
        request_size = td.MIN_CHUNK_SIZE
    elif request_size > td.MAX_CHUNK_SIZE:
        request_size = td.MAX_CHUNK_SIZE

    if chunk_size == request_size and offset % td.MIN_CHUNK_SIZE == 0 and stride % td.MIN_CHUNK_SIZE == 0:
        cls = td._DirectDownloadIter
    else:
        cls = td._GenericDownloadIter

    return cls(
        self, limit, file=file_loc, dc_id=dc_id, offset=offset,
        stride=stride, chunk_size=chunk_size, request_size=request_size,
        file_size=file_size, msg_data=msg_data, cdn_redirect=cdn_redirect
    )

td.DownloadMethods._iter_download = _patched_iter_download

class DuplicateAccountError(ValueError):
    """Raised when attempting to link a Telegram account already logged in under another slot."""
    pass


class SessionExpiredAuthError(RuntimeError):
    """Raised when a pending Telegram QR/OTP/2FA auth session expired or lost its server auth key."""
    pass


MAX_TURBO_ACCOUNTS = 3


class TelegramClientManager:
    _instance: Optional["TelegramClientManager"] = None
    _client: Optional[TelegramClient] = None
    _secondary_client: Optional[TelegramClient] = None
    _secondary_auth_client: Optional[TelegramClient] = None
    _extra_clients: Dict[int, TelegramClient] = {}
    _cached_extra_me: Dict[int, dict] = {}
    _extra_locks: Dict[int, asyncio.Lock] = {}
    _lock = asyncio.Lock()
    _secondary_lock = asyncio.Lock()
    _turbo_add_lock = asyncio.Lock()
    _is_ready = False
    _is_secondary_ready = False
    _cached_me: Optional[dict] = None
    _cached_secondary_me: Optional[dict] = None

    _qr_login: Optional[Any] = None
    _qr_wait_task: Optional[asyncio.Task] = None
    _qr_status: Dict[str, Any] = {"status": "idle"}
    _qr_expires_at: float = 0.0

    _secondary_qr_login: Optional[Any] = None
    _secondary_qr_wait_task: Optional[asyncio.Task] = None
    _secondary_qr_status: Dict[str, Any] = {"status": "idle"}
    _secondary_qr_expires_at: float = 0.0

    _turbo_auth_client: Optional[TelegramClient] = None
    _turbo_auth_slot: Optional[int] = None
    _turbo_qr_login: Optional[Any] = None
    _turbo_qr_wait_task: Optional[asyncio.Task] = None
    _turbo_qr_status: Dict[str, Any] = {"status": "idle"}
    _turbo_qr_expires_at: float = 0.0

    _relay_channel_id: Optional[int] = None
    _relay_message_map: Dict[Tuple[str, int], int] = {}
    _relay_restricted_chats: Dict[str, float] = {}
    _relay_lock = asyncio.Lock()

    @staticmethod
    def _compute_qr_expiry(qr: Any, default_ttl: int = 30) -> Tuple[float, int]:
        """Compute `(expires_at_epoch, expires_in_seconds)` from a Telethon QRLogin object."""
        now = time.time()
        raw_exp = getattr(qr, "expires", None)
        exp_ts: Optional[float] = None
        if raw_exp is not None:
            if hasattr(raw_exp, "timestamp"):
                exp_ts = float(raw_exp.timestamp())
            elif isinstance(raw_exp, (int, float)):
                exp_ts = float(raw_exp)
        if exp_ts is None or exp_ts <= now:
            exp_ts = now + default_ttl
        return exp_ts, max(1, int(round(exp_ts - now)))

    @staticmethod
    def _enrich_qr_status(status: Dict[str, Any], expires_at: float) -> Dict[str, Any]:
        """Attach live countdown fields `expires_at` / `expires_in` for waiting or scanned QR states."""
        payload = dict(status)
        if payload.get("status") in ("waiting", "scanned") and expires_at > 0:
            payload["expires_at"] = expires_at
            payload["expires_in"] = max(0, int(round(expires_at - time.time())))
        return payload

    @classmethod
    def _attach_qr_scan_observer(cls, client: Any, status_attr: str, client_attr: str):
        """Listen for UpdateLoginToken so UI receives immediate 'scanned' feedback upon scan."""
        add_fn = getattr(client, "add_event_handler", None)
        if not client or not callable(add_fn) or asyncio.iscoroutinefunction(add_fn):
            return lambda: None

        event_type = getattr(tl_types, "UpdateLoginToken", None)
        if event_type is None:
            return lambda: None

        async def _on_login_token(_update):
            if getattr(cls, client_attr) is not client:
                return
            curr = dict(getattr(cls, status_attr, {}) or {})
            if curr.get("status") == "waiting":
                curr["status"] = "scanned"
                curr["message"] = "QR Code scanned! Verifying with Telegram..."
                setattr(cls, status_attr, curr)

        try:
            matcher = tl_events.Raw(event_type)
            client.add_event_handler(_on_login_token, matcher)
        except Exception:
            return lambda: None

        def _detach():
            try:
                client.remove_event_handler(_on_login_token, matcher)
            except Exception:
                pass

        return _detach

    @staticmethod
    def _auto_enable_multi_account_turbo() -> None:
        """Automatically turn on Multi-Account Turbo whenever an account logs in."""
        try:
            from app.config import set_multi_account_turbo
            set_multi_account_turbo(True)
        except Exception as exc:
            logger.debug(f"Auto-enable multi-account turbo skipped: {exc}")

    @staticmethod
    def _format_tg_profile(me: Any, fallback_name: str = "Telegram User") -> dict:
        full_name = f"{getattr(me, 'first_name', '') or ''} {getattr(me, 'last_name', '') or ''}".strip()
        raw_phone = getattr(me, "phone", None)
        masked_phone = None
        if raw_phone:
            raw_str = str(raw_phone)
            masked_phone = f"+{raw_str[:3]}******{raw_str[-4:]}" if len(raw_str) >= 7 else "***"
        return {
            "id": getattr(me, "id", None),
            "first_name": getattr(me, "first_name", ""),
            "last_name": getattr(me, "last_name", ""),
            "name": full_name or getattr(me, "username", None) or fallback_name,
            "username": getattr(me, "username", None),
            "phone": masked_phone,
            "is_bot": getattr(me, "bot", False),
            "is_premium": getattr(me, "premium", False),
        }

    @classmethod
    def _turbo_slot_path(cls, slot: int) -> Path:
        if slot == 2:
            return SESSION_FILE_PATH_2
        return SESSION_DIR / f"tg_suite_turbo_{slot}"

    @classmethod
    def _get_extra_lock(cls, slot: int) -> asyncio.Lock:
        lock = cls._extra_locks.get(slot)
        if lock is None:
            lock = asyncio.Lock()
            cls._extra_locks[slot] = lock
        return lock

    @classmethod
    def _load_persisted_extra_slots(cls) -> list[int]:
        slots: set[int] = set()
        try:
            from app.services.app_settings_store import get_setting
            saved = get_setting("MULTI_TURBO_EXTRA_SLOTS", default=None)
            if isinstance(saved, list):
                for s in saved:
                    try:
                        si = int(s)
                        if 3 <= si <= MAX_TURBO_ACCOUNTS:
                            slots.add(si)
                    except (TypeError, ValueError):
                        pass
        except Exception:
            pass
        try:
            for p in SESSION_DIR.glob("tg_suite_turbo_*.session"):
                stem = p.stem
                suffix = stem.replace("tg_suite_turbo_", "")
                if suffix.isdigit():
                    si = int(suffix)
                    if 3 <= si <= MAX_TURBO_ACCOUNTS:
                        slots.add(si)
        except Exception:
            pass
        return sorted(slots)

    @classmethod
    def _save_persisted_extra_slots(cls, slots: list[int]) -> None:
        clean = sorted({int(s) for s in slots if 3 <= int(s) <= MAX_TURBO_ACCOUNTS})
        try:
            from app.services.app_settings_store import set_setting
            set_setting("MULTI_TURBO_EXTRA_SLOTS", clean)
        except Exception as e:
            logger.warning(f"Failed to persist extra turbo slots in DB: {e}")

    @classmethod
    def sync_tier_limits(cls) -> None:
        from app.services.rate_governor import rate_governor
        primary_active = bool(cls._client and cls._is_ready)
        secondary_active = bool(cls._secondary_client and cls._is_secondary_ready and cls._cached_secondary_me)
        primary_prem = bool(cls._cached_me and cls._cached_me.get("is_premium"))
        secondary_prem = bool(cls._cached_secondary_me and cls._cached_secondary_me.get("is_premium"))

        extra_slots = sorted(cls._cached_extra_me.keys())
        extra_premiums = [bool(cls._cached_extra_me[s].get("is_premium")) for s in extra_slots]

        if primary_active and (secondary_active or extra_premiums):
            if secondary_active:
                rate_governor.configure_for_tier(
                    is_premium=primary_prem,
                    secondary_premium=secondary_prem,
                    extra_premiums=extra_premiums or None,
                )
            else:
                rate_governor.configure_for_tier(
                    is_premium=primary_prem,
                    secondary_premium=extra_premiums[0],
                    extra_premiums=extra_premiums[1:] or None,
                )
        elif primary_active:
            rate_governor.configure_for_tier(is_premium=primary_prem, secondary_premium=None)
        elif secondary_active and extra_premiums:
            rate_governor.configure_for_tier(
                is_premium=secondary_prem,
                secondary_premium=extra_premiums[0],
                extra_premiums=extra_premiums[1:] or None,
            )
        elif secondary_active:
            rate_governor.configure_for_tier(is_premium=secondary_prem, secondary_premium=None)
        elif extra_premiums:
            rate_governor.configure_for_tier(
                is_premium=extra_premiums[0],
                secondary_premium=extra_premiums[1] if len(extra_premiums) > 1 else None,
                extra_premiums=extra_premiums[2:] or None,
            )
        else:
            rate_governor.configure_for_tier(is_premium=False, secondary_premium=None)
        if sender_pool.max_per_dc != 32:
            sender_pool.set_max_senders(32)

    @staticmethod
    def _is_loop_mismatched(client, running_loop) -> bool:
        if client is None:
            return False
        if "loop" in getattr(client, "__dict__", {}):
            return getattr(client, "loop", None) is not running_loop
        client_loop = getattr(client, "loop", None)
        if isinstance(client_loop, asyncio.AbstractEventLoop):
            return client_loop is not running_loop
        return False

    _consecutive_db_locks: int = 0

    @classmethod
    def _record_db_lock_or_reset(cls, err: Optional[BaseException] = None) -> None:
        """Reset lock counter on healthy connect, or exit non-zero on repeated self-locks so systemd restarts."""
        if err is None:
            cls._consecutive_db_locks = 0
            return
        if "database is locked" not in str(err).lower():
            return
        cls._consecutive_db_locks += 1
        if (
            cls._consecutive_db_locks >= 3
            and os.getenv("TG_TEST_MODE", "").strip() != "1"
            and "pytest" not in sys.modules
        ):
            logger.error(
                "Fatal: Telethon session hit %d consecutive 'database is locked' errors; exiting for systemd auto-restart.",
                cls._consecutive_db_locks,
            )
            os._exit(75)

    @staticmethod
    def _secure_session_permissions():
        try:
            if SESSION_DIR.exists():
                os.chmod(SESSION_DIR, 0o700)
                for sf in SESSION_DIR.glob("*"):
                    if sf.is_file() and sf.name != ".gitkeep":
                        try:
                            os.chmod(sf, 0o600)
                        except Exception:
                            pass
        except Exception:
            pass

    @staticmethod
    async def _bounded_connect(client: Any, label: str, timeout: float = 15.0) -> None:
        """Connects a Telethon client with a hard timeout so connection_retries=None cannot stall callers forever."""
        is_test_env = bool(os.getenv("PYTEST_CURRENT_TEST")) or os.getenv("TG_TEST_MODE", "").lower() in ("1", "true", "yes")
        effective_timeout = min(timeout, 3.0) if is_test_env else timeout
        await asyncio.wait_for(client.connect(), timeout=effective_timeout)

    @staticmethod
    async def _close_client_safely(client: Any) -> None:
        """Gracefully disconnect a Telethon client and close its underlying SQLite session handle."""
        if client is None:
            return
        try:
            if hasattr(client, "is_connected") and client.is_connected():
                await client.disconnect()
        except Exception:
            pass
        sess = getattr(client, "session", None)
        if sess is not None and hasattr(sess, "close"):
            try:
                sess.close()
            except Exception:
                pass

    @classmethod
    def _persist_authorized_session(
        cls,
        client: Any,
        session_path: Optional[Path],
        slot: int = 1,
    ) -> Optional[str]:
        """
        Persist an authenticated client session cleanly to SQLite without colliding
        with an already-open SQLiteSession file handle.
        """
        if client is None:
            return None
        sess = getattr(client, "session", None)
        if sess is None:
            return None

        session_str = None
        try:
            session_str = StringSession.save(sess)
        except Exception:
            session_str = None

        if isinstance(sess, SQLiteSession):
            try:
                sess.save()
            except Exception as save_err:
                logger.debug(f"SQLite session flush notice for slot #{slot}: {save_err}")
            if slot == 1 and session_str:
                update_session_string_in_env(session_str, persist=False)
            elif slot == 2 and session_str:
                update_secondary_session_string_in_env(session_str, persist=False)
            cls._secure_session_permissions()
            return session_str

        if session_str:
            if slot == 1:
                update_session_string_in_env(session_str, persist=True)
            elif slot == 2:
                update_secondary_session_string_in_env(session_str, persist=True)
            elif session_path is not None:
                save_session_string_to_sqlite(session_str, session_path)
            cls._secure_session_permissions()
        return session_str

    @classmethod
    async def _prefetch_2fa_password(cls, client: Any) -> Optional[str]:
        """
        Pre-fetch SRP account.Password immediately when SessionPasswordNeededError occurs
        while the migrated DC socket is still warm and bound.
        """
        if client is None:
            return None
        try:
            if hasattr(client, "is_connected") and not client.is_connected():
                await client.connect()
            if callable(client):
                pwd = await client(functions.account.GetPasswordRequest())
                if pwd is not None:
                    client._pending_2fa_pwd = pwd
                    return getattr(pwd, "hint", None) or None
        except Exception as e:
            logger.debug(f"2FA password prefetch notice: {e}")
        return None

    @classmethod
    async def _complete_2fa_signin(cls, client: Any, password: str) -> Any:
        """
        Submit 2FA SRP password cleanly on the active auth client, avoiding premature get_me()
        RPC calls on migrated pre-2FA DC sockets and handling SRP refreshes + dead sessions.
        """
        if client is None:
            raise SessionExpiredAuthError(
                "Authentication session expired. Please generate a new QR code or restart login."
            )

        try:
            if hasattr(client, "is_connected") and not client.is_connected():
                await client.connect()
        except SESSION_REVOKED_ERRORS as conn_err:
            await cls._close_client_safely(client)
            raise SessionExpiredAuthError(
                "Telegram 2FA session expired before verification completed. Please scan a new QR code or sign in again."
            ) from conn_err

        sess = getattr(client, "session", None)
        if isinstance(sess, (StringSession, SQLiteSession)) and getattr(sess, "auth_key", None) is None:
            raise SessionExpiredAuthError(
                "Telegram session key expired before 2FA verification. Please scan a new QR code or sign in again."
            )

        srp_algo = getattr(tl_types, "PasswordKdfAlgoSHA256SHA256PBKDF2HMACSHA512iter100000SHA256ModPow", None)
        cached_pwd = getattr(client, "_pending_2fa_pwd", None)

        if callable(client) and hasattr(client, "_on_login"):
            for attempt in range(2):
                try:
                    pwd = cached_pwd
                    if pwd is None or attempt > 0:
                        pwd = await client(functions.account.GetPasswordRequest())
                        client._pending_2fa_pwd = pwd

                    if srp_algo is not None and isinstance(getattr(pwd, "current_algo", None), srp_algo):
                        srp_check = tg_password.compute_check(pwd, password)
                        result = await client(functions.auth.CheckPasswordRequest(srp_check))
                        client._pending_2fa_pwd = None
                        return await client._on_login(result.user)
                    break
                except SESSION_REVOKED_ERRORS as rev_err:
                    client._pending_2fa_pwd = None
                    await cls._close_client_safely(client)
                    raise SessionExpiredAuthError(
                        "Telegram 2FA session expired or was revoked. Please generate a fresh QR code or request a new login code."
                    ) from rev_err
                except Exception as exc:
                    exc_name = type(exc).__name__
                    exc_msg = str(exc)
                    if attempt == 0 and (
                        "SrpIdInvalid" in exc_name
                        or "SRP_ID_INVALID" in exc_msg
                        or "PasswordMissing" in exc_name
                    ):
                        cached_pwd = None
                        client._pending_2fa_pwd = None
                        continue
                    if "PasswordHashInvalid" in exc_name or "PASSWORD_HASH_INVALID" in exc_msg:
                        try:
                            client._pending_2fa_pwd = await client(functions.account.GetPasswordRequest())
                        except Exception:
                            client._pending_2fa_pwd = None
                        raise ValueError("Incorrect 2FA password. Please double-check and try again.") from exc
                    raise

        try:
            user = await client.sign_in(password=password)
            client._pending_2fa_pwd = None
            return user
        except SESSION_REVOKED_ERRORS as rev_err:
            client._pending_2fa_pwd = None
            await cls._close_client_safely(client)
            raise SessionExpiredAuthError(
                "Telegram 2FA session expired or was revoked. Please generate a fresh QR code or request a new login code."
            ) from rev_err
        except Exception as exc:
            if "PasswordHashInvalid" in type(exc).__name__ or "PASSWORD_HASH_INVALID" in str(exc):
                raise ValueError("Incorrect 2FA password. Please double-check and try again.") from exc
            if not await client.is_user_authorized():
                raise
            return await client.get_me()

    _session_lock_fd: Optional[int] = None

    @classmethod
    def _acquire_session_flock(cls) -> None:
        """Enforce single-process ownership of the live Telethon SQLite session directory."""
        if os.getenv("PYTEST_CURRENT_TEST") or os.getenv("TG_TEST_MODE", "").lower() in ("1", "true", "yes"):
            return
        if cls._session_lock_fd is not None:
            return
        try:
            import fcntl
            SESSION_DIR.mkdir(parents=True, exist_ok=True)
            lock_path = SESSION_DIR / ".tg_session.lock"
            fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                os.close(fd)
                raise RuntimeError(
                    f"Another process already holds the Telethon session lock ({lock_path})."
                ) from exc
            cls._session_lock_fd = fd
        except ImportError:
            pass

    @classmethod
    async def get_client(cls, principal: Optional[Any] = None) -> TelegramClient:
        """
        Retrieves the Telethon client instance.
        If a tenant Principal is provided, resolves the tenant-scoped client from MultiTenantTelegramManager.
        Otherwise falls back to the singleton user Telethon client instance.
        """
        if principal is not None:
            from app.telegram.client_manager import multi_tenant_manager
            return await multi_tenant_manager.get_client(principal)

        running_loop = asyncio.get_running_loop()
        if cls._client is not None and cls._is_loop_mismatched(cls._client, running_loop):
            logger.info("Active event loop changed; rebinding primary Telethon client...")
            cls._client = None
            cls._is_ready = False
            cls._cached_me = None

        if cls._client is None or not cls._client.is_connected():
            async with cls._lock:
                if cls._client is not None and cls._is_loop_mismatched(cls._client, running_loop):
                    cls._client = None
                    cls._is_ready = False
                    cls._cached_me = None
                if cls._client is None:
                    if not API_ID or not API_HASH:
                        logger.warning("TG_API_ID or TG_API_HASH is not set. Telethon client cannot start.")
                        raise ValueError("TG_API_ID and TG_API_HASH must be configured in environment variables.")

                    logger.info("Initializing Telethon user client with persistent SQLite session...")
                    cls._acquire_session_flock()
                    live_primary_str = (_app_config.SESSION_STRING or os.getenv("TG_SESSION_STRING", "")).strip()
                    if live_primary_str and not _sqlite_session_has_auth_key(SESSION_FILE_PATH):
                        save_session_string_to_sqlite(live_primary_str, SESSION_FILE_PATH)
                    session_target = open_resilient_sqlite_session(SESSION_FILE_PATH)
                    cls._client = TelegramClient(
                        session_target,
                        API_ID,
                        API_HASH,
                        loop=running_loop,
                        flood_sleep_threshold=0,
                        connection_retries=None,
                        retry_delay=3,
                        auto_reconnect=True,
                        timeout=15,
                        receive_updates=True,
                        catch_up=True,
                    )
                    try:
                        from app.services.telegram_sync import telegram_sync_service
                        telegram_sync_service.attach_to_client(cls._client, trigger_catch_up=False)
                    except Exception:
                        pass

                was_ready = cls._is_ready
                if not cls._client.is_connected():
                    logger.info("Connecting Telethon user client to Telegram MTProto...")
                    try:
                        await cls._bounded_connect(cls._client, "primary", timeout=15.0)
                    except SESSION_REVOKED_ERRORS as rev_err:
                        if _is_permanent_revocation(rev_err):
                            logger.warning(f"Session permanently revoked ({type(rev_err).__name__}: {rev_err}). Resetting to clean StringSession...")
                            await cls._close_client_safely(cls._client)
                            delete_session_sqlite_files(SESSION_FILE_PATH)
                            update_session_string_in_env("", persist=True)
                        else:
                            logger.warning(f"Session temporarily revoked/expired ({type(rev_err).__name__}: {rev_err}). Keeping stored session; will retry on next auth attempt.")
                        cls._client = TelegramClient(
                            StringSession(),
                            API_ID,
                            API_HASH,
                            loop=running_loop,
                            flood_sleep_threshold=0,
                            connection_retries=None,
                            retry_delay=3,
                            auto_reconnect=True,
                            timeout=15
                        )
                        try:
                            await cls._bounded_connect(cls._client, "primary-fallback", timeout=15.0)
                        except (asyncio.TimeoutError, Exception) as fb_err:
                            logger.warning(f"Primary fallback connect notice: {_format_exc(fb_err)}")
                            await cls._close_client_safely(cls._client)
                            cls._client = None
                            return None
                    except (asyncio.TimeoutError, Exception) as conn_err:
                        logger.warning(f"MTProto connect error (network may be switching): {_format_exc(conn_err)}")
                        cls._record_db_lock_or_reset(conn_err)
                        await cls._close_client_safely(cls._client)
                        cls._client = None
                        return None

                if cls._client.is_connected():
                    cls._record_db_lock_or_reset(None)
                    cls._secure_session_permissions()
                    try:
                        cls._is_ready = await cls._client.is_user_authorized()
                    except SESSION_REVOKED_ERRORS as auth_rev_err:
                        logger.warning(f"Session auth check detected revoked key ({type(auth_rev_err).__name__}). Resetting to clean StringSession...")
                        await cls._close_client_safely(cls._client)
                        if _is_permanent_revocation(auth_rev_err):
                            delete_session_sqlite_files(SESSION_FILE_PATH)
                            update_session_string_in_env("", persist=True)
                        cls._is_ready = False
                        cls._cached_me = None
                        cls._client = TelegramClient(
                            StringSession(),
                            API_ID,
                            API_HASH,
                            loop=running_loop,
                            flood_sleep_threshold=0,
                            connection_retries=None,
                            retry_delay=3,
                            auto_reconnect=True,
                            timeout=15
                        )
                        try:
                            await cls._bounded_connect(cls._client, "primary-reset", timeout=15.0)
                        except (asyncio.TimeoutError, Exception) as reset_err:
                            logger.warning(f"Primary reset connect notice: {_format_exc(reset_err)}")
                            await cls._close_client_safely(cls._client)
                            cls._client = None
                            return None

                    if cls._is_ready:
                        cls._persist_authorized_session(cls._client, SESSION_FILE_PATH, slot=1)

                        if not cls._cached_me:
                            try:
                                me = await cls._client.get_me()
                                full_name = f"{getattr(me, 'first_name', '') or ''} {getattr(me, 'last_name', '') or ''}".strip()
                                is_prem = getattr(me, "premium", False)
                                cls._cached_me = {
                                    "id": getattr(me, "id", None),
                                    "name": full_name or getattr(me, "username", "Telegram User"),
                                    "username": getattr(me, "username", None),
                                    "is_premium": is_prem
                                }
                                if getattr(me, "id", None):
                                    setattr(cls._client, "_cached_self_user_id", int(me.id))
                                cls.sync_tier_limits()
                                logger.info(f"Telegram user client authorized as: {getattr(me, 'first_name', '')} (@{getattr(me, 'username', 'N/A')}, Premium: {is_prem})")
                                try:
                                    from app.services.telegram_sync import telegram_sync_service
                                    from app.services.series_tracker import series_tracker
                                    telegram_sync_service.attach_to_client(cls._client, account_id=getattr(me, "id", None), trigger_catch_up=True)
                                    series_tracker.attach_to_client(cls._client)
                                except Exception:
                                    pass
                            except Exception as me_err:
                                logger.debug(f"get_me notice: {me_err}")
                    elif BOT_TOKEN:
                        logger.info("User session not authorized; attempting Bot login with BOT_TOKEN...")
                        try:
                            await cls._client.start(bot_token=BOT_TOKEN)
                            cls._is_ready = True
                            me = await cls._client.get_me()
                            cls._cached_me = {
                                "id": getattr(me, "id", None),
                                "name": getattr(me, "first_name", "Telegram Bot"),
                                "username": getattr(me, "username", None)
                            }
                            cls.sync_tier_limits()
                            logger.info(f"Telegram client started as Bot: @{getattr(me, 'username', 'N/A')}")
                        except Exception as bot_err:
                            logger.warning(f"Failed bot login on user client: {bot_err}")
                    else:
                        cls._cached_me = None
                        logger.warning("Telethon client connected but NOT authorized yet. Run backend/scripts/setup_auth.py to log in.")
                else:
                    if was_ready:
                        cls._is_ready = True

        cls.sync_tier_limits()
        return cls._client

    @classmethod
    async def reconnect_primary(cls, timeout: float = 15.0) -> bool:
        async with cls._lock:
            if cls._client:
                try:
                    from app.services.telegram_sync import telegram_sync_service
                    await telegram_sync_service.detach_client(cls._client, clear_scope_state=False)
                except Exception:
                    pass
                try:
                    await sender_pool.disconnect_all(cls._client)
                except Exception:
                    pass
                try:
                    await cls._client.disconnect()
                except Exception:
                    pass
                cls._client = None
                cls._is_ready = False

        deadline = time.time() + timeout

        async def _check_client_auth_state(client: Any) -> str:
            if not client or not client.is_connected():
                return "retry"
            remaining = deadline - time.time()
            auth_timeout = max(0.5, min(5.0, remaining))
            try:
                is_auth = bool(await asyncio.wait_for(client.is_user_authorized(), timeout=auth_timeout))
            except asyncio.TimeoutError as auth_timeout_err:
                logger.debug(f"reconnect_primary auth check timed out: {_format_exc(auth_timeout_err)}")
                return "retry"
            except SESSION_REVOKED_ERRORS as auth_rev_err:
                logger.warning(f"reconnect_primary auth check detected revoked key ({_format_exc(auth_rev_err)}).")
                cls._is_ready = False
                return "unauthorized"
            except Exception as auth_err:
                logger.debug(f"reconnect_primary auth check notice: {_format_exc(auth_err)}")
                return "retry"
            cls._is_ready = is_auth
            return "ok" if is_auth else "unauthorized"

        delay = 0.5
        while time.time() < deadline:
            try:
                client = await cls.get_client()
                state = await _check_client_auth_state(client)
                if state == "ok":
                    return True
                if state == "unauthorized":
                    return False
            except Exception as e:
                logger.debug(f"reconnect_primary retry notice: {_format_exc(e)}")
            await asyncio.sleep(min(delay, max(0.1, deadline - time.time())))
            delay = min(2.0, delay * 1.5)
        return (await _check_client_auth_state(cls._client)) == "ok"

    @classmethod
    async def ensure_connected(cls, timeout: float = 15.0) -> bool:
        if cls._client is not None and cls._client.is_connected():
            return True

        from app.services.connection_recovery import (
            connection_recovery_manager,
            RecoveryScope,
            RecoveryReason,
            ConnectionState,
        )

        dc = 5
        if cls._client and hasattr(cls._client, "session") and hasattr(cls._client.session, "dc_id"):
            dc = cls._client.session.dc_id or 5

        scope = RecoveryScope(
            tenant_id="default",
            account_id="primary",
            dc_id=dc,
            transport="telethon"
        )

        async def _do_reconnect() -> bool:
            if cls._client is not None:
                try:
                    await asyncio.wait_for(cls._client.connect(), timeout=min(5.0, timeout))
                    if cls._client.is_connected():
                        return True
                except Exception:
                    pass
            return await cls.reconnect_primary(timeout=timeout)

        state = await connection_recovery_manager.recover_connection(
            scope=scope,
            reason=RecoveryReason.SOCKET_RESET,
            client=cls._client,
            on_reconnect_coro=_do_reconnect
        )
        return state == ConnectionState.CONNECTED

    @classmethod
    async def is_authorized(cls) -> bool:
        """Check if client is authorized (instant memory check first)."""
        try:
            if cls._is_ready:
                return True
            if cls._client is not None and cls._client.is_connected() and cls._cached_me:
                return True
            session_file = SESSION_FILE_PATH.with_suffix(".session") if not str(SESSION_FILE_PATH).endswith(".session") else SESSION_FILE_PATH
            live_primary_str = (_app_config.SESSION_STRING or os.getenv("TG_SESSION_STRING", "")).strip()
            if not live_primary_str and not session_file.exists() and not SESSION_FILE_PATH.exists():
                return False
            client = await cls.get_client()
            if client and client.is_connected():
                cls._is_ready = await client.is_user_authorized()
            return cls._is_ready
        except Exception as e:
            logger.debug(f"Error checking authorization status: {e}")
            return False

    @classmethod
    async def get_me_info(cls) -> Optional[dict]:
        """Fetch current authenticated Telegram user info (served from memory cache with phone privacy masking)."""
        if cls._cached_me and "phone" in cls._cached_me and "is_premium" in cls._cached_me:
            return cls._cached_me
        try:
            client = await cls.get_client()
            if not await client.is_user_authorized():
                return None
            me = await client.get_me()
            full_name = f"{getattr(me, 'first_name', '') or ''} {getattr(me, 'last_name', '') or ''}".strip()
            raw_phone = getattr(me, "phone", None)
            masked_phone = None
            if raw_phone:
                raw_str = str(raw_phone)
                masked_phone = f"+{raw_str[:3]}******{raw_str[-4:]}" if len(raw_str) >= 7 else "***"

            cls._cached_me = {
                "id": me.id,
                "first_name": getattr(me, "first_name", ""),
                "last_name": getattr(me, "last_name", ""),
                "name": full_name or getattr(me, "username", "Telegram User"),
                "username": getattr(me, "username", None),
                "phone": masked_phone,
                "is_bot": getattr(me, "bot", False),
                "is_premium": getattr(me, "premium", False)
            }
            if cls._secondary_client and cls._is_secondary_ready and cls._cached_secondary_me:
                cls.sync_tier_limits()
            else:
                from app.services.rate_governor import rate_governor
                rate_governor.configure_for_tier(is_premium=cls._cached_me.get("is_premium", False), secondary_premium=None)
            return cls._cached_me
        except Exception as e:
            logger.error(f"Error getting Telegram profile: {e}")
            return None

    @classmethod
    def get_cached_me(cls) -> Optional[dict]:
        """Returns in-memory cached profile of currently authorized Telegram user."""
        return cls._cached_me

    @classmethod
    async def send_login_code(cls, phone: str) -> dict:
        """Sends Telegram verification login code to the specified phone number."""
        if cls._qr_wait_task and not cls._qr_wait_task.done():
            cls._qr_wait_task.cancel()

        async with cls._lock:
            client = cls._client
            is_unauth_sqlite = False
            if client is not None and isinstance(getattr(client, "session", None), SQLiteSession):
                try:
                    is_auth = await client.is_user_authorized() if client.is_connected() else False
                except Exception:
                    is_auth = False
                if not is_auth:
                    is_unauth_sqlite = True

            if client is None or is_unauth_sqlite:
                if is_unauth_sqlite:
                    await cls._close_client_safely(client)
                    delete_session_sqlite_files(SESSION_FILE_PATH)
                    update_session_string_in_env("", persist=True)
                cls._is_ready = False
                cls._cached_me = None
                cls._client = TelegramClient(
                    StringSession(),
                    API_ID,
                    API_HASH,
                    flood_sleep_threshold=0,
                    connection_retries=None,
                    retry_delay=3,
                    auto_reconnect=True,
                    timeout=15
                )
            client = cls._client
            if not client.is_connected():
                await client.connect()

        try:
            sent_code = await client.send_code_request(phone)
        except SESSION_REVOKED_ERRORS as rev_err:
            logger.warning(f"send_login_code hit revoked/duplicated session ({type(rev_err).__name__}). Resetting client...")
            async with cls._lock:
                await cls._close_client_safely(client)
                delete_session_sqlite_files(SESSION_FILE_PATH)
                update_session_string_in_env("", persist=True)
                cls._is_ready = False
                cls._cached_me = None
                cls._client = TelegramClient(
                    StringSession(),
                    API_ID,
                    API_HASH,
                    flood_sleep_threshold=0,
                    connection_retries=None,
                    retry_delay=3,
                    auto_reconnect=True,
                    timeout=15
                )
                await cls._client.connect()
                client = cls._client
            sent_code = await client.send_code_request(phone)

        return {
            "phone": phone,
            "phone_code_hash": sent_code.phone_code_hash,
            "timeout": getattr(sent_code, "timeout", 60)
        }

    @classmethod
    async def sign_in_with_code(cls, phone: str, code: str, phone_code_hash: str) -> dict:
        """Completes sign-in with phone verification code. Handles 2FA if enabled."""
        client = cls._client or await cls.get_client()
        if not client.is_connected():
            await client.connect()
        try:
            await client.sign_in(phone=phone, code=code, phone_code_hash=phone_code_hash)
            await cls._ensure_distinct_account(client, target_slot=1)
            cls._persist_authorized_session(client, SESSION_FILE_PATH, slot=1)
            client._turbo_slot = 1
            cls._is_ready = True
            cls._cached_me = None
            me_info = await cls.get_me_info()
            cls._auto_enable_multi_account_turbo()
            cls.sync_tier_limits()
            cls._qr_status = {"status": "authorized", "user": me_info}
            return {"status": "authorized", "authenticated": True, "user": me_info}
        except DuplicateAccountError:
            await cls._close_client_safely(client)
            cls._client = None
            cls._is_ready = False
            cls._cached_me = None
            raise
        except SessionPasswordNeededError:
            hint = await cls._prefetch_2fa_password(client)
            payload = {
                "status": "2fa_required",
                "message": "Two-Step Verification (2FA) is enabled on this Telegram account.",
            }
            if hint:
                payload["hint"] = hint
            return payload

    @classmethod
    async def sign_in_with_2fa(cls, password: str) -> dict:
        """Completes sign-in with 2FA password."""
        client = cls._client
        if client is None:
            cls._qr_status = {"status": "idle"}
            raise SessionExpiredAuthError("Authentication session expired. Please generate a new QR code or restart login.")
        try:
            await cls._complete_2fa_signin(client, password)
            await cls._ensure_distinct_account(client, target_slot=1)
        except SessionExpiredAuthError:
            cls._client = None
            cls._is_ready = False
            cls._cached_me = None
            cls._qr_status = {"status": "idle"}
            raise
        except DuplicateAccountError:
            await cls._close_client_safely(client)
            cls._client = None
            cls._is_ready = False
            cls._cached_me = None
            cls._qr_status = {"status": "idle"}
            raise
        cls._persist_authorized_session(client, SESSION_FILE_PATH, slot=1)
        client._turbo_slot = 1
        cls._is_ready = True
        cls._cached_me = None
        me_info = await cls.get_me_info()
        cls._auto_enable_multi_account_turbo()
        cls.sync_tier_limits()
        cls._qr_status = {"status": "authorized", "user": me_info}
        return {"status": "authorized", "authenticated": True, "user": me_info}

    @classmethod
    async def start_qr_login(cls) -> dict:
        """Initiates Telegram QR code login for the primary account."""
        if not API_ID or not API_HASH:
            raise ValueError("TG_API_ID and TG_API_HASH must be configured in environment variables.")

        if await cls.is_authorized():
            me_info = await cls.get_me_info()
            return {"status": "authorized", "user": me_info}

        async with cls._lock:
            if cls._qr_wait_task and not cls._qr_wait_task.done():
                cls._qr_wait_task.cancel()
            if cls._client is not None:
                await cls._close_client_safely(cls._client)
                cls._client = None
            cls._is_ready = False
            cls._cached_me = None

            auth_client = TelegramClient(
                StringSession(),
                API_ID,
                API_HASH,
                flood_sleep_threshold=0,
                connection_retries=None,
                retry_delay=3,
                auto_reconnect=True,
                timeout=15
            )
            cls._client = auth_client
            await auth_client.connect()
            qr = await auth_client.qr_login()
            exp_ts, exp_in = cls._compute_qr_expiry(qr)
            cls._qr_login = qr
            cls._qr_expires_at = exp_ts
            cls._qr_status = {"status": "waiting"}
            cls._qr_wait_task = asyncio.create_task(cls._wait_qr_login(qr, auth_client))
            qr_img = generate_qr_data_url(qr.url)
            return {
                "status": "waiting",
                "url": qr.url,
                "token_url": qr.url,
                "qr_image": qr_img,
                "expires": str(getattr(qr, "expires", "")),
                "expires_at": exp_ts,
                "expires_in": exp_in,
            }

    @classmethod
    async def _wait_qr_login(cls, qr, auth_client: Optional[TelegramClient] = None):
        target_client = auth_client or cls._client
        detach_observer = cls._attach_qr_scan_observer(target_client, "_qr_status", "_client")
        try:
            await qr.wait()
            if cls._client is not target_client:
                await cls._close_client_safely(target_client)
                return
            await cls._ensure_distinct_account(target_client, target_slot=1)
            cls._persist_authorized_session(target_client, SESSION_FILE_PATH, slot=1)
            target_client._turbo_slot = 1
            cls._is_ready = True
            cls._cached_me = None
            me_info = await cls.get_me_info()
            cls._auto_enable_multi_account_turbo()
            cls.sync_tier_limits()
            cls._qr_status = {"status": "authorized", "user": me_info}
            logger.info(f"✅ Telegram QR login successful: {me_info.get('name') if me_info else 'User'}")
        except DuplicateAccountError as dup_err:
            logger.warning(f"Rejected duplicate Telegram account on primary QR login: {dup_err}")
            await cls._close_client_safely(target_client)
            if cls._client is target_client:
                cls._client = None
                cls._is_ready = False
                cls._cached_me = None
                cls._qr_status = {"status": "error", "message": str(dup_err), "duplicate_account": True}
        except SessionPasswordNeededError:
            if cls._client is not target_client:
                return
            hint = await cls._prefetch_2fa_password(target_client)
            status_payload: Dict[str, Any] = {
                "status": "2fa_required",
                "message": "Two-Step Verification (2FA) is enabled on this Telegram account.",
            }
            if hint:
                status_payload["hint"] = hint
            cls._qr_status = status_payload
        except asyncio.TimeoutError:
            await cls._close_client_safely(target_client)
            if cls._client is target_client:
                cls._client = None
                cls._qr_status = {"status": "expired", "message": "QR code expired. Please generate a new QR code."}
        except asyncio.CancelledError:
            if cls._client is target_client and not cls._is_ready:
                cls._qr_status = {"status": "cancelled"}
        except Exception as e:
            logger.warning(f"QR login wait error: {e}")
            await cls._close_client_safely(target_client)
            if cls._client is target_client:
                cls._client = None
                cls._qr_status = {"status": "error", "message": str(e)}
        finally:
            detach_observer()

    @classmethod
    def get_qr_status(cls) -> dict:
        """Returns current status of primary QR login."""
        return cls._enrich_qr_status(cls._qr_status, cls._qr_expires_at)

    @classmethod
    async def cancel_qr_login(cls) -> dict:
        """Cancels any pending unauthenticated primary QR/OTP login attempt."""
        async with cls._lock:
            if cls._qr_wait_task and not cls._qr_wait_task.done():
                cls._qr_wait_task.cancel()
            if cls._client is not None and not cls._is_ready:
                await cls._close_client_safely(cls._client)
                cls._client = None
                cls._cached_me = None
            if not cls._is_ready:
                cls._qr_status = {"status": "idle"}
        return {"status": "cancelled"}

    @classmethod
    async def logout(cls) -> dict:
        """Logs out from Telegram and clears local session."""
        if cls._qr_wait_task and not cls._qr_wait_task.done():
            cls._qr_wait_task.cancel()
        async with cls._lock:
            if cls._client:
                try:
                    from app.services.telegram_sync import telegram_sync_service
                    await telegram_sync_service.detach_client(cls._client, clear_scope_state=True)
                except Exception:
                    pass
            if cls._client and cls._client.is_connected():
                try:
                    await cls._client.log_out()
                except Exception as e:
                    logger.debug(f"Logout notice: {e}")
            await cls._close_client_safely(cls._client)
            cls._client = None
            cls._cached_me = None
            cls._is_ready = False
            cls._qr_login = None
            cls._qr_status = {"status": "idle"}
            delete_session_sqlite_files(SESSION_FILE_PATH)
            update_session_string_in_env("", persist=True)
            cls.sync_tier_limits()
            return {"status": "logged_out"}

    @classmethod
    async def get_secondary_client(cls) -> Optional[TelegramClient]:
        running_loop = asyncio.get_running_loop()
        if cls._secondary_client is not None and cls._is_loop_mismatched(cls._secondary_client, running_loop):
            logger.info("Active event loop changed; rebinding secondary Telethon client...")
            cls._secondary_client = None
            cls._is_secondary_ready = False
            cls._cached_secondary_me = None

        if cls._secondary_client is not None and getattr(cls._secondary_client, "is_connected", lambda: True)():
            return cls._secondary_client

        if not API_ID or not API_HASH:
            return None

        sec_session = (
            os.getenv("TG_SESSION_STRING_2", "").strip()
            or os.getenv("SESSION_STRING_2", "").strip()
            or _app_config.SESSION_STRING_2
        )
        has_session_string = bool(sec_session)
        session_file = SESSION_FILE_PATH_2.with_suffix(".session") if not str(SESSION_FILE_PATH_2).endswith(".session") else SESSION_FILE_PATH_2
        has_session_file = session_file.exists() or SESSION_FILE_PATH_2.exists()
        if not has_session_string and not has_session_file:
            return None

        if cls._secondary_client is None or not cls._secondary_client.is_connected():
            async with cls._secondary_lock:
                if cls._secondary_client is not None and getattr(cls._secondary_client, "loop", None) is not running_loop:
                    cls._secondary_client = None
                    cls._is_secondary_ready = False
                    cls._cached_secondary_me = None
                if cls._secondary_client is None:
                    if sec_session and not _sqlite_session_has_auth_key(SESSION_FILE_PATH_2):
                        save_session_string_to_sqlite(sec_session, SESSION_FILE_PATH_2)
                    session_target = open_resilient_sqlite_session(SESSION_FILE_PATH_2)
                    cls._secondary_client = TelegramClient(
                        session_target,
                        API_ID,
                        API_HASH,
                        loop=running_loop,
                        flood_sleep_threshold=0,
                        connection_retries=None,
                        retry_delay=3,
                        auto_reconnect=True,
                        timeout=15,
                        receive_updates=False,
                        catch_up=False,
                    )
                    cls._secondary_client._is_secondary_client = True
                    cls._secondary_client._download_only = True

                if not cls._secondary_client.is_connected():
                    if getattr(cls, "_secondary_connect_backoff_until", 0.0) > time.monotonic():
                        return None
                    logger.info("Connecting secondary Telethon client to Telegram MTProto...")
                    try:
                        await cls._bounded_connect(cls._secondary_client, "secondary", timeout=15.0)
                        cls._secondary_connect_backoff_until = 0.0
                    except SESSION_REVOKED_ERRORS as rev_err:
                        logger.warning(f"Secondary connect error ({type(rev_err).__name__}: {rev_err}).")
                        if _is_permanent_revocation(rev_err):
                            await cls._close_client_safely(cls._secondary_client)
                            delete_session_sqlite_files(SESSION_FILE_PATH_2)
                            update_secondary_session_string_in_env("", persist=True)
                            cls._secondary_client = None
                            cls._cached_secondary_me = None
                            cls._is_secondary_ready = False
                            return None
                    except (asyncio.TimeoutError, Exception) as conn_err:
                        logger.warning(f"Secondary MTProto connect error: {_format_exc(conn_err)}")
                        cls._secondary_connect_backoff_until = time.monotonic() + 30.0
                        await cls._close_client_safely(cls._secondary_client)
                        cls._secondary_client = None
                        cls._is_secondary_ready = False
                        return None

                if cls._secondary_client and cls._secondary_client.is_connected():
                    cls._secure_session_permissions()
                    try:
                        cls._is_secondary_ready = await cls._secondary_client.is_user_authorized()
                    except SESSION_REVOKED_ERRORS as auth_rev_err:
                        logger.warning(f"Secondary auth check detected revoked key ({type(auth_rev_err).__name__}).")
                        if _is_permanent_revocation(auth_rev_err):
                            await cls._close_client_safely(cls._secondary_client)
                            delete_session_sqlite_files(SESSION_FILE_PATH_2)
                            update_secondary_session_string_in_env("", persist=True)
                            cls._secondary_client = None
                            cls._cached_secondary_me = None
                        cls._is_secondary_ready = False
                        cls.sync_tier_limits()
                        return None
                    if cls._is_secondary_ready:
                        cls._persist_authorized_session(cls._secondary_client, SESSION_FILE_PATH_2, slot=2)

                        if not cls._cached_secondary_me:
                            try:
                                me = await cls._secondary_client.get_me()
                                full_name = f"{getattr(me, 'first_name', '') or ''} {getattr(me, 'last_name', '') or ''}".strip()
                                is_prem = getattr(me, "premium", False)
                                raw_phone = getattr(me, "phone", None)
                                masked_phone = None
                                if raw_phone:
                                    raw_str = str(raw_phone)
                                    masked_phone = f"+{raw_str[:3]}******{raw_str[-4:]}" if len(raw_str) >= 7 else "***"

                                cls._cached_secondary_me = {
                                    "id": getattr(me, "id", None),
                                    "name": full_name or getattr(me, "username", "Secondary User"),
                                    "first_name": getattr(me, "first_name", ""),
                                    "last_name": getattr(me, "last_name", ""),
                                    "username": getattr(me, "username", None),
                                    "phone": masked_phone,
                                    "is_premium": is_prem
                                }
                                cls.sync_tier_limits()
                                logger.info(f"Secondary Telegram client authorized as: {getattr(me, 'first_name', '')} (@{getattr(me, 'username', 'N/A')}, Premium: {is_prem})")
                            except Exception as me_err:
                                logger.debug(f"Secondary get_me notice: {me_err}")
                else:
                    return None

        cls.sync_tier_limits()
        return cls._secondary_client if cls._is_secondary_ready else None

    @classmethod
    async def is_secondary_authorized(cls) -> bool:
        try:
            if cls._is_secondary_ready and cls._secondary_client and cls._secondary_client.is_connected():
                return True
            client = await cls.get_secondary_client()
            return bool(client and cls._is_secondary_ready)
        except Exception as e:
            logger.debug(f"Error checking secondary authorization: {e}")
            return False

    @classmethod
    async def get_secondary_me_info(cls) -> Optional[dict]:
        if cls._cached_secondary_me:
            return cls._cached_secondary_me
        try:
            client = await cls.get_secondary_client()
            if not client or not await client.is_user_authorized():
                return None
            me = await client.get_me()
            full_name = f"{getattr(me, 'first_name', '') or ''} {getattr(me, 'last_name', '') or ''}".strip()
            raw_phone = getattr(me, "phone", None)
            masked_phone = None
            if raw_phone:
                raw_str = str(raw_phone)
                masked_phone = f"+{raw_str[:3]}******{raw_str[-4:]}" if len(raw_str) >= 7 else "***"

            cls._cached_secondary_me = {
                "id": me.id,
                "first_name": getattr(me, "first_name", ""),
                "last_name": getattr(me, "last_name", ""),
                "name": full_name or getattr(me, "username", "Secondary User"),
                "username": getattr(me, "username", None),
                "phone": masked_phone,
                "is_premium": getattr(me, "premium", False)
            }
            cls.sync_tier_limits()
            return cls._cached_secondary_me
        except Exception as e:
            logger.error(f"Error getting secondary profile: {e}")
            return None

    @classmethod
    async def get_extra_client(cls, slot: int) -> Optional[TelegramClient]:
        """Connects and returns an extra persisted Turbo slot client (slot >= 3)."""
        if slot == 2:
            return await cls.get_secondary_client()
        if slot < 3 or slot > MAX_TURBO_ACCOUNTS:
            return None

        running_loop = asyncio.get_running_loop()
        existing = cls._extra_clients.get(slot)
        if existing is not None and cls._is_loop_mismatched(existing, running_loop):
            cls._extra_clients.pop(slot, None)
            cls._cached_extra_me.pop(slot, None)
            existing = None

        if existing is not None and getattr(existing, "is_connected", lambda: True)():
            return existing

        if not API_ID or not API_HASH:
            return None

        base_path = cls._turbo_slot_path(slot)
        session_file = base_path.with_suffix(".session")
        if not session_file.exists() and not base_path.exists():
            return None

        lock = cls._get_extra_lock(slot)
        async with lock:
            existing = cls._extra_clients.get(slot)
            if existing is not None and getattr(existing, "loop", None) is not running_loop:
                cls._extra_clients.pop(slot, None)
                cls._cached_extra_me.pop(slot, None)
                existing = None
            if existing is None:
                client = TelegramClient(
                    open_resilient_sqlite_session(base_path),
                    API_ID,
                    API_HASH,
                    loop=running_loop,
                    flood_sleep_threshold=0,
                    connection_retries=5,
                    retry_delay=2,
                    auto_reconnect=True,
                    timeout=15,
                    receive_updates=False,
                    catch_up=False,
                )
                client._is_secondary_client = True
                client._download_only = True
                client._turbo_slot = slot
                cls._extra_clients[slot] = client
            else:
                client = existing

            if not client.is_connected():
                try:
                    await cls._bounded_connect(client, f"turbo-{slot}", timeout=15.0)
                except SESSION_REVOKED_ERRORS as rev_err:
                    logger.warning(f"Turbo slot #{slot} connect error ({type(rev_err).__name__}): {rev_err}")
                    if _is_permanent_revocation(rev_err):
                        await cls._close_client_safely(client)
                        delete_session_sqlite_files(base_path)
                        cls._extra_clients.pop(slot, None)
                        cls._cached_extra_me.pop(slot, None)
                        remaining = [s for s in cls._load_persisted_extra_slots() if s != slot]
                        cls._save_persisted_extra_slots(remaining)
                    return None
                except (asyncio.TimeoutError, Exception) as e:
                    logger.warning(f"Failed connecting Turbo account slot #{slot}: {e}")
                    await cls._close_client_safely(client)
                    cls._extra_clients.pop(slot, None)
                    return None

            try:
                is_auth = await client.is_user_authorized()
            except SESSION_REVOKED_ERRORS as auth_rev_err:
                logger.warning(f"Turbo slot #{slot} auth check revoked ({type(auth_rev_err).__name__}).")
                if _is_permanent_revocation(auth_rev_err):
                    await cls._close_client_safely(client)
                    delete_session_sqlite_files(base_path)
                    remaining = [s for s in cls._load_persisted_extra_slots() if s != slot]
                    cls._save_persisted_extra_slots(remaining)
                cls._extra_clients.pop(slot, None)
                cls._cached_extra_me.pop(slot, None)
                return None

            if not is_auth:
                cls._extra_clients.pop(slot, None)
                cls._cached_extra_me.pop(slot, None)
                return None

            if slot not in cls._cached_extra_me:
                try:
                    me = await client.get_me()
                    if me:
                        cls._cached_extra_me[slot] = cls._format_tg_profile(me, fallback_name=f"Turbo Account #{slot}")
                except Exception as me_err:
                    logger.debug(f"Extra Turbo slot #{slot} get_me notice: {me_err}")
            return client

    @classmethod
    async def get_extra_me_info(cls, slot: int) -> Optional[dict]:
        if slot == 2:
            return await cls.get_secondary_me_info()
        if slot in cls._cached_extra_me:
            return cls._cached_extra_me[slot]
        client = await cls.get_extra_client(slot)
        if not client:
            return None
        try:
            me = await client.get_me()
            if me:
                info = cls._format_tg_profile(me, fallback_name=f"Turbo Account #{slot}")
                cls._cached_extra_me[slot] = info
                return info
        except Exception as e:
            logger.debug(f"Error loading extra Turbo account #{slot} profile: {e}")
        return None

    @classmethod
    async def get_client_by_slot(cls, slot: int) -> Optional[TelegramClient]:
        if slot == 1:
            return cls._client
        if slot == 2:
            return cls._secondary_client
        return cls._extra_clients.get(slot)

    @classmethod
    async def initialize_extra_turbo_clients(cls) -> list[dict]:
        """Auto-connect all persisted additional Turbo slots (>= 3) on startup."""
        loaded: list[dict] = []
        for slot in cls._load_persisted_extra_slots():
            try:
                client = await cls.get_extra_client(slot)
                if client:
                    info = await cls.get_extra_me_info(slot)
                    if info:
                        loaded.append({"slot": slot, **info})
            except Exception as e:
                logger.warning(f"Could not auto-start Turbo account slot #{slot}: {e}")
        cls.sync_tier_limits()
        return loaded

    @classmethod
    async def get_all_logged_in_accounts(cls, exclude_slot: Optional[int] = None) -> list[dict]:
        """Returns profiles + slot numbers for every currently authorized Telegram account."""
        accounts: list[dict] = []
        if exclude_slot != 1:
            try:
                if await cls.is_authorized():
                    me1 = await cls.get_me_info()
                    if me1 and me1.get("id") is not None:
                        accounts.append({**me1, "slot": 1, "role": "primary"})
            except Exception:
                pass

        if exclude_slot != 2:
            try:
                if await cls.is_secondary_authorized():
                    me2 = await cls.get_secondary_me_info()
                    if me2 and me2.get("id") is not None:
                        accounts.append({**me2, "slot": 2, "role": "secondary"})
            except Exception:
                pass

        for slot in cls._load_persisted_extra_slots():
            if exclude_slot == slot:
                continue
            try:
                info = await cls.get_extra_me_info(slot)
                if info and info.get("id") is not None:
                    accounts.append({**info, "slot": slot, "role": "turbo"})
            except Exception:
                pass

        seen_slots = {int(a["slot"]) for a in accounts}
        for slot, info in list(cls._cached_extra_me.items()):
            if exclude_slot == slot or slot in seen_slots:
                continue
            if info and info.get("id") is not None:
                accounts.append({**info, "slot": slot, "role": "turbo"})

        return accounts

    @classmethod
    async def get_turbo_accounts_list(cls) -> list[dict]:
        """Returns connected additional Turbo accounts (slots >= 2) for Settings UI."""
        all_accounts = await cls.get_all_logged_in_accounts(exclude_slot=1)
        all_accounts.sort(key=lambda a: int(a.get("slot", 99)))
        return all_accounts

    @classmethod
    async def _ensure_distinct_account(cls, candidate_client: Any, target_slot: Optional[int] = None) -> dict:
        """
        Verify a newly signed-in Telegram client is NOT already logged into any other active slot.
        Raises DuplicateAccountError if the Telegram user ID matches an already connected account.
        """
        me = await candidate_client.get_me()
        if not me or getattr(me, "id", None) is None:
            raise ValueError("Could not verify Telegram account identity.")

        profile = cls._format_tg_profile(me)
        existing_accounts = await cls.get_all_logged_in_accounts(exclude_slot=target_slot)
        for acc in existing_accounts:
            if acc.get("id") is not None and int(acc["id"]) == int(profile["id"]):
                handle = f"@{profile['username']}" if profile.get("username") else (profile.get("name") or str(profile["id"]))
                slot_num = int(acc.get("slot", 1))
                slot_label = "Primary Account" if slot_num == 1 else f"Turbo Account #{slot_num}"
                raise DuplicateAccountError(
                    f"This Telegram account ({handle}) is already logged in as your {slot_label}. "
                    "Please connect a different Telegram account."
                )
        return profile

    @classmethod
    async def get_next_turbo_slot(cls) -> int:
        """Determine the next free Telegram slot: 1 (Primary first) -> 2 -> 3 (max 3 total)."""
        if not await cls.is_authorized():
            return 1
        if not await cls.is_secondary_authorized():
            return 2
        used_extra = set()
        for slot in cls._load_persisted_extra_slots():
            if await cls.get_extra_client(slot) is not None:
                used_extra.add(slot)
        for slot in range(3, MAX_TURBO_ACCOUNTS + 1):
            if slot not in used_extra:
                return slot
        raise ValueError(f"Maximum limit of {MAX_TURBO_ACCOUNTS} linked Telegram accounts reached.")

    @classmethod
    async def _activate_turbo_slot(cls, slot: int, auth_client: TelegramClient, profile: dict) -> dict:
        """Persist and promote an authenticated Telethon client into slot 1 (Primary) or Turbo slots 2..3."""
        if hasattr(auth_client, "_pending_2fa_pwd"):
            auth_client._pending_2fa_pwd = None

        if slot == 1:
            cls._persist_authorized_session(auth_client, SESSION_FILE_PATH, slot=1)
            auth_client._is_secondary_client = False
            auth_client._download_only = False
            auth_client._turbo_slot = 1
            if getattr(profile, "get", None) and profile.get("id"):
                setattr(auth_client, "_cached_self_user_id", int(profile["id"]))
            if cls._client and cls._client is not auth_client:
                try:
                    from app.services.telegram_sync import telegram_sync_service
                    await telegram_sync_service.detach_client(cls._client, clear_scope_state=True)
                except Exception:
                    pass
                await cls._close_client_safely(cls._client)
            cls._client = auth_client
            cls._cached_me = None
            cls._is_ready = True
            me_info = await cls.get_me_info() or profile
            if me_info and me_info.get("id"):
                setattr(auth_client, "_cached_self_user_id", int(me_info["id"]))
            try:
                from app.services.telegram_sync import telegram_sync_service
                from app.services.series_tracker import series_tracker
                telegram_sync_service.attach_to_client(auth_client, account_id=(me_info or {}).get("id"), trigger_catch_up=True)
                series_tracker.attach_to_client(auth_client)
            except Exception:
                pass
            cls._auto_enable_multi_account_turbo()
            cls.sync_tier_limits()
            return {"slot": 1, "role": "primary", **me_info}

        auth_client._is_secondary_client = True
        auth_client._turbo_slot = slot

        if slot == 2:
            cls._persist_authorized_session(auth_client, SESSION_FILE_PATH_2, slot=2)
            if cls._secondary_client and cls._secondary_client is not auth_client:
                await cls._close_client_safely(cls._secondary_client)
            cls._secondary_client = auth_client
            cls._cached_secondary_me = profile
            cls._is_secondary_ready = True
        else:
            cls._persist_authorized_session(auth_client, cls._turbo_slot_path(slot), slot=slot)
            prev = cls._extra_clients.get(slot)
            if prev and prev is not auth_client:
                await cls._close_client_safely(prev)
            cls._extra_clients[slot] = auth_client
            cls._cached_extra_me[slot] = profile
            slots = cls._load_persisted_extra_slots()
            if slot not in slots:
                slots.append(slot)
            cls._save_persisted_extra_slots(slots)

        cls._auto_enable_multi_account_turbo()
        cls.sync_tier_limits()
        return {"slot": slot, **profile}

    @classmethod
    async def get_active_streaming_clients(cls) -> list:
        clients = []
        try:
            primary = await cls.get_client()
            if primary and await cls.is_authorized():
                primary._turbo_slot = 1
                clients.append(primary)
        except Exception as pe:
            logger.debug(f"Primary client check notice: {pe}")

        try:
            sec = await cls.get_secondary_client()
            if not sec and cls._secondary_client is not None and cls._is_secondary_ready and getattr(cls._secondary_client, "is_connected", lambda: True)():
                sec = cls._secondary_client
            if sec and cls._is_secondary_ready and sec not in clients:
                sec._turbo_slot = 2
                clients.append(sec)
        except Exception as se:
            logger.debug(f"Secondary client check notice: {se}")

        for slot in cls._load_persisted_extra_slots():
            try:
                ec = await cls.get_extra_client(slot)
                if ec and ec not in clients:
                    ec._turbo_slot = slot
                    clients.append(ec)
            except Exception as ee:
                logger.debug(f"Extra Turbo client slot #{slot} check notice: {ee}")

        for slot in sorted(cls._extra_clients.keys()):
            ec = cls._extra_clients[slot]
            if ec and getattr(ec, "is_connected", lambda: True)() and ec not in clients:
                ec._turbo_slot = slot
                clients.append(ec)

        return clients

    @classmethod
    def get_relay_channel_id(cls) -> Optional[int]:
        if cls._relay_channel_id:
            return cls._relay_channel_id
        from app.config import STREAMING_RELAY_CHANNEL_ID
        if STREAMING_RELAY_CHANNEL_ID:
            cls._relay_channel_id = STREAMING_RELAY_CHANNEL_ID
            return cls._relay_channel_id
        return None

    @classmethod
    async def ensure_streaming_relay_channel(cls) -> Optional[int]:
        if cls._relay_channel_id:
            return cls._relay_channel_id
        async with cls._relay_lock:
            if cls._relay_channel_id:
                return cls._relay_channel_id

            from app.config import STREAMING_RELAY_CHANNEL_ID, update_relay_channel_id_in_env
            primary = await cls.get_client()
            if not primary or not await cls.is_authorized():
                return None

            sec = None
            if await cls.is_secondary_authorized():
                try:
                    sec = await cls.get_secondary_client()
                except Exception:
                    sec = None

            target_id = STREAMING_RELAY_CHANNEL_ID
            if target_id:
                try:
                    entity = await primary.get_entity(target_id)
                    if entity:
                        cls._relay_channel_id = target_id
                        if sec:
                            try:
                                await sec.get_entity(target_id)
                            except Exception:
                                try:
                                    from telethon.tl.functions.messages import ExportChatInviteRequest, ImportChatInviteRequest
                                    invite = await primary(ExportChatInviteRequest(peer=entity))
                                    if invite and hasattr(invite, "link"):
                                        inv_hash = invite.link.split("/")[-1].lstrip("+")
                                        await sec(ImportChatInviteRequest(hash=inv_hash))
                                except Exception:
                                    pass
                        return cls._relay_channel_id
                except Exception as ent_err:
                    logger.debug(f"Configured relay channel check error: {ent_err}")

            try:
                from telethon.tl.functions.channels import CreateChannelRequest
                from telethon.tl.functions.messages import ExportChatInviteRequest, ImportChatInviteRequest
                from telethon import utils as tg_utils

                res = await primary(CreateChannelRequest(
                    title="TG Stream Relay",
                    about="Automated Streaming Relay Hub for TPot.G",
                    megagroup=False
                ))
                if res and hasattr(res, "chats") and res.chats:
                    channel = res.chats[0]
                    peer_id = tg_utils.get_peer_id(channel)
                    cls._relay_channel_id = peer_id
                    update_relay_channel_id_in_env(peer_id)
                    logger.info(f"Created dedicated streaming relay channel: {channel.title} (ID: {peer_id})")

                    if sec:
                        try:
                            invite = await primary(ExportChatInviteRequest(peer=channel))
                            if invite and hasattr(invite, "link"):
                                inv_hash = invite.link.split("/")[-1].lstrip("+")
                                await sec(ImportChatInviteRequest(hash=inv_hash))
                                logger.info(f"Joined secondary account into streaming relay channel: {peer_id}")
                        except Exception as inv_err:
                            logger.debug(f"Secondary relay join error: {inv_err}")

                    return cls._relay_channel_id
            except Exception as cr_err:
                logger.warning(f"Could not auto-provision streaming relay channel: {cr_err}")
                return None

    @classmethod
    async def forward_to_relay_channel(cls, chat_id: Union[str, int], message_id: int) -> Optional[int]:
        relay_id = cls.get_relay_channel_id()
        if not relay_id:
            relay_id = await cls.ensure_streaming_relay_channel()
        if not relay_id:
            return None

        cid_str = str(chat_id)
        if cid_str == str(relay_id):
            return message_id

        cache_key = (cid_str, int(message_id))
        if cache_key in cls._relay_message_map:
            return cls._relay_message_map[cache_key]

        restricted_until = cls._relay_restricted_chats.get(cid_str, 0.0)
        if restricted_until > time.monotonic():
            return None

        try:
            client = await cls.get_client()
            if not client or not await cls.is_authorized():
                return None

            from telethon import errors
            try:
                entity = await client.get_entity(relay_id)
                fwd_res = await client.forward_messages(
                    entity=entity,
                    messages=message_id,
                    from_peer=chat_id
                )
                if fwd_res:
                    fwd_msg = fwd_res[0] if isinstance(fwd_res, list) else fwd_res
                    new_id = getattr(fwd_msg, "id", None)
                    if new_id:
                        cls._relay_message_map[cache_key] = new_id
                        logger.info(f"Relayed media from chat {chat_id}:{message_id} to relay channel {relay_id}:{new_id}")
                        return new_id
            except (getattr(errors, "ChatForwardsRestrictedError", Exception),
                    getattr(errors, "ChatAdminRequiredError", Exception),
                    getattr(errors, "ChannelPrivateError", Exception)) as perm_err:
                if len(cls._relay_restricted_chats) > 2048:
                    now_m = time.monotonic()
                    cls._relay_restricted_chats = {k: v for k, v in cls._relay_restricted_chats.items() if v > now_m}
                cls._relay_restricted_chats[cid_str] = time.monotonic() + 1800.0
                logger.info(f"Media in chat {chat_id} is protected/restricted ({type(perm_err).__name__}); fallback to direct stream.")
                return None
        except Exception as e:
            logger.debug(f"Relay forward exception: {e}")
            return None
        return None

    @classmethod
    async def send_secondary_login_code(cls, phone: str) -> dict:
        """Sends login code to secondary phone number using a dedicated auth client."""
        if not API_ID or not API_HASH:
            raise ValueError("TG_API_ID and TG_API_HASH must be configured.")
        async with cls._secondary_lock:
            if cls._secondary_auth_client is None:
                cls._secondary_auth_client = TelegramClient(
                    StringSession(),
                    API_ID,
                    API_HASH,
                    flood_sleep_threshold=0,
                    connection_retries=5,
                    retry_delay=2,
                    auto_reconnect=True,
                    timeout=15
                )
                cls._secondary_auth_client._is_secondary_client = True
            if not cls._secondary_auth_client.is_connected():
                await cls._secondary_auth_client.connect()
            sent_code = await cls._secondary_auth_client.send_code_request(phone)
            return {
                "phone": phone,
                "phone_code_hash": sent_code.phone_code_hash,
                "timeout": getattr(sent_code, "timeout", 60)
            }

    @classmethod
    async def sign_in_secondary_with_code(cls, phone: str, code: str, phone_code_hash: str) -> dict:
        """Completes sign-in for secondary account using phone code."""
        auth_client = cls._secondary_auth_client
        if auth_client is None:
            raise SessionExpiredAuthError("Authentication session expired. Please request a new code.")
        if not auth_client.is_connected():
            await auth_client.connect()
        try:
            await auth_client.sign_in(phone=phone, code=code, phone_code_hash=phone_code_hash)
            profile = await cls._ensure_distinct_account(auth_client, target_slot=2)
            cls._secondary_auth_client = None
            me_info = await cls._activate_turbo_slot(2, auth_client, profile)
            return {"status": "authorized", "authenticated": True, "user": me_info}
        except DuplicateAccountError:
            await cls._close_client_safely(auth_client)
            cls._secondary_auth_client = None
            raise
        except SessionPasswordNeededError:
            hint = await cls._prefetch_2fa_password(auth_client)
            payload = {
                "status": "2fa_required",
                "message": "Two-Step Verification (2FA) is enabled on this Telegram account.",
            }
            if hint:
                payload["hint"] = hint
            return payload

    @classmethod
    async def sign_in_secondary_with_2fa(cls, password: str) -> dict:
        """Completes 2FA sign-in for secondary account."""
        auth_client = cls._secondary_auth_client
        if auth_client is None:
            cls._secondary_qr_status = {"status": "idle"}
            raise SessionExpiredAuthError("Authentication session expired. Please start login again.")
        try:
            await cls._complete_2fa_signin(auth_client, password)
            profile = await cls._ensure_distinct_account(auth_client, target_slot=2)
            cls._secondary_auth_client = None
            me_info = await cls._activate_turbo_slot(2, auth_client, profile)
            cls._secondary_qr_status = {"status": "authorized", "user": me_info}
            return {"status": "authorized", "authenticated": True, "user": me_info}
        except SessionExpiredAuthError:
            cls._secondary_auth_client = None
            cls._secondary_qr_status = {"status": "idle"}
            raise
        except DuplicateAccountError:
            await cls._close_client_safely(auth_client)
            cls._secondary_auth_client = None
            cls._secondary_qr_status = {"status": "idle"}
            raise

    @classmethod
    async def import_secondary_session_string(cls, session_string: str) -> dict:
        """Directly imports and activates a secondary StringSession."""
        if not session_string or not session_string.strip():
            raise ValueError("Session string cannot be empty.")
        clean_str = session_string.strip()
        client = TelegramClient(
            StringSession(clean_str),
            API_ID,
            API_HASH,
            flood_sleep_threshold=0,
            connection_retries=5,
            retry_delay=2,
            auto_reconnect=True,
            timeout=15
        )
        client._is_secondary_client = True
        await client.connect()
        if not await client.is_user_authorized():
            await cls._close_client_safely(client)
            raise ValueError("The provided session string is invalid or expired.")

        try:
            profile = await cls._ensure_distinct_account(client, target_slot=2)
        except DuplicateAccountError:
            await cls._close_client_safely(client)
            raise

        async with cls._secondary_lock:
            me_info = await cls._activate_turbo_slot(2, client, profile)
            return {"status": "authorized", "authenticated": True, "user": me_info}

    @classmethod
    async def start_secondary_qr_login(cls) -> dict:
        """Initiates Telegram QR code login for the secondary account."""
        if not API_ID or not API_HASH:
            raise ValueError("TG_API_ID and TG_API_HASH must be configured in environment variables.")

        async with cls._secondary_lock:
            if cls._secondary_qr_wait_task and not cls._secondary_qr_wait_task.done():
                cls._secondary_qr_wait_task.cancel()
            if cls._secondary_auth_client is not None:
                await cls._close_client_safely(cls._secondary_auth_client)
                cls._secondary_auth_client = None

            auth_client = TelegramClient(
                StringSession(),
                API_ID,
                API_HASH,
                flood_sleep_threshold=0,
                connection_retries=5,
                retry_delay=2,
                auto_reconnect=True,
                timeout=15
            )
            auth_client._is_secondary_client = True
            cls._secondary_auth_client = auth_client
            await auth_client.connect()
            qr = await auth_client.qr_login()
            exp_ts, exp_in = cls._compute_qr_expiry(qr)
            cls._secondary_qr_login = qr
            cls._secondary_qr_expires_at = exp_ts
            cls._secondary_qr_status = {"status": "waiting"}
            cls._secondary_qr_wait_task = asyncio.create_task(cls._wait_secondary_qr_login(qr, auth_client))
            qr_img = generate_qr_data_url(qr.url)
            return {
                "status": "waiting",
                "url": qr.url,
                "token_url": qr.url,
                "qr_image": qr_img,
                "expires": str(getattr(qr, "expires", "")),
                "expires_at": exp_ts,
                "expires_in": exp_in,
            }

    @classmethod
    async def _wait_secondary_qr_login(cls, qr, auth_client: Optional[TelegramClient] = None):
        target_client = auth_client or cls._secondary_auth_client
        detach_observer = cls._attach_qr_scan_observer(
            target_client, "_secondary_qr_status", "_secondary_auth_client"
        )
        try:
            await qr.wait()
            if cls._secondary_auth_client is not target_client:
                await cls._close_client_safely(target_client)
                return
            profile = await cls._ensure_distinct_account(target_client, target_slot=2)
            cls._secondary_auth_client = None
            me_info = await cls._activate_turbo_slot(2, target_client, profile)
            cls._secondary_qr_status = {"status": "authorized", "user": me_info}
            logger.info(f"✅ Secondary Telegram QR login successful: {me_info.get('name') if me_info else 'User'}")
        except DuplicateAccountError as dup_err:
            logger.warning(f"Rejected duplicate Telegram account on secondary QR login: {dup_err}")
            await cls._close_client_safely(target_client)
            if cls._secondary_auth_client is target_client:
                cls._secondary_auth_client = None
                cls._secondary_qr_status = {"status": "error", "message": str(dup_err), "duplicate_account": True}
        except SessionPasswordNeededError:
            if cls._secondary_auth_client is not target_client:
                return
            hint = await cls._prefetch_2fa_password(target_client)
            status_payload: Dict[str, Any] = {
                "status": "2fa_required",
                "message": "Two-Step Verification (2FA) is enabled on this Telegram account.",
            }
            if hint:
                status_payload["hint"] = hint
            cls._secondary_qr_status = status_payload
        except asyncio.TimeoutError:
            await cls._close_client_safely(target_client)
            if cls._secondary_auth_client is target_client:
                cls._secondary_auth_client = None
                cls._secondary_qr_status = {"status": "expired", "message": "QR code expired. Please generate a new QR code."}
        except asyncio.CancelledError:
            if cls._secondary_auth_client is target_client:
                cls._secondary_qr_status = {"status": "cancelled"}
        except Exception as e:
            logger.warning(f"Secondary QR login wait error: {e}")
            await cls._close_client_safely(target_client)
            if cls._secondary_auth_client is target_client:
                cls._secondary_auth_client = None
                cls._secondary_qr_status = {"status": "error", "message": str(e)}
        finally:
            detach_observer()

    @classmethod
    def get_secondary_qr_status(cls) -> dict:
        """Returns current status of secondary QR login."""
        return cls._enrich_qr_status(cls._secondary_qr_status, cls._secondary_qr_expires_at)

    @classmethod
    async def logout_secondary(cls) -> dict:
        """Logs out and unlinks the secondary Telegram account."""
        if cls._secondary_qr_wait_task and not cls._secondary_qr_wait_task.done():
            cls._secondary_qr_wait_task.cancel()
        async with cls._secondary_lock:
            if cls._secondary_client and cls._secondary_client.is_connected():
                try:
                    await cls._secondary_client.log_out()
                except Exception as e:
                    logger.debug(f"Secondary logout notice: {e}")
            await cls._close_client_safely(cls._secondary_client)
            cls._secondary_client = None
            cls._cached_secondary_me = None
            cls._is_secondary_ready = False
            cls._secondary_qr_login = None
            cls._secondary_qr_status = {"status": "idle"}
            delete_session_sqlite_files(SESSION_FILE_PATH_2)
            update_secondary_session_string_in_env("", persist=True)
            cls.sync_tier_limits()
            return {"status": "logged_out"}

    @classmethod
    async def start_add_turbo_qr_login(cls) -> dict:
        """Start QR login for the next available account slot (Slot 1 if unassigned, then 2..3)."""
        if not API_ID or not API_HASH:
            raise ValueError("TG_API_ID and TG_API_HASH must be configured.")
        slot = await cls.get_next_turbo_slot()
        async with cls._turbo_add_lock:
            if cls._turbo_qr_wait_task and not cls._turbo_qr_wait_task.done():
                cls._turbo_qr_wait_task.cancel()
            if cls._turbo_auth_client is not None:
                await cls._close_client_safely(cls._turbo_auth_client)
                cls._turbo_auth_client = None

            cls._turbo_auth_slot = slot
            auth_client = TelegramClient(
                StringSession(),
                API_ID,
                API_HASH,
                flood_sleep_threshold=0,
                connection_retries=5,
                retry_delay=2,
                auto_reconnect=True,
                timeout=15,
            )
            auth_client._is_secondary_client = slot != 1
            auth_client._turbo_slot = slot
            cls._turbo_auth_client = auth_client
            await auth_client.connect()
            qr = await auth_client.qr_login()
            exp_ts, exp_in = cls._compute_qr_expiry(qr)
            cls._turbo_qr_login = qr
            cls._turbo_qr_expires_at = exp_ts
            cls._turbo_qr_status = {"status": "waiting", "slot": slot}
            cls._turbo_qr_wait_task = asyncio.create_task(cls._wait_add_turbo_qr_login(qr, slot, auth_client))
            return {
                "status": "waiting",
                "slot": slot,
                "url": qr.url,
                "token_url": qr.url,
                "qr_image": generate_qr_data_url(qr.url),
                "expires": str(getattr(qr, "expires", "")),
                "expires_at": exp_ts,
                "expires_in": exp_in,
            }

    @classmethod
    async def _wait_add_turbo_qr_login(cls, qr: Any, slot: int, auth_client: Optional[TelegramClient] = None):
        target_client = auth_client or cls._turbo_auth_client
        detach_observer = cls._attach_qr_scan_observer(
            target_client, "_turbo_qr_status", "_turbo_auth_client"
        )
        try:
            await qr.wait()
            if cls._turbo_auth_client is not target_client:
                await cls._close_client_safely(target_client)
                return
            profile = await cls._ensure_distinct_account(target_client, target_slot=slot)
            cls._turbo_auth_client = None
            me_info = await cls._activate_turbo_slot(slot, target_client, profile)
            cls._turbo_qr_status = {"status": "authorized", "slot": slot, "user": me_info}
            logger.info(f"✅ Account slot #{slot} QR login successful: {me_info.get('name')}")
        except DuplicateAccountError as dup_err:
            logger.warning(f"Rejected duplicate Telegram account for slot #{slot}: {dup_err}")
            await cls._close_client_safely(target_client)
            if cls._turbo_auth_client is target_client:
                cls._turbo_auth_client = None
                cls._turbo_qr_status = {"status": "error", "message": str(dup_err), "duplicate_account": True}
        except SessionPasswordNeededError:
            if cls._turbo_auth_client is not target_client:
                return
            hint = await cls._prefetch_2fa_password(target_client)
            status_payload: Dict[str, Any] = {
                "status": "2fa_required",
                "slot": slot,
                "message": "Two-Step Verification (2FA) is enabled on this Telegram account.",
            }
            if hint:
                status_payload["hint"] = hint
            cls._turbo_qr_status = status_payload
        except asyncio.TimeoutError:
            await cls._close_client_safely(target_client)
            if cls._turbo_auth_client is target_client:
                cls._turbo_auth_client = None
                cls._turbo_qr_status = {"status": "expired", "message": "QR code expired. Please refresh and scan again."}
        except asyncio.CancelledError:
            if cls._turbo_auth_client is target_client:
                cls._turbo_qr_status = {"status": "cancelled"}
        except Exception as e:
            logger.warning(f"Account slot #{slot} QR login wait error: {e}")
            await cls._close_client_safely(target_client)
            if cls._turbo_auth_client is target_client:
                cls._turbo_auth_client = None
                cls._turbo_qr_status = {"status": "error", "message": str(e)}
        finally:
            detach_observer()

    @classmethod
    def get_add_turbo_qr_status(cls) -> dict:
        return cls._enrich_qr_status(cls._turbo_qr_status, cls._turbo_qr_expires_at)

    @classmethod
    async def cancel_add_turbo_auth(cls) -> dict:
        """Cancels any pending Add-Account QR/OTP login attempt cleanly."""
        async with cls._turbo_add_lock:
            if cls._turbo_qr_wait_task and not cls._turbo_qr_wait_task.done():
                cls._turbo_qr_wait_task.cancel()
            if cls._turbo_auth_client is not None:
                await cls._close_client_safely(cls._turbo_auth_client)
                cls._turbo_auth_client = None
            cls._turbo_auth_slot = None
            cls._turbo_qr_login = None
            cls._turbo_qr_status = {"status": "idle"}
        return {"status": "cancelled"}

    @classmethod
    async def send_add_turbo_login_code(cls, phone: str) -> dict:
        if not API_ID or not API_HASH:
            raise ValueError("TG_API_ID and TG_API_HASH must be configured.")
        slot = await cls.get_next_turbo_slot()
        async with cls._turbo_add_lock:
            if cls._turbo_qr_wait_task and not cls._turbo_qr_wait_task.done():
                cls._turbo_qr_wait_task.cancel()
            if cls._turbo_auth_client is not None:
                await cls._close_client_safely(cls._turbo_auth_client)
                cls._turbo_auth_client = None
            cls._turbo_auth_slot = slot
            auth_client = TelegramClient(
                StringSession(),
                API_ID,
                API_HASH,
                flood_sleep_threshold=0,
                connection_retries=5,
                retry_delay=2,
                auto_reconnect=True,
                timeout=15,
            )
            auth_client._is_secondary_client = slot != 1
            auth_client._turbo_slot = slot
            cls._turbo_auth_client = auth_client
            await auth_client.connect()
            sent_code = await auth_client.send_code_request(phone)
            return {
                "slot": slot,
                "phone": phone,
                "phone_code_hash": sent_code.phone_code_hash,
                "timeout": getattr(sent_code, "timeout", 60),
            }

    @classmethod
    async def sign_in_add_turbo_with_code(cls, phone: str, code: str, phone_code_hash: str) -> dict:
        auth_client = cls._turbo_auth_client
        if auth_client is None:
            raise SessionExpiredAuthError("Authentication session expired. Please request a new code.")
        if not auth_client.is_connected():
            await auth_client.connect()
        slot = cls._turbo_auth_slot or await cls.get_next_turbo_slot()
        try:
            await auth_client.sign_in(phone=phone, code=code, phone_code_hash=phone_code_hash)
            profile = await cls._ensure_distinct_account(auth_client, target_slot=slot)
            cls._turbo_auth_client = None
            cls._turbo_auth_slot = None
            me_info = await cls._activate_turbo_slot(slot, auth_client, profile)
            cls._turbo_qr_status = {"status": "authorized", "slot": slot, "user": me_info}
            return {"status": "authorized", "authenticated": True, "slot": slot, "user": me_info}
        except DuplicateAccountError:
            await cls._close_client_safely(auth_client)
            cls._turbo_auth_client = None
            cls._turbo_auth_slot = None
            raise
        except SessionPasswordNeededError:
            hint = await cls._prefetch_2fa_password(auth_client)
            payload: Dict[str, Any] = {
                "status": "2fa_required",
                "slot": slot,
                "message": "Two-Step Verification (2FA) is enabled on this Telegram account.",
            }
            if hint:
                payload["hint"] = hint
            return payload

    @classmethod
    async def sign_in_add_turbo_with_2fa(cls, password: str) -> dict:
        auth_client = cls._turbo_auth_client
        if auth_client is None:
            cls._turbo_qr_status = {"status": "idle"}
            raise SessionExpiredAuthError("Authentication session expired. Please start login again.")
        slot = cls._turbo_auth_slot or await cls.get_next_turbo_slot()
        try:
            await cls._complete_2fa_signin(auth_client, password)
            profile = await cls._ensure_distinct_account(auth_client, target_slot=slot)
            cls._turbo_auth_client = None
            cls._turbo_auth_slot = None
            me_info = await cls._activate_turbo_slot(slot, auth_client, profile)
            cls._turbo_qr_status = {"status": "authorized", "slot": slot, "user": me_info}
            return {"status": "authorized", "authenticated": True, "slot": slot, "user": me_info}
        except SessionExpiredAuthError:
            cls._turbo_auth_client = None
            cls._turbo_auth_slot = None
            cls._turbo_qr_status = {"status": "idle"}
            raise
        except DuplicateAccountError:
            await cls._close_client_safely(auth_client)
            cls._turbo_auth_client = None
            cls._turbo_auth_slot = None
            cls._turbo_qr_status = {"status": "idle"}
            raise

    @classmethod
    async def import_add_turbo_session_string(cls, session_string: str) -> dict:
        if not session_string or not session_string.strip():
            raise ValueError("Session string cannot be empty.")
        clean_str = session_string.strip()
        client = TelegramClient(
            StringSession(clean_str),
            API_ID,
            API_HASH,
            flood_sleep_threshold=0,
            connection_retries=5,
            retry_delay=2,
            auto_reconnect=True,
            timeout=15,
        )
        await client.connect()
        if not await client.is_user_authorized():
            await cls._close_client_safely(client)
            raise ValueError("The provided session string is invalid or expired.")
        try:
            profile = await cls._ensure_distinct_account(client, target_slot=None)
            slot = await cls.get_next_turbo_slot()
        except Exception:
            await cls._close_client_safely(client)
            raise
        me_info = await cls._activate_turbo_slot(slot, client, profile)
        return {"status": "authorized", "authenticated": True, "slot": slot, "user": me_info}

    @classmethod
    async def logout_turbo_slot(cls, slot: int) -> dict:
        """Logs out and removes a linked Turbo account slot (2..MAX_TURBO_ACCOUNTS)."""
        if slot == 2:
            return await cls.logout_secondary()
        if slot < 3 or slot > MAX_TURBO_ACCOUNTS:
            raise ValueError(f"Invalid Turbo account slot: {slot}")

        lock = cls._get_extra_lock(slot)
        async with lock:
            client = cls._extra_clients.pop(slot, None)
            if client and client.is_connected():
                try:
                    await client.log_out()
                except Exception as e:
                    logger.debug(f"Turbo slot #{slot} logout notice: {e}")
                try:
                    await client.disconnect()
                except Exception:
                    pass
            cls._cached_extra_me.pop(slot, None)
            from app.services.app_settings_store import delete_session_sqlite_files
            delete_session_sqlite_files(cls._turbo_slot_path(slot))
            remaining = [s for s in cls._load_persisted_extra_slots() if s != slot]
            cls._save_persisted_extra_slots(remaining)
            cls.sync_tier_limits()
            return {"status": "logged_out", "slot": slot}

    @classmethod
    async def disconnect(cls):
        """Cleanly disconnect all clients on shutdown."""
        if cls._qr_wait_task and not cls._qr_wait_task.done():
            cls._qr_wait_task.cancel()
        if cls._secondary_qr_wait_task and not cls._secondary_qr_wait_task.done():
            cls._secondary_qr_wait_task.cancel()
        if cls._turbo_qr_wait_task and not cls._turbo_qr_wait_task.done():
            cls._turbo_qr_wait_task.cancel()

        async with cls._lock:
            if cls._client is not None:
                logger.info("Disconnecting Telethon user client...")
                try:
                    from app.services.telegram_sync import telegram_sync_service
                    await telegram_sync_service.detach_client(cls._client, clear_scope_state=False)
                except Exception:
                    pass
                try:
                    if cls._client.is_connected():
                        await cls._client.disconnect()
                except Exception as e:
                    logger.error(f"Error during user client disconnect: {e}")
                finally:
                    cls._client = None
                    cls._is_ready = False

        async with cls._secondary_lock:
            if cls._secondary_client is not None:
                logger.info("Disconnecting Telethon secondary client...")
                try:
                    if cls._secondary_client.is_connected():
                        await cls._secondary_client.disconnect()
                except Exception as e:
                    logger.error(f"Error during secondary client disconnect: {e}")
                finally:
                    cls._secondary_client = None
                    cls._is_secondary_ready = False

            if cls._secondary_auth_client is not None:
                try:
                    if cls._secondary_auth_client.is_connected():
                        await cls._secondary_auth_client.disconnect()
                except Exception:
                    pass
                finally:
                    cls._secondary_auth_client = None

        async with cls._turbo_add_lock:
            if cls._turbo_auth_client is not None:
                try:
                    if cls._turbo_auth_client.is_connected():
                        await cls._turbo_auth_client.disconnect()
                except Exception:
                    pass
                finally:
                    cls._turbo_auth_client = None
                    cls._turbo_auth_slot = None

        for slot in list(cls._extra_clients.keys()):
            ec = cls._extra_clients.pop(slot, None)
            if ec is not None:
                try:
                    if ec.is_connected():
                        await ec.disconnect()
                except Exception:
                    pass

        await sender_pool.disconnect_all()


from contextlib import asynccontextmanager


class MTProtoSenderPool:
    """
    High-Throughput Multi-Connection MTProto Sender Pool.
    Maintains multiple persistent TCP sockets to Telegram MTProto DCs.
    Allows parallel HTTP Range streams (e.g. Free Download Manager with 8-16 segments)
    to achieve 18-30+ MB/s aggregate throughput by eliminating single-socket serialization
    and preventing socket exhaustion / FloodWait.
    """
    def __init__(self, max_per_dc: int = 32):
        self.max_per_dc = max_per_dc
        self._semaphores: Dict[Any, asyncio.Semaphore] = {}
        self._bulk_semaphores: Dict[Any, asyncio.Semaphore] = {}
        self._idle_senders: Dict[Any, list] = {}
        self._active_senders: Dict[Any, set] = {}
        self._auth_keys: Dict[Any, Any] = {}
        self._last_active: Dict[Any, float] = {}
        self._export_auth_cooldowns: Dict[Tuple[int, int], float] = {}
        self._dc_circuits: Dict[Tuple[int, int], float] = {}
        self._dc_failures: Dict[Tuple[int, int], int] = {}
        self._prewarming_keys: Set[Any] = set()
        self._keepalive_task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()
        self._create_lock = asyncio.Lock()

    def _is_dc_circuit_open(self, client: Any, dc_id: int) -> bool:
        key = (id(client), dc_id)
        until = self._dc_circuits.get(key, 0.0)
        return time.monotonic() < until

    def _record_dc_failure(self, client: Any, dc_id: int) -> None:
        key = (id(client), dc_id)
        fails = self._dc_failures.get(key, 0) + 1
        self._dc_failures[key] = fails
        if fails >= 3:
            backoff_s = min(60.0, 15.0 * (2 ** min(2, fails - 3)))
            self._dc_circuits[key] = time.monotonic() + backoff_s
            logger.warning(f"MTProtoPool: Tripped DC {dc_id} circuit breaker for {backoff_s:.0f}s after {fails} consecutive failures")

    def _record_dc_success(self, client: Any, dc_id: int) -> None:
        key = (id(client), dc_id)
        self._dc_failures[key] = 0
        self._dc_circuits.pop(key, None)

    def _get_key(self, client: Any, dc_id: int):
        slot = getattr(client, "_turbo_slot", None)
        if isinstance(slot, int) and not isinstance(slot, bool):
            base = dc_id if slot <= 1 else (f"sec_{dc_id}" if slot == 2 else f"sec{slot}_{dc_id}")
        elif client is not None and getattr(client, "_is_secondary_client", False) is True:
            base = f"sec_{dc_id}"
        else:
            base = dc_id
        import uuid as _uuid
        tenant_uid = getattr(client, "_tenant_user_id", None) if client is not None else None
        if isinstance(tenant_uid, (str, _uuid.UUID)):
            t_clean = str(tenant_uid).strip()
            if t_clean and t_clean not in ("default", "None"):
                return f"u_{t_clean}_{base}"
        return base

    def get_semaphore(self, dc_id: Any, client: Any = None) -> asyncio.Semaphore:
        if isinstance(dc_id, int):
            key = self._get_key(client, dc_id)
        elif client is not None and isinstance(client, int):
            key = self._get_key(dc_id, client)
        else:
            key = dc_id

        if key not in self._semaphores:
            self._semaphores[key] = asyncio.Semaphore(self.max_per_dc)
        return self._semaphores[key]

    def get_bulk_semaphore(self, key: Any) -> asyncio.Semaphore:
        if key not in self._bulk_semaphores:
            max_bulk = max(1, self.max_per_dc - 4) if self.max_per_dc > 8 else self.max_per_dc
            self._bulk_semaphores[key] = asyncio.Semaphore(max_bulk)
        return self._bulk_semaphores[key]

    def set_max_senders(self, max_per_dc: int):
        if self.max_per_dc == max_per_dc:
            return
        self.max_per_dc = max_per_dc
        for dc_id in list(self._semaphores.keys()):
            if dc_id not in self._active_senders or not self._active_senders[dc_id]:
                self._semaphores[dc_id] = asyncio.Semaphore(max_per_dc)
        max_bulk = max(1, max_per_dc - 4) if max_per_dc > 8 else max_per_dc
        for k in list(self._bulk_semaphores.keys()):
            if k not in self._active_senders or not self._active_senders[k]:
                self._bulk_semaphores[k] = asyncio.Semaphore(max_bulk)

    async def prewarm_dc(self, client: Any, dc_id: int, target_hot_senders: int = 2) -> None:
        if client is None:
            return
        if hasattr(client, "is_connected") and not client.is_connected():
            try:
                await asyncio.wait_for(client.connect(), timeout=5.0)
            except Exception:
                return

        key = self._get_key(client, dc_id)
        self._ensure_keepalive(client)

        async with self._lock:
            if not hasattr(self, "_prewarming_keys"):
                self._prewarming_keys = set()
            if key in self._prewarming_keys:
                return
            self._prewarming_keys.add(key)

            current_idles = [s for s in self._idle_senders.get(key, []) if s.is_connected()]
            self._idle_senders[key] = current_idles
            active_count = len(self._active_senders.get(key, set()))
            to_create = max(0, min(target_hot_senders - len(current_idles), self.max_per_dc - (len(current_idles) + active_count)))

        try:
            for _ in range(to_create):
                try:
                    sender = await self._create_sender(client, dc_id)
                    if sender:
                        async with self._lock:
                            self._idle_senders.setdefault(key, []).append(sender)
                            self._last_active[sender] = time.time()
                        logger.debug(f"MTProtoPool: Pre-warmed hot sender for DC {dc_id} (key={key})")
                except Exception as e:
                    logger.debug(f"MTProtoPool: Pre-warm sender for DC {dc_id} skipped: {e}")
                    break
        finally:
            async with self._lock:
                self._prewarming_keys.discard(key)

    def _ensure_keepalive(self, client):
        if self._keepalive_task is None or self._keepalive_task.done():
            try:
                self._keepalive_task = asyncio.create_task(self._keepalive_loop(client))
            except RuntimeError:
                pass

    async def _keepalive_loop(self, client):
        """Pings active idle senders on demand, reaps >120s stale senders, and exits when pool is idle."""
        while True:
            try:
                await asyncio.sleep(20.0)
                now = time.time()
                senders_to_ping = []
                stale_senders = []
                async with self._lock:
                    has_senders = any(self._idle_senders.values()) or any(self._active_senders.values())
                    if not has_senders:
                        break
                    for key, idles in list(self._idle_senders.items()):
                        for s in list(idles):
                            idle_for = now - self._last_active.get(s, 0)
                            if idle_for >= 120.0:
                                stale_senders.append((key, s))
                                idles.remove(s)
                                self._last_active.pop(s, None)
                            elif idle_for >= 18.0:
                                senders_to_ping.append((key, s))

                for key, s in stale_senders:
                    logger.debug(f"MTProtoPool: Reaped >120s idle sender on {key}")
                    try:
                        await s.disconnect()
                    except Exception:
                        pass

                for key, s in senders_to_ping:
                    base_key = key
                    if isinstance(key, str) and key.startswith("u_"):
                        parts = key.split("_", 2)
                        base_key = parts[2] if len(parts) == 3 else key
                    if isinstance(base_key, str) and base_key.startswith("sec_"):
                        target_client = TelegramClientManager._secondary_client or client
                    elif isinstance(base_key, str) and base_key.startswith("sec"):
                        slot_prefix = base_key.split("_", 1)[0].replace("sec", "")
                        slot_num = int(slot_prefix) if slot_prefix.isdigit() else 2
                        target_client = TelegramClientManager._extra_clients.get(slot_num) or client
                    else:
                        target_client = client or TelegramClientManager._client

                    if not s.is_connected():
                        async with self._lock:
                            if key in self._idle_senders and s in self._idle_senders[key]:
                                self._idle_senders[key].remove(s)
                            self._last_active.pop(s, None)
                        try:
                            await s.disconnect()
                        except Exception:
                            pass
                        continue
                    try:
                        await asyncio.wait_for(
                            target_client._call(s, functions.PingRequest(ping_id=secrets.randbits(31))),
                            timeout=2.0
                        )
                        self._last_active[s] = time.time()
                    except Exception:
                        logger.debug(f"MTProtoPool: Evicted stale idle sender on {key}")
                        async with self._lock:
                            if key in self._idle_senders and s in self._idle_senders[key]:
                                self._idle_senders[key].remove(s)
                            self._last_active.pop(s, None)
                        try:
                            await s.disconnect()
                        except Exception:
                            pass
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(f"MTProtoPool keepalive notice: {e}")

    async def _create_sender(self, client, dc_id: int) -> MTProtoSender:
        current_dc = getattr(getattr(client, "session", None), "dc_id", None)
        if current_dc and current_dc == dc_id:
            dc = await client._get_dc(dc_id)
            s = MTProtoSender(client.session.auth_key, loggers=client._log)
            conn = client._connection(
                dc.ip_address, dc.port, dc.id,
                loggers=client._log, proxy=client._proxy, local_addr=client._local_addr
            )
            try:
                await asyncio.wait_for(s.connect(conn), timeout=15.0)
                self._last_active[s] = time.time()
                return s
            except Exception:
                try:
                    await s.disconnect()
                except Exception:
                    pass
                raise
        else:
            exp_key = (id(client), dc_id)
            now_mono = time.monotonic()
            exp_until = self._export_auth_cooldowns.get(exp_key, 0.0)
            if now_mono < exp_until:
                rem_secs = max(1, int(exp_until - now_mono + 0.999))
                from telethon import errors as _tg_errors
                raise _tg_errors.FloodWaitError(request=None, capture=rem_secs)

            async with self._create_lock:
                now_mono = time.monotonic()
                exp_until = self._export_auth_cooldowns.get(exp_key, 0.0)
                if now_mono < exp_until:
                    rem_secs = max(1, int(exp_until - now_mono + 0.999))
                    from telethon import errors as _tg_errors
                    raise _tg_errors.FloodWaitError(request=None, capture=rem_secs)

                sender = None
                try:
                    if hasattr(client, "is_connected") and not client.is_connected():
                        try:
                            await asyncio.wait_for(client.connect(), timeout=8.0)
                        except Exception:
                            pass
                    dc = await client._get_dc(dc_id)
                    sender = MTProtoSender(None, loggers=client._log)
                    conn = client._connection(
                        dc.ip_address, dc.port, dc.id,
                        loggers=client._log, proxy=client._proxy, local_addr=client._local_addr
                    )
                    await asyncio.wait_for(sender.connect(conn), timeout=15.0)
                    auth = await asyncio.wait_for(
                        client(functions.auth.ExportAuthorizationRequest(dc_id)),
                        timeout=10.0
                    )
                    init_req_copy = copy.copy(client._init_request)
                    init_req_copy.query = functions.auth.ImportAuthorizationRequest(id=auth.id, bytes=auth.bytes)
                    req = functions.InvokeWithLayerRequest(LAYER, init_req_copy)
                    await asyncio.wait_for(sender.send(req), timeout=10.0)
                    sender.dc_id = dc_id
                    sender._is_independent = True
                    self._last_active[sender] = time.time()
                    return sender
                except Exception as e:
                    if sender:
                        try:
                            await sender.disconnect()
                        except Exception:
                            pass
                    from telethon import errors as _tg_errors
                    if isinstance(e, _tg_errors.FloodWaitError):
                        wait_s = max(1, int(getattr(e, "seconds", 5) or 5))
                        self._export_auth_cooldowns[exp_key] = time.monotonic() + wait_s + 1.0
                        try:
                            from app.services.rate_governor import rate_governor
                            rate_governor.report_flood_wait(wait_s, f"ExportAuthorization DC {dc_id}", client=client)
                        except Exception:
                            pass
                        raise
                    logger.debug(f"Export authorization for DC {dc_id} delegated to Telethon borrower: {e}")
                    try:
                        if hasattr(client, "is_connected") and not client.is_connected():
                            try:
                                await asyncio.wait_for(client.connect(), timeout=8.0)
                            except Exception:
                                pass
                        borrowed_sender = await asyncio.wait_for(client._borrow_exported_sender(dc_id), timeout=8.0)
                        self._last_active[borrowed_sender] = time.time()
                        return borrowed_sender
                    except Exception as fe:
                        if hasattr(client, "_borrowed_senders") and isinstance(client._borrowed_senders, dict):
                            client._borrowed_senders.pop(dc_id, None)
                        raise fe

    async def acquire(self, client, dc_id: int, priority: bool = False) -> MTProtoSender:
        key = self._get_key(client, dc_id)
        bulk_sem = None
        if not priority:
            bulk_sem = self.get_bulk_semaphore(key)
            await bulk_sem.acquire()
        sem = self.get_semaphore(key)
        try:
            await sem.acquire()
        except BaseException:
            if bulk_sem:
                try:
                    bulk_sem.release()
                except ValueError:
                    pass
            raise
        sender = None
        self._ensure_keepalive(client)
        try:
            async with self._lock:
                if key not in self._idle_senders:
                    self._idle_senders[key] = []
                if key not in self._active_senders:
                    self._active_senders[key] = set()

                idle_list = self._idle_senders[key]
                while idle_list:
                    candidate = idle_list.pop()
                    last_used = self._last_active.get(candidate, 0)
                    if (time.time() - last_used) > 45.0:
                        try:
                            await asyncio.wait_for(
                                client._call(candidate, functions.PingRequest(ping_id=secrets.randbits(31))),
                                timeout=1.0
                            )
                            self._last_active[candidate] = time.time()
                            sender = candidate
                            break
                        except Exception:
                            try:
                                await candidate.disconnect()
                            except Exception:
                                pass
                            self._last_active.pop(candidate, None)
                            continue
                    elif candidate.is_connected():
                        self._last_active[candidate] = time.time()
                        sender = candidate
                        break
                    try:
                        await candidate.disconnect()
                    except Exception:
                        pass
                    self._last_active.pop(candidate, None)

            if hasattr(client, "_borrowed_senders") and isinstance(client._borrowed_senders, dict):
                borrowed_entry = client._borrowed_senders.get(dc_id)
                if borrowed_entry and len(borrowed_entry) > 1:
                    b_sender = borrowed_entry[1]
                    if b_sender and not b_sender.is_connected():
                        client._borrowed_senders.pop(dc_id, None)

            if sender is None:
                if self._is_dc_circuit_open(client, dc_id):
                    raise RuntimeError(f"DC {dc_id} circuit breaker open; skipping Telethon sender creation")
                current_dc = getattr(getattr(client, "session", None), "dc_id", None)
                if current_dc and current_dc != dc_id:
                    borrowed_entry = getattr(client, "_borrowed_senders", {}).get(dc_id)
                    if borrowed_entry and len(borrowed_entry) > 1:
                        b_sender = borrowed_entry[1]
                        async with self._lock:
                            is_in_use = b_sender in self._active_senders.get(key, set())
                        if b_sender and b_sender.is_connected() and not is_in_use:
                            sender = b_sender
                            self._last_active[sender] = time.time()
                            self._record_dc_success(client, dc_id)
                            logger.debug(f"MTProtoPool: Fast-reused Telethon exported sender for DC {dc_id} (0ms TTFB)")
                    if sender is None and len(self._active_senders.get(key, set())) == 0:
                        exp_key = (id(client), dc_id)
                        exp_until = self._export_auth_cooldowns.get(exp_key, 0.0)
                        in_flight_borrows = getattr(self, "_in_flight_borrows", None)
                        if in_flight_borrows is None:
                            in_flight_borrows = set()
                            self._in_flight_borrows = in_flight_borrows
                        if time.monotonic() >= exp_until and key not in in_flight_borrows:
                            in_flight_borrows.add(key)
                            try:
                                sender = await asyncio.wait_for(client._borrow_exported_sender(dc_id), timeout=8.0)
                                self._last_active[sender] = time.time()
                                self._record_dc_success(client, dc_id)
                                logger.info(f"MTProtoPool: Borrowed exported MTProto sender for DC {dc_id}")
                            except Exception as fe:
                                if isinstance(fe, errors.FloodWaitError):
                                    wait_s = max(1, int(getattr(fe, "seconds", 5) or 5))
                                    self._export_auth_cooldowns[exp_key] = time.monotonic() + wait_s + 1.0
                                logger.debug(f"Borrow fallback: {fe}")
                                if hasattr(client, "_borrowed_senders") and isinstance(client._borrowed_senders, dict):
                                    client._borrowed_senders.pop(dc_id, None)
                            finally:
                                in_flight_borrows.discard(key)

            if sender is None:
                try:
                    sender = await self._create_sender(client, dc_id)
                    self._record_dc_success(client, dc_id)
                    logger.info(f"MTProtoPool: Connected new parallel MTProto sender for DC {dc_id}")
                except Exception as ce:
                    err_msg = f"{type(ce).__name__}: {ce}" if str(ce) else type(ce).__name__
                    logger.debug(f"Parallel MTProto sender init for DC {dc_id} redirected to borrower: {err_msg}")
                    current_dc = getattr(getattr(client, "session", None), "dc_id", None)
                    if current_dc and current_dc == dc_id:
                        sender = getattr(client, "_sender", None)
                        if sender is None:
                            self._record_dc_failure(client, dc_id)
                    else:
                        exp_key = (id(client), dc_id)
                        exp_until = self._export_auth_cooldowns.get(exp_key, 0.0)
                        if time.monotonic() >= exp_until:
                            try:
                                if hasattr(client, "is_connected") and not client.is_connected():
                                    try:
                                        await asyncio.wait_for(client.connect(), timeout=8.0)
                                    except Exception:
                                        pass
                                sender = await asyncio.wait_for(client._borrow_exported_sender(dc_id), timeout=10.0)
                                self._last_active[sender] = time.time()
                                self._record_dc_success(client, dc_id)
                                logger.info(f"MTProtoPool: Borrowed exported MTProto sender for DC {dc_id}")
                            except Exception as fe:
                                if isinstance(fe, errors.FloodWaitError):
                                    wait_s = max(1, int(getattr(fe, "seconds", 5) or 5))
                                    self._export_auth_cooldowns[exp_key] = time.monotonic() + wait_s + 1.0
                                self._record_dc_failure(client, dc_id)
                                err_f = f"{type(fe).__name__}: {fe}" if str(fe) else type(fe).__name__
                                logger.warning(f"Fallback borrow sender for DC {dc_id} failed: {err_f}")
                                if hasattr(client, "_borrowed_senders") and isinstance(client._borrowed_senders, dict):
                                    client._borrowed_senders.pop(dc_id, None)
                                sender = None
                        else:
                            self._record_dc_failure(client, dc_id)
                            sender = None

            if sender is None:
                raise RuntimeError(f"Unable to establish MTProto connection for DC {dc_id}")

            if sender and sender != getattr(client, "_sender", None):
                async with self._lock:
                    self._active_senders.setdefault(key, set()).add(sender)
                self._last_active[sender] = time.time()
                logger.debug(f"MTProtoPool: Leased MTProto sender for DC {dc_id} (active: {len(self._active_senders[key])})")
            return sender
        except BaseException:
            try:
                sem.release()
            except ValueError:
                pass
            if bulk_sem:
                try:
                    bulk_sem.release()
                except ValueError:
                    pass
            if sender is not None and sender != getattr(client, "_sender", None):
                try:
                    from app.task_utils import spawn_background_task
                    spawn_background_task(sender.disconnect(), name=f"sender_disconnect_dc_{dc_id}", task_logger=logger)
                except Exception:
                    pass
            raise

    async def release(self, client, dc_id: int, sender: MTProtoSender, healthy: bool = True, priority: bool = False):
        """Returns sender to idle cache or disposes of broken socket, always releasing semaphore slot."""
        key = self._get_key(client, dc_id)
        current_dc = getattr(getattr(client, "session", None), "dc_id", None)
        try:
            if sender and sender != getattr(client, "_sender", None):
                is_foreign = current_dc is not None and current_dc != dc_id
                borrowed = None
                if hasattr(client, "_borrowed_senders") and isinstance(client._borrowed_senders, dict):
                    borrowed_entry = client._borrowed_senders.get(dc_id)
                    if borrowed_entry and len(borrowed_entry) > 1:
                        borrowed = borrowed_entry[1]

                async with self._lock:
                    if key in self._active_senders:
                        self._active_senders[key].discard(sender)

                if not healthy:
                    try:
                        await sender.disconnect()
                    except Exception:
                        pass
                    self._last_active.pop(sender, None)
                    if hasattr(client, "_borrowed_senders") and isinstance(client._borrowed_senders, dict):
                        if sender == borrowed or dc_id in client._borrowed_senders:
                            client._borrowed_senders.pop(dc_id, None)
                    async with self._lock:
                        if key in self._idle_senders:
                            self._idle_senders[key] = [s for s in self._idle_senders[key] if s != sender]
                elif sender == borrowed or (is_foreign and getattr(sender, "_is_independent", None) is not True and hasattr(client, "_return_exported_sender")):
                    self._last_active[sender] = time.time()
                    if hasattr(client, "_return_exported_sender"):
                        try:
                            await client._return_exported_sender(sender)
                        except Exception:
                            pass
                else:
                    async with self._lock:
                        if sender.is_connected():
                            self._last_active[sender] = time.time()
                            if key not in self._idle_senders:
                                self._idle_senders[key] = []
                            if sender not in self._idle_senders[key]:
                                self._idle_senders[key].append(sender)
                        else:
                            self._last_active.pop(sender, None)
                            if hasattr(client, "_borrowed_senders") and isinstance(client._borrowed_senders, dict):
                                if sender == borrowed or dc_id in client._borrowed_senders:
                                    client._borrowed_senders.pop(dc_id, None)
                            try:
                                await sender.disconnect()
                            except Exception:
                                pass
        finally:
            sem = self.get_semaphore(key)
            try:
                sem.release()
            except ValueError:
                pass
            if not priority:
                bulk_sem = self.get_bulk_semaphore(key)
                try:
                    bulk_sem.release()
                except ValueError:
                    pass

    @asynccontextmanager
    async def borrow(self, client, dc_id: int, priority: bool = False):
        """Context manager for acquiring and safely returning a pooled sender."""
        sender = await self.acquire(client, dc_id, priority=priority)
        healthy = True
        try:
            yield sender
        except (ConnectionResetError, ConnectionError, BrokenPipeError, OSError, asyncio.TimeoutError):
            healthy = False
            raise
        except errors.FloodWaitError:
            healthy = True
            raise
        except asyncio.CancelledError:
            healthy = False
            raise
        except BaseException:
            if sender and not sender.is_connected():
                healthy = False
            raise
        finally:
            await asyncio.shield(self.release(client, dc_id, sender, healthy=healthy, priority=priority))

    async def purge_dc(self, dc_id: int, client=None):
        dc_suffix = f"_{dc_id}"
        async with self._lock:
            all_keys = set(self._idle_senders.keys()) | set(self._active_senders.keys())
            keys_to_purge = [
                k for k in all_keys
                if k == dc_id or (isinstance(k, str) and (k == f"sec_{dc_id}" or k.endswith(dc_suffix)))
            ]
            for k in keys_to_purge:
                idle = self._idle_senders.pop(k, [])
                for s in idle:
                    self._last_active.pop(s, None)
                    try:
                        await s.disconnect()
                    except Exception:
                        pass
                active = self._active_senders.get(k, set()).copy()
                for s in active:
                    self._last_active.pop(s, None)
                    try:
                        await s.disconnect()
                    except Exception:
                        pass
                self._active_senders.pop(k, None)

        if client is not None:
            clients = [client]
        else:
            clients = [
                getattr(TelegramClientManager, "_client", None),
                getattr(TelegramClientManager, "_secondary_client", None),
                *list(getattr(TelegramClientManager, "_extra_clients", {}).values()),
            ]
        for c in clients:
            if c and hasattr(c, "_borrowed_senders") and isinstance(c._borrowed_senders, dict):
                borrowed_entry = c._borrowed_senders.pop(dc_id, None)
                if borrowed_entry and len(borrowed_entry) > 1 and borrowed_entry[1]:
                    try:
                        await borrowed_entry[1].disconnect()
                    except Exception:
                        pass

    async def disconnect_all(self, client=None):
        if self._keepalive_task and not self._keepalive_task.done():
            self._keepalive_task.cancel()
        async with self._lock:
            for dc_id, senders in self._idle_senders.items():
                for s in senders:
                    try:
                        await s.disconnect()
                    except Exception:
                        pass
            for dc_id, senders in self._active_senders.items():
                for s in senders:
                    try:
                        await s.disconnect()
                    except Exception:
                        pass
            self._idle_senders.clear()
            self._active_senders.clear()
            self._semaphores.clear()
            self._last_active.clear()
            self._dc_circuits.clear()
            self._dc_failures.clear()
            self._export_auth_cooldowns.clear()
            if hasattr(self, "_prewarming_keys"):
                self._prewarming_keys.clear()

        if client is not None:
            clients = [client]
        else:
            clients = [
                getattr(TelegramClientManager, "_client", None),
                getattr(TelegramClientManager, "_secondary_client", None),
                *list(getattr(TelegramClientManager, "_extra_clients", {}).values()),
            ]
        for c in clients:
            if c and hasattr(c, "_borrowed_senders") and isinstance(c._borrowed_senders, dict):
                for b_dc, borrowed_entry in list(c._borrowed_senders.items()):
                    if borrowed_entry and len(borrowed_entry) > 1 and borrowed_entry[1]:
                        try:
                            await borrowed_entry[1].disconnect()
                        except Exception:
                            pass
                c._borrowed_senders.clear()


sender_pool = MTProtoSenderPool(max_per_dc=32)
