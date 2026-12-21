"""Transactional, idempotent cache & identity migration for Sync & Messaging v2.

Features:
- Online SQLite backup snapshot before any schema or data mutation.
- Atomic `BEGIN IMMEDIATE` migration upgrading `cinema_videos_cache` schema to
  `PRIMARY KEY (user_id, account_id, chat_id)`.
- Resolves `'me'` via authorized `account_id`, merges union of valid video items across
  legacy alias rows, removes SQLi/malformed junk rows and duplicate aliases, preserves
  unambiguous metadata, and refuses to guess ambiguous bare IDs.
- Records audit ledger rows in `sync_migrations_ledger` and provides transactional
  restore rollback from the pre-migration SQLite backup.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from telethon import utils as tg_utils
from telethon.tl.types import PeerChannel, PeerChat, PeerUser

from app.services.peer_identity import (
    AmbiguousPeerIdError,
    PeerResolver,
    _marked_id_from_raw,
    _safe_int,
    is_self_alias,
    peer_registry,
)

logger = logging.getLogger("sync_migration")

MIGRATION_ID_V2 = "sync_v2_identity_and_cache_unification_v1"


@dataclass
class MigrationReport:
    migration_id: str
    db_path: str
    backup_path: Optional[str]
    rows_before: int = 0
    rows_after: int = 0
    merged_groups: int = 0
    merged_source_rows: int = 0
    saved_messages_merged_rows: int = 0
    saved_messages_union_videos: int = 0
    junk_rows_removed: int = 0
    ambiguous_rows_preserved: int = 0
    quarantined_ambiguous_rows: int = 0
    quarantined_total_rows: int = 0
    quarantined_total_videos: int = 0
    empty_ambiguous_removed: int = 0
    already_canonical_rows: int = 0
    session_resolved_peers: int = 0
    total_unique_videos_after: int = 0
    idempotent_noop: bool = False
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def load_known_peers_from_session(
    session_path: Optional[Path],
    account_id: Optional[int] = None,
) -> Tuple[Dict[int, Set[int]], Optional[int]]:
    """Read-only inspection of a Telethon SQLite `.session` `entities` table for marked peer IDs."""
    known: Dict[int, Set[int]] = {}
    discovered_self_id: Optional[int] = None
    if not session_path:
        return known, discovered_self_id
    spath = Path(session_path)
    if not spath.exists():
        return known, discovered_self_id
    try:
        conn = sqlite3.connect(f"file:{spath.resolve()}?mode=ro", uri=True, timeout=5.0)
        try:
            row0 = conn.execute("SELECT hash FROM entities WHERE id = 0").fetchone()
            if row0 and row0[0]:
                discovered_self_id = int(row0[0])
            eff_self = account_id if account_id is not None else discovered_self_id
            if eff_self and eff_self > 0:
                known.setdefault(int(eff_self), set()).add(_marked_id_from_raw(int(eff_self), PeerUser))
            for (ent_id,) in conn.execute("SELECT id FROM entities WHERE id != 0"):
                marked = _safe_int(ent_id)
                if marked is None or marked == 0:
                    continue
                try:
                    raw_id, _ = tg_utils.resolve_id(marked)
                    known.setdefault(int(raw_id), set()).add(int(marked))
                except Exception:
                    continue
        finally:
            conn.close()
    except Exception as exc:
        logger.warning(f"Failed reading session entities read-only from {spath}: {exc}")
    return known, discovered_self_id


def load_known_peers_from_chats_cache(
    chats_cache_path: Optional[Path],
    account_id: Optional[int] = None,
) -> Dict[int, Set[int]]:
    """Builds `raw_id -> {marked_id}` map using official `utils.get_peer_id` via Peer* types."""
    known: Dict[int, Set[int]] = {}
    if account_id is not None and account_id > 0:
        known.setdefault(int(account_id), set()).add(_marked_id_from_raw(int(account_id), PeerUser))

    if not chats_cache_path or not Path(chats_cache_path).exists():
        return known

    try:
        items = json.loads(Path(chats_cache_path).read_text(encoding="utf-8"))
        if not isinstance(items, list):
            return known
        for item in items:
            if not isinstance(item, dict):
                continue
            raw_or_marked = _safe_int(item.get("canonical_peer_id") or item.get("id"))
            if raw_or_marked is None or raw_or_marked == 0:
                continue
            ptype = str(item.get("type") or "").strip().lower()
            raw_abs = abs(raw_or_marked)
            # Strip legacy channel 100-prefix if already marked channel ID
            if raw_or_marked < -1000000000000:
                known.setdefault(abs(raw_or_marked + 1000000000000), set()).add(raw_or_marked)
                continue
            if ptype in ("channel", "supergroup"):
                known.setdefault(raw_abs, set()).add(_marked_id_from_raw(raw_abs, PeerChannel))
            elif ptype == "group":
                known.setdefault(raw_abs, set()).add(_marked_id_from_raw(raw_abs, PeerChat))
            elif ptype in ("user", "bot", "saved_messages", "contact"):
                known.setdefault(raw_abs, set()).add(_marked_id_from_raw(raw_abs, PeerUser))
    except Exception as exc:
        logger.warning(f"Failed loading known peers from {chats_cache_path}: {exc}")
    return known


def _assert_not_session_file(path: Path) -> None:
    """Refuses to back up or restore Telethon/Rust session files."""
    name = path.name.lower()
    if (
        name.endswith((".session", ".session-wal", ".session-shm", ".session-journal"))
        or (name.startswith("rust_session_") and ".db" in name)
        or "sessions" in [p.lower() for p in path.parts]
    ):
        raise ValueError(f"Refusing to include session file in backup/rollback: {path.name}")


def create_online_backup(db_path: Path, backup_dir: Optional[Path] = None) -> Path:
    """Creates a consistent online SQLite snapshot using `Connection.backup()`."""
    src_path = Path(db_path)
    _assert_not_session_file(src_path)
    if not src_path.exists():
        raise FileNotFoundError(f"Database not found for backup: {src_path}")
    target_dir = backup_dir or (src_path.parent / "backups")
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    dst_path = target_dir / f"{src_path.stem}_pre_sync_v2_{stamp}.db"
    src_conn = sqlite3.connect(str(src_path), timeout=15.0)
    dst_conn = sqlite3.connect(str(dst_path), timeout=15.0)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return dst_path


def rollback_from_backup(db_path: Path, backup_path: Path) -> None:
    """Restores a SQLite database atomically from backup via `Connection.backup()`."""
    _assert_not_session_file(Path(db_path))
    bkp = Path(backup_path)
    _assert_not_session_file(bkp)
    if not bkp.exists():
        raise FileNotFoundError(f"Backup file does not exist: {bkp}")
    src_conn = sqlite3.connect(str(bkp), timeout=15.0)
    dst_conn = sqlite3.connect(str(db_path), timeout=15.0)
    try:
        src_conn.backup(dst_conn)
        dst_conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    finally:
        dst_conn.close()
        src_conn.close()


def _video_metadata_score(video: Dict[str, Any], row_updated_at: float) -> Tuple[int, float]:
    """Scores metadata completeness so union merges retain the richest record for any message ID."""
    score = 0
    if video.get("duration") not in (None, 0, "0", ""):
        score += 4
    if video.get("thumb_url") or video.get("thumbnail_url"):
        score += 2
    if video.get("title") or video.get("name"):
        score += 2
    if video.get("file_size") or video.get("size"):
        score += 1
    if video.get("mime_type"):
        score += 1
    if video.get("caption"):
        score += 1
    return score, float(row_updated_at or 0.0)


def _merge_video_lists(rows_data: List[Tuple[List[Dict[str, Any]], float, str]]) -> List[Dict[str, Any]]:
    """Computes the deduplicated union of valid video items keyed by integer message ID."""
    by_msg_id: Dict[int, Tuple[Dict[str, Any], Tuple[int, float]]] = {}
    for videos, updated_at, canon_peer_id in rows_data:
        if not isinstance(videos, list):
            continue
        for item in videos:
            if not isinstance(item, dict):
                continue
            mid = _safe_int(item.get("id") or item.get("message_id"))
            if mid is None or mid <= 0:
                continue
            candidate = dict(item)
            candidate["id"] = mid
            # Update canonical chat reference inside metadata without stripping existing keys
            if canon_peer_id:
                candidate["chat_id"] = canon_peer_id
            rank = _video_metadata_score(candidate, updated_at)
            existing = by_msg_id.get(mid)
            if existing is None or rank > existing[1]:
                merged_item = dict(existing[0]) if existing else {}
                merged_item.update({k: v for k, v in candidate.items() if v is not None or k not in merged_item})
                by_msg_id[mid] = (merged_item, rank)

    result = [pair[0] for pair in by_msg_id.values()]
    result.sort(key=lambda x: int(x.get("id", 0)), reverse=True)
    return result


def _infer_sibling_known_peers(
    rows: List[sqlite3.Row],
    account_id: Optional[int],
    base_known: Dict[int, Set[int]],
) -> Dict[int, Set[int]]:
    """Safely promotes explicit `-100<raw>` marked sibling entries into `known_peers`."""
    inferred: Dict[int, Set[int]] = {k: set(v) for k, v in base_known.items()}
    for row in rows:
        cid = str(row["chat_id"]).strip()
        val = _safe_int(cid)
        if val is None or val >= -1000000000000:
            continue
        raw_abs = abs(val + 1000000000000)
        if account_id is not None and raw_abs == account_id:
            # Explicit self account ID must never be confused with a `-100{self_id}` artifact
            continue
        inferred.setdefault(raw_abs, set()).add(val)
    return inferred


def _ensure_v2_cache_schema(
    conn: sqlite3.Connection,
    target_account_id: str,
    default_tenant_id: str = "default",
) -> None:
    """Upgrades `cinema_videos_cache` schema in-place inside an open transaction if `account_id` is absent.

    Never assigns `target_account_id` to legacy rows owned by unrelated tenants.
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cinema_videos_cache (
            user_id TEXT NOT NULL DEFAULT 'default',
            account_id TEXT NOT NULL DEFAULT 'default',
            chat_id TEXT NOT NULL,
            videos_json TEXT NOT NULL,
            video_count INTEGER NOT NULL,
            updated_at REAL NOT NULL,
            PRIMARY KEY (user_id, account_id, chat_id)
        );
        """
    )
    cols = {row[1] for row in conn.execute("PRAGMA table_info(cinema_videos_cache)").fetchall()}
    if "account_id" not in cols:
        conn.execute("ALTER TABLE cinema_videos_cache RENAME TO cinema_videos_cache_pre_sync_v2")
        conn.execute(
            """
            CREATE TABLE cinema_videos_cache (
                user_id TEXT NOT NULL DEFAULT 'default',
                account_id TEXT NOT NULL DEFAULT 'default',
                chat_id TEXT NOT NULL,
                videos_json TEXT NOT NULL,
                video_count INTEGER NOT NULL,
                updated_at REAL NOT NULL,
                PRIMARY KEY (user_id, account_id, chat_id)
            );
            """
        )
        conn.execute(
            """
            INSERT INTO cinema_videos_cache (user_id, account_id, chat_id, videos_json, video_count, updated_at)
            SELECT user_id,
                   CASE WHEN user_id = ? THEN ? ELSE 'default' END,
                   chat_id,
                   videos_json,
                   video_count,
                   updated_at
            FROM cinema_videos_cache_pre_sync_v2
            """,
            (default_tenant_id, target_account_id),
        )
        conn.execute("DROP TABLE cinema_videos_cache_pre_sync_v2")

    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_cinema_cache_tenant_account
        ON cinema_videos_cache (user_id, account_id, chat_id);
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cinema_videos_legacy_quarantine (
            user_id TEXT NOT NULL DEFAULT 'default',
            account_id TEXT NOT NULL DEFAULT 'default',
            chat_id TEXT NOT NULL,
            videos_json TEXT NOT NULL,
            video_count INTEGER NOT NULL,
            updated_at REAL NOT NULL,
            reason TEXT NOT NULL,
            quarantined_at REAL NOT NULL,
            PRIMARY KEY (user_id, account_id, chat_id)
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sync_migrations_ledger (
            migration_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            backup_path TEXT,
            stats_json TEXT,
            started_at REAL NOT NULL,
            completed_at REAL
        );
        """
    )


def migrate_cinema_cache(
    db_path: Path,
    *,
    account_id: Optional[int] = None,
    default_tenant_id: str = "default",
    known_peers: Optional[Dict[int, Set[int]]] = None,
    chats_cache_path: Optional[Path] = None,
    session_path: Optional[Path] = None,
    tenant_account_map: Optional[Dict[str, int]] = None,
    create_backup: bool = True,
    backup_dir: Optional[Path] = None,
    inject_failure_before_commit: bool = False,
) -> MigrationReport:
    """Runs an atomic, idempotent migration of `cinema_videos_cache` keys, quarantining unresolvable legacy rows."""
    db_file = Path(db_path)
    backup_path: Optional[Path] = None
    if create_backup and db_file.exists():
        backup_path = create_online_backup(db_file, backup_dir=backup_dir)

    report = MigrationReport(
        migration_id=MIGRATION_ID_V2,
        db_path=str(db_file),
        backup_path=str(backup_path) if backup_path else None,
    )

    merged_known = load_known_peers_from_chats_cache(chats_cache_path, account_id=account_id)
    if session_path:
        sess_known, discovered_self = load_known_peers_from_session(session_path, account_id=account_id)
        if account_id is not None and discovered_self is not None and int(discovered_self) != int(account_id):
            raise ValueError(
                f"Session self_id ({discovered_self}) does not match requested migration account_id ({account_id})."
            )
        report.session_resolved_peers = len(sess_known)
        for raw, marked_set in sess_known.items():
            merged_known.setdefault(int(raw), set()).update(int(m) for m in marked_set)

    if known_peers:
        for raw, marked_set in known_peers.items():
            merged_known.setdefault(int(raw), set()).update(int(m) for m in marked_set)

    target_acc_str = str(account_id) if (account_id is not None and account_id > 0) else "default"
    resolver = PeerResolver(peer_registry)

    conn = sqlite3.connect(str(db_file), timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    started_at = time.time()
    try:
        conn.execute("PRAGMA busy_timeout=15000;")
        conn.execute("BEGIN IMMEDIATE;")
        _ensure_v2_cache_schema(conn, target_acc_str, default_tenant_id=default_tenant_id)

        rows = conn.execute(
            "SELECT user_id, account_id, chat_id, videos_json, video_count, updated_at FROM cinema_videos_cache"
        ).fetchall()
        report.rows_before = len(rows)

        # Group rows strictly per `(tenant_id, scoped_account_id, canonical_peer_id)`
        grouped: Dict[Tuple[str, str, str], List[Tuple[str, str, List[Dict[str, Any]], float, int]]] = {}
        delete_keys: List[Tuple[str, str, str]] = []
        quarantine_rows: List[Tuple[str, str, str, str, int, float, str, float]] = []

        # Build per-tenant known peer sets so sibling inference cannot cross tenants
        rows_by_tenant: Dict[str, List[sqlite3.Row]] = {}
        for row in rows:
            t_key = str(row["user_id"] or default_tenant_id).strip() or default_tenant_id
            rows_by_tenant.setdefault(t_key, []).append(row)

        for tenant, t_rows in rows_by_tenant.items():
            mapped_tenant_acct = (tenant_account_map or {}).get(tenant)
            tenant_acct_int: Optional[int] = (
                int(mapped_tenant_acct)
                if mapped_tenant_acct is not None
                else (int(account_id) if (account_id is not None and tenant == default_tenant_id) else None)
            )
            tenant_default_acc_str = str(tenant_acct_int) if (tenant_acct_int and tenant_acct_int > 0) else "default"
            # Known dialog/session hints apply only to the tenant whose account owns them
            base_for_tenant = merged_known if tenant_acct_int is not None else {}
            resolved_known = _infer_sibling_known_peers(t_rows, account_id=tenant_acct_int, base_known=base_for_tenant)

            for row in t_rows:
                row_acc = str(row["account_id"] or "").strip()
                effective_acc = row_acc if (row_acc and row_acc != "default") else tenant_default_acc_str
                acc_int = _safe_int(effective_acc)
                raw_cid = str(row["chat_id"]).strip()

                try:
                    videos = json.loads(row["videos_json"] or "[]")
                    if not isinstance(videos, list):
                        videos = []
                except Exception:
                    videos = []

                updated_at = float(row["updated_at"] or 0.0)
                vcnt = int(row["video_count"] or len(videos))

                if is_self_alias(raw_cid) and acc_int is None:
                    if vcnt == 0 and not videos:
                        delete_keys.append((tenant, row_acc or "default", raw_cid))
                        report.empty_ambiguous_removed += 1
                    else:
                        report.ambiguous_rows_preserved += 1
                        report.quarantined_ambiguous_rows += 1
                        report.warnings.append(
                            f"Quarantined unmapped tenant self-alias ({tenant}, {effective_acc}, {raw_cid!r}) with {vcnt} videos"
                        )
                        delete_keys.append((tenant, row_acc or "default", raw_cid))
                        quarantine_rows.append(
                            (
                                tenant,
                                effective_acc,
                                raw_cid,
                                row["videos_json"] or "[]",
                                vcnt,
                                updated_at,
                                "unresolved_self_alias_missing_account_id",
                                started_at,
                            )
                        )
                    continue

                try:
                    resolved = resolver.resolve_storage_key_sync(
                        raw_cid,
                        tenant_id=tenant,
                        account_id=acc_int,
                        known_peers=resolved_known,
                        reject_ambiguous=True,
                    )
                except AmbiguousPeerIdError:
                    if vcnt == 0 and not videos:
                        delete_keys.append((tenant, row_acc or "default", raw_cid))
                        report.empty_ambiguous_removed += 1
                    else:
                        report.ambiguous_rows_preserved += 1
                        report.quarantined_ambiguous_rows += 1
                        report.warnings.append(
                            f"Quarantined ambiguous non-empty key ({tenant}, {effective_acc}, {raw_cid!r}) with {vcnt} videos"
                        )
                        delete_keys.append((tenant, row_acc or "default", raw_cid))
                        quarantine_rows.append(
                            (
                                tenant,
                                effective_acc,
                                raw_cid,
                                row["videos_json"] or "[]",
                                vcnt,
                                updated_at,
                                "ambiguous_bare_legacy_peer_id",
                                started_at,
                            )
                        )
                    continue
                except ValueError:
                    delete_keys.append((tenant, row_acc or "default", raw_cid))
                    report.junk_rows_removed += 1
                    continue

                canon_cid = resolved.canonical_peer_id
                target_acc = effective_acc
                if resolved.is_saved_messages and resolved.account_id:
                    target_acc = str(resolved.account_id)
                grouped.setdefault((tenant, target_acc, canon_cid), []).append(
                    (row_acc or "default", raw_cid, videos, updated_at, vcnt)
                )

        if inject_failure_before_commit:
            raise RuntimeError("Injected failure before migration commit (rollback verification)")

        for q_row in quarantine_rows:
            conn.execute(
                """
                INSERT INTO cinema_videos_legacy_quarantine (
                    user_id, account_id, chat_id, videos_json, video_count, updated_at, reason, quarantined_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, account_id, chat_id) DO UPDATE SET
                    videos_json = excluded.videos_json,
                    video_count = excluded.video_count,
                    updated_at = excluded.updated_at,
                    reason = excluded.reason,
                    quarantined_at = excluded.quarantined_at
                """,
                q_row,
            )

        for d_uid, d_acc, d_cid in delete_keys:
            conn.execute(
                "DELETE FROM cinema_videos_cache WHERE user_id = ? AND account_id = ? AND chat_id = ?",
                (d_uid, d_acc, d_cid),
            )

        changed_any = bool(delete_keys or quarantine_rows)
        total_unique = 0

        for (tenant, target_acc, canon_cid), entries in grouped.items():
            merged_videos = _merge_video_lists([(e[2], e[3], canon_cid) for e in entries])
            total_unique += len(merged_videos)

            if len(entries) == 1 and entries[0][0] == target_acc and entries[0][1] == canon_cid and entries[0][4] == len(merged_videos):
                report.already_canonical_rows += 1
                continue

            if len(entries) > 1:
                report.merged_groups += 1
                report.merged_source_rows += len(entries)
            changed_any = True
            max_updated = max(e[3] for e in entries)

            if account_id is not None and tenant == default_tenant_id and canon_cid == str(account_id):
                report.saved_messages_merged_rows = len(entries)
                report.saved_messages_union_videos = len(merged_videos)

            for orig_acc, orig_raw_cid, _, _, _ in entries:
                conn.execute(
                    "DELETE FROM cinema_videos_cache WHERE user_id = ? AND account_id = ? AND chat_id = ?",
                    (tenant, orig_acc, orig_raw_cid),
                )

            conn.execute(
                """
                INSERT INTO cinema_videos_cache (user_id, account_id, chat_id, videos_json, video_count, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, account_id, chat_id) DO UPDATE SET
                    videos_json = excluded.videos_json,
                    video_count = excluded.video_count,
                    updated_at = excluded.updated_at
                """,
                (tenant, target_acc, canon_cid, json.dumps(merged_videos), len(merged_videos), max_updated),
            )

        q_stats = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(video_count), 0) AS vsum FROM cinema_videos_legacy_quarantine"
        ).fetchone()
        report.quarantined_total_rows = int(q_stats["cnt"]) if q_stats else 0
        report.quarantined_total_videos = int(q_stats["vsum"]) if q_stats else 0
        report.rows_after = int(conn.execute("SELECT COUNT(*) FROM cinema_videos_cache").fetchone()[0])
        report.total_unique_videos_after = total_unique
        report.idempotent_noop = not changed_any

        conn.execute(
            """
            INSERT INTO sync_migrations_ledger (migration_id, status, backup_path, stats_json, started_at, completed_at)
            VALUES (?, 'completed', ?, ?, ?, ?)
            ON CONFLICT(migration_id) DO UPDATE SET
                status='completed',
                backup_path=COALESCE(excluded.backup_path, sync_migrations_ledger.backup_path),
                stats_json=excluded.stats_json,
                completed_at=excluded.completed_at
            """,
            (
                MIGRATION_ID_V2,
                report.backup_path,
                json.dumps(report.to_dict()),
                started_at,
                time.time(),
            ),
        )
        conn.execute("COMMIT;")
        return report
    except Exception:
        try:
            conn.execute("ROLLBACK;")
        except Exception:
            pass
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    import argparse
    import sys

    backend_dir = Path(__file__).resolve().parent.parent.parent
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))
    import app.config as cfg

    parser = argparse.ArgumentParser(description="Sync & Messaging v2 transactional DB migration CLI")
    parser.add_argument("--db-path", type=Path, default=cfg.DB_PATH, help="Target history.db SQLite path")
    parser.add_argument("--chats-cache", type=Path, default=cfg.DATA_DIR / "chats_cache.json", help="Path to chats_cache.json")
    parser.add_argument("--session-path", type=Path, default=None, help="Optional offline/copied .session file (read-only)")
    parser.add_argument("--account-id", type=int, default=None, help="Authorized Telegram account ID for default tenant")
    parser.add_argument("--no-backup", action="store_true", help="Skip pre-migration online backup")
    parser.add_argument("--rollback-from", type=Path, default=None, help="Restore --db-path from backup snapshot and exit")
    args = parser.parse_args()

    print(f"RESOLVED_DB_PATH={Path(args.db_path).resolve()}")
    if args.rollback_from:
        rollback_from_backup(args.db_path, args.rollback_from)
        print(f"ROLLBACK_RESTORED={Path(args.db_path).resolve()} FROM={Path(args.rollback_from).resolve()}")
    else:
        rep = migrate_cinema_cache(
            args.db_path,
            account_id=args.account_id,
            chats_cache_path=args.chats_cache,
            session_path=args.session_path,
            create_backup=not args.no_backup,
        )
        print(json.dumps(rep.to_dict(), indent=2))
