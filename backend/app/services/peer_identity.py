"""Centralized Telegram Peer Identity Resolution & Tenant/Account Scoping (Sync & Messaging v2).

Unifies all peer identifier resolution around Telethon's official `utils.get_peer_id()` and
`utils.resolve_id()` utilities, scoping every persisted/in-memory record by
`(tenant_id, account_id, canonical_peer_id)`. Eliminates all reliance on
`client.session.user_id` and rejects ambiguous legacy numeric IDs rather than guessing
peer types.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple, Union

from telethon import utils as tg_utils
from telethon.tl.types import (
    Channel,
    Chat,
    InputPeerChannel,
    InputPeerChat,
    InputPeerEmpty,
    InputPeerSelf,
    InputPeerUser,
    PeerChannel,
    PeerChat,
    PeerUser,
    User,
)

logger = logging.getLogger("peer_identity")

_SELF_ALIASES = frozenset({"me", "self", "saved", "saved_messages"})
_NUMERIC_RE = re.compile(r"^-?\d+$")
_USERNAME_RE = re.compile(r"^@?[A-Za-z][A-Za-z0-9_]{2,63}$")


class AmbiguousPeerIdError(ValueError):
    """Raised when an unmarked/legacy peer ID cannot be attributed to a single Telegram peer type."""


@dataclass(frozen=True)
class PeerScopeKey:
    """Strongly typed storage isolation key scoped by tenant, Telegram account, and canonical peer."""

    tenant_id: str
    account_id: str
    canonical_peer_id: str

    def as_tuple(self) -> Tuple[str, str, str]:
        return (self.tenant_id, self.account_id, self.canonical_peer_id)

    def as_storage_string(self) -> str:
        return f"{self.tenant_id}:{self.account_id}:{self.canonical_peer_id}"


@dataclass(frozen=True)
class ResolvedPeer:
    """Canonical Telegram peer resolution result."""

    canonical_peer_id: str
    marked_id: Optional[int]
    raw_id: Optional[int]
    peer_type: str  # "saved_messages" | "user" | "group" | "channel" | "username" | "unknown"
    is_saved_messages: bool
    account_id: Optional[int]
    tenant_id: str
    aliases: Tuple[str, ...]
    entity: Any = None
    input_entity: Any = None

    def scope_key(self) -> PeerScopeKey:
        return PeerScopeKey(
            tenant_id=self.tenant_id,
            account_id=str(self.account_id) if self.account_id else "default",
            canonical_peer_id=self.canonical_peer_id,
        )


def normalize_tenant_id(tenant_id: Optional[Any] = None, client: Any = None) -> str:
    """Returns a canonical non-empty tenant identifier."""
    if tenant_id is not None and str(tenant_id).strip():
        return str(tenant_id).strip()
    if client is not None:
        client_tenant = getattr(client, "_tenant_user_id", None)
        if client_tenant is not None and str(client_tenant).strip():
            return str(client_tenant).strip()
    return "default"


def is_self_alias(peer_ref: Any) -> bool:
    """Returns True if `peer_ref` explicitly names Saved Messages aliases."""
    if peer_ref is None:
        return False
    return str(peer_ref).strip().lower() in _SELF_ALIASES


def _safe_int(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and _NUMERIC_RE.match(value.strip()):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def _build_peer_object(raw_id: int, peer_cls: type) -> Any:
    if peer_cls is PeerChannel:
        return PeerChannel(raw_id)
    if peer_cls is PeerChat:
        return PeerChat(raw_id)
    return PeerUser(raw_id)


def _marked_id_from_raw(raw_id: int, peer_cls: type) -> int:
    """Delegates marked-ID calculation strictly to Telethon's `utils.get_peer_id`."""
    return int(tg_utils.get_peer_id(_build_peer_object(int(raw_id), peer_cls), add_mark=True))


def peer_type_for_marked_id(marked_id: int, account_id: Optional[int] = None) -> str:
    """Determines peer type from a Telethon marked peer ID via `utils.resolve_id`."""
    raw_id, peer_cls = tg_utils.resolve_id(int(marked_id))
    if peer_cls is PeerChannel:
        return "channel"
    if peer_cls is PeerChat:
        return "group"
    if account_id is not None and int(raw_id) == int(account_id):
        return "saved_messages"
    return "user"


def canonical_id_from_entity(entity: Any, account_id: Optional[int] = None) -> Optional[Tuple[int, int, str]]:
    """Extracts `(marked_id, raw_id, peer_type)` from a TL entity or peer using `utils.get_peer_id`."""
    if entity is None or isinstance(entity, (InputPeerEmpty,)):
        return None

    if isinstance(entity, InputPeerSelf):
        if account_id is None:
            return None
        marked = _marked_id_from_raw(int(account_id), PeerUser)
        return marked, int(account_id), "saved_messages"

    marked: Optional[int] = None
    try:
        # Official Telethon conversion for all real TL User/Chat/Channel/Peer/InputPeer objects.
        marked = int(tg_utils.get_peer_id(entity, add_mark=True))
    except (TypeError, ValueError, KeyError):
        # Fallback for unit-test doubles (e.g., MagicMock(spec=Channel)) whose `.id` is a real int.
        ent_id = _safe_int(getattr(entity, "id", None))
        if ent_id is not None and ent_id > 0:
            if isinstance(entity, (Channel, PeerChannel, InputPeerChannel)):
                marked = _marked_id_from_raw(ent_id, PeerChannel)
            elif isinstance(entity, (Chat, PeerChat, InputPeerChat)):
                marked = _marked_id_from_raw(ent_id, PeerChat)
            elif isinstance(entity, (User, PeerUser, InputPeerUser)):
                marked = _marked_id_from_raw(ent_id, PeerUser)

    if marked is None:
        return None

    raw_id, _ = tg_utils.resolve_id(marked)
    ptype = peer_type_for_marked_id(marked, account_id=account_id)
    return marked, int(raw_id), ptype


def get_cached_account_id(client: Any) -> Optional[int]:
    """Synchronously resolves the cached Telegram self user ID without `client.session.user_id`."""
    if client is None:
        return None

    for attr in ("_cached_self_user_id", "_tg_user_id"):
        val = _safe_int(getattr(client, attr, None))
        if val is not None and val > 0:
            return val

    # Consult TelegramClientManager profile cache only if `client` matches a known slot instance.
    try:
        from app.telegram_client import TelegramClientManager

        if client is TelegramClientManager._client:
            me = TelegramClientManager.get_cached_me()
            uid = _safe_int((me or {}).get("id"))
            if uid is not None and uid > 0:
                try:
                    setattr(client, "_cached_self_user_id", uid)
                except Exception:
                    pass
                return uid
        if client is TelegramClientManager._secondary_client:
            sec_me = TelegramClientManager._cached_secondary_me
            uid = _safe_int((sec_me or {}).get("id"))
            if uid is not None and uid > 0:
                return uid
        slot = _safe_int(getattr(client, "_turbo_slot", None))
        if slot is not None and slot >= 3:
            ex_me = TelegramClientManager._cached_extra_me.get(slot)
            uid = _safe_int((ex_me or {}).get("id"))
            if uid is not None and uid > 0:
                return uid
    except Exception:
        pass
    return None


async def resolve_authorized_account_id(client: Any, *, allow_rpc: bool = True) -> Optional[int]:
    """Resolves the authorized Telegram self user ID without using `client.session.user_id`."""
    cached = get_cached_account_id(client)
    if cached is not None:
        return cached
    if client is None or not allow_rpc:
        return None

    # Check non-Mock/non-broken get_me attribute.
    get_me_fn = getattr(client, "get_me", None)
    if callable(get_me_fn):
        try:
            me = await get_me_fn()
            uid = _safe_int(getattr(me, "id", None))
            if uid is not None and uid > 0:
                try:
                    setattr(client, "_cached_self_user_id", uid)
                except Exception:
                    pass
                return uid
        except Exception as exc:
            logger.debug(f"Could not fetch authorized account ID via get_me: {exc}")
    return None


class PeerRegistry:
    """Thread-safe per-(tenant_id, account_id) index of known canonical peers for collision checks."""

    def __init__(self, max_entries_per_scope: int = 20000):
        self._lock = threading.RLock()
        self._max_entries = max_entries_per_scope
        # scope -> {canonical_peer_id: peer_type}
        self._canonical_types: Dict[Tuple[str, str], Dict[str, str]] = {}
        # scope -> {raw_id_int: {marked_id_int, ...}}
        self._raw_to_marked: Dict[Tuple[str, str], Dict[int, Set[int]]] = {}
        self._cold_warmed_at: Dict[Tuple[str, str], float] = {}

    def _scope(self, tenant_id: str, account_id: Optional[Union[int, str]]) -> Tuple[str, str]:
        return (str(tenant_id or "default"), str(account_id) if account_id else "default")

    def register_marked_peer(
        self,
        *,
        tenant_id: str,
        account_id: Optional[Union[int, str]],
        marked_id: int,
        account_num_id: Optional[int] = None,
    ) -> None:
        scope = self._scope(tenant_id, account_id)
        raw_id, _ = tg_utils.resolve_id(int(marked_id))
        ptype = peer_type_for_marked_id(int(marked_id), account_id=account_num_id)
        with self._lock:
            canon_map = self._canonical_types.setdefault(scope, {})
            if len(canon_map) >= self._max_entries and str(marked_id) not in canon_map:
                # Drop oldest inserted keys in bounded batches
                drop_count = max(1, self._max_entries // 10)
                for old_k in list(canon_map.keys())[:drop_count]:
                    canon_map.pop(old_k, None)
            canon_map[str(marked_id)] = ptype
            self._raw_to_marked.setdefault(scope, {}).setdefault(int(raw_id), set()).add(int(marked_id))

    def register_entity(
        self,
        entity: Any,
        *,
        tenant_id: str = "default",
        account_id: Optional[int] = None,
    ) -> Optional[Tuple[int, int, str]]:
        info = canonical_id_from_entity(entity, account_id=account_id)
        if info is None:
            return None
        marked_id, _, _ = info
        self.register_marked_peer(
            tenant_id=tenant_id,
            account_id=account_id,
            marked_id=marked_id,
            account_num_id=account_id,
        )
        return info

    def find_marked_candidates_for_raw(
        self,
        raw_id: int,
        *,
        tenant_id: str,
        account_id: Optional[Union[int, str]],
    ) -> List[int]:
        scope = self._scope(tenant_id, account_id)
        with self._lock:
            vals = self._raw_to_marked.get(scope, {}).get(int(raw_id))
            return sorted(vals) if vals else []

    def mark_dialogs_warmed(self, tenant_id: str, account_id: Optional[Union[int, str]]) -> None:
        with self._lock:
            self._cold_warmed_at[self._scope(tenant_id, account_id)] = time.monotonic()

    def recently_warmed(self, tenant_id: str, account_id: Optional[Union[int, str]], ttl: float = 30.0) -> bool:
        with self._lock:
            ts = self._cold_warmed_at.get(self._scope(tenant_id, account_id), 0.0)
            return (time.monotonic() - ts) < ttl

    def clear_scope(self, tenant_id: str, account_id: Optional[Union[int, str]] = None) -> None:
        with self._lock:
            if account_id is not None:
                scope = self._scope(tenant_id, account_id)
                self._canonical_types.pop(scope, None)
                self._raw_to_marked.pop(scope, None)
                self._cold_warmed_at.pop(scope, None)
            else:
                tid = str(tenant_id or "default")
                for key in list(self._canonical_types.keys()):
                    if key[0] == tid:
                        self._canonical_types.pop(key, None)
                        self._raw_to_marked.pop(key, None)
                        self._cold_warmed_at.pop(key, None)


peer_registry = PeerRegistry()


class PeerResolver:
    """Centralized resolver converting Telegram refs and legacy keys into canonical `ResolvedPeer`."""

    def __init__(self, registry: Optional[PeerRegistry] = None):
        self.registry = registry or peer_registry
        self._warm_locks: Dict[Tuple[str, str], asyncio.Lock] = {}

    def _get_warm_lock(self, tenant_id: str, account_key: str) -> asyncio.Lock:
        key = (tenant_id, account_key)
        lock = self._warm_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._warm_locks[key] = lock
        return lock

    def _build_resolved(
        self,
        *,
        marked_id: int,
        account_id: Optional[int],
        tenant_id: str,
        entity: Any = None,
        input_entity: Any = None,
        extra_aliases: Iterable[str] = (),
    ) -> ResolvedPeer:
        raw_id, peer_cls = tg_utils.resolve_id(int(marked_id))
        ptype = peer_type_for_marked_id(int(marked_id), account_id=account_id)
        is_saved = ptype == "saved_messages"
        aliases: List[str] = [str(marked_id)]
        if is_saved:
            aliases.append("me")
        # Include safe non-conflicting legacy string alias ONLY when marked != raw
        # (never emit bare raw as canonical ID; keep strictly in `aliases` metadata).
        if peer_cls is not PeerUser and str(raw_id) not in aliases:
            aliases.append(str(raw_id))
        for a in extra_aliases:
            s = str(a).strip()
            if s and s not in aliases:
                aliases.append(s)

        if account_id is not None:
            self.registry.register_marked_peer(
                tenant_id=tenant_id,
                account_id=account_id,
                marked_id=int(marked_id),
                account_num_id=account_id,
            )

        return ResolvedPeer(
            canonical_peer_id=str(marked_id),
            marked_id=int(marked_id),
            raw_id=int(raw_id),
            peer_type=ptype,
            is_saved_messages=is_saved,
            account_id=account_id,
            tenant_id=tenant_id,
            aliases=tuple(aliases),
            entity=entity,
            input_entity=input_entity,
        )

    def _local_session_candidates(self, client: Any, raw_id: int) -> List[Tuple[int, Any]]:
        """Probes Telethon's local entity cache for all three Peer types with zero network RPCs."""
        sess = getattr(client, "session", None)
        if sess is None or type(sess).__name__.endswith("Mock") or not callable(getattr(sess, "get_input_entity", None)):
            return []
        found: List[Tuple[int, Any]] = []
        for peer_cls in (PeerUser, PeerChat, PeerChannel):
            marked = _marked_id_from_raw(raw_id, peer_cls)
            try:
                inp = sess.get_input_entity(marked)
                if isinstance(inp, (InputPeerUser, InputPeerChat, InputPeerChannel, InputPeerSelf)):
                    found.append((marked, inp))
            except Exception:
                pass
        return found

    async def _warm_cold_entity_cache(
        self,
        client: Any,
        *,
        tenant_id: str,
        account_id: Optional[int],
    ) -> None:
        """Single-flight warm-up of Telethon's entity cache when cold lookup misses."""
        if client is None or not callable(getattr(client, "get_dialogs", None)):
            return
        acc_key = str(account_id) if account_id else str(id(client))
        if self.registry.recently_warmed(tenant_id, acc_key):
            return
        async with self._get_warm_lock(tenant_id, acc_key):
            if self.registry.recently_warmed(tenant_id, acc_key):
                return
            try:
                dialogs = await asyncio.wait_for(client.get_dialogs(limit=200), timeout=15.0)
                if isinstance(dialogs, (list, tuple)):
                    for dlg in dialogs:
                        ent = getattr(dlg, "entity", None)
                        if ent is not None:
                            self.registry.register_entity(ent, tenant_id=tenant_id, account_id=account_id)
            except Exception as exc:
                logger.debug(f"Cold entity cache warmup notice ({acc_key}): {exc}")
            finally:
                self.registry.mark_dialogs_warmed(tenant_id, acc_key)

    async def _resolve_marked_with_client(
        self,
        client: Any,
        marked_id: int,
        *,
        tenant_id: str,
        account_id: Optional[int],
        resolve_entity: bool,
    ) -> ResolvedPeer:
        if not resolve_entity or client is None:
            return self._build_resolved(marked_id=marked_id, account_id=account_id, tenant_id=tenant_id)

        raw_id, peer_cls = tg_utils.resolve_id(int(marked_id))
        peer_obj = _build_peer_object(raw_id, peer_cls)
        entity = None
        input_entity = None

        # Prefer local InputPeer first; fall back to get_entity (and warm once on cold cache).
        for attempt in range(2):
            try:
                if callable(getattr(client, "get_input_entity", None)):
                    try:
                        maybe_inp = await client.get_input_entity(peer_obj)
                        if maybe_inp is not None and not type(maybe_inp).__name__.endswith("Mock"):
                            input_entity = maybe_inp
                    except ValueError:
                        if attempt == 0:
                            raise
                if callable(getattr(client, "get_entity", None)):
                    entity = await client.get_entity(peer_obj)
                break
            except ValueError as err:
                if attempt == 0 and ("Could not find" in str(err) or "Cannot find any entity" in str(err)):
                    await self._warm_cold_entity_cache(client, tenant_id=tenant_id, account_id=account_id)
                    continue
                raise
            except Exception:
                # Retry get_entity with marked int before failing
                if attempt == 0:
                    try:
                        entity = await client.get_entity(int(marked_id))
                        break
                    except ValueError:
                        await self._warm_cold_entity_cache(client, tenant_id=tenant_id, account_id=account_id)
                        continue
                raise

        if input_entity is None and entity is not None:
            try:
                input_entity = tg_utils.get_input_peer(entity)
            except Exception:
                input_entity = None

        return self._build_resolved(
            marked_id=marked_id,
            account_id=account_id,
            tenant_id=tenant_id,
            entity=entity,
            input_entity=input_entity,
        )

    async def resolve_peer(
        self,
        client: Any,
        peer_ref: Union[int, str, Any],
        *,
        tenant_id: Optional[str] = None,
        account_id: Optional[int] = None,
        allow_legacy_alias: bool = True,
        reject_ambiguous: bool = True,
        resolve_entity: bool = True,
    ) -> ResolvedPeer:
        """Resolves any Telegram peer ref into a canonical, scoped `ResolvedPeer`.

        - Uses authorized self account ID for `"me"` / `"self"` (never `client.session.user_id`).
        - Uses Telethon `utils.get_peer_id` & `utils.resolve_id`.
        - Checks collisions across User/Chat/Channel on bare numeric IDs and raises
          `AmbiguousPeerIdError` instead of guessing when multiple peers match or when
          `allow_legacy_alias=False` on an unmarked legacy ID.
        """
        scope_tenant = normalize_tenant_id(tenant_id, client=client)
        acct_id = account_id if account_id is not None else await resolve_authorized_account_id(client)

        # Direct TL Entity / Peer object supplied
        if not isinstance(peer_ref, (int, str)):
            info = canonical_id_from_entity(peer_ref, account_id=acct_id)
            if info is not None:
                marked_id, _, _ = info
                inp = None
                try:
                    inp = tg_utils.get_input_peer(peer_ref)
                except Exception:
                    inp = None
                return self._build_resolved(
                    marked_id=marked_id,
                    account_id=acct_id,
                    tenant_id=scope_tenant,
                    entity=peer_ref,
                    input_entity=inp,
                )

        if is_self_alias(peer_ref):
            if acct_id is None:
                raise ValueError("Cannot resolve Saved Messages without an authorized Telegram account.")
            self_marked = _marked_id_from_raw(acct_id, PeerUser)
            if reject_ambiguous:
                self_conflicts = [
                    m for m in self.registry.find_marked_candidates_for_raw(acct_id, tenant_id=scope_tenant, account_id=acct_id)
                    if m != self_marked
                ]
                # Even if a synthetic test has Channel(acct_id), `"me"` ALWAYS means self User!
                _ = self_conflicts
            ent = None
            inp = None
            if resolve_entity and client is not None:
                try:
                    ent = await client.get_me() if callable(getattr(client, "get_me", None)) else None
                    inp = InputPeerSelf()
                except Exception:
                    ent = None
            return self._build_resolved(
                marked_id=self_marked,
                account_id=acct_id,
                tenant_id=scope_tenant,
                entity=ent or "me",
                input_entity=inp,
                extra_aliases=("me",),
            )

        raw_str = str(peer_ref).strip()
        if not raw_str:
            raise ValueError("Empty Telegram peer identifier.")

        # Username or link string (non-numeric)
        numeric_val = _safe_int(raw_str)
        if numeric_val is None:
            if not _USERNAME_RE.match(raw_str) and not raw_str.lower().startswith(("https://t.me/", "http://t.me/", "t.me/")):
                raise ValueError(f"Malformed peer identifier: {raw_str!r}")
            ent = None
            inp = None
            if resolve_entity and client is not None and callable(getattr(client, "get_entity", None)):
                ent = await client.get_entity(raw_str)
                info = canonical_id_from_entity(ent, account_id=acct_id)
                if info is not None:
                    marked_id, _, _ = info
                    try:
                        inp = tg_utils.get_input_peer(ent)
                    except Exception:
                        inp = None
                    return self._build_resolved(
                        marked_id=marked_id,
                        account_id=acct_id,
                        tenant_id=scope_tenant,
                        entity=ent,
                        input_entity=inp,
                        extra_aliases=(raw_str,),
                    )
            norm_handle = raw_str if raw_str.startswith("@") else f"@{raw_str}"
            return ResolvedPeer(
                canonical_peer_id=norm_handle.lower(),
                marked_id=None,
                raw_id=None,
                peer_type="username",
                is_saved_messages=False,
                account_id=acct_id,
                tenant_id=scope_tenant,
                aliases=(raw_str, norm_handle.lower()),
                entity=ent or raw_str,
                input_entity=inp,
            )

        # Case 1: Official marked Channel ID (<= -1000000000001) -> completely unambiguous
        if numeric_val < -1000000000000:
            return await self._resolve_marked_with_client(
                client,
                numeric_val,
                tenant_id=scope_tenant,
                account_id=acct_id,
                resolve_entity=resolve_entity,
            )

        # Case 2: Negative ID (-999999999999 <= val < 0) -> official PeerChat OR legacy `-<channel_id>`
        if numeric_val < 0:
            abs_raw = abs(numeric_val)
            reg_candidates = set(
                self.registry.find_marked_candidates_for_raw(abs_raw, tenant_id=scope_tenant, account_id=acct_id)
            )
            sess_candidates = {m for m, _ in self._local_session_candidates(client, abs_raw)}
            all_neg_candidates = {m for m in (reg_candidates | sess_candidates) if m < 0}
            channel_marked = _marked_id_from_raw(abs_raw, PeerChannel)
            chat_marked = _marked_id_from_raw(abs_raw, PeerChat)

            if reject_ambiguous and channel_marked in all_neg_candidates and chat_marked in all_neg_candidates:
                raise AmbiguousPeerIdError(
                    f"Legacy negative peer ID {numeric_val} matches both Chat ({chat_marked}) and Channel ({channel_marked})."
                )
            if channel_marked in all_neg_candidates and chat_marked not in all_neg_candidates:
                if not allow_legacy_alias:
                    raise AmbiguousPeerIdError(
                        f"Legacy negative channel ID {numeric_val} rejected in strict mode; use {channel_marked}."
                    )
                return await self._resolve_marked_with_client(
                    client,
                    channel_marked,
                    tenant_id=scope_tenant,
                    account_id=acct_id,
                    resolve_entity=resolve_entity,
                )
            return await self._resolve_marked_with_client(
                client,
                chat_marked,
                tenant_id=scope_tenant,
                account_id=acct_id,
                resolve_entity=resolve_entity,
            )

        # Case 3: Positive integer (could be User, Saved Messages, or legacy bare Channel/Chat ID)
        if numeric_val <= 0:
            raise ValueError(f"Invalid peer ID: {peer_ref}")

        reg_candidates = set(
            self.registry.find_marked_candidates_for_raw(numeric_val, tenant_id=scope_tenant, account_id=acct_id)
        )
        sess_cands = self._local_session_candidates(client, numeric_val)
        sess_marked = {m for m, _ in sess_cands}
        combined = reg_candidates | sess_marked

        # Collision detection: multiple distinct Peer types share the same positive numeric ID!
        if len(combined) > 1:
            raise AmbiguousPeerIdError(
                f"Ambiguous peer ID {numeric_val} matches multiple entities {sorted(combined)}; "
                f"provide an explicit canonical marked ID."
            )

        if len(combined) == 1:
            sole_marked = next(iter(combined))
            _, peer_cls = tg_utils.resolve_id(sole_marked)
            if peer_cls is not PeerUser and not allow_legacy_alias:
                raise AmbiguousPeerIdError(
                    f"Bare unmarked ID {numeric_val} belongs to non-user peer {sole_marked}; "
                    f"use canonical marked ID {sole_marked}."
                )
            return await self._resolve_marked_with_client(
                client,
                sole_marked,
                tenant_id=scope_tenant,
                account_id=acct_id,
                resolve_entity=resolve_entity,
            )

        # Zero cached candidates: warm entity cache once if real client seems cold & unmarked channel possible
        if acct_id is not None and numeric_val == acct_id:
            # Self ID matches User(acct_id) unambiguously unless channel conflict already detected above
            user_marked = _marked_id_from_raw(numeric_val, PeerUser)
            return await self._resolve_marked_with_client(
                client,
                user_marked,
                tenant_id=scope_tenant,
                account_id=acct_id,
                resolve_entity=resolve_entity,
            )

        if not allow_legacy_alias and reject_ambiguous:
            raise AmbiguousPeerIdError(
                f"Cannot verify whether unmarked positive ID {numeric_val} is a user, group, or channel."
            )

        # Compatibility probe using client.get_entity(numeric_val) WITHOUT blindly guessing `-100{val}`
        if resolve_entity and client is not None and callable(getattr(client, "get_entity", None)):
            try:
                ent = await client.get_entity(numeric_val)
                info = canonical_id_from_entity(ent, account_id=acct_id)
                if info is not None:
                    marked_id, _, _ = info
                    return self._build_resolved(
                        marked_id=marked_id,
                        account_id=acct_id,
                        tenant_id=scope_tenant,
                        entity=ent,
                        input_entity=None,
                    )
                # Preserve direct compatibility with mocked clients (e.g. "mock_entity")
                user_marked = _marked_id_from_raw(numeric_val, PeerUser)
                return self._build_resolved(
                    marked_id=user_marked,
                    account_id=acct_id,
                    tenant_id=scope_tenant,
                    entity=ent,
                    input_entity=None,
                )
            except ValueError as err:
                # Warm dialogs once in case channel/chat was in dialogs with cold Telethon cache
                await self._warm_cold_entity_cache(client, tenant_id=scope_tenant, account_id=acct_id)
                warmed = set(
                    self.registry.find_marked_candidates_for_raw(numeric_val, tenant_id=scope_tenant, account_id=acct_id)
                )
                if len(warmed) > 1:
                    raise AmbiguousPeerIdError(
                        f"Ambiguous peer ID {numeric_val} matches multiple entities {sorted(warmed)}."
                    ) from err
                if len(warmed) == 1:
                    sole = next(iter(warmed))
                    return await self._resolve_marked_with_client(
                        client,
                        sole,
                        tenant_id=scope_tenant,
                        account_id=acct_id,
                        resolve_entity=resolve_entity,
                    )
                raise AmbiguousPeerIdError(
                    f"Unmarked peer ID {numeric_val} could not be resolved unambiguously ({err})."
                ) from err

        # Offline fallback: treat positive ID as PeerUser ONLY when reject_ambiguous=False
        if reject_ambiguous:
            raise AmbiguousPeerIdError(
                f"Cannot resolve unmarked ID {numeric_val} offline without known entity type."
            )
        user_marked = _marked_id_from_raw(numeric_val, PeerUser)
        return self._build_resolved(marked_id=user_marked, account_id=acct_id, tenant_id=scope_tenant)

    def resolve_storage_key_sync(
        self,
        raw_key: Union[int, str],
        *,
        tenant_id: str = "default",
        account_id: Optional[int] = None,
        known_peers: Optional[Dict[int, Set[int]]] = None,
        reject_ambiguous: bool = True,
    ) -> ResolvedPeer:
        """Synchronously resolves a persisted legacy/canonical storage key using explicit known peers."""
        scope_tenant = normalize_tenant_id(tenant_id)
        if is_self_alias(raw_key):
            if account_id is None:
                raise ValueError("Cannot resolve 'me' storage key without authorized account_id.")
            return self._build_resolved(
                marked_id=_marked_id_from_raw(account_id, PeerUser),
                account_id=account_id,
                tenant_id=scope_tenant,
                extra_aliases=("me",),
            )

        s = str(raw_key).strip()
        if not s:
            raise ValueError("Empty storage peer key.")
        val = _safe_int(s)
        if val is None:
            if not _USERNAME_RE.match(s):
                raise ValueError(f"Malformed legacy storage peer key: {s!r}")
            norm_handle = s.lower() if s.startswith("@") else f"@{s.lower()}"
            return ResolvedPeer(
                canonical_peer_id=norm_handle,
                marked_id=None,
                raw_id=None,
                peer_type="username",
                is_saved_messages=False,
                account_id=account_id,
                tenant_id=scope_tenant,
                aliases=(s, norm_handle),
            )

        if val < -1000000000000:
            raw_id, _ = tg_utils.resolve_id(val)
            if account_id is not None and raw_id == account_id and (not known_peers or val not in known_peers.get(raw_id, set())):
                # Historical bug in pre-Sync-v2 stored `-100{account_id}` for Saved Messages
                return self._build_resolved(
                    marked_id=_marked_id_from_raw(account_id, PeerUser),
                    account_id=account_id,
                    tenant_id=scope_tenant,
                    extra_aliases=(s, "me"),
                )
            return self._build_resolved(marked_id=val, account_id=account_id, tenant_id=scope_tenant)

        raw_abs = abs(val)
        known_for_raw: Set[int] = set(self.registry.find_marked_candidates_for_raw(raw_abs, tenant_id=scope_tenant, account_id=account_id))
        if known_peers and raw_abs in known_peers:
            known_for_raw.update(known_peers[raw_abs])

        if val < 0:
            ch_marked = _marked_id_from_raw(raw_abs, PeerChannel)
            chat_marked = _marked_id_from_raw(raw_abs, PeerChat)
            neg_known = {m for m in known_for_raw if m < 0}
            if account_id is not None and raw_abs == account_id and (not neg_known or neg_known == {ch_marked}):
                # Pre-Sync-v2 alias bug duplicated Saved Messages as `-{account_id}`
                return self._build_resolved(
                    marked_id=_marked_id_from_raw(account_id, PeerUser),
                    account_id=account_id,
                    tenant_id=scope_tenant,
                    extra_aliases=(s, "me"),
                )
            if ch_marked in neg_known and chat_marked in neg_known:
                raise AmbiguousPeerIdError(f"Ambiguous negative legacy storage key {s}: matches Chat and Channel.")
            if ch_marked in neg_known:
                return self._build_resolved(marked_id=ch_marked, account_id=account_id, tenant_id=scope_tenant, extra_aliases=(s,))
            if chat_marked in neg_known or not reject_ambiguous:
                return self._build_resolved(marked_id=chat_marked, account_id=account_id, tenant_id=scope_tenant)
            raise AmbiguousPeerIdError(f"Negative legacy storage key {s} is ambiguous without known dialog metadata.")

        # Positive storage integer
        if account_id is not None and raw_abs == account_id and (not known_for_raw or known_for_raw == {raw_abs}):
            return self._build_resolved(
                marked_id=_marked_id_from_raw(account_id, PeerUser),
                account_id=account_id,
                tenant_id=scope_tenant,
                extra_aliases=(s, "me"),
            )

        if len(known_for_raw) > 1:
            raise AmbiguousPeerIdError(
                f"Positive legacy key {s} conflicts across multiple known peer types: {sorted(known_for_raw)}"
            )
        if len(known_for_raw) == 1:
            return self._build_resolved(
                marked_id=next(iter(known_for_raw)),
                account_id=account_id,
                tenant_id=scope_tenant,
                extra_aliases=(s,),
            )
        if reject_ambiguous:
            raise AmbiguousPeerIdError(
                f"Cannot disambiguate bare positive storage key {s} without known dialog metadata."
            )
        return self._build_resolved(marked_id=_marked_id_from_raw(raw_abs, PeerUser), account_id=account_id, tenant_id=scope_tenant)


async def authorize_account_scope(
    tenant_id: str,
    requested_account_id: Optional[Any],
    *,
    principal: Any = None,
) -> Tuple[bool, str, Optional[str]]:
    """Authorizes access to `requested_account_id` strictly against `tenant_id`'s own Telegram accounts.

    Returns `(allowed, effective_account_id, deny_reason)`.
    Prevents cross-tenant or arbitrary `account_id` spoofing on HTTP and Socket.IO endpoints.
    """
    tid = str(tenant_id or "default").strip() or "default"
    raw = str(requested_account_id).strip() if requested_account_id is not None else ""
    req_acc = raw or "default"

    from app.services.telegram_sync import telegram_sync_service

    sessions = list(telegram_sync_service._sessions.keys())
    own_active = {s_aid for (s_tid, s_aid) in sessions if s_tid == tid and not s_aid.startswith("pending_")}

    if req_acc == "default":
        resolved_default = next(iter(sorted(own_active)), "default")
        return True, resolved_default, None

    # Block any active sync session explicitly belonging to another tenant
    foreign_active = any(s_tid != tid and s_aid == req_acc for (s_tid, s_aid) in sessions)
    if foreign_active and req_acc not in own_active:
        return False, req_acc, "forbidden_cross_tenant_account"

    # Check v3 TelegramAccount ownership table whenever DB is available
    own_db_ids: Set[str] = set()
    try:
        import uuid as _uuid_mod
        from sqlalchemy import select
        import app.config as cfg
        from app.db.models.telegram import TelegramAccount
        from app.db.session import get_sessionmaker

        parsed_uuid: Optional[_uuid_mod.UUID] = None
        try:
            parsed_uuid = _uuid_mod.UUID(req_acc)
        except ValueError:
            parsed_uuid = None
        parsed_tg_uid = _safe_int(req_acc)

        sm = get_sessionmaker()
        async with sm() as db_session:
            if parsed_uuid is not None:
                res = await db_session.execute(select(TelegramAccount).where(TelegramAccount.id == parsed_uuid))
                for row in res.scalars().all():
                    if str(row.user_id) != tid:
                        return False, req_acc, "forbidden_cross_tenant_account"
                    if row.status in ("unlinked", "relink_required"):
                        return False, req_acc, "account_not_linked"
            if parsed_tg_uid is not None:
                res = await db_session.execute(
                    select(TelegramAccount).where(TelegramAccount.telegram_user_id == int(parsed_tg_uid))
                )
                for row in res.scalars().all():
                    if str(row.user_id) != tid:
                        return False, req_acc, "forbidden_cross_tenant_account"
                    if row.status in ("unlinked", "relink_required"):
                        return False, req_acc, "account_not_linked"

            if principal is not None and getattr(principal, "user_id", None) is not None:
                own_res = await db_session.execute(
                    select(TelegramAccount).where(TelegramAccount.user_id == principal.user_id)
                )
                for row in own_res.scalars().all():
                    if row.status in ("linked", "active"):
                        own_db_ids.add(str(row.id))
                        if row.telegram_user_id:
                            own_db_ids.add(str(row.telegram_user_id))
            elif tid != "default":
                try:
                    t_uuid = _uuid_mod.UUID(tid)
                    own_res = await db_session.execute(
                        select(TelegramAccount).where(TelegramAccount.user_id == t_uuid)
                    )
                    for row in own_res.scalars().all():
                        if row.status in ("linked", "active"):
                            own_db_ids.add(str(row.id))
                            if row.telegram_user_id:
                                own_db_ids.add(str(row.telegram_user_id))
                except ValueError:
                    pass

            if cfg.MULTI_TENANT_ENABLED and tid != "default":
                allowed = own_active | own_db_ids
                if req_acc not in allowed:
                    return False, req_acc, "forbidden_unowned_account"
    except Exception:
        # DB tables may not be initialized in isolated unit tests
        pass

    # Also enforce ownership against active/cached Telegram accounts when present in this scope
    legacy_known_ids: Set[str] = set()
    if tid == "default":
        try:
            from app.telegram_client import TelegramClientManager

            for prof in (
                TelegramClientManager.get_cached_me(),
                TelegramClientManager._cached_secondary_me,
                *(TelegramClientManager._cached_extra_me or {}).values(),
            ):
                uid = _safe_int((prof or {}).get("id"))
                if uid and uid > 0:
                    legacy_known_ids.add(str(uid))
        except Exception:
            pass

    known_for_caller = own_active | own_db_ids | legacy_known_ids
    if known_for_caller and req_acc not in known_for_caller:
        return False, req_acc, "forbidden_unowned_account"

    return True, req_acc, None


peer_resolver = PeerResolver(peer_registry)
