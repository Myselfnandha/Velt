"""Shared pytest fixtures preventing unit tests from mutating production SQLite DBs or .env."""

import os
from pathlib import Path
import shutil
import tempfile
import pytest

_PYTEST_ISOLATED_DIR = Path(tempfile.mkdtemp(prefix="tpotg_pytest_"))
os.environ.setdefault("TG_API_ID", "123456")
os.environ.setdefault("TG_API_HASH", "0123456789abcdef0123456789abcdef")
os.environ.setdefault("DATABASE_URL", f"sqlite+aiosqlite:///{_PYTEST_ISOLATED_DIR / 'tg_power_suite_v3.db'}")


# keep tests off the real user settings/db dir even before fixtures run
def pytest_configure(config):
    """Fail-fast session abort before collection if env points at live backend/data, backend/sessions, or port 8099."""
    backend_dir = Path(__file__).resolve().parents[1]
    live_data_dir = (backend_dir / "data").resolve()
    live_sess_dir = (backend_dir / "sessions").resolve()
    db_url = os.environ.get("DATABASE_URL", "")
    if str(live_data_dir) in db_url:
        pytest.exit(f"Test isolation violation: DATABASE_URL points to live production directory: {db_url}", returncode=2)
    for env_key in ("SESSION_DIR", "DATA_DIR", "TG_DATA_DIR", "RUST_CORE_DATA_DIR"):
        val = os.environ.get(env_key, "").strip()
        if val:
            rp = Path(val).resolve()
            if rp == live_data_dir or live_data_dir in rp.parents or rp == live_sess_dir or live_sess_dir in rp.parents:
                pytest.exit(f"Test isolation violation: {env_key}={rp} points to live production directory!", returncode=2)
    for port_key in ("TG_RUST_CORE_PORT", "RUST_CORE_PORT"):
        if os.environ.get(port_key, "").strip() == "8099":
            pytest.exit(f"Test isolation violation: {port_key}=8099 targets the live Rust core daemon!", returncode=2)
    for url_key in ("TG_RUST_CORE_URL", "RUST_CORE_URL", "RUST_CORE_BASE_URL"):
        url_val = os.environ.get(url_key, "").strip()
        if ":8099" in url_val:
            pytest.exit(f"Test isolation violation: {url_key}={url_val} targets live port 8099!", returncode=2)
    live_rust_token_file = live_data_dir / ".rust_core_token"
    live_rust_token = live_rust_token_file.read_text(encoding="utf-8").strip() if live_rust_token_file.is_file() else ""
    env_rust_token = os.environ.get("TG_RUST_CORE_AUTH_TOKEN", "").strip()
    if live_rust_token and env_rust_token and env_rust_token == live_rust_token:
        pytest.exit("Test isolation violation: TG_RUST_CORE_AUTH_TOKEN matches the live Rust core token!", returncode=2)
    import logging
    root_logger = logging.getLogger()
    for handler in list(root_logger.handlers):
        base_fn = getattr(handler, "baseFilename", None)
        if base_fn:
            try:
                rp = Path(base_fn).resolve()
                if rp == live_data_dir or live_data_dir in rp.parents:
                    root_logger.removeHandler(handler)
                    handler.close()
            except Exception:
                pass


@pytest.fixture(autouse=True)
def _guard_no_prod_file_logger():
    """Ensure no test leaves a FileHandler writing into live backend/data/tg_power_suite.log*."""
    import logging
    backend_dir = Path(__file__).resolve().parents[1]
    live_data_dir = (backend_dir / "data").resolve()
    def _strip():
        root_logger = logging.getLogger()
        for handler in list(root_logger.handlers):
            base_fn = getattr(handler, "baseFilename", None)
            if base_fn:
                try:
                    rp = Path(base_fn).resolve()
                    if rp == live_data_dir or live_data_dir in rp.parents:
                        root_logger.removeHandler(handler)
                        handler.close()
                except Exception:
                    pass
    _strip()
    try:
        yield
    finally:
        _strip()


# swap in a fresh tmp store per test so env mutations never bleed across suites
@pytest.fixture(scope="session", autouse=True)
def _isolate_test_settings_store(tmp_path_factory: pytest.TempPathFactory):
    """Redirect app.config DB_PATH, DATA_DIR, SESSION_DIR, and ENV_FILE into a temporary pytest directory."""
    import app.config as cfg
    import app.auth as auth_mod
    import app.telegram_client as tg_client_mod

    orig_db = getattr(cfg, "DB_PATH", None)
    orig_env = getattr(cfg, "ENV_FILE", None)
    orig_data = getattr(cfg, "DATA_DIR", None)
    orig_sess = getattr(cfg, "SESSION_DIR", None)
    orig_tg_sess_dir = getattr(tg_client_mod, "SESSION_DIR", None)
    orig_tg_sess_path = getattr(tg_client_mod, "SESSION_PATH", None)
    orig_tg_sec_path = getattr(tg_client_mod, "SECONDARY_SESSION_PATH", None)

    tmp_dir: Path = tmp_path_factory.mktemp("tg_suite_test_state")
    sess_dir = tmp_dir / "sessions"
    sess_dir.mkdir(parents=True, exist_ok=True)
    test_db = tmp_dir / "history.db"
    test_env = tmp_dir / ".env"
    test_env.write_text("", encoding="utf-8")

    cfg.DB_PATH = test_db
    cfg.ENV_FILE = test_env
    cfg.DATA_DIR = tmp_dir
    cfg.SESSION_DIR = sess_dir
    cfg.API_ID = 123456
    cfg.API_HASH = "0123456789abcdef0123456789abcdef"
    tg_client_mod.API_ID = 123456
    tg_client_mod.API_HASH = "0123456789abcdef0123456789abcdef"
    tg_client_mod.SESSION_DIR = sess_dir
    tg_client_mod.SESSION_PATH = sess_dir / "tg_suite_user_session"
    tg_client_mod.SECONDARY_SESSION_PATH = sess_dir / "tg_suite_secondary_session"
    cfg.MULTI_TENANT_STREAMING_ENABLED = False
    live_data_dir = (Path(cfg.ROOT_DIR) / "backend" / "data").resolve()
    live_sess_dir = (Path(cfg.ROOT_DIR) / "backend" / "sessions").resolve()
    for label, p in (
        ("cfg.DATA_DIR", Path(cfg.DATA_DIR)),
        ("cfg.DB_PATH", Path(cfg.DB_PATH)),
        ("cfg.SESSION_DIR", Path(cfg.SESSION_DIR)),
        ("tg_client.SESSION_DIR", Path(tg_client_mod.SESSION_DIR)),
        ("tg_client.SESSION_PATH", Path(tg_client_mod.SESSION_PATH)),
    ):
        rp = p.resolve()
        if rp == live_data_dir or live_data_dir in rp.parents or rp == live_sess_dir or live_sess_dir in rp.parents:
            pytest.fail(f"Test isolation violation: {label}={rp} points to live production directory!")
    if "tg_power_suite_v3.db" in os.environ.get("DATABASE_URL", "") and str(live_data_dir) in os.environ.get("DATABASE_URL", ""):
        pytest.fail(f"Test isolation violation: DATABASE_URL points to live DB: {os.environ.get('DATABASE_URL')}")
    os.environ["TG_API_ID"] = "123456"
    os.environ["TG_API_HASH"] = "0123456789abcdef0123456789abcdef"
    os.environ["MULTI_TENANT_STREAMING_ENABLED"] = "false"
    import asyncio
    from app.db.session import init_db
    asyncio.run(init_db())
    try:
        yield
    finally:
        if orig_db is not None:
            cfg.DB_PATH = orig_db
        if orig_env is not None:
            cfg.ENV_FILE = orig_env
        if orig_data is not None:
            cfg.DATA_DIR = orig_data
        if orig_sess is not None:
            cfg.SESSION_DIR = orig_sess
        if orig_tg_sess_dir is not None:
            tg_client_mod.SESSION_DIR = orig_tg_sess_dir
        if orig_tg_sess_path is not None:
            tg_client_mod.SESSION_PATH = orig_tg_sess_path
        if orig_tg_sec_path is not None:
            tg_client_mod.SECONDARY_SESSION_PATH = orig_tg_sec_path
        shutil.rmtree(_PYTEST_ISOLATED_DIR, ignore_errors=True)


@pytest.fixture(autouse=True)
def _restore_runtime_config_defaults():
    """Restore runtime boolean feature flags and env vars mutated inside individual tests."""
    import app.config as cfg
    import app.auth as auth_mod
    import app.telegram_client as tg_client_mod

    prev_turbo = cfg.ENABLE_MULTI_ACCOUNT_TURBO
    prev_adaptive = cfg.ADAPTIVE_MULTI_TURBO_ENABLED
    prev_mt = cfg.MULTI_TENANT_STREAMING_ENABLED
    prev_env_mt = os.environ.get("MULTI_TENANT_STREAMING_ENABLED")
    try:
        yield
    finally:
        cfg.ENABLE_MULTI_ACCOUNT_TURBO = prev_turbo
        cfg.ADAPTIVE_MULTI_TURBO_ENABLED = prev_adaptive
        cfg.MULTI_TENANT_STREAMING_ENABLED = prev_mt
        if prev_env_mt is None:
            os.environ.pop("MULTI_TENANT_STREAMING_ENABLED", None)
        else:
            os.environ["MULTI_TENANT_STREAMING_ENABLED"] = prev_env_mt
        try:
            from app.services.rate_governor import rate_governor
            rate_governor._current_tier_state = None
            rate_governor.configure_for_tier(is_premium=False)
        except Exception:
            pass


@pytest.fixture(autouse=True)
def _reset_telegram_client_manager():
    """Reset TelegramClientManager singleton state between tests to prevent event-loop reuse."""
    import app.telegram_client as tg_client_mod

    mgr = tg_client_mod.TelegramClientManager
    mgr._client = None
    mgr._is_ready = False
    mgr._cached_me = None
    try:
        yield
    finally:
        mgr._client = None
        mgr._is_ready = False
        mgr._cached_me = None
