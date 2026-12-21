import os
import time
import uuid
import json
import base64
import hmac
import hashlib
import secrets
import threading
import logging
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple, Union, Set
from dataclasses import dataclass

from app.security_utils import canonical_chat_id

logger = logging.getLogger("playback_grants")

DEFAULT_PLAYBACK_TTL_SECONDS = int(os.getenv("PLAYBACK_GRANT_TTL_SECONDS", "14400"))  # 4 hours


def _is_production() -> bool:
    env = os.getenv("ENVIRONMENT", "").lower()
    profile = os.getenv("DEPLOYMENT_PROFILE", "").lower()
    return env in ("production", "prod") or profile in ("production", "render_free")


def _get_signing_secret() -> bytes:
    """
    Obtains dedicated playback signing secret.
    Prioritizes PLAYBACK_SIGNING_SECRET from environment.
    Falls back to a persistent secret file in DATA_DIR with 0o600 permissions.
    Fails closed in production if secret cannot be securely verified.
    Never derives from or couples with Telegram API credentials.
    """
    env_secret = os.getenv("PLAYBACK_SIGNING_SECRET", "").strip()
    if env_secret:
        return env_secret.encode("utf-8")

    try:
        from app.config import DATA_DIR
        secret_file = DATA_DIR / ".playback_signing_secret"
        if secret_file.exists():
            content = secret_file.read_text(encoding="utf-8").strip()
            if content:
                return content.encode("utf-8")

        if _is_production():
            raise RuntimeError(
                "CRITICAL: PLAYBACK_SIGNING_SECRET environment variable is required in production. "
                "Failing closed to prevent insecure ephemeral tokens."
            )

        new_secret = secrets.token_hex(32)
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            secret_file.write_text(new_secret, encoding="utf-8")
            try:
                os.chmod(secret_file, 0o600)
            except Exception:
                pass
        except Exception:
            pass
        return new_secret.encode("utf-8")
    except RuntimeError:
        raise
    except Exception as e:
        if _is_production():
            raise RuntimeError(f"CRITICAL: Failed to load playback secret in production: {e}")
        return secrets.token_hex(32).encode("utf-8")


# Use dedicated playback signing secret (never share VAULT/SESSION encryption keys)
_RAW_KEY = os.getenv("PLAYBACK_SIGNING_SECRET", "").strip()
SIGNING_KEY = hashlib.sha256(_RAW_KEY.encode("utf-8")).digest() if _RAW_KEY else hashlib.sha256(_get_signing_secret()).digest()


@dataclass(frozen=True)
class PlaybackGrant:
    chat_id: str
    message_id: int
    expires_at: Optional[float]
    grant_id: str = ""
    created_at: float = 0.0
    revoked: bool = False
    tenant_id: Optional[str] = None


@dataclass
class TenantPlaybackGrant:
    grant_id: str
    user_id: uuid.UUID
    chat_id: str
    message_id: int
    operation: str  # "stream", "download", or "all"
    account_id: Optional[uuid.UUID]
    created_at: float
    expires_at: float
    revoked: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "grant_id": self.grant_id,
            "user_id": str(self.user_id),
            "chat_id": self.chat_id,
            "message_id": self.message_id,
            "operation": self.operation,
            "account_id": str(self.account_id) if self.account_id else None,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "revoked": self.revoked
        }


def normalize_chat_id(chat_id: Union[str, int]) -> str:
    """Normalizes Telegram chat ID by stripping -100 or - prefixes for uniform comparison."""
    s = str(chat_id).strip()
    if s.startswith("-100"):
        return s[4:]
    if s.startswith("-"):
        return s[1:]
    return s


class PlaybackGrantService:
    """
    Manages cryptographic, revocable, tenant-scoped Playback Grants for VLC,
    mobile players, and external streaming consumers.
    """
    def __init__(self, default_ttl_seconds: int = 14400, max_grants: int = 10000, db_path: Optional[Any] = None):
        self.default_ttl = default_ttl_seconds
        self.max_grants = max_grants
        self._db_path = db_path
        self._grants: Dict[str, TenantPlaybackGrant] = {}
        # Maps revoked grant_id -> (owner_user_id, expires_at); backed by SQLite for crash/restart durability
        self._revoked_grants: Dict[str, tuple[Optional[uuid.UUID], float]] = {}
        self._revoked_media: Dict[Tuple[str, int], float] = {}
        self._loaded_revocations_db: Optional[str] = None
        self._lock = threading.Lock()
        self.vlc_store = PlaybackGrantStore(
            ttl_seconds=DEFAULT_PLAYBACK_TTL_SECONDS,
            service=self,
        )

    def _get_revocation_db_path(self):
        from app.services.app_settings_store import resolve_db_path
        return resolve_db_path(self._db_path)

    def _connect_revocation_db(self):
        import sqlite3
        db_p = self._get_revocation_db_path()
        db_p.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_p), timeout=10.0, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS v3_revoked_grants (
                grant_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                expires_at REAL NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS v3_revoked_media (
                media_key TEXT PRIMARY KEY,
                revoked_at REAL NOT NULL
            )
            """
        )
        return conn, str(db_p.resolve())

    def _ensure_revocations_loaded_locked(self, now: float) -> bool:
        db_key = str(self._get_revocation_db_path().resolve())
        if self._loaded_revocations_db == db_key:
            return True
        conn = None
        try:
            conn, resolved_key = self._connect_revocation_db()
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM v3_revoked_grants WHERE expires_at <= ?", (now,))
            rows = conn.execute("SELECT grant_id, user_id, expires_at FROM v3_revoked_grants").fetchall()
            media_rows = conn.execute("SELECT media_key, revoked_at FROM v3_revoked_media").fetchall()
            conn.execute("COMMIT")
            loaded: Dict[str, tuple[Optional[uuid.UUID], float]] = {}
            for gid, uid_s, exp_f in rows:
                try:
                    parsed_uid = uuid.UUID(str(uid_s)) if uid_s else None
                    loaded[str(gid)] = (parsed_uid, float(exp_f))
                except Exception:
                    loaded[str(gid)] = (None, float(exp_f))
            # Merge any already in-memory entries (for tests/pre-load)
            loaded.update(self._revoked_grants)
            self._revoked_grants = loaded

            loaded_media: Dict[Tuple[str, int], float] = {}
            for mkey, ts in media_rows:
                if ":" in str(mkey):
                    c, m = str(mkey).split(":", 1)
                    if m.isdigit():
                        loaded_media[(c, int(m))] = float(ts)
            loaded_media.update(self._revoked_media)
            self._revoked_media = loaded_media

            self._loaded_revocations_db = resolved_key
            return True
        except Exception as e:
            logger.error(f"Failed to load durable v3 grant revocations (fail-closed): {e}")
            if conn is not None:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
            return False
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def _persist_revocations_locked(self, items: List[tuple[str, Optional[uuid.UUID], float]], now: float) -> bool:
        conn = None
        try:
            conn, resolved_key = self._connect_revocation_db()
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM v3_revoked_grants WHERE expires_at <= ?", (now,))
            if items:
                conn.executemany(
                    "INSERT OR REPLACE INTO v3_revoked_grants (grant_id, user_id, expires_at) VALUES (?, ?, ?)",
                    [(gid, str(uid) if uid is not None else "", float(exp)) for gid, uid, exp in items],
                )
            conn.execute("COMMIT")
            self._loaded_revocations_db = resolved_key
            return True
        except Exception as e:
            logger.error(f"Failed to persist durable v3 grant revocation: {e}")
            if conn is not None:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
            return False
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def _persist_media_revocation_locked(self, norm_chat: str, message_id: int, revoked_at: float) -> bool:
        conn = None
        try:
            conn, resolved_key = self._connect_revocation_db()
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT OR REPLACE INTO v3_revoked_media (media_key, revoked_at) VALUES (?, ?)",
                (f"{norm_chat}:{int(message_id)}", float(revoked_at)),
            )
            conn.execute("COMMIT")
            self._loaded_revocations_db = resolved_key
            return True
        except Exception as e:
            logger.error(f"Failed to persist durable media revocation: {e}")
            if conn is not None:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
            return False
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def _sign(self, data: bytes) -> str:
        return hmac.new(SIGNING_KEY, data, hashlib.sha256).hexdigest()

    def issue_grant(
        self,
        user_id: uuid.UUID,
        chat_id: Union[str, int],
        message_id: int,
        operation: str = "stream",
        account_id: Optional[uuid.UUID] = None,
        ttl_seconds: Optional[int] = None
    ) -> str:
        """Issues a signed, revocable playback grant token."""
        now = time.time()
        ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl
        expires_at = now + ttl
        grant_id = uuid.uuid4().hex

        norm_chat = normalize_chat_id(chat_id)
        grant = TenantPlaybackGrant(
            grant_id=grant_id,
            user_id=user_id,
            chat_id=norm_chat,
            message_id=int(message_id),
            operation=operation,
            account_id=account_id,
            created_at=now,
            expires_at=expires_at,
            revoked=False
        )

        payload_dict = {
            "gid": grant_id,
            "uid": str(user_id),
            "cid": norm_chat,
            "mid": int(message_id),
            "op": operation,
            "aid": str(account_id) if account_id else None,
            "iat": int(now),
            "exp": int(expires_at)
        }
        payload_bytes = json.dumps(payload_dict, separators=(",", ":")).encode("utf-8")
        b64_payload = base64.urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
        sig = self._sign(b64_payload.encode("ascii"))
        token = f"{b64_payload}.{sig}"

        with self._lock:
            self._prune(now)
            if len(self._grants) >= self.max_grants:
                oldest = min(self._grants, key=lambda k: self._grants[k].expires_at)
                self._grants.pop(oldest, None)
            self._grants[grant_id] = grant

        return token

    def verify_grant(
        self,
        token: str,
        chat_id: Union[str, int],
        message_id: int,
        operation: str = "stream"
    ) -> Optional[TenantPlaybackGrant]:
        """
        Validates token signature, expiration, non-revocation, and media scope.
        Returns TenantPlaybackGrant if valid, None otherwise.
        """
        if not token or token.count(".") != 1:
            return None

        parts = token.split(".", 1)
        if len(parts) != 2:
            return None

        b64_payload, signature = parts
        expected_sig = self._sign(b64_payload.encode("ascii"))
        if not hmac.compare_digest(signature, expected_sig):
            logger.warning("Playback grant signature mismatch")
            return None

        try:
            # Re-pad base64
            padded = b64_payload + "=" * ((4 - len(b64_payload) % 4) % 4)
            payload_bytes = base64.urlsafe_b64decode(padded)
            payload = json.loads(payload_bytes.decode("utf-8"))
        except Exception as e:
            logger.warning(f"Failed to decode playback grant payload: {e}")
            return None

        grant_id = payload.get("gid")
        user_id_str = payload.get("uid")
        cid = str(payload.get("cid", ""))
        mid = int(payload.get("mid", 0))
        op = payload.get("op", "stream")
        aid_str = payload.get("aid")
        exp = float(payload.get("exp", 0))

        now = time.time()
        if exp < now:
            logger.info(f"Playback grant {grant_id} has expired")
            return None

        try:
            user_uuid = uuid.UUID(user_id_str)
            acc_uuid = uuid.UUID(aid_str) if aid_str else None
        except Exception:
            return None

        norm_req_chat = normalize_chat_id(chat_id)
        iat_val = float(payload.get("iat", exp - self.default_ttl))

        with self._lock:
            if not self._ensure_revocations_loaded_locked(now):
                return None
            self._prune(now)
            rev_entry = self._revoked_grants.get(grant_id)
            if rev_entry is not None and (rev_entry[0] is None or rev_entry[0] == user_uuid) and rev_entry[1] > now:
                logger.warning(f"Playback grant {grant_id} has been revoked")
                return None

            revoked_media_at = self._revoked_media.get((norm_req_chat, int(message_id)))
            if revoked_media_at is not None and iat_val <= (revoked_media_at + 1.0):
                logger.warning(f"Playback grant {grant_id} invalidated by media revocation")
                return None

            stored_grant = self._grants.get(grant_id)
            if stored_grant and stored_grant.revoked and stored_grant.user_id == user_uuid:
                return None

        # Verify media scope
        if cid != norm_req_chat or mid != int(message_id):
            logger.warning(
                f"Playback grant media mismatch: grant=({cid}, {mid}) vs req=({norm_req_chat}, {message_id})"
            )
            return None

        # Verify operation scope
        if op != "all" and op != operation:
            logger.warning(f"Playback grant operation mismatch: grant={op} vs req={operation}")
            return None

        return TenantPlaybackGrant(
            grant_id=grant_id,
            user_id=user_uuid,
            chat_id=cid,
            message_id=mid,
            operation=op,
            account_id=acc_uuid,
            created_at=float(payload.get("iat", exp - self.default_ttl)),
            expires_at=exp,
            revoked=False
        )

    def revoke_grant(self, user_id: uuid.UUID, grant_id: str) -> bool:
        """Revokes an active grant by ID strictly for the authorized owner (durable across restarts)."""
        now = time.time()
        with self._lock:
            if not self._ensure_revocations_loaded_locked(now):
                return False
            self._prune(now)
            if grant_id in self._grants:
                grant = self._grants[grant_id]
                if grant.user_id != user_id:
                    return False
                exp_ts = grant.expires_at
                if not self._persist_revocations_locked([(grant_id, user_id, exp_ts)], now):
                    return False
                grant.revoked = True
                self._revoked_grants[grant_id] = (user_id, exp_ts)
                return True
            # For post-restart grants not in memory, never evict unexpired revocations
            exp_ts = now + max(self.default_ttl, 86400 * 7)
            if not self._persist_revocations_locked([(grant_id, user_id, exp_ts)], now):
                return False
            self._revoked_grants[grant_id] = (user_id, exp_ts)
            return True

    def revoke_all_user_grants(self, user_id: uuid.UUID) -> int:
        """Revokes all active grants belonging to a user (durable across restarts)."""
        count = 0
        now = time.time()
        with self._lock:
            if not self._ensure_revocations_loaded_locked(now):
                return 0
            self._prune(now)
            to_persist: List[tuple[str, uuid.UUID, float]] = []
            for gid, grant in list(self._grants.items()):
                if grant.user_id == user_id:
                    to_persist.append((gid, user_id, grant.expires_at))
            if to_persist and not self._persist_revocations_locked(to_persist, now):
                return 0
            for gid, uid, exp_ts in to_persist:
                self._grants[gid].revoked = True
                self._revoked_grants[gid] = (uid, exp_ts)
                count += 1
        return count

    def list_user_grants(self, user_id: uuid.UUID) -> List[Dict[str, Any]]:
        """Lists active (non-expired, non-revoked) grants for a user."""
        now = time.time()
        with self._lock:
            self._prune(now)
            active = [
                g.to_dict() for g in self._grants.values()
                if g.user_id == user_id and not g.revoked and g.expires_at > now
            ]
        return active

    def _prune(self, now: float) -> None:
        """Prunes expired grants and expired revocation tombstones to bound memory usage."""
        expired = [gid for gid, g in self._grants.items() if g.expires_at <= now]
        for gid in expired:
            self._grants.pop(gid, None)
        expired_rev = [gid for gid, (_, exp) in self._revoked_grants.items() if exp <= now]
        for gid in expired_rev:
            self._revoked_grants.pop(gid, None)

    def revoke_vlc_token(self, token: str, grant_id: str = "", expires_at: Optional[float] = None, tenant_id: Optional[str] = None) -> bool:
        """Durably revokes a VLC/legacy capability token in the unified SQLite store."""
        if not token:
            return False
        now = time.time()
        exp_ts = float(expires_at) if expires_at and expires_at > now else (now + max(self.default_ttl, 86400 * 7))
        parsed_uid: Optional[uuid.UUID] = None
        if tenant_id:
            try:
                parsed_uid = uuid.UUID(str(tenant_id))
            except Exception:
                parsed_uid = None
        items: List[tuple[str, Optional[uuid.UUID], float]] = [(token, parsed_uid, exp_ts)]
        if grant_id:
            items.append((grant_id, parsed_uid, exp_ts))
        with self._lock:
            if not self._ensure_revocations_loaded_locked(now):
                return False
            self._prune(now)
            if not self._persist_revocations_locked(items, now):
                return False
            for key, uid, exp in items:
                self._revoked_grants[key] = (uid, exp)
            if grant_id and grant_id in self._grants:
                self._grants[grant_id].revoked = True
            return True

    def revoke_media(self, chat_id: Union[str, int], message_id: int) -> int:
        """Durably revokes all grants (v3 and VLC) for a specific media item."""
        norm_chat = normalize_chat_id(chat_id)
        mid = int(message_id)
        now = time.time()
        revoked_count = 0
        with self._lock:
            if not self._ensure_revocations_loaded_locked(now):
                return 0
            self._prune(now)
            if not self._persist_media_revocation_locked(norm_chat, mid, now):
                return 0
            self._revoked_media[(norm_chat, mid)] = now
            to_persist: List[tuple[str, Optional[uuid.UUID], float]] = []
            for gid, grant in list(self._grants.items()):
                if normalize_chat_id(grant.chat_id) == norm_chat and grant.message_id == mid:
                    grant.revoked = True
                    to_persist.append((gid, grant.user_id, grant.expires_at))
                    self._revoked_grants[gid] = (grant.user_id, grant.expires_at)
                    revoked_count += 1
            if to_persist:
                self._persist_revocations_locked(to_persist, now)
        revoked_count += self.vlc_store._revoke_media_in_memory(norm_chat, mid, now)
        return revoked_count

    def is_vlc_revoked(
        self,
        token: str,
        grant_id: str,
        chat_id: Union[str, int],
        message_id: int,
        created_at: float,
    ) -> bool:
        """Checks unified SQLite revocation state for a VLC/legacy token."""
        now = time.time()
        norm_chat = normalize_chat_id(chat_id)
        mid = int(message_id)
        with self._lock:
            if not self._ensure_revocations_loaded_locked(now):
                return True  # fail-closed if revocation DB is unavailable
            self._prune(now)
            rev_tok = self._revoked_grants.get(token)
            if rev_tok is not None and rev_tok[1] > now:
                return True
            if grant_id:
                rev_gid = self._revoked_grants.get(grant_id)
                if rev_gid is not None and rev_gid[1] > now:
                    return True
            revoked_at = self._revoked_media.get((norm_chat, mid))
            if revoked_at is not None and created_at <= (revoked_at + 1.0):
                return True
        return False

    def verify_playback_token(
        self,
        token: str,
        chat_id: Union[str, int],
        message_id: int,
        operation: str = "stream",
        tenant_id: Optional[Any] = None,
        allow_stream_fallback: bool = False,
    ) -> Optional[Union[TenantPlaybackGrant, PlaybackGrant]]:
        """
        Unified verification entrypoint for both v3 TenantPlaybackGrant tokens (1 dot)
        and VLC/legacy PlaybackGrant tokens (4 or 5 dots), enforcing unified
        revocation and tenant isolation.
        """
        if not token or not isinstance(token, str):
            return None

        dot_count = token.count(".")
        if dot_count == 1:
            grant = self.verify_grant(token, chat_id, message_id, operation=operation)
            if grant is None and allow_stream_fallback:
                grant = self.verify_grant(token, chat_id, message_id, operation="stream")
            if grant is not None and (tenant_id is None or grant.user_id == tenant_id):
                return grant
            return None

        vlc_grant = self.vlc_store.verify(token, chat_id, message_id, tenant_id=tenant_id)
        if vlc_grant is not None:
            if vlc_grant.tenant_id:
                try:
                    parsed_uid = uuid.UUID(str(vlc_grant.tenant_id))
                    return TenantPlaybackGrant(
                        grant_id=vlc_grant.grant_id,
                        user_id=parsed_uid,
                        chat_id=vlc_grant.chat_id,
                        message_id=vlc_grant.message_id,
                        operation="all",
                        account_id=None,
                        created_at=vlc_grant.created_at,
                        expires_at=vlc_grant.expires_at or 0.0,
                        revoked=vlc_grant.revoked,
                    )
                except ValueError:
                    pass
            return vlc_grant
        return None


class PlaybackGrantStore:
    def __init__(
        self,
        ttl_seconds: Optional[int] = DEFAULT_PLAYBACK_TTL_SECONDS,
        max_grants: int = 8192,
        secret: Optional[bytes] = None,
        persistence_file: Optional[Path] = None,
        service: Optional[PlaybackGrantService] = None,
    ):
        self.ttl_seconds = ttl_seconds
        self.max_grants = max_grants
        self.secret = secret if secret is not None else _get_signing_secret()
        self.persistence_file = persistence_file
        if service is None and persistence_file is not None:
            self._service = PlaybackGrantService(
                default_ttl_seconds=int(ttl_seconds or DEFAULT_PLAYBACK_TTL_SECONDS),
                db_path=Path(persistence_file).with_suffix(".db"),
            )
        else:
            self._service = service
        self._grants: Dict[str, PlaybackGrant] = {}
        self._revoked_tokens: Set[str] = set()
        self._revoked_media: Dict[Tuple[str, int], float] = {}
        self._lock = threading.Lock()

    def _norm_chat(self, chat_id: Union[str, int]) -> str:
        return canonical_chat_id(chat_id)

    def issue(
        self,
        chat_id: Union[str, int],
        message_id: int,
        ttl_seconds: Optional[int] = None,
        tenant_id: Optional[str] = None,
    ) -> str:
        now = time.time()
        effective_ttl = ttl_seconds if ttl_seconds is not None else self.ttl_seconds
        if effective_ttl is None:
            effective_ttl = DEFAULT_PLAYBACK_TTL_SECONDS

        expires_at = (now + effective_ttl) if (effective_ttl is not None) else (now + DEFAULT_PLAYBACK_TTL_SECONDS)
        norm_chat = self._norm_chat(chat_id)
        grant_id = secrets.token_hex(16)
        tid_str = str(tenant_id).strip() if tenant_id else ""

        if tid_str:
            payload = f"{norm_chat}:{int(message_id)}:{int(expires_at)}:{grant_id}:{tid_str}"
        else:
            payload = f"{norm_chat}:{int(message_id)}:{int(expires_at)}:{grant_id}"
        sig = hmac.new(self.secret, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
        token = f"{norm_chat}.{int(message_id)}.{int(expires_at)}.{grant_id}.{sig}"
        if tid_str:
            token = f"{token}.{tid_str}"

        grant = PlaybackGrant(
            chat_id=str(chat_id),
            message_id=int(message_id),
            expires_at=expires_at,
            grant_id=grant_id,
            created_at=now,
            revoked=False,
            tenant_id=tenant_id,
        )

        with self._lock:
            self._prune(now)
            if len(self._grants) >= self.max_grants:
                oldest = min(self._grants, key=lambda k: self._grants[k].expires_at or float("inf"))
                self._grants.pop(oldest, None)
            self._grants[token] = grant

        return token

    def verify(
        self,
        token: str,
        chat_id: Union[str, int],
        message_id: int,
        tenant_id: Optional[Any] = None,
    ) -> Optional[PlaybackGrant]:
        if not token or not isinstance(token, str):
            return None
        if self.ttl_seconds == 0:
            return None

        now = time.time()
        norm_target = self._norm_chat(chat_id)
        target_mid = int(message_id)
        expected_tid = str(tenant_id).strip() if tenant_id else ""

        # 1. In-memory registry lookup
        with self._lock:
            if token in self._revoked_tokens:
                return None
            revoked_at = self._revoked_media.get((norm_target, target_mid))

            grant = self._grants.get(token)
            if grant:
                if grant.revoked:
                    return None
                if revoked_at is not None and grant.created_at <= revoked_at:
                    return None
                if grant.expires_at is not None and grant.expires_at <= now:
                    self._grants.pop(token, None)
                    return None
                norm_grant = self._norm_chat(grant.chat_id)
                if norm_grant == norm_target and grant.message_id == target_mid:
                    if grant.tenant_id and str(grant.tenant_id) != expected_tid:
                        return None
                    if self._service is not None and self._service.is_vlc_revoked(
                        token, grant.grant_id, norm_target, target_mid, grant.created_at
                    ):
                        return None
                    return grant
                return None

        # 2. Cryptographic capability token verification (handles post-restart active tokens)
        parts = token.split(".")
        if len(parts) in (5, 6):
            t_chat = parts[0]
            t_mid_str = parts[1]
            t_exp_str = parts[2]
            t_gid = parts[3]
            t_sig = parts[4]
            t_tid = parts[5] if len(parts) == 6 else ""

            try:
                t_mid = int(t_mid_str)
                t_exp = int(t_exp_str)
            except ValueError:
                return None

            if t_exp <= now:
                return None
            if t_chat != norm_target or t_mid != target_mid:
                return None
            if t_tid and t_tid != expected_tid:
                return None

            if t_tid:
                expected_payload = f"{t_chat}:{t_mid}:{t_exp}:{t_gid}:{t_tid}".encode("utf-8")
            else:
                expected_payload = f"{t_chat}:{t_mid}:{t_exp}:{t_gid}".encode("utf-8")

            expected_sig = hmac.new(self.secret, expected_payload, hashlib.sha256).hexdigest()[:32]
            if not hmac.compare_digest(t_sig, expected_sig):
                return None

            token_issued_at = float(t_exp) - float(self.ttl_seconds or DEFAULT_PLAYBACK_TTL_SECONDS)
            with self._lock:
                if t_gid in self._revoked_tokens or token in self._revoked_tokens:
                    return None
                revoked_at = self._revoked_media.get((norm_target, target_mid))
                if revoked_at is not None and token_issued_at <= (revoked_at + 1.0):
                    return None

            if self._service is not None and self._service.is_vlc_revoked(
                token, t_gid, norm_target, target_mid, token_issued_at
            ):
                return None

            return PlaybackGrant(
                chat_id=t_chat,
                message_id=t_mid,
                expires_at=float(t_exp),
                grant_id=t_gid,
                created_at=token_issued_at,
                revoked=False,
                tenant_id=t_tid or None,
            )

        return None

    def allows(
        self,
        token: str,
        chat_id: Union[str, int],
        message_id: int,
        tenant_id: Optional[Any] = None,
    ) -> bool:
        return self.verify(token, chat_id, message_id, tenant_id=tenant_id) is not None

    def revoke(self, token: str) -> bool:
        """Explicitly revoke an active grant token with durable SQLite persistence."""
        if not token:
            return False
        parts = token.split(".")
        grant_id = parts[3] if len(parts) >= 5 else ""
        exp_ts: Optional[float] = None
        tenant_id: Optional[str] = parts[5] if len(parts) == 6 else None
        if len(parts) >= 5:
            try:
                exp_ts = float(int(parts[2]))
            except ValueError:
                exp_ts = None

        with self._lock:
            self._revoked_tokens.add(token)
            if grant_id:
                self._revoked_tokens.add(grant_id)
            self._grants.pop(token, None)

        if self._service is not None:
            return self._service.revoke_vlc_token(token, grant_id=grant_id, expires_at=exp_ts, tenant_id=tenant_id)
        return True

    def _revoke_media_in_memory(self, norm_chat: str, mid: int, now: float) -> int:
        revoked_count = 0
        with self._lock:
            self._revoked_media[(norm_chat, mid)] = now
            to_remove = [
                tok for tok, grant in self._grants.items()
                if self._norm_chat(grant.chat_id) == norm_chat and grant.message_id == mid
            ]
            for tok in to_remove:
                self._revoked_tokens.add(tok)
                self._grants.pop(tok, None)
                revoked_count += 1
        return revoked_count

    def revoke_media(self, chat_id: Union[str, int], message_id: int) -> int:
        """Revoke all issued grants for a specific media item with durable SQLite persistence."""
        if self._service is not None:
            return self._service.revoke_media(chat_id, message_id)
        norm_chat = self._norm_chat(chat_id)
        mid = int(message_id)
        return self._revoke_media_in_memory(norm_chat, mid, time.time())

    def _prune(self, now: float) -> None:
        expired = [k for k, g in self._grants.items() if g.expires_at is not None and g.expires_at <= now]
        for k in expired:
            self._grants.pop(k, None)
        if len(self._revoked_tokens) > self.max_grants:
            self._revoked_tokens = set(list(self._revoked_tokens)[-self.max_grants // 2:])


playback_grant_service = PlaybackGrantService()
