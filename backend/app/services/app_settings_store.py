from contextlib import closing, contextmanager
import json
import logging
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

logger = logging.getLogger("app_settings_store")
_INIT_LOCK = threading.Lock()
_INITIALIZED_DBS: set[str] = set()


def resolve_db_path(db_path: Optional[Path] = None) -> Path:
    """Resolve the active SQLite database path dynamically."""
    if db_path is not None:
        return Path(db_path)
    try:
        import app.config as cfg
        cfg_db = getattr(cfg, "DB_PATH", None)
        if cfg_db:
            return Path(cfg_db)
    except Exception:
        pass
    return Path(__file__).resolve().parent.parent.parent / "data" / "history.db"


def _connect(db_path: Optional[Path] = None) -> sqlite3.Connection:
    """Open a WAL-enabled SQLite connection with generous busy timeout."""
    path = resolve_db_path(db_path)
    path_key = str(path.resolve())
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=10000;")
    # double-checked lock so WAL setup runs once per db file without contending on every query
    if path_key not in _INITIALIZED_DBS:
        with _INIT_LOCK:
            if path_key not in _INITIALIZED_DBS:
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute("PRAGMA synchronous=NORMAL;")
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS app_settings (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL,
                        updated_at REAL NOT NULL
                    )
                """)
                conn.commit()
                _INITIALIZED_DBS.add(path_key)
    return conn


@contextmanager
def _closing_connect(db_path: Optional[Path] = None) -> Iterator[sqlite3.Connection]:
    with closing(_connect(db_path)) as conn:
        with conn:
            yield conn


def get_setting(key: str, default: Any = None, db_path: Optional[Path] = None) -> Any:
    """Read a persisted setting by key from SQLite, returning default if absent."""
    try:
        with _closing_connect(db_path) as conn:
            row = conn.execute(
                "SELECT value FROM app_settings WHERE key = ?",
                (key,),
            ).fetchone()
            if row is None:
                return default
            raw = row["value"]
            try:
                return json.loads(raw)
            except Exception:
                return raw
    except Exception as e:
        logger.warning(f"Failed to read app setting '{key}' from DB: {e}")
        return default


def get_bool_setting(key: str, default: bool = False, db_path: Optional[Path] = None) -> bool:
    """Read a boolean setting reliably from SQLite."""
    val = get_setting(key, default=None, db_path=db_path)
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        return val.strip().lower() in ("1", "true", "yes", "on")
    return default


def set_setting(key: str, value: Any, db_path: Optional[Path] = None) -> bool:
    """Persist a single setting value as JSON in SQLite."""
    try:
        now = time.time()
        payload = json.dumps(value)
        with _closing_connect(db_path) as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (key, payload, now),
            )
        return True
    except Exception as e:
        logger.warning(f"Failed to persist app setting '{key}' to DB: {e}")
        return False


def set_many_settings(updates: Dict[str, Any], db_path: Optional[Path] = None) -> bool:
    """Persist multiple settings atomically in a single SQLite transaction."""
    if not updates:
        return True
    try:
        now = time.time()
        rows = [(str(k), json.dumps(v), now) for k, v in updates.items()]
        with _closing_connect(db_path) as conn:
            conn.executemany(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                rows,
            )
        return True
    except Exception as e:
        logger.warning(f"Failed to persist batch settings to DB: {e}")
        return False


def get_all_settings(db_path: Optional[Path] = None) -> Dict[str, Any]:
    """Return all persisted settings as a dictionary."""
    result: Dict[str, Any] = {}
    try:
        with _closing_connect(db_path) as conn:
            rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
            for row in rows:
                raw = row["value"]
                try:
                    result[row["key"]] = json.loads(raw)
                except Exception:
                    result[row["key"]] = raw
    except Exception as e:
        logger.warning(f"Failed to load all app settings from DB: {e}")
    return result


def delete_session_sqlite_files(session_path: Path) -> None:
    """Remove a Telethon .session SQLite file and its SQLite sidecar files."""
    base = session_path.with_suffix("") if str(session_path).endswith(".session") else Path(session_path)
    for ext in ("", ".session", ".session.bak", ".session-journal", ".session-wal", ".session-shm"):
        candidate = Path(f"{base}{ext}")
        try:
            if candidate.exists():
                candidate.unlink()
        except Exception as e:
            logger.debug(f"Could not unlink session artifact {candidate}: {e}")


def save_session_string_to_sqlite(session_string: str, session_path: Path) -> bool:
    """
    Persist an authenticated Telethon StringSession into a 0600 SQLite .session file
    so credentials survive server restarts without writing secrets into plaintext .env.
    """
    if not session_string or not session_string.strip():
        return False
    try:
        from telethon.sessions import StringSession
        from app.config import open_resilient_sqlite_session

        src = StringSession(session_string.strip())
        if not getattr(src, "auth_key", None):
            logger.warning("Refusing to persist StringSession without auth_key to SQLite.")
            return False

        target = Path(session_path)
        target = target.with_suffix(".session") if target.suffix != ".session" else target
        target.parent.mkdir(parents=True, exist_ok=True)
        base = str(target.with_suffix(""))

        dst = open_resilient_sqlite_session(base)
        try:
            dst.set_dc(src.dc_id, src.server_address, src.port)
            dst.auth_key = src.auth_key
            dst.save()
        finally:
            dst.close()

        try:
            os.chmod(target, 0o600)
        except Exception:
            pass
        return target.exists() and target.stat().st_size > 0
    except Exception as e:
        logger.error(f"Failed to persist StringSession into SQLite file {session_path}: {e}")
        return False
