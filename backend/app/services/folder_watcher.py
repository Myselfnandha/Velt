"""
Auto-Directory Watcher & Background Backup Sync Daemon.
Monitors local folders, detects new or updated files, and automatically enqueues them for MTProto upload.
"""

import os
import time
import sqlite3
import logging
import asyncio
from pathlib import Path
from typing import Optional, Dict, Any, List

from app.config import DATA_DIR, ROOT_DIR, SESSION_DIR, TEMP_UPLOAD_DIR

logger = logging.getLogger("folder_watcher")

DEFAULT_SYNC_DIR = Path.home() / "Downloads" / "Telegram_Sync"
DB_PATH = DATA_DIR / "tg_power_suite.db"

_FORBIDDEN_WATCH_ROOTS = (
    Path("/etc"),
    Path("/proc"),
    Path("/sys"),
    Path("/dev"),
    Path("/bin"),
    Path("/sbin"),
    Path("/usr"),
    Path("/lib"),
    Path("/lib64"),
    Path("/boot"),
    Path("/root"),
)


_SENSITIVE_FILENAMES = frozenset({
    ".env",
    ".session_master_key",
    ".playback_signing_secret",
    ".rust_core_token",
    ".rust_core_env",
    "admin_bootstrap_token.txt",
})


def _is_excluded_session_or_secret(filename: str) -> bool:
    low = filename.lower()
    if low in _SENSITIVE_FILENAMES or low.startswith(".env"):
        return True
    if low.endswith((".session", ".session-wal", ".session-shm", ".session-journal")):
        return True
    if low.startswith("rust_session_") and ".db" in low:
        return True
    return False


def _validate_watch_dir(raw_path: str | Path) -> Path:
    """Validates watch_dir, rejecting OS directories and sensitive secret/session trees."""
    p = Path(str(raw_path)).expanduser().resolve()
    if p == Path("/"):
        raise ValueError("Cannot watch filesystem root '/'.")
    for forbidden in _FORBIDDEN_WATCH_ROOTS:
        if p == forbidden or p.is_relative_to(forbidden):
            raise ValueError(f"Watch directory '{p}' points to restricted system path '{forbidden}'.")
    for app_sensitive in (SESSION_DIR.resolve(), DATA_DIR.resolve(), TEMP_UPLOAD_DIR.resolve(), ROOT_DIR.resolve()):
        # Allow subdirectories only if explicitly under downloads/sync, never repo root / sessions / data / .git
        if p == app_sensitive or (app_sensitive != ROOT_DIR.resolve() and p.is_relative_to(app_sensitive)):
            raise ValueError(f"Watch directory '{p}' cannot overlap internal app directory '{app_sensitive}'.")
    if (p / ".env").exists() or (p / ".git").exists():
        raise ValueError(f"Watch directory '{p}' cannot target a directory containing .env or .git.")
    return p


class FolderWatcherDaemon:
    def __init__(self):
        self._enabled: bool = False
        self._watch_dir: Path = DEFAULT_SYNC_DIR
        self._target_chat: str = "me"
        self._delete_after_upload: bool = False
        self._scan_interval: float = 6.0
        self._task: Optional[asyncio.Task] = None
        self._stop_task: Optional[asyncio.Task] = None
        self._file_stability_cache: Dict[str, Dict[str, Any]] = {}
        self._init_db()
        self._load_persisted_config()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(DB_PATH), timeout=10.0)
        conn.execute("PRAGMA busy_timeout=10000;")
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        try:
            self._watch_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass

        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS synced_files (
                    filepath TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    file_size INTEGER DEFAULT 0,
                    last_mtime REAL NOT NULL,
                    status TEXT DEFAULT 'synced',
                    uploaded_at REAL,
                    telegram_chat_id TEXT,
                    telegram_message_id INTEGER
                )
            """)
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_synced_mtime ON synced_files(last_mtime DESC)")
            # Recover any files interrupted mid-upload from a previous run
            cursor.execute("UPDATE synced_files SET status = 'pending' WHERE status = 'uploading'")
            conn.commit()

    def _load_persisted_config(self) -> None:
        try:
            from app.services.app_settings_store import get_setting
            cfg = get_setting("folder_watcher_config", default=None)
            if isinstance(cfg, dict):
                if cfg.get("watch_dir"):
                    p = _validate_watch_dir(str(cfg["watch_dir"]))
                    p.mkdir(parents=True, exist_ok=True)
                    self._watch_dir = p
                if "target_chat" in cfg and cfg["target_chat"] is not None:
                    self._target_chat = str(cfg["target_chat"])
                if "delete_after_upload" in cfg:
                    self._delete_after_upload = bool(cfg["delete_after_upload"])
                if "enabled" in cfg:
                    self._enabled = bool(cfg["enabled"])
        except Exception as e:
            logger.warning(f"Failed to load persisted folder watcher config: {e}")

    def _persist_config(self) -> None:
        try:
            from app.services.app_settings_store import set_setting
            set_setting("folder_watcher_config", {
                "enabled": self._enabled,
                "watch_dir": str(self._watch_dir),
                "target_chat": self._target_chat,
                "delete_after_upload": self._delete_after_upload,
            })
        except Exception as e:
            logger.warning(f"Failed to persist folder watcher config: {e}")

    @property
    def is_enabled(self) -> bool:
        return self._enabled

    def start(self):
        if self._stop_task and not self._stop_task.done():
            self._stop_task.cancel()
            self._stop_task = None
        self._enabled = True
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._watch_loop())
            logger.info(f"📁 FolderWatcherDaemon started. Watching: {self._watch_dir}")

    async def stop(self):
        self._enabled = False
        if self._stop_task and not self._stop_task.done() and asyncio.current_task() != self._stop_task:
            self._stop_task.cancel()
            self._stop_task = None
        task = self._task
        self._task = None
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        logger.info("📁 FolderWatcherDaemon stopped.")

    async def _watch_loop(self):
        while self._enabled:
            try:
                await self.scan_directory()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(f"Folder watcher scan error: {e}")
            await asyncio.sleep(self._scan_interval)

    def _scan_and_mark_sync(self) -> List[tuple[Path, str, int]]:
        """Runs blocking os.walk + sqlite3 stability/dedup scan in a worker thread."""
        enqueued_candidates: List[tuple[Path, str, int]] = []
        now = time.time()
        try:
            for root, _dirs, files in os.walk(self._watch_dir):
                for fn in files:
                    if fn.startswith(".") or fn.endswith((".crdownload", ".part", ".tmp", ".download", ".saving")):
                        continue
                    if _is_excluded_session_or_secret(fn):
                        continue

                    full_path = Path(root) / fn
                    try:
                        stat = full_path.stat()
                        fsize = stat.st_size
                        fmtime = stat.st_mtime
                    except Exception:
                        continue

                    if fsize == 0:
                        continue

                    path_str = str(full_path.resolve())
                    last_seen = self._file_stability_cache.get(path_str)

                    if not last_seen:
                        self._file_stability_cache[path_str] = {"size": fsize, "mtime": fmtime, "time": now}
                        if (now - fmtime) < 1.0:
                            continue
                    else:
                        if last_seen["size"] != fsize or last_seen["mtime"] != fmtime:
                            self._file_stability_cache[path_str] = {"size": fsize, "mtime": fmtime, "time": now}
                            continue
                        if (now - last_seen["time"]) < 1.0:
                            continue

                    with self._get_connection() as conn:
                        cursor = conn.cursor()
                        cursor.execute("SELECT status, last_mtime, file_size FROM synced_files WHERE filepath = ?", (path_str,))
                        row = cursor.fetchone()
                        if row and row["status"] in ("synced", "uploading") and row["last_mtime"] == fmtime and row["file_size"] == fsize:
                            continue
                        cursor.execute("""
                            INSERT INTO synced_files (filepath, filename, file_size, last_mtime, status, uploaded_at, telegram_chat_id)
                            VALUES (?, ?, ?, ?, 'uploading', ?, ?)
                            ON CONFLICT(filepath) DO UPDATE SET
                                status = 'uploading',
                                file_size = excluded.file_size,
                                last_mtime = excluded.last_mtime,
                                telegram_chat_id = excluded.telegram_chat_id
                        """, (path_str, fn, fsize, fmtime, now, str(self._target_chat)))
                        conn.commit()
                    enqueued_candidates.append((full_path, fn, fsize))
        except Exception as scan_err:
            logger.debug(f"Error during folder scan: {scan_err}")
        return enqueued_candidates

    async def scan_directory(self) -> List[str]:
        """
        Scans the watch directory for new or modified files without blocking the event loop.
        Verifies stability (debounce) before enqueuing to QueueManager.
        """
        if not self._watch_dir.exists():
            return []

        from app.services.queue_manager import queue_manager, UploadItem

        candidates = await asyncio.to_thread(self._scan_and_mark_sync)
        enqueued_files: List[str] = []
        import uuid
        for full_path, fn, fsize in candidates:
            task_id = str(uuid.uuid4())
            item = UploadItem(
                task_id=task_id,
                file_path=full_path,
                original_filename=fn,
                chat_id=self._target_chat,
                caption=f"📁 Auto-Synced: {fn}",
                send_as="auto",
                is_temp_file=False
            )
            await queue_manager.add_task(item)
            enqueued_files.append(fn)
            logger.info(f"📁 FolderWatcher auto-enqueued: '{fn}' ({fsize / (1024*1024):.1f}MB) -> Task {task_id}")

        return enqueued_files

    def on_file_uploaded(self, filepath: str, chat_id: str, message_id: int):
        """Called by FastUploader/QueueManager upon verified upload success."""
        path_str = str(Path(filepath).resolve())
        now = time.time()
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE synced_files
                SET status = 'synced', uploaded_at = ?, telegram_chat_id = ?, telegram_message_id = ?
                WHERE filepath = ?
            """, (now, str(chat_id), message_id, path_str))
            conn.commit()

        # Handle post-upload auto-delete if enabled
        if self._delete_after_upload:
            try:
                p = Path(filepath)
                if p.exists() and p.is_file():
                    p.unlink()
                    logger.info(f"🗑️ FolderWatcher: Deleted local file after verified upload: {p.name}")
            except Exception as de:
                logger.warning(f"Could not delete local file {filepath}: {de}")

    def get_status(self) -> Dict[str, Any]:
        """Returns the current watcher status and statistics."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) as total FROM synced_files WHERE status = 'synced'")
            synced_count = cursor.fetchone()["total"]

        return {
            "enabled": self._enabled,
            "watch_dir": str(self._watch_dir),
            "target_chat": str(self._target_chat),
            "delete_after_upload": self._delete_after_upload,
            "synced_files_count": synced_count,
            "status_label": "Active (Watching)" if self._enabled else "Paused"
        }

    def update_config(
        self,
        enabled: Optional[bool] = None,
        watch_dir: Optional[str] = None,
        target_chat: Optional[str] = None,
        delete_after_upload: Optional[bool] = None
    ) -> Dict[str, Any]:
        if watch_dir:
            p = _validate_watch_dir(watch_dir)
            p.mkdir(parents=True, exist_ok=True)
            self._watch_dir = p
        if target_chat is not None:
            self._target_chat = target_chat
        if delete_after_upload is not None:
            self._delete_after_upload = bool(delete_after_upload)
        if enabled is not None:
            if enabled:
                self.start()
            else:
                self._enabled = False
                task = self._task
                self._task = None
                if task and not task.done():
                    task.cancel()
                try:
                    loop = asyncio.get_running_loop()
                    if self._stop_task and not self._stop_task.done():
                        self._stop_task.cancel()
                    self._stop_task = loop.create_task(self.stop())
                except RuntimeError:
                    pass

        self._persist_config()
        return self.get_status()

    async def update_config_async(
        self,
        enabled: Optional[bool] = None,
        watch_dir: Optional[str] = None,
        target_chat: Optional[str] = None,
        delete_after_upload: Optional[bool] = None
    ) -> Dict[str, Any]:
        if watch_dir:
            p = _validate_watch_dir(watch_dir)
            p.mkdir(parents=True, exist_ok=True)
            self._watch_dir = p
        if target_chat is not None:
            self._target_chat = target_chat
        if delete_after_upload is not None:
            self._delete_after_upload = bool(delete_after_upload)
        if enabled is not None:
            if enabled:
                self.start()
            else:
                await self.stop()

        self._persist_config()
        return self.get_status()


# Global singleton folder watcher daemon
folder_watcher = FolderWatcherDaemon()
