"""Behavioral regression tests for TPot.G audit fixes (T-101, T-105, T-106, T-203, T-204)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.auth import verify_admin_auth, verify_auth
from app.routes import proxy_thumbnails, upload as upload_route
from app.services.queue_manager import QueueManager, UploadItem, UploadStatus, UploadFailedError
from app.services.rust_bridge import RustBridge, _get_or_create_auth_token
from app.services.stream_engine import StreamEngine


def _route_dependencies(router, path_suffix: str, method: str = "GET") -> list:
    for route in router.routes:
        rpath = getattr(route, "path", "") or ""
        if (rpath == path_suffix or rpath.endswith(path_suffix)) and method in getattr(route, "methods", set()):
            deps = []
            for d in getattr(route, "dependencies", []) or []:
                if hasattr(d, "dependency"):
                    deps.append(d.dependency)
            dependant = getattr(route, "dependant", None)
            if dependant is not None:
                for d in getattr(dependant, "dependencies", []) or []:
                    if hasattr(d, "call"):
                        deps.append(d.call)
            return deps
    return []


def test_t203_concurrency_requires_admin_and_thumbnails_require_auth():
    assert verify_admin_auth in _route_dependencies(upload_route.router, "/settings/concurrency", "POST")
    assert verify_auth in _route_dependencies(proxy_thumbnails.router, "/dl/{chat_id}/{message_id}/thumb", "GET")
    assert verify_auth in _route_dependencies(proxy_thumbnails.router, "/stream/{chat_id}/{message_id}/thumb", "GET")
    assert verify_auth in _route_dependencies(proxy_thumbnails.router, "/api/media/preview/{chat_id}/{message_id}/{frame_idx}", "GET")


def test_t106_rust_bridge_refuses_silent_token_rotation_on_read_error(tmp_path, monkeypatch):
    monkeypatch.delenv("TG_RUST_CORE_AUTH_TOKEN", raising=False)
    token_file = tmp_path / ".rust_core_token"
    token_file.write_text("existing-token", encoding="utf-8")

    with patch("app.config.DATA_DIR", tmp_path), \
         patch.object(Path, "read_text", side_effect=PermissionError("denied")):
        with pytest.raises(RuntimeError, match="Unable to read Rust core auth token"):
            _get_or_create_auth_token()


@pytest.mark.asyncio
async def test_t106_rust_bridge_refuses_duplicate_spawn_when_process_alive():
    rb = RustBridge(base_url="http://127.0.0.1:65432")
    mock_proc = MagicMock()
    mock_proc.pid = 424242
    mock_proc.poll.return_value = None
    rb._process = mock_proc

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(side_effect=OSError("transient timeout"))
    with patch.object(rb, "_get_client", return_value=mock_client), \
         patch("app.services.rust_bridge.subprocess.Popen") as mock_popen:
        started = await rb.start_daemon(binary_path="/bin/true")

    assert started is False
    mock_popen.assert_not_called()


# one bad client lookup shouldnt kill the whole background queue worker loop
@pytest.mark.asyncio
async def test_t105_queue_manager_worker_survives_client_resolution_failure(tmp_path):
    dummy_file = tmp_path / "video.mp4"
    dummy_file.write_bytes(b"data")

    qm = QueueManager()
    qm._is_running = True
    item = UploadItem(
        task_id="item-1",
        file_path=dummy_file,
        original_filename="video.mp4",
        chat_id="-100123",
    )

    async def fail_resolve(_item, _wid):
        raise UploadFailedError("Tenant client unavailable")

    async def feed_then_stop():
        await qm.queue.put(item)
        for _ in range(50):
            if item.status == UploadStatus.FAILED:
                break
            await asyncio.sleep(0.02)
        qm._is_running = False
        worker_task.cancel()

    with patch.object(qm, "_resolve_client_for_item", side_effect=fail_resolve):
        worker_task = asyncio.create_task(qm._worker_loop(0))
        feeder_task = asyncio.create_task(feed_then_stop())
        await asyncio.wait_for(asyncio.gather(worker_task, feeder_task), timeout=5.0)

    assert item.status == UploadStatus.FAILED
    assert "Tenant client unavailable" in (item.error_message or "")
    assert "item-1" not in qm._active_task_ids


# keep vlc streams on the rust path instead of silently degrading to slow python fallback
@pytest.mark.asyncio
async def test_t101_stream_engine_vlc_does_not_fallback_to_telethon():
    from app.services.rust_bridge import rust_bridge
    from app.services.stream_buffer import stream_buffer

    stream_buffer.clear()
    engine = StreamEngine()
    client = MagicMock()
    client.session = MagicMock(dc_id=5, user_id="111")
    client.is_connected = MagicMock(return_value=True)
    client._call = AsyncMock(side_effect=AssertionError("Telethon fallback MUST NOT be called for VLC"))
    fake_msg = MagicMock()
    fake_msg.id = 1
    fake_msg.document = MagicMock(id=999, access_hash=123, file_reference=b"ref", dc_id=5, size=1024 * 1024)
    fake_msg.media = MagicMock(document=fake_msg.document)

    before_fb = rust_bridge.python_fallback_chunks
    with patch("app.services.rust_bridge.rust_bridge.is_healthy", AsyncMock(return_value=False)), \
         patch("app.services.rust_bridge.rust_bridge.stream_chunk", AsyncMock(side_effect=AssertionError("Should not call stream_chunk when unhealthy"))), \
         patch("app.telegram_client.TelegramClientManager.get_active_streaming_clients", AsyncMock(return_value=[client])), \
         patch("app.telegram_client.TelegramClientManager.get_relay_channel_id", return_value=None):
        with pytest.raises(RuntimeError, match="Rust-only VLC playback failed"):
            async for _ in engine.stream_media(
                client=client,
                chat_id="-100123",
                message_id=1,
                start=0,
                length=524288,
                file_size=1024 * 1024,
                is_media_player=True,
                clean_name="vlc_test.mp4",
                message=fake_msg,
            ):
                pass

    assert rust_bridge.python_fallback_chunks == before_fb
    client._call.assert_not_called()
