import asyncio
import logging
import os
import stat
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.main import SensitiveDataFilter
from app.models import UploadStatus
from app.services.folder_watcher import _is_excluded_session_or_secret
from app.services.playback_diagnostics import PlaybackDiagnosticsRecorder
from app.services.queue_manager import QueueManager, UploadItem
from app.services.rate_governor import RateGovernor
from app.services.rust_bridge import RustBridge, RustFloodWaitError
from app.services.stream_engine import StreamEngine
from app.services.sync_migration import create_online_backup, rollback_from_backup
from app.services.uploader import UploadCooldownError


def test_session_exclusions_in_backups_logs_and_diagnostics(tmp_path):
    # 1. FolderWatcher exclusion
    assert _is_excluded_session_or_secret("tg_suite_user_session.session") is True
    assert _is_excluded_session_or_secret("tg_suite_user_session.session-wal") is True
    assert _is_excluded_session_or_secret("tg_suite_user_session.session-shm") is True
    assert _is_excluded_session_or_secret("rust_session_0.db") is True
    assert _is_excluded_session_or_secret("rust_session_tenant_1.db-wal") is True
    assert _is_excluded_session_or_secret("movie.mkv") is False

    # 2. Online backup/rollback refuses session files
    sess_file = tmp_path / "tg_suite_user_session.session"
    sess_file.write_bytes(b"sqlite")
    with pytest.raises(ValueError):
        create_online_backup(sess_file, backup_dir=tmp_path / "backups")

    rust_sess = tmp_path / "rust_session_0.db"
    rust_sess.write_bytes(b"sqlite")
    with pytest.raises(ValueError):
        create_online_backup(rust_sess, backup_dir=tmp_path / "backups")

    with pytest.raises(ValueError):
        rollback_from_backup(tmp_path / "target.db", sess_file)

    # 3. Log sanitization redacts session_string / TG_SESSION_STRING / auth_key
    flt = SensitiveDataFilter()
    rec = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="TG_SESSION_STRING=1BVtsOHoBu_secret_payload session_string='abc123xyz' auth_key=deadbeef",
        args=(),
        exc_info=None,
    )
    assert flt.filter(rec) is True
    assert "1BVtsOHoBu_secret_payload" not in rec.msg
    assert "abc123xyz" not in rec.msg
    assert "deadbeef" not in rec.msg
    assert "[REDACTED]" in rec.msg

    # 4. PlaybackDiagnosticsRecorder strips session fields
    diag = PlaybackDiagnosticsRecorder()
    diag.record(
        chat_id=-100123456,
        message_id=42,
        event_type="chunk_test",
        session_id="play_1",
        session_string="secret_str",
        auth_key="secret_key",
        session_path="/app/sessions/tg_suite_user_session.session",
        rust_session="rust_session_0.db",
        note="/tmp/rust_session_0.db",
        ok_field="preserved",
    )
    inc = diag.capture_incident("test", chat_id=-100123456, message_id=42, session_id="play_1")
    assert inc is not None
    ev = inc["events"][0]
    for forbidden in ("session_string", "auth_key", "session_path", "rust_session", "note"):
        assert forbidden not in ev
    assert ev["ok_field"] == "preserved"


@pytest.mark.asyncio
async def test_queue_manager_cooldown_pauses_affected_and_allows_other_work(tmp_path):
    qm = QueueManager(max_concurrent=1)
    f1 = tmp_path / "a.bin"
    f2 = tmp_path / "b.bin"
    f1.write_bytes(b"1234")
    f2.write_bytes(b"5678")

    item1 = UploadItem("t1", f1, "a.bin", "me", is_temp_file=True)
    item2 = UploadItem("t2", f2, "b.bin", "me", is_temp_file=False)

    completed = []

    async def fake_process(item, client=None):
        if item.id == "t1":
            raise UploadCooldownError(30.0, client=client, reason="FloodWait 30s")
        completed.append(item.id)
        item.status = UploadStatus.COMPLETED

    qm.start_workers()
    try:
        with patch.object(qm, "_resolve_client_for_item", new=AsyncMock(return_value=object())), \
             patch.object(qm, "_process_upload", side_effect=fake_process), \
             patch("app.services.rate_governor.rate_governor.is_client_cooling_down", return_value=False):
            await qm.add_task(item1)
            await qm.add_task(item2)
            for _ in range(40):
                if "t2" in completed and item1.status == UploadStatus.SCHEDULED:
                    break
                await asyncio.sleep(0.05)

        assert item1.status == UploadStatus.SCHEDULED
        assert item1.cooldown_until is not None and item1.cooldown_until > time.time()
        assert item1.scheduled_at == item1.cooldown_until
        assert f1.exists(), "Temp file must NOT be deleted when rescheduled for cooldown"
        assert "t2" in completed, "Other eligible work must continue while t1 is cooling down"

        # Manual start/resume must NOT bypass active cooldown
        assert await qm.start_task_now("t1") is False
        assert item1.status == UploadStatus.SCHEDULED
        item1.status = UploadStatus.PAUSED
        assert qm.resume_task("t1") is False
        assert item1.status == UploadStatus.SCHEDULED
    finally:
        await qm.stop_workers()


@pytest.mark.asyncio
async def test_rust_flood_wait_does_not_bypass_via_telethon_fallback():
    bridge = RustBridge(base_url="http://127.0.0.1:8099")
    mock_resp = MagicMock()
    mock_resp.status_code = 429
    mock_resp.text = "FLOOD_WAIT_12: FloodWait(Some(12))"

    mock_client = MagicMock()
    mock_client.post = AsyncMock(return_value=mock_resp)
    with patch.object(bridge, "_get_client", return_value=mock_client):
        with pytest.raises(RustFloodWaitError) as exc_info:
            await bridge.stream_chunk(
                dc_id=4,
                doc_id=100,
                access_hash=200,
                file_reference=b"\x01\x02",
                offset=0,
                limit=512 * 1024,
                account_idx=0,
            )
    assert exc_info.value.seconds == 12
    assert bridge._is_account_circuit_open("default", 0) is True
