import email.utils
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routes.proxy_streaming import parse_http_range
from app.services.playback_grants import PlaybackGrantService
from app.services.vlc_playback import PlaybackGrantStore


def test_playback_grant_service_durable_revocation_across_restart(tmp_path):
    db_file = tmp_path / "grants_test.db"
    svc1 = PlaybackGrantService(default_ttl_seconds=3600, db_path=db_file)
    uid = uuid.uuid4()
    other_uid = uuid.uuid4()

    tok = svc1.issue_grant(uid, "-100123456", 42, operation="stream")
    verified = svc1.verify_grant(tok, "-100123456", 42, operation="stream")
    assert verified is not None
    assert svc1.revoke_grant(other_uid, verified.grant_id) is False
    assert svc1.revoke_grant(uid, verified.grant_id) is True

    # Simulate fresh process restart reading same DB
    svc2 = PlaybackGrantService(default_ttl_seconds=3600, db_path=db_file)
    assert svc2.verify_grant(tok, "-100123456", 42, operation="stream") is None


def test_playback_grant_service_fails_closed_when_db_unavailable(tmp_path):
    bad_path = tmp_path / "not_a_dir"
    bad_path.write_text("corrupt", encoding="utf-8")
    svc = PlaybackGrantService(default_ttl_seconds=3600, db_path=bad_path / "sub.db")
    uid = uuid.uuid4()
    tok = svc.issue_grant(uid, "-100123456", 42, operation="stream")
    assert svc.verify_grant(tok, "-100123456", 42, operation="stream") is None


def test_vlc_playback_store_rejects_tenant_token_when_expected_tid_empty(tmp_path):
    store = PlaybackGrantStore(secret=b"test-secret-key", persistence_file=tmp_path / "rev.json")
    tok = store.issue("-100999", 10, tenant_id="tenant-a")
    assert store.verify(tok, "-100999", 10, tenant_id="tenant-a") is not None
    assert store.verify(tok, "-100999", 10, tenant_id=None) is None
    assert store.verify(tok, "-100999", 10, tenant_id="") is None


def test_parse_http_range_empty_file_and_case_insensitive():
    start, end, status, resp = parse_http_range(None, 0)
    assert resp is None
    assert status == 200
    assert (end - start + 1) == 0

    _, _, status_r, resp_r = parse_http_range("bytes=0-0", 0)
    assert status_r == 416
    assert resp_r is not None
    assert resp_r.headers["Content-Range"] == "bytes */0"

    s2, e2, st2, r2 = parse_http_range("Bytes=10-19", 100)
    assert r2 is None
    assert (s2, e2, st2) == (10, 19, 206)


def test_proxy_dl_empty_file_and_if_range_http_date():
    from telethon.tl.types import Document
    fake_client = MagicMock()
    fake_client.is_connected.return_value = True
    fake_client.is_user_authorized = AsyncMock(return_value=True)
    fake_doc_empty = Document(
        id=1, access_hash=2, file_reference=b"ref", date=datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc),
        mime_type="application/octet-stream", size=0, dc_id=5, thumbs=None, video_thumbs=None, attributes=[],
    )
    fake_msg = SimpleNamespace(
        media=fake_doc_empty,
        file=SimpleNamespace(size=0, name="empty.bin", mime_type="application/octet-stream"),
        date=datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc),
    )

    with patch("app.routes.proxy_streaming.TelegramClientManager.ensure_connected", AsyncMock(return_value=True)), \
         patch("app.routes.proxy_streaming.TelegramClientManager.get_client", AsyncMock(return_value=fake_client)), \
         patch("app.routes.proxy_streaming.get_streamable_message", AsyncMock(return_value=fake_msg)), \
         patch("app.routes.proxy_streaming.stream_cache_service.get_cached_file", return_value=None):
        client = TestClient(app)
        from app.services.vlc_playback import playback_grants as vlc_grants
        tok_empty = vlc_grants.issue("-100111", 1)
        r_head = client.head(f"/dl/-100111/1/empty.bin?playback_token={tok_empty}")
        assert r_head.status_code == 200
        assert r_head.headers["Content-Length"] == "0"
        assert r_head.headers["Cache-Control"] == "private, no-store"

        r_get = client.get(f"/dl/-100111/1/empty.bin?playback_token={tok_empty}")
        assert r_get.status_code == 200
        assert r_get.headers["Content-Length"] == "0"
        assert r_get.content == b""

    # Non-empty file If-Range HTTP-date check on HEAD
    fake_doc_nonempty = Document(
        id=2, access_hash=3, file_reference=b"ref2", date=datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc),
        mime_type="video/mp4", size=1000, dc_id=5, thumbs=None, video_thumbs=None, attributes=[],
    )
    fake_msg_nonempty = SimpleNamespace(
        media=fake_doc_nonempty,
        file=SimpleNamespace(size=1000, name="clip.mp4", mime_type="video/mp4"),
        date=datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc),
    )
    last_mod = email.utils.formatdate(timeval=fake_msg_nonempty.date.timestamp(), usegmt=True)
    with patch("app.routes.proxy_streaming.TelegramClientManager.ensure_connected", AsyncMock(return_value=True)), \
         patch("app.routes.proxy_streaming.TelegramClientManager.get_client", AsyncMock(return_value=fake_client)), \
         patch("app.routes.proxy_streaming.get_streamable_message", AsyncMock(return_value=fake_msg_nonempty)), \
         patch("app.routes.proxy_streaming.stream_cache_service.get_cached_file", return_value=None):
        client = TestClient(app)
        tok_clip = vlc_grants.issue("-100111", 2)
        r_match = client.head(f"/dl/-100111/2/clip.mp4?playback_token={tok_clip}", headers={"Range": "bytes=0-99", "If-Range": last_mod})
        assert r_match.status_code == 206
        assert r_match.headers["Content-Range"] == "bytes 0-99/1000"

        r_stale = client.head(f"/dl/-100111/2/clip.mp4?playback_token={tok_clip}", headers={"Range": "bytes=0-99", "If-Range": "Mon, 01 Jan 2024 00:00:00 GMT"})
        assert r_stale.status_code == 200
        assert r_stale.headers["Content-Length"] == "1000"


def test_strict_auth_rejects_unauthenticated_dl_for_remote_or_multi_tenant(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_STREAMING_ENABLED", "true")
    monkeypatch.setattr("app.config.MULTI_TENANT_STREAMING_ENABLED", True)
    client = TestClient(app)
    r = client.get("/dl/-100111/1/empty.bin")
    assert r.status_code in (401, 403)

    monkeypatch.setenv("MULTI_TENANT_STREAMING_ENABLED", "false")
    monkeypatch.setattr("app.config.MULTI_TENANT_STREAMING_ENABLED", False)
    r_remote = client.get("/dl/-100111/1/empty.bin", headers={"X-Forwarded-For": "203.0.113.10"})
    assert r_remote.status_code in (401, 403)
