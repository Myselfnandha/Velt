"""Account-scoped real-time Telegram synchronization engine (Sync & Messaging v2).

Features:
- Account-scoped `AccountSyncSession` coordinator keyed by `(tenant_id, account_id)` supporting both
  legacy single-user clients and multi-tenant clients simultaneously.
- Registers Telethon update handlers BEFORE triggering single-flight `catch_up()` with bounded retries
  and exponential backoff.
- Never installs redundant update receivers on dedicated download/streaming-only clients
  (`_download_only=True`, `_turbo_role='turbo'`, or `_is_secondary_client=True` unless explicitly opted in).
- Handles `NewMessage`, `MessageEdited`, `MessageDeleted`, and `MessageRead`, deduplicating across
  primary and secondary sessions on `(account_id, canonical_peer_id, msg_id, kind, fingerprint)`.
- Persists bounded versioned v2 events in `sync_journal`, indexes message->peer mappings for
  incomplete `UpdateDeleteMessages`, maintains accurate unread counts (never incrementing on edits,
  duplicates, or outgoing messages), emits compact `chats:dialog_delta` instead of full dialog lists,
  and isolates Cinema cache updates from chat delivery.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import dataclass, field
import hashlib
import logging
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

from telethon import events
from telethon.errors import FloodWaitError

from app.services.message_serializer import serialize_message
from app.services.peer_identity import (
    AmbiguousPeerIdError,
    canonical_id_from_entity,
    get_cached_account_id,
    normalize_tenant_id,
    peer_registry,
    peer_resolver,
    resolve_authorized_account_id,
)
from app.services.sync_journal import PROTOCOL_VERSION, sync_journal
from app.task_utils import spawn_background_task

logger = logging.getLogger("telegram_sync")

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".wmv", ".m4v", ".ts", ".m2ts"}

_MAX_DEDUP_KEYS = 4096
_DEFAULT_CATCHUP_RETRIES = 4
_DEFAULT_SETTLE_TIMEOUT_S = 6.0
_NETWORK_RESTORED_SETTLE_TIMEOUT_S = 15.0


def evaluate_client_sync_health(
    client: Any,
    *,
    is_recovering: bool = False,
    last_catchup_ok: Optional[bool] = None,
    last_error: Optional[str] = None,
) -> Dict[str, Any]:
    """Evaluates MTProto transport connectivity separately from Telethon update-loop health."""
    if client is None:
        return {
            "transport_connected": False,
            "updates_enabled": False,
            "updates_healthy": False,
            "pending_diff": False,
            "pending_gaps": 0,
            "pending_tasks": 0,
            "updates_error": last_error or "no_client",
            "sync_health": "disconnected",
        }

    try:
        transport_connected = bool(client.is_connected()) if callable(getattr(client, "is_connected", None)) else True
    except Exception:
        transport_connected = False

    updates_enabled = not bool(getattr(client, "_no_updates", False))
    updates_handle = getattr(client, "_updates_handle", None)
    updates_error_obj = getattr(client, "_updates_error", None)
    updates_error = str(updates_error_obj) if updates_error_obj is not None else last_error

    updates_queue = getattr(client, "_updates_queue", None)
    msg_box = getattr(client, "_message_box", None)
    handler_tasks = getattr(client, "_event_handler_tasks", None)

    queue_pending = False
    if updates_queue is not None and callable(getattr(updates_queue, "empty", None)):
        try:
            queue_pending = not updates_queue.empty()
        except Exception:
            queue_pending = False

    getting_diff_for = getattr(msg_box, "getting_diff_for", None) if msg_box is not None else None
    possible_gaps = getattr(msg_box, "possible_gaps", None) if msg_box is not None else None
    pending_diff = bool(getting_diff_for) or queue_pending
    pending_gaps = len(possible_gaps) if possible_gaps is not None else 0
    pending_tasks = len(handler_tasks) if handler_tasks is not None else 0

    loop_alive = True
    if updates_handle is not None and callable(getattr(updates_handle, "done", None)):
        loop_alive = not updates_handle.done()

    updates_healthy = (
        transport_connected
        and updates_enabled
        and loop_alive
        and (updates_error_obj is None)
        and (last_catchup_ok is not False)
    )

    if not transport_connected:
        sync_health = "disconnected"
    elif is_recovering or pending_diff:
        sync_health = "recovering"
    elif not updates_healthy:
        sync_health = "degraded"
    else:
        sync_health = "live"

    return {
        "transport_connected": transport_connected,
        "updates_enabled": updates_enabled,
        "updates_healthy": updates_healthy,
        "pending_diff": pending_diff,
        "pending_gaps": pending_gaps,
        "pending_tasks": pending_tasks,
        "updates_error": updates_error,
        "sync_health": sync_health,
    }


async def wait_for_catch_up_settled(client: Any, *, timeout: float = _DEFAULT_SETTLE_TIMEOUT_S) -> Tuple[bool, Optional[str]]:
    """Waits for Telethon's background `_update_loop` to drain queued catch-up differences and handlers.

    Telethon `catch_up()` returns immediately after enqueuing `UpdatesTooLong()`. If the client exposes
    Telethon's update queue / message box internals, wait up to `timeout` seconds for them to settle.
    Mock test clients lacking those internals settle immediately.
    """
    if client is None:
        return False, "no_client"

    has_internals = any(
        getattr(client, attr, None) is not None
        for attr in ("_updates_queue", "_message_box", "_updates_handle", "_event_handler_tasks")
    )
    if not has_internals:
        return True, None

    deadline = time.monotonic() + max(0.05, float(timeout))
    # Yield once so `_update_loop` gets a turn to dequeue UpdatesTooLong pushed by catch_up()
    await asyncio.sleep(0)

    while time.monotonic() < deadline:
        snap = evaluate_client_sync_health(client)
        if not snap["transport_connected"]:
            return False, "transport_disconnected"
        if getattr(client, "_updates_error", None) is not None:
            return False, str(getattr(client, "_updates_error"))
        updates_handle = getattr(client, "_updates_handle", None)
        if updates_handle is not None and callable(getattr(updates_handle, "done", None)) and updates_handle.done():
            return False, "update_loop_stopped"
        if not snap["pending_diff"] and snap["pending_gaps"] == 0 and snap["pending_tasks"] == 0:
            return True, None
        await asyncio.sleep(0.04)

    snap = evaluate_client_sync_health(client)
    if not snap["pending_diff"] and snap["pending_gaps"] == 0 and snap["pending_tasks"] == 0 and snap["updates_healthy"]:
        return True, None
    return False, f"settle_timeout(pending_diff={snap['pending_diff']},gaps={snap['pending_gaps']},tasks={snap['pending_tasks']})"


def canonicalize_chat_id(chat_id: Union[int, str], my_id: Optional[int] = None) -> Tuple[str, List[str]]:
    """Backward-compatible wrapper delegating peer identity canonicalization to `peer_identity`.

    Returns `(canonical_peer_id, compatibility_aliases)` using official marked IDs via Telethon
    `utils.get_peer_id` / `utils.resolve_id`. When `my_id` is supplied, Saved Messages resolves
    to `str(my_id)` with `'me'` preserved only in aliases.
    """
    raw = str(chat_id).strip()
    resolved = peer_resolver.resolve_storage_key_sync(
        raw,
        account_id=int(my_id) if my_id else None,
        reject_ambiguous=False,
    )
    return resolved.canonical_peer_id, list(resolved.aliases)


async def resolve_telegram_entity(
    client: Any,
    chat_id: Union[int, str],
    *,
    tenant_id: Optional[str] = None,
    reject_ambiguous: bool = True,
) -> Any:
    """Centralized peer entity resolution delegating to `PeerResolver`."""
    resolved = await peer_resolver.resolve_peer(
        client,
        chat_id,
        tenant_id=tenant_id,
        allow_legacy_alias=True,
        reject_ambiguous=reject_ambiguous,
        resolve_entity=True,
    )
    if resolved.entity is not None:
        return resolved.entity
    if resolved.input_entity is not None:
        return resolved.input_entity
    if resolved.marked_id is not None:
        return resolved.marked_id
    return chat_id


def _is_download_only_client(client: Any) -> bool:
    if getattr(client, "_download_only", False):
        return True
    role = str(getattr(client, "_turbo_role", "") or "").lower()
    if role == "turbo":
        return True
    if bool(getattr(client, "_is_secondary_client", False)) and not bool(getattr(client, "_enable_sync_updates", False)):
        return True
    return False


def _socket_target_user_id(tenant_id: str) -> Optional[str]:
    if not tenant_id or tenant_id in ("default", "legacy_admin", "None"):
        return None
    return str(tenant_id)


def _preview_text_from_msg(msg: Any) -> str:
    txt = getattr(msg, "raw_text", None) or getattr(msg, "message", None) or ""
    if txt:
        return str(txt)[:100]
    if getattr(msg, "video", None):
        return "[Video]"
    if getattr(msg, "photo", None):
        return "[Photo]"
    if getattr(msg, "document", None):
        return "[File]"
    return ""


@dataclass
class _AttachedClientRecord:
    client: Any
    handlers: List[Tuple[Callable[..., Any], Any]] = field(default_factory=list)


class AccountSyncSession:
    """Manages Telethon handlers, catch-up orchestration, and deduplication for one `(tenant, account)` scope."""

    def __init__(self, coordinator: "TelegramSyncCoordinator", tenant_id: str, account_id: str):
        self.coordinator = coordinator
        self.tenant_id = tenant_id
        self.account_id = account_id
        self.numeric_account_id: Optional[int] = int(account_id) if account_id.isdigit() else None
        self.clients: Dict[int, _AttachedClientRecord] = {}
        self._dedup: OrderedDict[str, float] = OrderedDict()
        self._catchup_lock = asyncio.Lock()
        self._catchup_task: Optional[asyncio.Task] = None
        self._watch_task: Optional[asyncio.Task] = None
        self._watch_interval_s: float = 5.0
        self._active_tasks: Set[asyncio.Task] = set()
        self._cinema_locks: Dict[str, asyncio.Lock] = {}
        self._stopped = False
        self._generation: int = 0
        self._is_recovering: bool = False
        self._last_catchup_ok: Optional[bool] = None
        self._last_catchup_settled: Optional[bool] = None
        self._last_error: Optional[str] = None
        self._last_update_at: float = 0.0
        self._last_reported_health: str = "live"
        self.metrics: Dict[str, int] = {
            "events_received": 0,
            "events_emitted": 0,
            "dedup_suppressed": 0,
            "catch_up_runs": 0,
            "catch_up_failures": 0,
            "catch_up_unsettled": 0,
            "cinema_isolated_errors": 0,
            "deleted_unattributed": 0,
        }

    def _get_cinema_lock(self, canon_cid: str) -> asyncio.Lock:
        lock = self._cinema_locks.get(canon_cid)
        if lock is None:
            lock = asyncio.Lock()
            self._cinema_locks[canon_cid] = lock
        return lock

    def get_health_snapshot(self) -> Dict[str, Any]:
        primary = self._primary_client()
        snap = evaluate_client_sync_health(
            primary,
            is_recovering=self._is_recovering,
            last_catchup_ok=self._last_catchup_ok,
            last_error=self._last_error,
        )
        snap.update(
            {
                "last_catchup_ok": self._last_catchup_ok,
                "last_catchup_settled": self._last_catchup_settled,
                "last_update_at": self._last_update_at,
            }
        )
        return snap

    async def _emit_health_if_changed(self, *, force: bool = False) -> None:
        snap = self.get_health_snapshot()
        cur_health = str(snap["sync_health"])
        if not force and cur_health == self._last_reported_health:
            return
        self._last_reported_health = cur_health
        await self._emit_custom_event(
            "sync:health_changed",
            {
                "version": PROTOCOL_VERSION,
                "tenant_id": self.tenant_id,
                "account_id": self.account_id,
                **snap,
                "ts": round(time.time(), 3),
            },
        )

    async def _emit_custom_event(self, event_name: str, data: Dict[str, Any]) -> None:
        target_uid = _socket_target_user_id(self.tenant_id)
        try:
            from app.socket_handlers import emit_scoped_event

            await emit_scoped_event(event_name, data, user_id=target_uid)
        except Exception as exc:
            logger.debug(f"Scoped control emit notice for {event_name}: {exc}")

    def _ensure_health_watcher(self) -> None:
        if self._watch_task is not None and not self._watch_task.done():
            return
        try:
            asyncio.get_running_loop()
            self._watch_task = spawn_background_task(
                self._watch_health_loop(),
                name=f"sync_health_watch_{self.tenant_id}_{self.account_id}",
                task_logger=logger,
            )
        except RuntimeError:
            pass

    async def _watch_health_loop(self) -> None:
        """Purely in-memory health monitor detecting silent MTProto drops/reconnects and dead update loops."""
        prev_connected: Optional[bool] = None
        while not self._stopped and self.clients:
            try:
                await asyncio.sleep(self._watch_interval_s)
                if self._stopped or not self.clients:
                    break
                primary = self._primary_client()
                if primary is None:
                    continue
                snap = self.get_health_snapshot()
                now_conn = bool(snap["transport_connected"])

                # Detect silent MTProto disconnect -> reconnect (Telethon 1.45 _handle_auto_reconnect bug skips catch_up)
                if prev_connected is False and now_conn:
                    logger.info(
                        f"Detected silent MTProto transport reconnect (tenant={self.tenant_id}, acct={self.account_id}); triggering recovery"
                    )
                    await self.trigger_recovery(reason="mtproto_reconnected")
                elif snap["sync_health"] != self._last_reported_health:
                    await self._emit_health_if_changed()

                prev_connected = now_conn
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.debug(f"Sync health watcher notice ({self.tenant_id}/{self.account_id}): {exc}")

    def _track_task(self, coro, *, name: str) -> asyncio.Task:
        t = spawn_background_task(coro, name=name, task_logger=logger)
        self._active_tasks.add(t)
        t.add_done_callback(lambda done: self._active_tasks.discard(done))
        return t

    def _is_duplicate(self, dedup_key: str) -> bool:
        now = time.monotonic()
        if dedup_key in self._dedup:
            self._dedup.move_to_end(dedup_key)
            return True
        self._dedup[dedup_key] = now
        while len(self._dedup) > _MAX_DEDUP_KEYS:
            self._dedup.popitem(last=False)
        return False

    def attach_client(self, client: Any) -> bool:
        """Idempotently attaches NewMessage, MessageEdited, MessageDeleted, and MessageRead handlers."""
        self._stopped = False
        cid = id(client)
        if cid in self.clients:
            return False

        async def _on_new_message(event: Any) -> None:
            await self.handle_new_message(event, client)

        async def _on_message_edited(event: Any) -> None:
            await self.handle_message_edited(event, client)

        async def _on_message_deleted(event: Any) -> None:
            await self.handle_message_deleted(event, client)

        async def _on_message_read(event: Any) -> None:
            await self.handle_message_read(event, client)

        builders = [
            (_on_new_message, events.NewMessage()),
            (_on_message_edited, events.MessageEdited()),
            (_on_message_deleted, events.MessageDeleted()),
            (_on_message_read, events.MessageRead()),
        ]
        registered: List[Tuple[Callable[..., Any], Any]] = []
        add_handler = getattr(client, "add_event_handler", None)
        if callable(add_handler):
            for fn, ev_builder in builders:
                add_handler(fn, ev_builder)
                registered.append((fn, ev_builder))

        # Enable Telethon catch-up flag on interactive primary clients cleanly
        try:
            setattr(client, "_catch_up", True)
        except Exception:
            pass

        self.clients[cid] = _AttachedClientRecord(client=client, handlers=registered)
        self._ensure_health_watcher()
        return True

    def detach_client(self, client: Any) -> bool:
        cid = id(client)
        rec = self.clients.pop(cid, None)
        if rec is None:
            return False
        rm_handler = getattr(client, "remove_event_handler", None)
        if callable(rm_handler):
            for fn, ev_builder in rec.handlers:
                try:
                    rm_handler(fn, ev_builder)
                except Exception:
                    pass
        return True

    async def stop(self) -> None:
        self._stopped = True
        self._generation += 1
        for cid in list(self.clients.keys()):
            rec = self.clients.get(cid)
            if rec:
                self.detach_client(rec.client)
        tasks = list(self._active_tasks)
        if self._catchup_task and not self._catchup_task.done():
            tasks.append(self._catchup_task)
        if self._watch_task and not self._watch_task.done():
            tasks.append(self._watch_task)
        for t in tasks:
            if not t.done():
                t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._active_tasks.clear()
        self._cinema_locks.clear()
        self._catchup_task = None
        self._watch_task = None

    def _primary_client(self) -> Any:
        for rec in self.clients.values():
            c = rec.client
            if not getattr(c, "_is_secondary_client", False):
                return c
        for rec in self.clients.values():
            return rec.client
        return None

    async def run_catch_up_single_flight(
        self,
        *,
        reason: str = "startup",
        max_retries: int = _DEFAULT_CATCHUP_RETRIES,
        base_backoff: float = 1.0,
        settle_timeout: float = _DEFAULT_SETTLE_TIMEOUT_S,
    ) -> bool:
        """Runs single-flight `client.catch_up()` + settling verification with bounded retries & backoff."""
        if self._stopped or not self.clients:
            return False

        async with self._catchup_lock:
            existing = self._catchup_task
            if existing is not None and not existing.done():
                task = existing
            else:
                task = self._track_task(
                    self._execute_catch_up_with_retry(
                        reason=reason,
                        max_retries=max_retries,
                        base_backoff=base_backoff,
                        settle_timeout=settle_timeout,
                    ),
                    name=f"sync_catchup_{self.tenant_id}_{self.account_id}",
                )
                self._catchup_task = task

        try:
            return await task
        except asyncio.CancelledError:
            return False

    async def trigger_recovery(
        self,
        *,
        reason: str = "network_restored",
        settle_timeout: Optional[float] = None,
    ) -> bool:
        """Runs full catch-up recovery lifecycle and emits truthful recovery/health control events."""
        eff_timeout = (
            float(settle_timeout)
            if settle_timeout is not None
            else (_NETWORK_RESTORED_SETTLE_TIMEOUT_S if reason == "network_restored" else _DEFAULT_SETTLE_TIMEOUT_S)
        )
        await self._emit_custom_event(
            "sync:recovery_started",
            {
                "version": PROTOCOL_VERSION,
                "tenant_id": self.tenant_id,
                "account_id": self.account_id,
                "reason": reason,
                "ts": round(time.time(), 3),
            },
        )
        ok = await self.run_catch_up_single_flight(reason=reason, settle_timeout=eff_timeout)
        snap = self.get_health_snapshot()
        await self._emit_health_if_changed(force=True)
        if ok:
            await self._emit_custom_event(
                "sync:recovery_completed",
                {
                    "version": PROTOCOL_VERSION,
                    "tenant_id": self.tenant_id,
                    "account_id": self.account_id,
                    "reason": reason,
                    "updates_settled": bool(self._last_catchup_settled),
                    "reconcile_recommended": True,
                    "sync_health": snap["sync_health"],
                    "ts": round(time.time(), 3),
                },
            )
        return ok

    async def _execute_catch_up_with_retry(
        self,
        *,
        reason: str,
        max_retries: int,
        base_backoff: float,
        settle_timeout: float = _DEFAULT_SETTLE_TIMEOUT_S,
    ) -> bool:
        self._is_recovering = True
        await self._emit_health_if_changed()
        try:
            for attempt in range(max_retries + 1):
                if self._stopped:
                    return False
                client = self._primary_client()
                if client is None:
                    self._last_catchup_ok = False
                    self._last_error = "no_client"
                    return False
                catch_fn = getattr(client, "catch_up", None)
                if not callable(catch_fn):
                    self._last_catchup_ok = False
                    self._last_error = "no_catch_up_method"
                    return False
                try:
                    is_conn = getattr(client, "is_connected", lambda: True)
                    if callable(is_conn) and not is_conn():
                        conn_fn = getattr(client, "connect", None)
                        if callable(conn_fn):
                            await asyncio.wait_for(conn_fn(), timeout=12.0)

                    self.metrics["catch_up_runs"] += 1
                    await asyncio.wait_for(catch_fn(), timeout=20.0)
                    settled, settle_err = await wait_for_catch_up_settled(client, timeout=settle_timeout)
                    self._last_catchup_settled = settled
                    if not settled:
                        self.metrics["catch_up_unsettled"] += 1
                        self._last_error = settle_err
                        if attempt < max_retries and settle_err in ("update_loop_stopped",):
                            raise RuntimeError(f"Telethon update loop unhealthy: {settle_err}")
                        self._last_catchup_ok = False if settle_err in ("transport_disconnected", "update_loop_stopped") else True
                        logger.warning(
                            f"Sync catch_up enqueued but update loop unsettled "
                            f"(tenant={self.tenant_id}, acct={self.account_id}, reason={reason}, detail={settle_err})"
                        )
                        return bool(self._last_catchup_ok)

                    self._last_catchup_ok = True
                    self._last_error = None
                    logger.info(
                        f"Sync catch_up succeeded & settled (tenant={self.tenant_id}, acct={self.account_id}, reason={reason})"
                    )
                    return True
                except asyncio.CancelledError:
                    raise
                except FloodWaitError as fw:
                    self.metrics["catch_up_failures"] += 1
                    self._last_catchup_ok = False
                    self._last_error = f"FloodWaitError({getattr(fw, 'seconds', 2)}s)"
                    wait_s = min(30.0, max(1.0, float(getattr(fw, "seconds", 2) or 2)))
                    if attempt >= max_retries:
                        logger.warning(f"Sync catch_up hit FloodWait({fw.seconds}s) and exhausted retries")
                        return False
                    await asyncio.sleep(wait_s)
                except Exception as exc:
                    self.metrics["catch_up_failures"] += 1
                    self._last_catchup_ok = False
                    self._last_error = f"{type(exc).__name__}: {exc}"
                    if attempt >= max_retries:
                        logger.warning(
                            f"Sync catch_up failed after {max_retries + 1} attempts "
                            f"(tenant={self.tenant_id}, acct={self.account_id}): {exc}"
                        )
                        return False
                    delay = min(16.0, base_backoff * (2 ** attempt))
                    await asyncio.sleep(delay)
            return False
        finally:
            self._is_recovering = False
            await self._emit_health_if_changed()

    async def _resolve_event_peer(self, event: Any, msg: Any, client: Any) -> Tuple[str, bool, List[str]]:
        """Resolves canonical peer ID `(str, is_channel, aliases)` strictly via `peer_identity`."""
        acct_id = self.numeric_account_id
        if acct_id is None:
            acct_id = await resolve_authorized_account_id(client, allow_rpc=False)
            if acct_id is not None:
                self.numeric_account_id = acct_id
                self.account_id = str(acct_id)

        chat_ent = None
        for attr in ("chat", "_chat"):
            cand = getattr(event, attr, None)
            if cand is not None:
                chat_ent = cand
                break
        if chat_ent is None and callable(getattr(event, "get_chat", None)):
            try:
                chat_ent = await event.get_chat()
            except Exception:
                chat_ent = None

        if chat_ent is not None:
            info = canonical_id_from_entity(chat_ent, account_id=acct_id)
            if info is not None:
                marked_id, _, ptype = info
                peer_registry.register_marked_peer(
                    tenant_id=self.tenant_id,
                    account_id=acct_id,
                    marked_id=marked_id,
                    account_num_id=acct_id,
                )
                aliases = [str(marked_id)]
                if ptype == "saved_messages":
                    aliases.append("me")
                return str(marked_id), (ptype == "channel"), aliases

        peer_obj = getattr(msg, "peer_id", None) if msg is not None else None
        if peer_obj is not None:
            info = canonical_id_from_entity(peer_obj, account_id=acct_id)
            if info is not None:
                marked_id, _, ptype = info
                peer_registry.register_marked_peer(
                    tenant_id=self.tenant_id,
                    account_id=acct_id,
                    marked_id=marked_id,
                    account_num_id=acct_id,
                )
                aliases = [str(marked_id)]
                if ptype == "saved_messages":
                    aliases.append("me")
                return str(marked_id), (ptype == "channel"), aliases

        raw_cid = getattr(event, "chat_id", None)
        if raw_cid is None and msg is not None:
            raw_cid = getattr(msg, "chat_id", None)
        if raw_cid is not None:
            resolved = peer_resolver.resolve_storage_key_sync(
                raw_cid,
                tenant_id=self.tenant_id,
                account_id=acct_id,
                reject_ambiguous=False,
            )
            return resolved.canonical_peer_id, (resolved.peer_type == "channel"), list(resolved.aliases)

        raise AmbiguousPeerIdError("Could not attribute update event to a canonical Telegram peer.")

    async def _dispatch_versioned_event(
        self,
        *,
        event_name: str,
        canonical_peer_id: str,
        payload: Dict[str, Any],
        revision: Optional[int] = None,
        event_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        enriched = await sync_journal.record_event(
            tenant_id=self.tenant_id,
            account_id=self.account_id,
            event_name=event_name,
            canonical_peer_id=canonical_peer_id,
            payload=payload,
            revision=revision,
            event_id=event_id,
        )
        if enriched is None:
            self.metrics["dedup_suppressed"] += 1
            return None

        await self._emit_enriched_event(event_name, enriched)
        return enriched

    async def _emit_enriched_event(self, event_name: str, enriched: Dict[str, Any]) -> None:
        target_uid = _socket_target_user_id(self.tenant_id)
        try:
            from app.socket_handlers import emit_scoped_event

            await emit_scoped_event(event_name, enriched, user_id=target_uid)
            self.metrics["events_emitted"] += 1
        except Exception as exc:
            logger.debug(f"Scoped emit notice for {event_name}: {exc}")

    def _schedule_isolated_cinema_add(self, client: Any, msg: Any, canon_cid: str) -> None:
        gen = self._generation

        async def _run() -> None:
            async with self._get_cinema_lock(canon_cid):
                if self._stopped or gen != self._generation:
                    return
                try:
                    from app.services.cinema_catalog import cinema_catalog

                    await cinema_catalog.process_incoming_video_message(
                        client,
                        msg,
                        canon_cid,
                        user_id=self.tenant_id,
                        account_id=self.account_id,
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.metrics["cinema_isolated_errors"] += 1
                    logger.warning(f"Isolated Cinema add update failure for {canon_cid}: {exc}")

        self._track_task(_run(), name=f"cinema_add_{self.account_id}_{canon_cid}")

    def _schedule_isolated_cinema_delete(self, canon_cid: str, deleted_ids: List[int]) -> None:
        gen = self._generation

        async def _run() -> None:
            async with self._get_cinema_lock(canon_cid):
                if self._stopped or gen != self._generation:
                    return
                try:
                    from app.services.cinema_catalog import cinema_catalog

                    await cinema_catalog.remove_deleted_video(
                        canon_cid,
                        deleted_ids,
                        user_id=self.tenant_id,
                        account_id=self.account_id,
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.metrics["cinema_isolated_errors"] += 1
                    logger.warning(f"Isolated Cinema delete failure for {canon_cid}: {exc}")

        self._track_task(_run(), name=f"cinema_del_{self.account_id}_{canon_cid}")

    async def handle_new_message(self, event: Any, client: Any) -> None:
        if self._stopped:
            return
        self._last_update_at = time.time()
        self.metrics["events_received"] += 1
        msg = getattr(event, "message", None)
        if not msg:
            return
        msg_id = getattr(msg, "id", None)
        if not isinstance(msg_id, int) or msg_id <= 0:
            return

        try:
            canon_cid, is_channel, aliases = await self._resolve_event_peer(event, msg, client)
        except Exception as exc:
            logger.debug(f"Skipping unattributable NewMessage {msg_id}: {exc}")
            return

        dedup_key = f"new:{canon_cid}:{msg_id}"
        if self._is_duplicate(dedup_key):
            self.metrics["dedup_suppressed"] += 1
            return

        is_outgoing = bool(getattr(msg, "out", False) is True)
        serialized = serialize_message(msg, canon_cid)
        preview = _preview_text_from_msg(msg)
        msg_date_ts = int(msg.date.timestamp()) if getattr(msg, "date", None) else int(time.time())

        def _build_delta_payload(unread_delta: int, unread_count: int) -> Dict[str, Any]:
            try:
                from app.routes.chats import apply_dialog_delta_cache

                delta_info = apply_dialog_delta_cache(
                    canon_cid,
                    tenant_uid=None if self.tenant_id == "default" else self.tenant_id,
                    unread_delta=unread_delta,
                    unread_count=unread_count,
                    last_message=preview,
                    last_message_date=msg_date_ts,
                    aliases=aliases,
                )
            except Exception:
                delta_info = {
                    "id": int(canon_cid) if canon_cid.lstrip("-").isdigit() else canon_cid,
                    "canonical_peer_id": canon_cid,
                    "unread_count": unread_count,
                    "last_message_date": msg_date_ts,
                    "last_message": preview,
                }
            return {
                "chat_id": canon_cid,
                "aliases": aliases,
                "unread_delta": unread_delta,
                "delta": delta_info,
            }

        msg_enriched, delta_enriched, _ = await sync_journal.record_incoming_message_tx(
            tenant_id=self.tenant_id,
            account_id=self.account_id,
            canonical_peer_id=canon_cid,
            msg_id=msg_id,
            is_channel=is_channel,
            is_outgoing=is_outgoing,
            msg_event_id=f"msg_new:{self.tenant_id}:{self.account_id}:{canon_cid}:{msg_id}",
            msg_payload={
                "chat_id": canon_cid,
                "aliases": aliases,
                "is_outgoing": is_outgoing,
                "message": serialized,
            },
            delta_event_id=f"dlg_new:{self.tenant_id}:{self.account_id}:{canon_cid}:{msg_id}",
            delta_builder=_build_delta_payload,
        )

        if msg_enriched is not None:
            await self._emit_enriched_event("chat:message_new", msg_enriched)
        if delta_enriched is not None:
            await self._emit_enriched_event("chats:dialog_delta", delta_enriched)

        # Isolate Cinema indexing cleanly AFTER chat delivery succeeds
        self._schedule_isolated_cinema_add(client, msg, canon_cid)

    async def notify_local_outgoing(
        self,
        *,
        canon_cid: str,
        aliases: List[str],
        msg: Any,
        is_channel: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Records and emits an outgoing HTTP-sent message immediately while deduping live MTProto echo."""
        msg_id = getattr(msg, "id", None)
        if not isinstance(msg_id, int) or msg_id <= 0:
            return None
        dedup_key = f"new:{canon_cid}:{msg_id}"
        if self._is_duplicate(dedup_key):
            self.metrics["dedup_suppressed"] += 1
            return None

        await sync_journal.index_messages_batch([(self.tenant_id, self.account_id, msg_id, canon_cid, is_channel)])
        wm = await sync_journal.update_watermarks(
            tenant_id=self.tenant_id,
            account_id=self.account_id,
            canonical_peer_id=canon_cid,
            observed_id=msg_id,
            unread_delta=0,
            bump_revision=True,
        )
        serialized = serialize_message(msg, canon_cid)
        enriched = await self._dispatch_versioned_event(
            event_name="chat:message_new",
            canonical_peer_id=canon_cid,
            revision=wm["revision"],
            event_id=f"msg_new:{self.tenant_id}:{self.account_id}:{canon_cid}:{msg_id}",
            payload={
                "chat_id": canon_cid,
                "aliases": aliases,
                "is_outgoing": True,
                "message": serialized,
            },
        )
        preview = _preview_text_from_msg(msg)
        msg_date_ts = int(msg.date.timestamp()) if getattr(msg, "date", None) else int(time.time())
        try:
            from app.routes.chats import apply_dialog_delta_cache

            delta_info = apply_dialog_delta_cache(
                canon_cid,
                tenant_uid=None if self.tenant_id == "default" else self.tenant_id,
                unread_delta=0,
                last_message=preview,
                last_message_date=msg_date_ts,
                aliases=aliases,
            )
        except Exception:
            delta_info = {"canonical_peer_id": canon_cid, "last_message": preview, "last_message_date": msg_date_ts}

        await self._dispatch_versioned_event(
            event_name="chats:dialog_delta",
            canonical_peer_id=canon_cid,
            revision=wm["revision"],
            event_id=f"dlg_new:{self.tenant_id}:{self.account_id}:{canon_cid}:{msg_id}",
            payload={
                "chat_id": canon_cid,
                "aliases": aliases,
                "unread_delta": 0,
                "delta": delta_info,
            },
        )
        self._schedule_isolated_cinema_add(self._primary_client(), msg, canon_cid)
        return enriched

    @staticmethod
    def _edit_dedup_key(canon_cid: str, msg_id: int, msg: Any) -> str:
        edit_stamp = getattr(msg, "edit_date", None)
        if edit_stamp is not None and hasattr(edit_stamp, "isoformat"):
            edit_tag = edit_stamp.isoformat()
        else:
            raw_txt = getattr(msg, "message", None)
            if raw_txt is None:
                raw_txt = getattr(msg, "text", None) or ""
            edit_tag = hashlib.blake2b(str(raw_txt).encode("utf-8"), digest_size=8).hexdigest()
        return f"edit:{canon_cid}:{msg_id}:{edit_tag}"

    async def _record_and_emit_edit(
        self,
        *,
        canon_cid: str,
        aliases: List[str],
        msg: Any,
    ) -> Optional[Dict[str, Any]]:
        msg_id = getattr(msg, "id", None)
        if not isinstance(msg_id, int) or msg_id <= 0:
            return None

        dedup_key = self._edit_dedup_key(canon_cid, msg_id, msg)
        if self._is_duplicate(dedup_key):
            self.metrics["dedup_suppressed"] += 1
            return None

        # Edits NEVER increment unread_count (`unread_delta=0`)
        wm = await sync_journal.update_watermarks(
            tenant_id=self.tenant_id,
            account_id=self.account_id,
            canonical_peer_id=canon_cid,
            observed_id=msg_id,
            unread_delta=0,
            bump_revision=True,
        )
        serialized = serialize_message(msg, canon_cid)
        return await self._dispatch_versioned_event(
            event_name="chat:message_edited",
            canonical_peer_id=canon_cid,
            revision=wm["revision"],
            event_id=f"msg_edit:{self.tenant_id}:{self.account_id}:{canon_cid}:{msg_id}:{wm['revision']}",
            payload={
                "chat_id": canon_cid,
                "aliases": aliases,
                "message": serialized,
            },
        )

    async def notify_local_edited(
        self,
        *,
        canon_cid: str,
        aliases: List[str],
        msg: Any,
    ) -> Optional[Dict[str, Any]]:
        """Records and emits an HTTP-edited message immediately while deduping live MTProto echo."""
        return await self._record_and_emit_edit(canon_cid=canon_cid, aliases=aliases, msg=msg)

    async def _record_and_emit_deleted_peer(
        self,
        *,
        canon_cid: str,
        ids_for_peer: List[int],
    ) -> Optional[Dict[str, Any]]:
        clean_ids = sorted({int(i) for i in ids_for_peer if isinstance(i, int) and i > 0})
        if not clean_ids:
            return None
        dedup_key = f"del:{canon_cid}:{','.join(map(str, clean_ids))}"
        if self._is_duplicate(dedup_key):
            self.metrics["dedup_suppressed"] += 1
            return None
        rev = await sync_journal.next_peer_revision(self.tenant_id, self.account_id, canon_cid)
        enriched = await self._dispatch_versioned_event(
            event_name="chat:message_deleted",
            canonical_peer_id=canon_cid,
            revision=rev,
            event_id=f"msg_del:{self.tenant_id}:{self.account_id}:{canon_cid}:{rev}:{clean_ids[0]}",
            payload={
                "chat_id": canon_cid,
                "deleted_ids": clean_ids,
                "unattributed_ids": [],
            },
        )
        self._schedule_isolated_cinema_delete(canon_cid, clean_ids)
        return enriched

    async def notify_local_deleted(
        self,
        *,
        canon_cid: str,
        deleted_ids: List[int],
    ) -> Optional[Dict[str, Any]]:
        """Records, redacts journal, and emits HTTP-deleted IDs immediately while deduping echo."""
        return await self._record_and_emit_deleted_peer(canon_cid=canon_cid, ids_for_peer=deleted_ids)

    async def handle_message_edited(self, event: Any, client: Any) -> None:
        if self._stopped:
            return
        self._last_update_at = time.time()
        self.metrics["events_received"] += 1
        msg = getattr(event, "message", None)
        if not msg:
            return
        msg_id = getattr(msg, "id", None)
        if not isinstance(msg_id, int) or msg_id <= 0:
            return

        try:
            canon_cid, _, aliases = await self._resolve_event_peer(event, msg, client)
        except Exception:
            return

        await self._record_and_emit_edit(canon_cid=canon_cid, aliases=aliases, msg=msg)

    async def handle_message_deleted(self, event: Any, client: Any) -> None:
        if self._stopped:
            return
        self._last_update_at = time.time()
        self.metrics["events_received"] += 1
        deleted_ids = [int(i) for i in (getattr(event, "deleted_ids", None) or []) if isinstance(i, int) and i > 0]
        if not deleted_ids:
            return

        explicit_cid: Optional[str] = None
        if getattr(event, "chat_id", None) is not None or getattr(event, "peer", None) is not None:
            try:
                explicit_cid, _, _ = await self._resolve_event_peer(event, None, client)
            except Exception:
                explicit_cid = None

        grouped, unattributed = await sync_journal.resolve_deleted_peers(
            tenant_id=self.tenant_id,
            account_id=self.account_id,
            msg_ids=deleted_ids,
            explicit_peer_id=explicit_cid,
        )

        for canon_cid, ids_for_peer in grouped.items():
            await self._record_and_emit_deleted_peer(canon_cid=canon_cid, ids_for_peer=ids_for_peer)

        if unattributed:
            self.metrics["deleted_unattributed"] += len(unattributed)
            dedup_key = f"del:__unknown__:{','.join(map(str, sorted(unattributed)))}"
            if not self._is_duplicate(dedup_key):
                rev = await sync_journal.next_peer_revision(self.tenant_id, self.account_id, "__unknown__")
                await self._dispatch_versioned_event(
                    event_name="chat:message_deleted",
                    canonical_peer_id="__unknown__",
                    revision=rev,
                    event_id=f"msg_del_unattr:{self.tenant_id}:{self.account_id}:{rev}:{unattributed[0]}",
                    payload={
                        "chat_id": "__unknown__",
                        "deleted_ids": [],
                        "unattributed_ids": unattributed,
                    },
                )

    async def handle_message_read(self, event: Any, client: Any) -> None:
        if self._stopped:
            return
        self._last_update_at = time.time()
        self.metrics["events_received"] += 1
        max_id = getattr(event, "max_id", None)
        if not isinstance(max_id, int) or max_id < 0:
            return
        try:
            canon_cid, _, aliases = await self._resolve_event_peer(event, None, client)
        except Exception:
            return

        is_out = bool(getattr(event, "out", False) is True)
        direction = "outbox" if is_out else "inbox"
        dedup_key = f"read:{canon_cid}:{direction}:{max_id}"
        if self._is_duplicate(dedup_key):
            self.metrics["dedup_suppressed"] += 1
            return

        prev = await sync_journal.get_watermarks(self.tenant_id, self.account_id, canon_cid)
        new_unread: Optional[int] = None
        if not is_out:
            hi_obs = int(prev.get("highest_observed_id") or 0)
            new_unread = 0 if max_id >= hi_obs else None

        wm = await sync_journal.update_watermarks(
            tenant_id=self.tenant_id,
            account_id=self.account_id,
            canonical_peer_id=canon_cid,
            unread_count=new_unread,
            read_inbox_max_id=max_id if not is_out else None,
            read_outbox_max_id=max_id if is_out else None,
            bump_revision=True,
        )

        await self._dispatch_versioned_event(
            event_name="chat:read_updated",
            canonical_peer_id=canon_cid,
            revision=wm["revision"],
            event_id=f"read:{self.tenant_id}:{self.account_id}:{canon_cid}:{direction}:{wm['revision']}:{max_id}",
            payload={
                "chat_id": canon_cid,
                "aliases": aliases,
                "direction": direction,
                "max_id": max_id,
                "unread_count": wm["unread_count"],
            },
        )

        if not is_out:
            try:
                from app.routes.chats import apply_dialog_delta_cache

                delta_info = apply_dialog_delta_cache(
                    canon_cid,
                    tenant_uid=None if self.tenant_id == "default" else self.tenant_id,
                    unread_count=wm["unread_count"],
                    aliases=aliases,
                )
            except Exception:
                delta_info = {"canonical_peer_id": canon_cid, "unread_count": wm["unread_count"]}

            await self._dispatch_versioned_event(
                event_name="chats:dialog_delta",
                canonical_peer_id=canon_cid,
                revision=wm["revision"],
                event_id=f"dlg_read:{self.tenant_id}:{self.account_id}:{canon_cid}:{wm['revision']}:{max_id}",
                payload={
                    "chat_id": canon_cid,
                    "aliases": aliases,
                    "unread_delta": 0,
                    "delta": delta_info,
                },
            )


class TelegramSyncCoordinator:
    """Multi-tenant, multi-account synchronization coordinator for all active primary Telegram clients."""

    def __init__(self):
        self._sessions: Dict[Tuple[str, str], AccountSyncSession] = {}
        self._client_to_scope: Dict[int, Tuple[str, str]] = {}

    def _scope_for_client(
        self,
        client: Any,
        *,
        tenant_id: Optional[str] = None,
        account_id: Optional[Union[int, str]] = None,
    ) -> Tuple[str, str]:
        tid = normalize_tenant_id(tenant_id, client=client)
        aid = account_id if account_id is not None else get_cached_account_id(client)
        aid_str = str(aid) if aid is not None else f"pending_{id(client)}"
        return (tid, aid_str)

    def get_session(self, tenant_id: str, account_id: Union[int, str]) -> Optional[AccountSyncSession]:
        return self._sessions.get((normalize_tenant_id(tenant_id), str(account_id)))

    def attach_to_client(
        self,
        client: Any,
        *,
        tenant_id: Optional[str] = None,
        account_id: Optional[Union[int, str]] = None,
        trigger_catch_up: bool = True,
        allow_secondary: bool = False,
    ) -> Optional[AccountSyncSession]:
        """Registers Telethon sync handlers idempotently BEFORE triggering single-flight catch-up."""
        if client is None:
            return None
        if not allow_secondary and _is_download_only_client(client):
            logger.debug("Skipping sync update registration on dedicated download/streaming client.")
            return None

        cid = id(client)
        tid, aid_str = self._scope_for_client(client, tenant_id=tenant_id, account_id=account_id)

        # Promote pending attach scope once account_id becomes known
        existing_scope = self._client_to_scope.get(cid)
        if existing_scope and existing_scope != (tid, aid_str):
            old_sess = self._sessions.get(existing_scope)
            if old_sess:
                old_sess.detach_client(client)
                if not old_sess.clients and existing_scope[1].startswith("pending_"):
                    self._sessions.pop(existing_scope, None)

        session = self._sessions.get((tid, aid_str))
        if session is None:
            session = AccountSyncSession(self, tid, aid_str)
            self._sessions[(tid, aid_str)] = session

        newly_attached = session.attach_client(client)
        self._client_to_scope[cid] = (tid, aid_str)

        async def _post_attach() -> None:
            is_conn_fn = getattr(client, "is_connected", lambda: True)
            is_conn = bool(is_conn_fn()) if callable(is_conn_fn) else True
            if not is_conn and not trigger_catch_up:
                return
            resolved_aid = await resolve_authorized_account_id(client, allow_rpc=is_conn)
            if resolved_aid is not None and aid_str.startswith("pending_"):
                new_scope = (tid, str(resolved_aid))
                if new_scope != (tid, aid_str):
                    # Migrate pending session key to real authorized Telegram account ID
                    target_sess = self._sessions.get(new_scope)
                    if target_sess is None:
                        session.account_id = str(resolved_aid)
                        session.numeric_account_id = int(resolved_aid)
                        self._sessions.pop((tid, aid_str), None)
                        self._sessions[new_scope] = session
                        self._client_to_scope[cid] = new_scope
                    else:
                        session.detach_client(client)
                        self._sessions.pop((tid, aid_str), None)
                        target_sess.attach_client(client)
                        self._client_to_scope[cid] = new_scope
                        if trigger_catch_up:
                            await target_sess.run_catch_up_single_flight(reason="attach_promoted")
                        return
            if trigger_catch_up:
                await session.run_catch_up_single_flight(reason="attach" if newly_attached else "reattach")

        if trigger_catch_up or (aid_str.startswith("pending_") and callable(getattr(client, "is_connected", None)) and client.is_connected()):
            try:
                asyncio.get_running_loop()
                session._track_task(_post_attach(), name=f"sync_post_attach_{tid}_{aid_str}")
            except RuntimeError:
                pass
        return session

    async def detach_client(self, client: Any, *, clear_scope_state: bool = False) -> None:
        if client is None:
            return
        cid = id(client)
        scope = self._client_to_scope.pop(cid, None)
        if not scope:
            return
        sess = self._sessions.get(scope)
        if sess:
            sess.detach_client(client)
            if not sess.clients:
                await sess.stop()
                self._sessions.pop(scope, None)
                if clear_scope_state:
                    acct_clean = None if scope[1].startswith("pending_") else scope[1]
                    await sync_journal.clear_account_scope(scope[0], acct_clean)
                    peer_registry.clear_scope(scope[0], acct_clean)
                    try:
                        from app.socket_handlers import emit_scoped_event

                        await emit_scoped_event(
                            "sync:account_changed",
                            {
                                "version": PROTOCOL_VERSION,
                                "tenant_id": scope[0],
                                "account_id": acct_clean or "default",
                                "reason": "account_cleared",
                                "sync_health": "disconnected",
                            },
                            user_id=_socket_target_user_id(scope[0]),
                        )
                    except Exception:
                        pass

    async def on_network_restored(self) -> int:
        """Runs single-flight `catch_up()` + settling verification across active synced accounts."""
        sessions = list(self._sessions.values())
        if not sessions:
            return 0
        results = await asyncio.gather(
            *(s.trigger_recovery(reason="network_restored") for s in sessions),
            return_exceptions=True,
        )
        return sum(1 for r in results if r is True)

    async def stop(self) -> None:
        sessions = list(self._sessions.values())
        self._sessions.clear()
        self._client_to_scope.clear()
        for sess in sessions:
            await sess.stop()

    def get_diagnostics(self) -> Dict[str, Any]:
        return {
            "active_sessions": len(self._sessions),
            "sessions": {
                f"{tid}:{aid}": {
                    "attached_clients": len(sess.clients),
                    "health": sess.get_health_snapshot(),
                    "metrics": dict(sess.metrics),
                }
                for (tid, aid), sess in self._sessions.items()
            },
        }


telegram_sync_service = TelegramSyncCoordinator()
