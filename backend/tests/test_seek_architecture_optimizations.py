import asyncio
import logging
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from starlette.requests import Request
from telethon import errors
from telethon.tl.types import Document

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.auth import is_authenticated
from app.services.playback_grants import playback_grant_service
from app.services.stream_buffer import stream_buffer
from app.services.stream_cache import StreamCacheManager
from app.services.stream_engine import ChunkTask, StreamEngine
from app.services.vlc_playback import playback_grants
from app.telegram_client import TelegramClientManager


def test_stream_cache_indexed_lookup_and_no_fsync_hot_path(tmp_path, monkeypatch):
    cache_dir = tmp_path / "tg_cache"
    blocks_dir = cache_dir / "blocks"
    cache_dir.mkdir(parents=True, exist_ok=True)
    blocks_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("app.services.stream_cache.CACHE_DIR", cache_dir)
    monkeypatch.setattr("app.services.stream_cache.BLOCKS_DIR", blocks_dir)

    mgr = StreamCacheManager()
    payload = b"ABCD" * 1024
    # Simulate external writer placing a large container slice directly on disk
    ext_slice = blocks_dir / "extchat_42_slice_0_4096.bin"
    ext_slice.write_bytes(payload)

    # First lookup populates directory index via scandir
    sub = mgr.get_slice("extchat", 42, 512, 1024)
    assert sub == payload[512:1536]

    # Second lookup must hit indexed cache without calling Path.glob or os.scandir
    with patch("os.scandir", side_effect=AssertionError("os.scandir should not be called when dir mtime unchanged")):
        sub2 = mgr.get_slice("extchat", 42, 1024, 512)
        assert sub2 == payload[1024:1536]

    # Hot put_slice must not block on os.fsync by default
    with patch("os.fsync", side_effect=AssertionError("os.fsync should not run on disposable stream slice writes")):
        assert mgr.put_slice("extchat", 42, 8192, b"Z" * 1024) is True
    assert mgr.get_slice("extchat", 42, 8192, 1024) == b"Z" * 1024


@pytest.mark.asyncio
async def test_relay_negative_cache_skips_repeat_forward_for_restricted_chat(monkeypatch):
    TelegramClientManager._relay_channel_id = -100999888777
    TelegramClientManager._relay_message_map.clear()
    TelegramClientManager._relay_restricted_chats.clear()

    mock_primary = MagicMock()
    mock_primary.get_entity = AsyncMock(return_value=MagicMock())
    mock_primary.forward_messages = AsyncMock(side_effect=errors.ChatForwardsRestrictedError(request=None))

    monkeypatch.setattr(TelegramClientManager, "get_client", AsyncMock(return_value=mock_primary))
    monkeypatch.setattr(TelegramClientManager, "is_authorized", AsyncMock(return_value=True))

    res1 = await TelegramClientManager.forward_to_relay_channel("-100555666", 10)
    res2 = await TelegramClientManager.forward_to_relay_channel("-100555666", 11)

    assert res1 is None
    assert res2 is None
    assert ("-100555666", 10) not in TelegramClientManager._relay_message_map
    assert mock_primary.forward_messages.await_count == 1


def test_v2_vlc_grant_no_v3_signature_mismatch_warning(caplog):
    token = playback_grants.issue("-100123456", 99, ttl_seconds=600)
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/dl/-100123456/99/video.mkv",
        "headers": [],
        "query_string": f"grant={token}".encode("ascii"),
        "client": ("127.0.0.1", 55555),
    }
    req = Request(scope)
    with caplog.at_level(logging.WARNING, logger="playback_grants"):
        assert is_authenticated(req) is True
    assert "Playback grant signature mismatch" not in caplog.text
    assert playback_grant_service.verify_grant(token, "-100123456", 99) is None


@pytest.mark.asyncio
async def test_stream_engine_hedges_slow_chunk0_onto_fast_secondary_and_rejects_wedged_task(tmp_path, monkeypatch):
    cache_dir = tmp_path / "tg_cache"
    blocks_dir = cache_dir / "blocks"
    cache_dir.mkdir(parents=True, exist_ok=True)
    blocks_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("app.services.stream_cache.CACHE_DIR", cache_dir)
    monkeypatch.setattr("app.services.stream_cache.BLOCKS_DIR", blocks_dir)

    engine = StreamEngine()
    stream_buffer.clear()

    file_size = 20 * 1024 * 1024
    fake_doc = Document(
        id=90001,
        access_hash=12345,
        file_reference=b"ref_hedge",
        date=None,
        mime_type="video/x-matroska",
        size=file_size,
        dc_id=5,
        thumbs=None,
        video_thumbs=None,
        attributes=[],
    )
    fake_msg = MagicMock(media=fake_doc, file=MagicMock(size=file_size, name="hedge.mkv"))

    primary_client = MagicMock(loop=asyncio.get_running_loop())
    primary_client.session = MagicMock(dc_id=5, user_id="1001")
    primary_client._turbo_slot = 1

    secondary_client = MagicMock(loop=asyncio.get_running_loop())
    secondary_client.session = MagicMock(dc_id=5, user_id="1002")
    secondary_client._turbo_slot = 2

    # Inject a wedged old task at Chunk 0 to verify stale ChunkTask superseding
    norm_cid = "777888"
    wedged_key = (norm_cid, 90001, 5 * 1024 * 1024, "default", "default", "default")
    wedged_task = ChunkTask(wedged_key, generation=0, is_urgent=False)
    wedged_task.created_at = time.time() - 5.0
    wedged_wt = asyncio.create_task(asyncio.sleep(10.0))
    wedged_task.wire_task = wedged_wt
    engine._chunk_task_registry[wedged_key] = wedged_task

    called_accounts = []

    async def fake_rust_chunk(*args, **kwargs):
        acc_idx = kwargs.get("account_idx", 0)
        called_accounts.append((acc_idx, kwargs.get("offset")))
        if acc_idx == 0:
            await asyncio.sleep(3.0)
            return b"SLOW" * (128 * 1024)
        await asyncio.sleep(0.02)
        return b"FAST" * (128 * 1024)

    with patch("app.services.rust_bridge.rust_bridge.is_healthy", AsyncMock(return_value=True)), \
         patch("app.services.rust_bridge.rust_bridge.ensure_dc_authed", AsyncMock(return_value=True)), \
         patch("app.services.rust_bridge.rust_bridge.stream_chunk", side_effect=fake_rust_chunk), \
         patch("app.telegram_client.TelegramClientManager.get_relay_channel_id", return_value=0), \
         patch("app.telegram_client.TelegramClientManager.get_active_streaming_clients", AsyncMock(return_value=[primary_client, secondary_client])):
        t0 = time.monotonic()
        gen = engine.stream_media(
            client=primary_client,
            chat_id=norm_cid,
            message_id=90001,
            start=5 * 1024 * 1024,
            length=512 * 1024,
            file_size=file_size,
            is_media_player=True,
            clean_name="hedge.mkv",
            message=fake_msg,
            get_fresh_message_fn=AsyncMock(return_value=fake_msg),
        )
        c0 = await gen.__anext__()
        elapsed = time.monotonic() - t0
        await gen.aclose()

    assert c0 == b"FAST" * (128 * 1024)
    # 350ms hedge trigger + 20ms fast account must beat the 3.0s stalled primary well under 1.2s
    assert elapsed < 1.2
    assert any(acc == 1 and off == 5 * 1024 * 1024 for acc, off in called_accounts)
    assert wedged_wt.cancelled() or wedged_wt.done()


@pytest.mark.asyncio
async def test_transmux_seek_uses_seekable_loopback_http_range_instead_of_pipe():
    from app.routes import proxy_streaming

    fake_doc = Document(
        id=5566,
        access_hash=7788,
        file_reference=b"ref_tx",
        date=None,
        mime_type="video/x-matroska",
        size=100 * 1024 * 1024,
        dc_id=5,
        thumbs=None,
        video_thumbs=None,
        attributes=[],
    )
    fake_msg = MagicMock(
        media=fake_doc,
        file=SimpleNamespace(size=100 * 1024 * 1024, name="movie.mkv"),
    )
    mock_client = MagicMock()
    mock_client.is_connected.return_value = True

    captured_cmd = []

    class _DummyStdout:
        async def read(self, _n):
            return b""

    class _DummyStderr:
        async def read(self):
            return b""

    async def fake_exec(*cmd, **kwargs):
        captured_cmd.extend(cmd)
        return SimpleNamespace(
            stdin=None,
            stdout=_DummyStdout(),
            stderr=_DummyStderr(),
            returncode=0,
            kill=lambda: None,
            wait=AsyncMock(return_value=0),
        )

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/stream/-100123/5566/movie.mkv",
        "headers": [(b"host", b"127.0.0.1:8088")],
        "query_string": b"ss=120.5&audio=0",
        "server": ("127.0.0.1", 8088),
        "client": ("127.0.0.1", 54321),
        "scheme": "http",
    }
    req = Request(scope)

    with patch("app.routes.proxy_streaming._resolve_streaming_client", AsyncMock(return_value=(mock_client, None, None, None))), \
         patch("app.routes.proxy_streaming.get_streamable_message", AsyncMock(return_value=fake_msg)), \
         patch("app.routes.proxy_streaming.stream_cache_service.get_cached_file", return_value=None), \
         patch("asyncio.create_subprocess_exec", side_effect=fake_exec):
        resp = await proxy_streaming.handle_transmux_stream(
            chat_id="-100123",
            message_id=5566,
            request=req,
            filename="movie.mkv",
            audio=0,
            ss=120.5,
        )
        # Drain response body generator cleanly
        async for _ in resp.body_iterator:
            pass

    assert "-seekable" in captured_cmd
    assert "pipe:0" not in captured_cmd
    ss_pos = captured_cmd.index("-ss")
    i_pos = captured_cmd.index("-i")
    assert ss_pos < i_pos
    assert captured_cmd[i_pos + 1].startswith("http://127.0.0.1:8088/dl/")
    assert "grant=" in captured_cmd[i_pos + 1]


@pytest.mark.asyncio
async def test_stream_engine_lookahead_uses_bulk_priority_and_early_ram_prefix():
    """Chunk 0 uses Express ('high'), lookahead chunks use 'bulk', and partial RAM prefix yields before secondary sync."""
    from fastapi import Request
    from app.services.stream_engine import StreamEngine
    from telethon.tl.types import Document

    engine = StreamEngine()
    fake_doc = Document(
        id=9901,
        access_hash=8802,
        file_reference=b"ref_prio",
        date=None,
        mime_type="video/mp4",
        size=3 * 1024 * 1024,
        dc_id=5,
        thumbs=None,
        video_thumbs=None,
        attributes=[],
    )
    fake_msg = MagicMock(media=fake_doc, file=SimpleNamespace(size=3 * 1024 * 1024, name="sample.mp4"))

    primary = MagicMock()
    primary.session = SimpleNamespace(dc_id=5, user_id=101)
    primary.is_connected.return_value = True

    sec_started = asyncio.Event()
    sec_release = asyncio.Event()

    async def slow_sec_lookup(*_args, **_kwargs):
        sec_started.set()
        await sec_release.wait()
        return None

    priorities = []

    async def fake_rust_stream_chunk(*, offset, limit, priority, **_kwargs):
        priorities.append((offset, priority))
        return b"W" * limit

    # Check RAM prefix before slow secondary client sync
    gen_prefix = engine.stream_media(
        client=primary,
        chat_id="-100123",
        message_id=9901,
        start=0,
        length=2 * 1024 * 1024,
        file_size=3 * 1024 * 1024,
        is_media_player=True,
        clean_name="sample.mp4",
        message=fake_msg,
        cached_prefix=b"P" * (512 * 1024),
        get_fresh_message_fn=slow_sec_lookup,
    )

    with patch("app.telegram_client.TelegramClientManager.get_relay_channel_id", return_value=0), \
         patch("app.telegram_client.TelegramClientManager.get_active_streaming_clients", AsyncMock(return_value=[primary, MagicMock(session=SimpleNamespace(dc_id=5, user_id=202))])), \
         patch("app.services.rust_bridge.rust_bridge.is_healthy", AsyncMock(return_value=True)), \
         patch("app.services.rust_bridge.rust_bridge.ensure_dc_authed", AsyncMock(return_value=True)), \
         patch("app.services.rust_bridge.rust_bridge.stream_chunk", side_effect=fake_rust_stream_chunk):
        first_chunk = await asyncio.wait_for(gen_prefix.__anext__(), timeout=0.5)
        assert first_chunk == b"P" * (512 * 1024)
        assert not sec_started.is_set()
        sec_release.set()
        await gen_prefix.aclose()

    # Check Express vs Bulk priority assignment on cold start (3MB -> 3 chunks)
    priorities.clear()
    engine2 = StreamEngine()
    fake_msg_3m = MagicMock(media=fake_doc, file=SimpleNamespace(size=3 * 1024 * 1024, name="cold.mp4"))
    gen_cold = engine2.stream_media(
        client=primary,
        chat_id="-100123",
        message_id=9902,
        start=0,
        length=3 * 1024 * 1024,
        file_size=3 * 1024 * 1024,
        is_media_player=True,
        clean_name="cold.mp4",
        message=fake_msg_3m,
    )
    with patch("app.telegram_client.TelegramClientManager.get_relay_channel_id", return_value=0), \
         patch("app.telegram_client.TelegramClientManager.get_active_streaming_clients", AsyncMock(return_value=[primary])), \
         patch("app.services.stream_engine.stream_buffer.get_slice", return_value=None), \
         patch("app.services.stream_engine.stream_buffer.push"), \
         patch("app.services.stream_engine.stream_cache_service.get_slice", return_value=None), \
         patch("app.services.stream_engine.stream_cache_service.put_slice_async"), \
         patch("app.services.rust_bridge.rust_bridge.is_healthy", AsyncMock(return_value=True)), \
         patch("app.services.rust_bridge.rust_bridge.ensure_dc_authed", AsyncMock(return_value=True)), \
         patch("app.services.rust_bridge.rust_bridge.stream_chunk", side_effect=fake_rust_stream_chunk):
        received = bytearray()
        async for part in gen_cold:
            received.extend(part)
        assert len(received) == 3 * 1024 * 1024

    by_offset = dict(priorities)
    assert by_offset[0] == "high"
    assert by_offset[1024 * 1024] == "bulk"
    assert by_offset[2 * 1024 * 1024] == "bulk"


@pytest.mark.asyncio
async def test_spawn_background_task_retains_ref_and_handles_exception():
    """spawn_background_task keeps strong refs until completion and safely consumes exceptions."""
    from app.task_utils import spawn_background_task

    registry = set()
    started = asyncio.Event()
    release = asyncio.Event()

    async def _worker():
        started.set()
        await release.wait()
        raise RuntimeError("boom")

    t = spawn_background_task(_worker(), name="test_supervised", registry=registry)
    assert t is not None
    await started.wait()
    assert t in registry
    release.set()
    await asyncio.gather(t, return_exceptions=True)
    await asyncio.sleep(0)
    assert t not in registry


@pytest.mark.asyncio
async def test_fast_uploader_skips_double_python_token_bucket_when_rust_healthy(tmp_path):
    """When Rust handles big-file part uploads, Python rate_governor.acquire_chunk_slot is not double-awaited."""
    from app.services import fast_uploader

    sample = tmp_path / "video.bin"
    sample.write_bytes(b"Z" * (11 * 1024 * 1024))  # >= 10MB triggers is_big path

    mock_client = MagicMock()
    mock_client.is_connected.return_value = True
    mock_client.return_value = AsyncMock()
    mock_client.upload_file = AsyncMock()

    slot_mock = AsyncMock()
    cool_mock = AsyncMock()

    with patch("app.services.rust_bridge.rust_bridge.is_healthy", AsyncMock(return_value=True)), \
         patch("app.services.rust_bridge.rust_bridge.upload_part", AsyncMock(return_value=True)) as up_mock, \
         patch("app.services.fast_uploader.rate_governor.acquire_chunk_slot", slot_mock), \
         patch("app.services.fast_uploader.rate_governor.wait_if_cooling_down", cool_mock), \
         patch("app.services.fast_uploader.speed_limiter.acquire", AsyncMock()):
        res = await fast_uploader.upload_file_turbo(mock_client, sample, "test.bin")

    assert res is not None
    assert up_mock.await_count > 0
    assert cool_mock.await_count > 0
    assert slot_mock.await_count == 0


@pytest.mark.asyncio
async def test_subtitles_route_uses_seekable_loopback_on_socket_server():
    """Uncached MKV subtitle extraction on a real socket server uses seekable HTTP Range /dl/ loopback."""
    from fastapi import Request
    from app.routes import proxy_subtitles
    from telethon.tl.types import Document

    fake_doc = Document(
        id=7711,
        access_hash=8822,
        file_reference=b"ref_sub",
        date=None,
        mime_type="video/x-matroska",
        size=1024 * 1024 * 1024,
        dc_id=5,
        thumbs=None,
        video_thumbs=None,
        attributes=[],
    )
    fake_msg = MagicMock(media=fake_doc, file=SimpleNamespace(size=1024 * 1024 * 1024, name="subbed.mkv"))
    mock_client = MagicMock()
    mock_client.is_connected.return_value = True

    captured_cmd = []

    async def fake_exec(*cmd, **_kwargs):
        captured_cmd.extend(cmd)
        return SimpleNamespace(
            communicate=AsyncMock(return_value=(b"WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHi\n", b"")),
            returncode=0,
            kill=lambda: None,
            wait=AsyncMock(return_value=0),
        )

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/media/subtitles/-100123/7711/0.vtt",
        "headers": [(b"host", b"127.0.0.1:8088")],
        "query_string": b"",
        "server": ("127.0.0.1", 8088),
        "client": ("127.0.0.1", 54321),
        "scheme": "http",
    }
    req = Request(scope)

    proxy_subtitles._SUBTITLE_CACHE.clear()
    with patch("app.routes.proxy_subtitles._resolve_subtitle_client", AsyncMock(return_value=(mock_client, None))), \
         patch("app.routes.proxy_subtitles.get_streamable_message", AsyncMock(return_value=fake_msg)), \
         patch("app.routes.proxy_subtitles.subtitle_service.get_cached_subtitle", return_value=None), \
         patch("app.routes.proxy_subtitles.stream_cache_service.get_cached_file", return_value=None), \
         patch("asyncio.create_subprocess_exec", side_effect=fake_exec):
        resp = await proxy_subtitles.get_stream_subtitles("-100123", 7711, 0, req)

    assert resp.status_code == 200
    assert b"Hi" in resp.body
    assert "-seekable" in captured_cmd
    assert "-multiple_requests" in captured_cmd
    assert "-discard:v" in captured_cmd
    assert "pipe:0" not in captured_cmd
    i_pos = captured_cmd.index("-i")
    assert captured_cmd[i_pos + 1].startswith("http://127.0.0.1:8088/dl/")
    assert "grant=" in captured_cmd[i_pos + 1]

