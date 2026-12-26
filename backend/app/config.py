import os
import sys
import sqlite3
import tempfile
import threading
import logging
from pathlib import Path
from typing import Any, Dict, List, Union
from dotenv import load_dotenv

logger = logging.getLogger("config")
_ENV_FILE_LOCK = threading.Lock()

IS_FROZEN = bool(getattr(sys, "frozen", False))
if IS_FROZEN:
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    APP_DIR = BUNDLE_DIR / "app"
    BACKEND_DIR = BUNDLE_DIR
    ROOT_DIR = BUNDLE_DIR
else:
    APP_DIR = Path(__file__).resolve().parent
    BACKEND_DIR = APP_DIR.parent
    ROOT_DIR = BACKEND_DIR.parent


def _resolve_user_data_root() -> Path:
    explicit = os.getenv("TPOTG_DATA_DIR", "").strip() or os.getenv("tpot.g_DATA_DIR", "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    if not IS_FROZEN and os.access(BACKEND_DIR, os.W_OK):
        return BACKEND_DIR
    if sys.platform == "win32":
        base = Path(os.getenv("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "tpot.g"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "tpot.g"
    xdg_data = os.getenv("XDG_DATA_HOME", "").strip()
    base = Path(xdg_data).expanduser() if xdg_data else (Path.home() / ".local" / "share")
    return base / "tpot.g"


USER_DATA_ROOT = _resolve_user_data_root()

ENV_FILE = USER_DATA_ROOT / ".env"
if not ENV_FILE.exists():
    ENV_FILE = ROOT_DIR / ".env"
if not ENV_FILE.exists():
    ENV_FILE = BACKEND_DIR / ".env"

load_dotenv(USER_DATA_ROOT / ".env")
load_dotenv(BACKEND_DIR / ".env")
load_dotenv(ROOT_DIR / ".env")
load_dotenv("/etc/secrets/.env")

TEMP_UPLOAD_DIR = USER_DATA_ROOT / "temp_uploads"
SESSION_DIR = USER_DATA_ROOT / "sessions"
DATA_DIR = USER_DATA_ROOT / "data"
DOWNLOADS_DIR = USER_DATA_ROOT / "downloads"
FRONTEND_DIR = ROOT_DIR / "frontend" / "dist"
ASSETS_DIR = ROOT_DIR / "assets"
if not ASSETS_DIR.exists():
    ASSETS_DIR = BACKEND_DIR / "assets"

TEMP_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
SESSION_DIR.mkdir(parents=True, exist_ok=True)
try:
    os.chmod(SESSION_DIR, 0o700)
    for sfile in SESSION_DIR.glob("*"):
        if sfile.is_file() and sfile.name != ".gitkeep":
            try:
                os.chmod(sfile, 0o600)
            except Exception:
                pass
except Exception:
    pass
DATA_DIR.mkdir(parents=True, exist_ok=True)
try:
    for rfile in DATA_DIR.glob("rust_session_*.db*"):
        if rfile.is_file():
            try:
                os.chmod(rfile, 0o600)
            except Exception:
                pass
except Exception:
    pass
DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

# leave pytest temp dirs alone so test fixtures don't pollute temp_uploads
if not os.getenv("TG_TEST_MODE") and "pytest" not in sys.modules:
    tempfile.tempdir = str(TEMP_UPLOAD_DIR)

DB_PATH = DATA_DIR / "history.db"
SUITE_DB_PATH = DATA_DIR / "tg_power_suite.db"
DISPATCH_PACING_SECS = float(os.getenv("DISPATCH_PACING_SECS", "1.5"))

API_ID_RAW = os.getenv("TG_API_ID", os.getenv("API_ID", "0"))
try:
    API_ID = int(API_ID_RAW) if API_ID_RAW.strip() else 0
except ValueError:
    API_ID = 0

API_HASH = os.getenv("TG_API_HASH", os.getenv("API_HASH", "")).strip()
PHONE_NUMBER = os.getenv("TG_PHONE", os.getenv("PHONE_NUMBER", "")).strip()
BOT_TOKEN = os.getenv("TG_BOT_TOKEN", os.getenv("BOT_TOKEN", "")).strip()
_env_session_name = os.getenv("TG_SESSION_NAME", "").strip()
if _env_session_name:
    SESSION_NAME = _env_session_name
else:
    _canonical_file = SESSION_DIR / "tg_suite_user_session.session"
    _legacy_file = SESSION_DIR / "tg_uploader.session"
    if not _canonical_file.exists() and _legacy_file.exists():
        SESSION_NAME = "tg_uploader"
    else:
        SESSION_NAME = "tg_suite_user_session"
SESSION_FILE_PATH = SESSION_DIR / SESSION_NAME
SESSION_STRING = os.getenv("TG_SESSION_STRING", "").strip()

SESSION_NAME_2 = (os.getenv("TG_SESSION_NAME_2", "").strip()) or "tg_suite_secondary_session"
SESSION_FILE_PATH_2 = SESSION_DIR / SESSION_NAME_2
SESSION_STRING_2 = os.getenv("TG_SESSION_STRING_2", "").strip()
ENABLE_MULTI_ACCOUNT_TURBO = os.getenv("ENABLE_MULTI_ACCOUNT_TURBO", "true").lower() in ("1", "true", "yes", "on")

MULTI_TENANT_ENABLED = os.getenv("MULTI_TENANT_ENABLED", "false").lower() in ("1", "true", "yes")
SESSION_VAULT_ENABLED = os.getenv("SESSION_VAULT_ENABLED", "false").lower() in ("1", "true", "yes")
DEVICE_VERIFICATION_REQUIRED = os.getenv("DEVICE_VERIFICATION_REQUIRED", "false").lower() in ("1", "true", "yes")
MULTI_TENANT_STREAMING_ENABLED = os.getenv("MULTI_TENANT_STREAMING_ENABLED", "false").lower() in ("1", "true", "yes")
ADAPTIVE_MULTI_TURBO_ENABLED = os.getenv("ADAPTIVE_MULTI_TURBO_ENABLED", "true").lower() in ("1", "true", "yes", "on")
RUST_MULTI_TENANT_ENABLED = os.getenv("RUST_MULTI_TENANT_ENABLED", "false").lower() in ("1", "true", "yes")

DEPLOYMENT_PROFILE = os.getenv("DEPLOYMENT_PROFILE", "local").lower()
if DEPLOYMENT_PROFILE == "render_free":
    DEFAULT_MAX_ACCOUNTS_PER_USER = 2
    DEFAULT_MAX_CONCURRENT_STREAMS = 2
    DEFAULT_BUFFER_CAPACITY_MB = 16
elif DEPLOYMENT_PROFILE == "production":
    DEFAULT_MAX_ACCOUNTS_PER_USER = 3
    DEFAULT_MAX_CONCURRENT_STREAMS = 6
    DEFAULT_BUFFER_CAPACITY_MB = 64
else:
    DEFAULT_MAX_ACCOUNTS_PER_USER = 3
    DEFAULT_MAX_CONCURRENT_STREAMS = 4
    DEFAULT_BUFFER_CAPACITY_MB = 32

STREAMING_RELAY_CHANNEL_ID_RAW = os.getenv("STREAMING_RELAY_CHANNEL_ID", "").strip()
try:
    STREAMING_RELAY_CHANNEL_ID = int(STREAMING_RELAY_CHANNEL_ID_RAW) if STREAMING_RELAY_CHANNEL_ID_RAW else 0
except ValueError:
    STREAMING_RELAY_CHANNEL_ID = 0

def get_env_dict() -> Dict[str, str]:
    """Reads .env file into key-value dictionary."""
    config: Dict[str, str] = {}
    candidates = [USER_DATA_ROOT / ".env", ROOT_DIR / ".env", BACKEND_DIR / ".env"]
    target = next((p for p in candidates if p.exists()), None)
    if target is None:
        return config
    
    with open(target, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if "=" in stripped:
                k, v = stripped.split("=", 1)
                config[k.strip()] = v.split(" #")[0].strip()
    return config


def _atomic_write_lines(target: Path, lines: List[str]) -> None:
    # write to temp file + os.replace so a crash never leaves a truncated .env
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.tmp.", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.writelines(lines)
        try:
            os.chmod(tmp_path, 0o600)
        except Exception:
            pass
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def save_env_dict(updates: Dict[str, Any]) -> None:
    """Updates key-value pairs atomically in the .env files after validating keys/values against injection."""
    import re
    if not updates:
        return

    filtered_updates: Dict[str, str] = {}
    for raw_k, raw_v in updates.items():
        k_str = str(raw_k).strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k_str):
            raise ValueError(f"Invalid environment variable key: {k_str!r}")
        if "SESSION_STRING" in k_str.upper():
            continue
        v_str = str(raw_v if raw_v is not None else "")
        if "\n" in v_str or "\r" in v_str or "\x00" in v_str:
            raise ValueError(f"Newlines or null bytes are not allowed in env value for '{k_str}'")
        filtered_updates[k_str] = v_str

    if not filtered_updates:
        return

    if IS_FROZEN or not os.access(BACKEND_DIR, os.W_OK):
        targets = [USER_DATA_ROOT / ".env"]
    else:
        targets = [ROOT_DIR / ".env", BACKEND_DIR / ".env"]
        if USER_DATA_ROOT != BACKEND_DIR and (USER_DATA_ROOT / ".env").exists():
            targets.append(USER_DATA_ROOT / ".env")
    etc_env = Path("/etc/secrets/.env")
    if etc_env.exists() and os.access(etc_env, os.W_OK):
        targets.append(etc_env)

    primary_target = targets[0]
    with _ENV_FILE_LOCK:
        for target in targets:
            if not target.exists() and target != primary_target:
                continue
            try:
                existing_lines: List[str] = []
                if target.exists():
                    with open(target, "r", encoding="utf-8", errors="replace") as f:
                        existing_lines = f.readlines()

                keys_written = set()
                new_lines = []

                for line in existing_lines:
                    stripped = line.strip()
                    if stripped and not stripped.startswith("#") and "=" in stripped:
                        key = stripped.split("=", 1)[0].strip()
                        if key in filtered_updates:
                            new_lines.append(f"{key}={filtered_updates[key]}\n")
                            keys_written.add(key)
                            continue
                    new_lines.append(line)

                for k, v in filtered_updates.items():
                    if k not in keys_written:
                        new_lines.append(f"{k}={v}\n")

                _atomic_write_lines(target, new_lines)
                load_dotenv(target, override=True)
            except Exception as e:
                logger.warning(f"Failed updating env file {target}: {e}")


def set_multi_account_turbo(enabled: bool) -> None:
    """Updates ENABLE_MULTI_ACCOUNT_TURBO in runtime environment, .env, and SQLite DB."""
    global ENABLE_MULTI_ACCOUNT_TURBO
    ENABLE_MULTI_ACCOUNT_TURBO = bool(enabled)
    val_str = "true" if ENABLE_MULTI_ACCOUNT_TURBO else "false"
    os.environ["ENABLE_MULTI_ACCOUNT_TURBO"] = val_str
    save_env_dict({"ENABLE_MULTI_ACCOUNT_TURBO": val_str})
    try:
        from app.services.app_settings_store import set_setting
        set_setting("ENABLE_MULTI_ACCOUNT_TURBO", ENABLE_MULTI_ACCOUNT_TURBO)
    except Exception as e:
        logger.warning(f"Failed to persist ENABLE_MULTI_ACCOUNT_TURBO in DB: {e}")


def reload_telegram_api_credentials(
    api_id: Union[int, str, None] = None,
    api_hash: Union[str, None] = None,
) -> tuple[int, str]:
    """Updates Telegram API_ID/API_HASH in env, config globals, and loaded consumer modules."""
    global API_ID_RAW, API_ID, API_HASH

    if api_id is not None:
        raw_id = str(api_id).strip()
        try:
            parsed_id = int(raw_id) if raw_id else 0
        except ValueError:
            parsed_id = 0
        API_ID_RAW = str(parsed_id) if parsed_id else raw_id
        API_ID = parsed_id
        os.environ["TG_API_ID"] = str(parsed_id) if parsed_id else ""
        os.environ["API_ID"] = str(parsed_id) if parsed_id else ""

    if api_hash is not None:
        cleaned_hash = str(api_hash).strip()
        API_HASH = cleaned_hash
        os.environ["TG_API_HASH"] = cleaned_hash
        os.environ["API_HASH"] = cleaned_hash

    # keep already-imported modules in sync so login/QR flows work without a restart
    for mod_name in (
        "app.telegram_client",
        "app.services.rust_bridge",
        "app.telegram.link_service",
        "app.telegram.client_manager",
    ):
        mod = sys.modules.get(mod_name)
        if mod is None:
            continue
        if api_id is not None and hasattr(mod, "API_ID"):
            setattr(mod, "API_ID", API_ID)
        if api_hash is not None and hasattr(mod, "API_HASH"):
            setattr(mod, "API_HASH", API_HASH)

    return API_ID, API_HASH


def get_multi_account_turbo() -> bool:
    """Returns current ENABLE_MULTI_ACCOUNT_TURBO boolean dynamically."""
    return bool(ENABLE_MULTI_ACCOUNT_TURBO)


AUTO_SAVE_STREAM = os.getenv("TG_AUTO_SAVE_STREAM", "false").lower() in ("1", "true", "yes")
DEFAULT_SUBTITLE_LANG = os.getenv("DEFAULT_SUBTITLE_LANG", "eng,tam,hin").strip()


def _purge_keys_from_env_files(keys_to_purge: set[str]) -> None:
    """Removes sensitive keys (such as legacy plaintext session strings) from .env files."""
    if not keys_to_purge:
        return

    upper_purge = {k.upper() for k in keys_to_purge}
    targets = [USER_DATA_ROOT / ".env", ROOT_DIR / ".env", BACKEND_DIR / ".env"]
    etc_env = Path("/etc/secrets/.env")
    if etc_env.exists() and os.access(etc_env, os.W_OK):
        targets.append(etc_env)

    with _ENV_FILE_LOCK:
        for target in targets:
            if not target.exists():
                continue
            try:
                with open(target, "r", encoding="utf-8", errors="replace") as f:
                    existing_lines = f.readlines()

                new_lines = []
                removed = False
                for line in existing_lines:
                    stripped = line.strip()
                    if stripped and not stripped.startswith("#") and "=" in stripped:
                        key = stripped.split("=", 1)[0].strip()
                        if key.upper() in upper_purge:
                            removed = True
                            continue
                    new_lines.append(line)

                if removed:
                    _atomic_write_lines(target, new_lines)
            except Exception as e:
                logger.warning(f"Failed purging env keys in {target}: {e}")


def open_resilient_sqlite_session(session_path: Union[Path, str]):
    """Open a Telethon SQLiteSession configured with WAL mode and busy_timeout to prevent lock errors."""
    from telethon.sessions import SQLiteSession

    raw = str(session_path)
    base = raw[:-8] if raw.endswith(".session") else raw

    class _ResilientSQLiteSession(SQLiteSession):
        def _cursor(self):
            # wal + generous busy_timeout avoid locking when sync and stream share a session
            if self._conn is None:
                self._conn = sqlite3.connect(
                    self.filename,
                    timeout=30.0,
                    check_same_thread=False,
                )
                try:
                    self._conn.execute("PRAGMA journal_mode=WAL")
                    self._conn.execute("PRAGMA synchronous=NORMAL")
                    self._conn.execute("PRAGMA busy_timeout=30000")
                except Exception:
                    pass
            return self._conn.cursor()

    return _ResilientSQLiteSession(base)


def _sqlite_session_has_auth_key(session_path: Path) -> bool:
    """Returns True if an existing SQLite .session file contains a stored auth_key."""
    target = session_path.with_suffix(".session") if not str(session_path).endswith(".session") else session_path
    if not target.exists() or target.stat().st_size == 0:
        return False
    sess = None
    try:
        sess = open_resilient_sqlite_session(target)
        return bool(getattr(sess, "auth_key", None))
    except Exception:
        return False
    finally:
        if sess is not None:
            try:
                sess.close()
            except Exception:
                pass


def update_session_string_in_env(session_string: str, persist: bool = True) -> None:
    """Updates in-memory session string and persists securely to SQLite .session file."""
    global SESSION_STRING
    SESSION_STRING = session_string
    os.environ["TG_SESSION_STRING"] = session_string
    if persist:
        if session_string:
            try:
                from app.services.app_settings_store import save_session_string_to_sqlite
                save_session_string_to_sqlite(session_string, SESSION_FILE_PATH)
            except Exception as e:
                logger.warning(f"Failed to persist primary session to SQLite: {e}")
        else:
            os.environ.pop("SESSION_STRING", None)
        _purge_keys_from_env_files({"TG_SESSION_STRING", "SESSION_STRING"})


def update_secondary_session_string_in_env(session_string: str, persist: bool = True) -> None:
    """Updates in-memory secondary session string and persists securely to SQLite .session file."""
    global SESSION_STRING_2
    SESSION_STRING_2 = session_string
    os.environ["TG_SESSION_STRING_2"] = session_string
    if persist:
        if session_string:
            try:
                from app.services.app_settings_store import save_session_string_to_sqlite
                save_session_string_to_sqlite(session_string, SESSION_FILE_PATH_2)
            except Exception as e:
                logger.warning(f"Failed to persist secondary session to SQLite: {e}")
        else:
            os.environ.pop("SESSION_STRING_2", None)
        _purge_keys_from_env_files({"TG_SESSION_STRING_2", "SESSION_STRING_2"})


def migrate_and_purge_env_sessions() -> None:
    """
    Safely migrates legacy StringSession strings from .env into SQLite .session files
    (with 0600 file permissions and 0700 directory permissions), then purges plaintext
    session credentials from .env.
    """
    from app.services.app_settings_store import save_session_string_to_sqlite

    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(SESSION_DIR, 0o700)
    except Exception:
        pass

    if SESSION_STRING and not _sqlite_session_has_auth_key(SESSION_FILE_PATH):
        save_session_string_to_sqlite(SESSION_STRING, SESSION_FILE_PATH)

    if SESSION_STRING_2 and not _sqlite_session_has_auth_key(SESSION_FILE_PATH_2):
        save_session_string_to_sqlite(SESSION_STRING_2, SESSION_FILE_PATH_2)

    _purge_keys_from_env_files({"TG_SESSION_STRING", "SESSION_STRING", "TG_SESSION_STRING_2", "SESSION_STRING_2"})

    for sf in SESSION_DIR.glob("*.session*"):
        try:
            os.chmod(sf, 0o600)
        except Exception:
            pass
    for rf in DATA_DIR.glob("rust_session_*.db*"):
        try:
            if rf.is_file():
                os.chmod(rf, 0o600)
        except Exception:
            pass

def hydrate_config_from_db() -> None:
    """Hydrates persistent runtime flags from SQLite app_settings or seeds DB from .env defaults."""
    global ENABLE_MULTI_ACCOUNT_TURBO, STREAMING_RELAY_CHANNEL_ID, AUTO_SAVE_STREAM
    try:
        from app.services.app_settings_store import get_setting, set_setting

        db_turbo = get_setting("ENABLE_MULTI_ACCOUNT_TURBO", default=None)
        if db_turbo is not None:
            if isinstance(db_turbo, bool):
                ENABLE_MULTI_ACCOUNT_TURBO = db_turbo
            else:
                ENABLE_MULTI_ACCOUNT_TURBO = str(db_turbo).strip().lower() in ("1", "true", "yes", "on")
            os.environ["ENABLE_MULTI_ACCOUNT_TURBO"] = "true" if ENABLE_MULTI_ACCOUNT_TURBO else "false"
        else:
            set_setting("ENABLE_MULTI_ACCOUNT_TURBO", bool(ENABLE_MULTI_ACCOUNT_TURBO))

        db_relay = get_setting("STREAMING_RELAY_CHANNEL_ID", default=None)
        if db_relay is not None and str(db_relay).strip():
            try:
                STREAMING_RELAY_CHANNEL_ID = int(db_relay)
                os.environ["STREAMING_RELAY_CHANNEL_ID"] = str(STREAMING_RELAY_CHANNEL_ID)
            except (TypeError, ValueError):
                pass
        elif STREAMING_RELAY_CHANNEL_ID:
            set_setting("STREAMING_RELAY_CHANNEL_ID", int(STREAMING_RELAY_CHANNEL_ID))

        db_auto_save = get_setting("offline_saver_enabled", default=None)
        if db_auto_save is not None:
            AUTO_SAVE_STREAM = bool(db_auto_save)
            os.environ["TG_AUTO_SAVE_STREAM"] = "true" if AUTO_SAVE_STREAM else "false"
    except Exception as e:
        logger.warning(f"Config DB hydration notice: {e}")


try:
    migrate_and_purge_env_sessions()
except Exception:
    pass

try:
    hydrate_config_from_db()
except Exception:
    pass


def update_relay_channel_id_in_env(channel_id: int) -> None:
    global STREAMING_RELAY_CHANNEL_ID
    STREAMING_RELAY_CHANNEL_ID = int(channel_id)
    os.environ["STREAMING_RELAY_CHANNEL_ID"] = str(STREAMING_RELAY_CHANNEL_ID)
    save_env_dict({"STREAMING_RELAY_CHANNEL_ID": str(STREAMING_RELAY_CHANNEL_ID)})
    try:
        from app.services.app_settings_store import set_setting
        set_setting("STREAMING_RELAY_CHANNEL_ID", STREAMING_RELAY_CHANNEL_ID)
    except Exception as e:
        logger.warning(f"Failed to persist STREAMING_RELAY_CHANNEL_ID in DB: {e}")


MAX_TELEGRAM_FILE_SIZE = 2 * 1024 * 1024 * 1024
SPLIT_THRESHOLD = int(os.getenv("SPLIT_THRESHOLD_BYTES", str(int(1.9 * 1024 * 1024 * 1024))))
STREAM_THRESHOLD = int(os.getenv("STREAM_THRESHOLD_BYTES", str(500 * 1024 * 1024)))
CHUNK_READ_SIZE = 4 * 1024 * 1024

PROXY_HOST = os.getenv("PROXY_HOST", "127.0.0.1")
PROXY_PORT = int(os.getenv("PROXY_PORT", "8088"))
MIN_FILE_SIZE_MB = int(os.getenv("MIN_FILE_SIZE_MB", "50"))
QUALITY_WAIT_SECS = int(os.getenv("QUALITY_WAIT_SECS", "30"))
ALLOWED_EXT = [x.strip().lower() for x in os.getenv("ALLOWED_EXT", ".mkv,.mp4,.avi,.mov,.flv,.wmv,.zip,.rar,.tar,.gz,.7z,.iso").split(",") if x.strip()]
KEYWORD_BLOCK = [x.strip().lower() for x in os.getenv("KEYWORD_BLOCK", "sample,trailer,cam,ts,telesync,PRE-DVD").split(",") if x.strip()]
KEYWORD_ALLOW = [x.strip().lower() for x in os.getenv("KEYWORD_ALLOW", "").split(",") if x.strip()]
TARGET_CHANNELS = [x.strip() for x in os.getenv("TARGET_CHANNELS", "").split(",") if x.strip()]
PREFERRED_MANAGER = os.getenv("PREFERRED_MANAGER", "auto").strip().lower()
ENABLE_NOTIFICATIONS = os.getenv("ENABLE_NOTIFICATIONS", "true").strip().lower() in ("true", "1", "yes", "on")
NOTIFICATION_MODE = os.getenv("NOTIFICATION_MODE", "downloads_only").strip().lower()

TMDB_API_KEY = os.getenv("TMDB_API_KEY", "").strip()
MDBLIST_API_KEY = os.getenv("MDBLIST_API_KEY", "").strip()
OMDB_API_KEY = os.getenv("OMDB_API_KEY", "").strip()
RELEASE_DEFAULT_REGION = os.getenv("RELEASE_DEFAULT_REGION", "IN").strip().upper() or "IN"
RELEASE_DEFAULT_LANGS = os.getenv("RELEASE_DEFAULT_LANGS", "ta,en,hi,te,ml").strip()
RELEASE_POLL_INTERVAL_SECS = int(os.getenv("RELEASE_POLL_INTERVAL_SECS", "21600"))

def _read_version_file() -> str:
    try:
        ver_path = ROOT_DIR / "VERSION"
        if ver_path.exists():
            val = ver_path.read_text(encoding="utf-8").strip().lstrip("vV")
            if val:
                return val
    except Exception:
        pass
    return "2.8.1"


def _read_app_version() -> str:
    """Prefers the latest git tag in a source checkout, falling back to VERSION file."""
    try:
        if (ROOT_DIR / ".git").exists():
            import subprocess
            proc = subprocess.run(
                ["git", "describe", "--tags", "--abbrev=0", "--match", "v*"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                timeout=3,
            )
            if proc.returncode == 0:
                tag = (proc.stdout or "").strip().lstrip("vV")
                if tag and any(ch.isdigit() for ch in tag):
                    return tag
    except Exception:
        pass
    return _read_version_file()


APP_VERSION = os.getenv("TPOTG_VERSION", _read_app_version())
GITHUB_REPO = "Myselfnandha/TPot.G"

HOST = os.getenv("HOST", "127.0.0.1")
BEHIND_REVERSE_PROXY = os.getenv("BEHIND_REVERSE_PROXY", "false").lower() in ("1", "true", "yes")
ALLOWED_HOSTS = [h.strip().lower() for h in os.getenv("ALLOWED_HOSTS", "").split(",") if h.strip()]
PORT = int(os.getenv("PORT", "8088"))
SECRET_KEY = os.getenv("SECRET_KEY", "tg-power-suite-secret-key")

_env_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
_render_url = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
_render_host = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()

_extra_origins = list(_env_origins)
if _render_url:
    _extra_origins.append(_render_url)
if _render_host:
    _extra_origins.append(f"https://{_render_host}")
    _extra_origins.append(f"http://{_render_host}")

CORS_ORIGINS = list(dict.fromkeys([
    f"http://localhost:{PORT}",
    f"http://127.0.0.1:{PORT}",
    "http://localhost:8088",
    "http://127.0.0.1:8088",
    "http://localhost:8080",
    "http://127.0.0.1:8080",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    *_extra_origins
]))

