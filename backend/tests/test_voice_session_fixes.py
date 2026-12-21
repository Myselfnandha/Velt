import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def test_app_settings_persistence_across_restart_simulations(tmp_path, monkeypatch):
    """Verify Multi-Account Turbo and all other RAM/.env-only settings persist in SQLite DB."""
    import app.config as cfg
    from app.services.app_settings_store import get_all_settings, get_setting, set_setting
    from app.services.folder_watcher import FolderWatcherDaemon
    from app.services.queue_manager import QueueManager
    from app.services.speed_limiter import SpeedLimiter
    from app.services.stream_saver import StreamSaverService
    from app.telegram.turbo_pool import TurboMode, TurboPoolManager

    test_db = tmp_path / "test_history.db"
    test_env = tmp_path / ".env"
    test_env.write_text("", encoding="utf-8")
    test_sessions = tmp_path / "sessions"
    test_sessions.mkdir(parents=True, exist_ok=True)
    test_lib = tmp_path / "library"

    monkeypatch.setattr(cfg, "DB_PATH", test_db)
    monkeypatch.setattr(cfg, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(cfg, "BACKEND_DIR", tmp_path)
    monkeypatch.setattr(cfg, "ENV_FILE", test_env)
    monkeypatch.setattr(cfg, "SESSION_FILE_PATH", test_sessions / "primary_sess")
    monkeypatch.setattr(cfg, "SESSION_FILE_PATH_2", test_sessions / "secondary_sess")
    monkeypatch.setenv("TG_LIBRARY_DIR", str(test_lib))

    # 1. Multi-account Turbo toggle persists in DB and survives runtime reset
    cfg.set_multi_account_turbo(False)
    assert cfg.ENABLE_MULTI_ACCOUNT_TURBO is False
    assert get_setting("ENABLE_MULTI_ACCOUNT_TURBO") is False
    # Simulate process restart with stale default global and wiped .env
    cfg.ENABLE_MULTI_ACCOUNT_TURBO = True
    test_env.write_text("", encoding="utf-8")
    cfg.hydrate_config_from_db()
    assert cfg.ENABLE_MULTI_ACCOUNT_TURBO is False

    cfg.set_multi_account_turbo(True)
    assert get_setting("ENABLE_MULTI_ACCOUNT_TURBO") is True

    # 2. Relay channel ID persists in DB and hydrates across restart
    cfg.update_relay_channel_id_in_env(-10099887766)
    cfg.STREAMING_RELAY_CHANNEL_ID = 0
    cfg.hydrate_config_from_db()
    assert cfg.STREAMING_RELAY_CHANNEL_ID == -10099887766

    # 3. Secondary StringSession persists to SQLite .session file (0600) while excluded from .env
    from telethon.crypto import AuthKey
    from telethon.sessions import SQLiteSession, StringSession

    fake_str_sess = StringSession()
    fake_str_sess.set_dc(5, "91.108.56.130", 443)
    fake_str_sess.auth_key = AuthKey(os.urandom(256))
    saved_session_str = fake_str_sess.save()

    cfg.update_secondary_session_string_in_env(saved_session_str, persist=True)
    assert "TG_SESSION_STRING_2" not in test_env.read_text(encoding="utf-8")
    sec_file = (test_sessions / "secondary_sess.session")
    assert sec_file.exists()
    assert (sec_file.stat().st_mode & 0o777) == 0o600
    reloaded = SQLiteSession(str(test_sessions / "secondary_sess"))
    try:
        assert reloaded.dc_id == 5
        assert reloaded.auth_key.key == fake_str_sess.auth_key.key
    finally:
        reloaded.close()

    # 4. StreamSaverService persists offline_saver toggle across restarts
    saver1 = StreamSaverService()
    saver1.set_enabled(True)
    saver2 = StreamSaverService()
    assert saver2.is_enabled is True
    saver2.set_enabled(False)
    assert StreamSaverService().is_enabled is False

    # 5. SpeedLimiter persists MB/s limit across restarts when load_persisted=True
    limiter1 = SpeedLimiter(limit_mb_s=0.0, load_persisted=True)
    limiter1.set_limit(14.5)
    limiter2 = SpeedLimiter(limit_mb_s=0.0, load_persisted=True)
    assert limiter2.limit_mb_s == 14.5

    # 6. Upload Night Mode persists across QueueManager restart
    qm1 = QueueManager()
    qm1.set_night_mode(True, "02:15", "05:45")
    qm2 = QueueManager()
    assert qm2.get_night_mode()["enabled"] is True
    assert qm2.get_night_mode()["start_time"] == "02:15"
    assert qm2.get_night_mode()["end_time"] == "05:45"

    # 7. FolderWatcherDaemon config persists across restarts
    watch_dir = Path(tempfile.mkdtemp(prefix="tg_sync_watch_", dir="/tmp"))
    try:
        fw1 = FolderWatcherDaemon()
        fw1.update_config(enabled=False, watch_dir=str(watch_dir), target_chat="-100777", delete_after_upload=True)
        fw2 = FolderWatcherDaemon()
        st = fw2.get_status()
        assert st["target_chat"] == "-100777"
        assert st["delete_after_upload"] is True
        assert Path(st["watch_dir"]).resolve() == watch_dir.resolve()
    finally:
        shutil.rmtree(watch_dir, ignore_errors=True)

    # 8. v3 UserTurboPool.mode persists across TurboPoolManager restart
    uid = uuid.uuid4()
    async def _check_turbo_pool():
        mgr1 = TurboPoolManager()
        mode = await mgr1.set_user_mode(uid, "maximum")
        assert mode == "maximum"
        mgr2 = TurboPoolManager()
        pool2 = await mgr2.get_pool(uid)
        assert pool2.mode == TurboMode.MAXIMUM

    asyncio.run(_check_turbo_pool())

    # 9. Batch settings persistence check
    set_setting("TARGET_CHANNELS", "-100111,-100222")
    all_db = get_all_settings()
    assert all_db["TARGET_CHANNELS"] == "-100111,-100222"


@pytest.mark.asyncio
async def test_duration_extraction_and_catalog_hydration(tmp_path):
    """Verify real ffprobe duration extraction for MKV/MP4 headers and CinemaCatalog preservation."""
    from telethon.tl.types import DocumentAttributeFilename
    from app.services.cinema_catalog import CinemaCatalog
    from app.services.thumbnail import parse_mp4_mvhd_duration, probe_video_metadata_async

    mkv_path = tmp_path / "sample_movie.mkv"
    mp4_tail_path = tmp_path / "sample_tail.mp4"

    # Synthesize a real 3s MKV (no faststart needed, MKV Info atom at front)
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=320x240:r=10",
            "-t", "3", "-c:v", "libx264", str(mkv_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    # Synthesize a real 4s MP4 with default moov atom at end of file
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=10",
            "-t", "4", "-c:v", "libx264", str(mp4_tail_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # Full file probe
    dur_full, w_full, h_full = await probe_video_metadata_async(file_path=mkv_path)
    assert dur_full == 3
    assert w_full == 320
    assert h_full == 240

    # Header slice probe (MKV first 256 KB)
    mkv_bytes = mkv_path.read_bytes()
    dur_hdr, _, _ = await probe_video_metadata_async(header_bytes=mkv_bytes[:262144])
    assert dur_hdr == 3

    # Non-faststart MP4 tail moov/mvhd fallback
    tail_dur = parse_mp4_mvhd_duration(mp4_tail_path.read_bytes()[-262144:])
    assert tail_dur == 4

    # parse_video_message rejects image/jpeg documents and parses MKV documents with duration 0
    catalog = CinemaCatalog()
    img_msg = SimpleNamespace(
        id=101,
        video=None,
        date=None,
        media=SimpleNamespace(document=SimpleNamespace(attributes=[DocumentAttributeFilename("poster.jpg")])),
        file=SimpleNamespace(name="poster.jpg", mime_type="image/jpeg", size=12000),
    )
    assert catalog.parse_video_message(img_msg, -1001) is None

    mkv_msg = SimpleNamespace(
        id=102,
        video=None,
        date=None,
        media=SimpleNamespace(
            document=SimpleNamespace(
                size=len(mkv_bytes),
                attributes=[DocumentAttributeFilename("Sample.2026.1080p.mkv")],
            )
        ),
        file=SimpleNamespace(name="Sample.2026.1080p.mkv", mime_type="video/x-matroska", size=len(mkv_bytes)),
    )
    parsed = catalog.parse_video_message(mkv_msg, -1001)
    assert parsed is not None
    assert parsed["duration"] == 0

    # Hydrate missing duration from mocked Telegram chunk download
    class FakeClient:
        async def iter_download(self, doc, offset=0, limit=262144, request_size=262144):
            yield mkv_bytes[:limit]

    catalog._message_cache[(id(FakeClient), -1001, 102)] = (mkv_msg, 9e9)
    fake_client = FakeClient()
    catalog._message_cache[(id(fake_client), -1001, 102)] = (mkv_msg, 9e9)

    async def _noop_save(*args, **kwargs):
        return None

    async def _noop_db(*args, **kwargs):
        return None

    with patch("app.services.cinema_catalog.save_cinema_cached_videos_db", side_effect=_noop_save), \
         patch("app.services.cinema_catalog.get_cinema_cached_videos_db", side_effect=_noop_db):
        catalog._videos_cache["-1001_0"] = {
            "data": {"chat_id": "-1001", "count": 1, "videos": [parsed]},
            "timestamp": 9e9,
        }
        await catalog._hydrate_missing_durations(
            fake_client,
            -1001,
            "-1001",
            ["-1001"],
            [parsed],
        )

    assert catalog._videos_cache["-1001_0"]["data"]["videos"][0]["duration"] == 3


@pytest.mark.asyncio
async def test_multi_account_duplicate_rejection_and_add_account_slots(tmp_path, monkeypatch):
    """Verify duplicate Telegram account logins are rejected and extra Turbo slots 3..5 persist cleanly."""
    from fastapi.testclient import TestClient
    from telethon.crypto import AuthKey
    from telethon.sessions import StringSession
    import app.config as cfg
    import app.telegram_client as tg_mod
    from app.main import app
    from app.telegram_client import DuplicateAccountError, TelegramClientManager, sender_pool

    test_db = tmp_path / "multi_acc.db"
    test_sessions = tmp_path / "sessions"
    test_sessions.mkdir(parents=True, exist_ok=True)
    test_env = tmp_path / ".env"
    test_env.write_text("", encoding="utf-8")

    monkeypatch.setattr(cfg, "DB_PATH", test_db)
    monkeypatch.setattr(cfg, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(cfg, "BACKEND_DIR", tmp_path)
    monkeypatch.setattr(cfg, "ENV_FILE", test_env)
    monkeypatch.setattr(cfg, "SESSION_DIR", test_sessions)
    monkeypatch.setattr(cfg, "SESSION_FILE_PATH", test_sessions / "primary_sess")
    monkeypatch.setattr(cfg, "SESSION_FILE_PATH_2", test_sessions / "secondary_sess")
    monkeypatch.setattr(tg_mod, "SESSION_DIR", test_sessions)
    monkeypatch.setattr(tg_mod, "SESSION_FILE_PATH", test_sessions / "primary_sess")
    monkeypatch.setattr(tg_mod, "SESSION_FILE_PATH_2", test_sessions / "secondary_sess")
    monkeypatch.setattr(tg_mod, "API_ID", 123456)
    monkeypatch.setattr(tg_mod, "API_HASH", "0123456789abcdef0123456789abcdef")

    def _make_str_session() -> str:
        s = StringSession()
        s.set_dc(5, "91.108.56.130", 443)
        s.auth_key = AuthKey(os.urandom(256))
        return s.save()

    s_str_1 = _make_str_session()
    s_str_2 = _make_str_session()
    s_str_3 = _make_str_session()

    session_identity_map = {
        s_str_1: SimpleNamespace(id=1001, first_name="Primary", last_name="", username="primary_u", phone="911111111111", bot=False, premium=False),
        s_str_2: SimpleNamespace(id=2002, first_name="Second", last_name="", username="second_u", phone="912222222222", bot=False, premium=False),
        s_str_3: SimpleNamespace(id=3003, first_name="Third", last_name="", username="third_u", phone="913333333333", bot=False, premium=True),
    }

    class FakeTelethonClient:
        def __init__(self, session, *args, **kwargs):
            self.session = session
            self._connected = False
            if isinstance(session, StringSession):
                self._token = session.save()
            else:
                self._token = None

        def is_connected(self):
            return self._connected

        async def connect(self):
            self._connected = True

        async def disconnect(self):
            self._connected = False

        async def is_user_authorized(self):
            return True

        def on(self, *args, **kwargs):
            return lambda fn: fn

        async def log_out(self):
            return True

        async def get_me(self):
            if self._token in session_identity_map:
                return session_identity_map[self._token]
            return session_identity_map[s_str_1]

    orig_state = (
        TelegramClientManager._client,
        TelegramClientManager._secondary_client,
        TelegramClientManager._secondary_auth_client,
        TelegramClientManager._turbo_auth_client,
        TelegramClientManager._turbo_auth_slot,
        TelegramClientManager._is_ready,
        TelegramClientManager._is_secondary_ready,
        TelegramClientManager._cached_me,
        TelegramClientManager._cached_secondary_me,
        dict(TelegramClientManager._extra_clients),
        dict(TelegramClientManager._cached_extra_me),
    )

    try:
        TelegramClientManager._extra_clients.clear()
        TelegramClientManager._cached_extra_me.clear()

        p_client = FakeTelethonClient(StringSession(s_str_1))
        await p_client.connect()
        p_client._turbo_slot = 1

        sec_client = FakeTelethonClient(StringSession(s_str_2))
        await sec_client.connect()
        sec_client._is_secondary_client = True
        sec_client._turbo_slot = 2

        TelegramClientManager._client = p_client
        TelegramClientManager._is_ready = True
        TelegramClientManager._cached_me = TelegramClientManager._format_tg_profile(session_identity_map[s_str_1])
        TelegramClientManager._secondary_client = sec_client
        TelegramClientManager._is_secondary_ready = True
        TelegramClientManager._cached_secondary_me = TelegramClientManager._format_tg_profile(session_identity_map[s_str_2])

        with patch.object(tg_mod, "TelegramClient", FakeTelethonClient), \
             patch.object(TelegramClientManager, "is_authorized", return_value=True), \
             patch.object(TelegramClientManager, "is_secondary_authorized", return_value=True):

            # 1. Attempting to import Primary's account into Add-Account workflow raises DuplicateAccountError
            with pytest.raises(DuplicateAccountError, match="Primary Account"):
                await TelegramClientManager.import_add_turbo_session_string(s_str_1)

            # 2. HTTP endpoint rejects duplicate Secondary account with 409 Conflict
            client = TestClient(app)
            dup_resp = client.post("/api/auth/turbo/accounts/add/session-string", json={"session_string": s_str_2})
            assert dup_resp.status_code == 409
            assert "already logged in" in dup_resp.json()["detail"]

            # 3. Importing genuine 3rd account succeeds and assigns Slot #3
            ok_resp = client.post("/api/auth/turbo/accounts/add/session-string", json={"session_string": s_str_3})
            assert ok_resp.status_code == 200
            body = ok_resp.json()
            assert body["status"] == "authorized"
            assert body["slot"] == 3
            assert body["user"]["id"] == 3003
            assert (test_sessions / "tg_suite_turbo_3.session").exists()

            # 4. Status endpoint lists both Slot 2 and Slot 3
            st_resp = client.get("/api/auth/secondary/status")
            assert st_resp.status_code == 200
            st_data = st_resp.json()
            assert [a["slot"] for a in st_data["accounts"]] == [2, 3]
            assert st_data["total_logged_in"] == 3

            # 5. Importing 3rd account AGAIN into slot 4 is rejected with 409 Conflict
            dup3_resp = client.post("/api/auth/turbo/accounts/add/session-string", json={"session_string": s_str_3})
            assert dup3_resp.status_code == 409
            assert "Turbo Account #3" in dup3_resp.json()["detail"]

            # 6. SenderPool isolates DC keys cleanly across slots 1, 2, 3
            slot3_client = TelegramClientManager._extra_clients[3]
            assert sender_pool._get_key(p_client, 5) == 5
            assert sender_pool._get_key(sec_client, 5) == "sec_5"
            assert sender_pool._get_key(slot3_client, 5) == "sec3_5"

            # 7. Active streaming clients include all 3 distinct accounts
            active_streamers = await TelegramClientManager.get_active_streaming_clients()
            assert len(active_streamers) == 3

            # 8. Removing slot #3 deletes its session file and updates status
            del_resp = client.post("/api/auth/turbo/accounts/3/logout")
            assert del_resp.status_code == 200
            assert not (test_sessions / "tg_suite_turbo_3.session").exists()
    finally:
        (
            TelegramClientManager._client,
            TelegramClientManager._secondary_client,
            TelegramClientManager._secondary_auth_client,
            TelegramClientManager._turbo_auth_client,
            TelegramClientManager._turbo_auth_slot,
            TelegramClientManager._is_ready,
            TelegramClientManager._is_secondary_ready,
            TelegramClientManager._cached_me,
            TelegramClientManager._cached_secondary_me,
            orig_extra,
            orig_extra_me,
        ) = orig_state
        TelegramClientManager._extra_clients.clear()
        TelegramClientManager._extra_clients.update(orig_extra)
        TelegramClientManager._cached_extra_me.clear()
        TelegramClientManager._cached_extra_me.update(orig_extra_me)


@pytest.mark.asyncio
async def test_3_account_cap_first_is_primary_and_env_purge(tmp_path, monkeypatch):
    """
    Verify:
    1) migrate_and_purge_env_sessions strips plaintext TG_SESSION_STRING* from .env files.
    2) When no account is logged in, the 1st Add-Account login promotes to Primary (Slot 1).
    3) Next 2 logins assign Slots 2 and 3; duplicate account returns 409; 4th distinct account returns 400 (cap=3).
    4) Logout cleanly deletes SQLite session + WAL/journal sidecars and purges .env.
    """
    from fastapi.testclient import TestClient
    from telethon.crypto import AuthKey
    from telethon.sessions import StringSession
    import app.config as cfg
    import app.telegram_client as tg_mod
    from app.main import app
    from app.telegram_client import MAX_TURBO_ACCOUNTS, TelegramClientManager

    assert MAX_TURBO_ACCOUNTS == 3

    test_db = tmp_path / "cap3.db"
    test_sessions = tmp_path / "sessions"
    test_sessions.mkdir(parents=True, exist_ok=True)
    test_env = tmp_path / ".env"
    test_env.write_text("HOST=127.0.0.1\nTG_SESSION_STRING=stale_token_to_purge\nTG_SESSION_STRING_2=stale_sec\n", encoding="utf-8")

    monkeypatch.setenv("TG_TEST_MODE", "1")
    monkeypatch.setenv("TG_SESSION_STRING", "")
    monkeypatch.setenv("TG_SESSION_STRING_2", "")
    monkeypatch.setenv("SESSION_STRING", "")
    monkeypatch.setenv("SESSION_STRING_2", "")
    monkeypatch.setattr(cfg, "DB_PATH", test_db)
    monkeypatch.setattr(cfg, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(cfg, "BACKEND_DIR", tmp_path)
    monkeypatch.setattr(cfg, "ENV_FILE", test_env)
    monkeypatch.setattr(cfg, "SESSION_DIR", test_sessions)
    monkeypatch.setattr(cfg, "SESSION_FILE_PATH", test_sessions / "primary_sess")
    monkeypatch.setattr(cfg, "SESSION_FILE_PATH_2", test_sessions / "secondary_sess")
    monkeypatch.setattr(cfg, "SESSION_STRING", "")
    monkeypatch.setattr(cfg, "SESSION_STRING_2", "")
    monkeypatch.setattr(tg_mod, "SESSION_DIR", test_sessions)
    monkeypatch.setattr(tg_mod, "SESSION_FILE_PATH", test_sessions / "primary_sess")
    monkeypatch.setattr(tg_mod, "SESSION_FILE_PATH_2", test_sessions / "secondary_sess")
    monkeypatch.setattr(tg_mod, "SESSION_STRING", "")
    monkeypatch.setattr(tg_mod, "SESSION_STRING_2", "")
    monkeypatch.setattr(tg_mod, "API_ID", 123456)
    monkeypatch.setattr(tg_mod, "API_HASH", "0123456789abcdef0123456789abcdef")

    cfg.migrate_and_purge_env_sessions()
    purged_env = test_env.read_text(encoding="utf-8")
    assert "TG_SESSION_STRING" not in purged_env
    assert "HOST=127.0.0.1" in purged_env

    def _make_str() -> str:
        s = StringSession()
        s.set_dc(5, "91.108.56.130", 443)
        s.auth_key = AuthKey(os.urandom(256))
        return s.save()

    s1, s2, s3, s4 = _make_str(), _make_str(), _make_str(), _make_str()
    users = {
        s1: SimpleNamespace(id=5001, first_name="First", last_name="", username="first_u", phone="911111111111", bot=False, premium=False),
        s2: SimpleNamespace(id=5002, first_name="Second", last_name="", username="second_u", phone="912222222222", bot=False, premium=True),
        s3: SimpleNamespace(id=5003, first_name="Third", last_name="", username="third_u", phone="913333333333", bot=False, premium=False),
        s4: SimpleNamespace(id=5004, first_name="Fourth", last_name="", username="fourth_u", phone="914444444444", bot=False, premium=False),
    }

    class FakeClient:
        def __init__(self, session, *args, **kwargs):
            self.session = session
            self._connected = False
            self._token = session.save() if isinstance(session, StringSession) else None

        def is_connected(self):
            return self._connected

        async def connect(self):
            self._connected = True

        async def disconnect(self):
            self._connected = False

        async def is_user_authorized(self):
            return True

        def on(self, *args, **kwargs):
            return lambda fn: fn

        async def log_out(self):
            return True

        async def get_me(self):
            return users[self._token]

    orig_state = (
        TelegramClientManager._client,
        TelegramClientManager._secondary_client,
        TelegramClientManager._secondary_auth_client,
        TelegramClientManager._turbo_auth_client,
        TelegramClientManager._turbo_auth_slot,
        TelegramClientManager._is_ready,
        TelegramClientManager._is_secondary_ready,
        TelegramClientManager._cached_me,
        TelegramClientManager._cached_secondary_me,
        dict(TelegramClientManager._extra_clients),
        dict(TelegramClientManager._cached_extra_me),
    )

    try:
        TelegramClientManager._client = None
        TelegramClientManager._secondary_client = None
        TelegramClientManager._secondary_auth_client = None
        TelegramClientManager._turbo_auth_client = None
        TelegramClientManager._turbo_auth_slot = None
        TelegramClientManager._is_ready = False
        TelegramClientManager._is_secondary_ready = False
        TelegramClientManager._cached_me = None
        TelegramClientManager._cached_secondary_me = None
        TelegramClientManager._extra_clients.clear()
        TelegramClientManager._cached_extra_me.clear()

        with patch.object(tg_mod, "TelegramClient", FakeClient):
            client = TestClient(app)

            # 1st login promotes automatically to Primary (Slot 1)
            r1 = client.post("/api/auth/turbo/accounts/add/session-string", json={"session_string": s1})
            assert r1.status_code == 200
            assert r1.json()["slot"] == 1
            assert r1.json()["user"]["id"] == 5001
            assert (test_sessions / "primary_sess.session").exists()

            # 2nd & 3rd logins go to Slots 2 and 3
            r2 = client.post("/api/auth/turbo/accounts/add/session-string", json={"session_string": s2})
            assert r2.status_code == 200
            assert r2.json()["slot"] == 2

            r3 = client.post("/api/auth/turbo/accounts/add/session-string", json={"session_string": s3})
            assert r3.status_code == 200
            assert r3.json()["slot"] == 3

            st = client.get("/api/auth/secondary/status").json()
            assert st["primary_authenticated"] is True
            assert st["total_logged_in"] == 3
            assert st["max_extra_accounts"] == 2

            # Duplicate rejected with 409 Conflict even at capacity
            r_dup = client.post("/api/auth/turbo/accounts/add/session-string", json={"session_string": s2})
            assert r_dup.status_code == 409

            # 4th distinct account rejected by 3-account hard limit
            r4 = client.post("/api/auth/turbo/accounts/add/session-string", json={"session_string": s4})
            assert r4.status_code == 400
            assert "Maximum limit of 3" in r4.json()["detail"]

            # Primary logout removes session + WAL/journal sidecars cleanly
            (test_sessions / "primary_sess.session-wal").write_bytes(b"wal")
            (test_sessions / "primary_sess.session-journal").write_bytes(b"jrnl")
            out = client.post("/api/auth/logout")
            assert out.status_code == 200
            assert not (test_sessions / "primary_sess.session").exists()
            assert not (test_sessions / "primary_sess.session-wal").exists()
            assert not (test_sessions / "primary_sess.session-journal").exists()
    finally:
        (
            TelegramClientManager._client,
            TelegramClientManager._secondary_client,
            TelegramClientManager._secondary_auth_client,
            TelegramClientManager._turbo_auth_client,
            TelegramClientManager._turbo_auth_slot,
            TelegramClientManager._is_ready,
            TelegramClientManager._is_secondary_ready,
            TelegramClientManager._cached_me,
            TelegramClientManager._cached_secondary_me,
            orig_extra,
            orig_extra_me,
        ) = orig_state
        TelegramClientManager._extra_clients.clear()
        TelegramClientManager._extra_clients.update(orig_extra)
        TelegramClientManager._cached_extra_me.clear()
        TelegramClientManager._cached_extra_me.update(orig_extra_me)


@pytest.mark.asyncio
async def test_qr_2fa_prefetch_srp_and_expired_session_recovery(tmp_path, monkeypatch):
    """
    Verify QR->2FA pre-fetches account.GetPasswordRequest immediately on SessionPasswordNeededError,
    retries SrpIdInvalidError cleanly, and converts AuthKeyUnregisteredError into HTTP 410 expiry recovery.
    """
    from fastapi.testclient import TestClient
    from telethon import functions, errors
    from telethon.crypto import AuthKey
    from telethon.sessions import StringSession
    from telethon.tl import types as tl_types
    import app.config as cfg
    import app.telegram_client as tg_mod
    from app.main import app
    from app.telegram_client import TelegramClientManager

    test_db = tmp_path / "qr_2fa.db"
    test_sessions = tmp_path / "sessions"
    test_sessions.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("TG_TEST_MODE", "1")
    monkeypatch.setenv("TG_SESSION_STRING", "")
    monkeypatch.setenv("TG_SESSION_STRING_2", "")
    monkeypatch.setenv("SESSION_STRING", "")
    monkeypatch.setenv("SESSION_STRING_2", "")
    monkeypatch.setattr(cfg, "DB_PATH", test_db)
    monkeypatch.setattr(cfg, "SESSION_DIR", test_sessions)
    monkeypatch.setattr(cfg, "SESSION_FILE_PATH", test_sessions / "primary_qr")
    monkeypatch.setattr(cfg, "SESSION_FILE_PATH_2", test_sessions / "secondary_qr")
    monkeypatch.setattr(cfg, "SESSION_STRING", "")
    monkeypatch.setattr(cfg, "SESSION_STRING_2", "")
    monkeypatch.setattr(tg_mod, "SESSION_DIR", test_sessions)
    monkeypatch.setattr(tg_mod, "SESSION_FILE_PATH", test_sessions / "primary_qr")
    monkeypatch.setattr(tg_mod, "SESSION_FILE_PATH_2", test_sessions / "secondary_qr")
    monkeypatch.setattr(tg_mod, "SESSION_STRING", "")
    monkeypatch.setattr(tg_mod, "SESSION_STRING_2", "")
    monkeypatch.setattr(tg_mod, "API_ID", 123456)
    monkeypatch.setattr(tg_mod, "API_HASH", "0123456789abcdef0123456789abcdef")

    fake_algo = tl_types.PasswordKdfAlgoSHA256SHA256PBKDF2HMACSHA512iter100000SHA256ModPow(
        salt1=b"1234",
        salt2=b"5678",
        g=3,
        p=b"\x01" * 256,
    )
    fake_pwd = SimpleNamespace(current_algo=fake_algo, hint="my-pet", srp_id=99, srp_B=b"\x02" * 256)
    fake_user = SimpleNamespace(id=777, first_name="TwoFA", last_name="", username="twofa_u", phone="919876543210", bot=False, premium=False)

    calls = []

    class FakeSrpClient:
        def __init__(self):
            s = StringSession()
            s.set_dc(5, "91.108.56.130", 443)
            s.auth_key = AuthKey(os.urandom(256))
            self.session = s
            self._connected = True
            self._pending_2fa_pwd = None
            self.fail_first_srp = True
            self.raise_revoked = False

        def is_connected(self):
            return self._connected

        async def connect(self):
            self._connected = True

        async def disconnect(self):
            self._connected = False

        async def is_user_authorized(self):
            return not self.raise_revoked

        async def get_me(self):
            calls.append("get_me")
            return fake_user

        async def _on_login(self, user):
            calls.append("_on_login")
            return user

        async def __call__(self, req):
            if isinstance(req, functions.account.GetPasswordRequest):
                calls.append("GetPasswordRequest")
                if self.raise_revoked:
                    raise errors.AuthKeyUnregisteredError(request=req)
                return fake_pwd
            if isinstance(req, functions.auth.CheckPasswordRequest):
                calls.append("CheckPasswordRequest")
                if self.fail_first_srp:
                    self.fail_first_srp = False
                    raise errors.SrpIdInvalidError(request=req)
                return SimpleNamespace(user=fake_user)
            raise AssertionError(f"Unexpected RPC: {req}")

    class FakeQr:
        async def wait(self):
            raise errors.SessionPasswordNeededError(request=None)

    orig_client = TelegramClientManager._client
    orig_ready = TelegramClientManager._is_ready
    orig_me = TelegramClientManager._cached_me
    orig_status = dict(TelegramClientManager._qr_status)

    try:
        client_mock = FakeSrpClient()
        TelegramClientManager._client = client_mock
        TelegramClientManager._is_ready = False
        TelegramClientManager._cached_me = None

        await TelegramClientManager._wait_qr_login(FakeQr(), client_mock)
        assert TelegramClientManager._qr_status["status"] == "2fa_required"
        assert TelegramClientManager._qr_status["hint"] == "my-pet"
        assert client_mock._pending_2fa_pwd is fake_pwd

        with patch.object(tg_mod.tg_password, "compute_check", return_value=tl_types.InputCheckPasswordSRP(srp_id=99, A=b"a", M1=b"m")):
            res = await TelegramClientManager.sign_in_with_2fa("secret-pw")

        assert res["status"] == "authorized"
        assert res["authenticated"] is True
        assert (test_sessions / "primary_qr.session").exists()
        # Verified SRP path skips premature get_me() before CheckPasswordRequest & retries SrpIdInvalidError once
        check_idx = calls.index("CheckPasswordRequest")
        assert "get_me" not in calls[:check_idx]
        assert calls.count("CheckPasswordRequest") == 2
        assert "_on_login" in calls

        # Expired / AuthKeyUnregisteredError returns 410 cleanly without trapping UI
        revoked_mock = FakeSrpClient()
        revoked_mock.raise_revoked = True
        TelegramClientManager._client = revoked_mock
        TelegramClientManager._is_ready = False
        http_client = TestClient(app)
        resp = http_client.post("/api/auth/2fa", json={"password": "any"})
        assert resp.status_code == 410
        assert "expired" in resp.json()["detail"].lower()
        assert TelegramClientManager._client is None
    finally:
        TelegramClientManager._client = orig_client
        TelegramClientManager._is_ready = orig_ready
        TelegramClientManager._cached_me = orig_me
        TelegramClientManager._qr_status = orig_status
