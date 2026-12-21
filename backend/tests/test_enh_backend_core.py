import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models import UploadStatus
import app.config as app_config


def test_rust_telemetry_endpoint_admin_and_non_admin():
    from app.auth_v3.models import Principal
    from app.services.lan_devices import issue_device_token, revoke_device

    client = TestClient(app)

    # Unauthenticated non-loopback -> 401 + WWW-Authenticate
    r_unauth = client.get("/api/system/rust-telemetry", headers={"X-Forwarded-For": "203.0.113.10"})
    assert r_unauth.status_code == 401
    assert "bearer" in r_unauth.headers.get("www-authenticate", "").lower()

    # Non-admin principal -> 403
    non_admin = Principal(user_id=uuid.uuid4(), role="user", display_name="user")
    with patch("app.auth._get_verified_principal", return_value=non_admin):
        r_non_admin = client.get("/api/system/rust-telemetry")
        assert r_non_admin.status_code == 403

    # Loopback / admin -> 200 with bridge, circuit_breakers, and rust_core sections
    with patch("app.services.rust_bridge.rust_bridge.get_status", AsyncMock(return_value={"status": "ok", "active_sessions": 0})):
        r_ok = client.get("/api/system/rust-telemetry")
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert "bridge" in body
        assert "circuit_breakers" in body
        assert "rust_core" in body
        assert body["rust_core"]["status"] == "ok"
        assert "python_fallback_chunks" in body["bridge"]
        assert "global_open" in body["circuit_breakers"]

    # Paired LAN device token on non-loopback -> 403 (device tokens cannot access admin telemetry)
    dev_tok, meta = issue_device_token(label="Admin Phone", ip="203.0.113.10")
    try:
        r_lan = client.get(
            "/api/system/rust-telemetry",
            headers={"X-Forwarded-For": "203.0.113.10", "Authorization": f"Bearer {dev_tok}"},
        )
        assert r_lan.status_code == 403
    finally:
        revoke_device(meta["device_id"])


@pytest.mark.asyncio
async def test_history_sqlalchemy_pool_roundtrip(tmp_path, monkeypatch):
    from app.routes import history as history_mod

    monkeypatch.setattr(app_config, "DB_PATH", tmp_path / "hist_sa_test.db")
    await history_mod.init_db()

    item = SimpleNamespace(
        id="sa_task_1",
        user_id="tenant-1",
        display_filename="demo.mkv",
        file_size=12345,
        mime_type="video/x-matroska",
        chat_id="-100123",
        chat_name="Demo Chat",
        message_ids=[42],
        caption="test",
        send_as="video",
        status=UploadStatus.COMPLETED,
        error_message=None,
        created_at=1700000000.0,
        completed_at=1700000010.0,
        total_parts=1,
    )
    await history_mod.record_task_history(item)

    await history_mod.save_cinema_cached_videos_db(
        "-100123",
        [{"message_id": 42, "filename": "demo.mkv"}],
        user_id="tenant-1",
        account_id="acc-1",
    )
    cached = await history_mod.get_cinema_cached_videos_db("-100123", user_id="tenant-1", account_id="acc-1")
    assert cached is not None
    assert cached["count"] == 1
    assert cached["videos"][0]["message_id"] == 42
