import os
import sys
import asyncio
import pytest
from pathlib import Path
from unittest.mock import MagicMock, AsyncMock, patch

TEST_DIR = Path(__file__).resolve().parent
BACKEND_DIR = TEST_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.stream_engine import StreamEngine, stream_buffer
from app.services.stream_cache import stream_cache_service
from telethon.tl.types import Document


# verify exact byte-for-byte delivery across chunk boundaries with no silent drops
@pytest.mark.asyncio
async def test_stream_engine_full_delivery_without_data_loss():
    """
    Verifies that StreamEngine delivers 100% of requested bytes without early truncation
    or data corruption when streaming without cancellation.
    """
    engine = StreamEngine()
    chat_id = "test_full_delivery_chat"
    msg_id = 9911
    chunk_size = 1024 * 1024
    total_chunks = 2
    length = total_chunks * chunk_size
    file_size = 20 * 1024 * 1024

    stream_buffer.clear()
    stream_cache_service.clear_cache()

    mock_client = MagicMock(loop=asyncio.get_running_loop())
    mock_client.session = MagicMock(dc_id=5)

    fake_doc = Document(
        id=msg_id,
        access_hash=998877,
        file_reference=b"ref_verify",
        date=None,
        mime_type="video/mp4",
        size=file_size,
        dc_id=5,
        thumbs=None,
        video_thumbs=None,
        attributes=[],
    )
    fake_msg = MagicMock(media=fake_doc, file=MagicMock(size=file_size, name="test_full.mp4"))

    expected_payload = b""
    chunk_dict = {}
    for i in range(total_chunks):
        pattern = f"CHUNK_{i:02d}_".encode("ascii")
        repeats = (chunk_size // len(pattern)) + 1
        c_bytes = (pattern * repeats)[:chunk_size]
        assert len(c_bytes) == chunk_size
        chunk_dict[i * chunk_size] = c_bytes
        expected_payload += c_bytes

    async def mock_call(s, req, flood_sleep_threshold=0):
        await asyncio.sleep(0.005)
        res = MagicMock()
        offset = getattr(req, "offset", 0)
        limit = getattr(req, "limit", chunk_size)
        data = expected_payload[offset : offset + limit]
        if len(data) < limit:
            data = data + (b"X" * (limit - len(data)))
        res.bytes = data
        return res

    mock_client._call = mock_call

    with patch("app.services.stream_engine.sender_pool.borrow") as mock_borrow, \
         patch("app.services.rust_bridge.rust_bridge.is_healthy", AsyncMock(return_value=False)), \
         patch("app.telegram_client.TelegramClientManager.get_active_streaming_clients", AsyncMock(return_value=[mock_client])):
        
        mock_borrow.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
        mock_borrow.return_value.__aexit__ = AsyncMock(return_value=None)

        gen = engine.stream_media(
            client=mock_client,
            chat_id=chat_id,
            message_id=msg_id,
            start=0,
            length=length,
            file_size=file_size,
            is_media_player=False,
            clean_name="test_full.mp4",
            message=fake_msg
        )

        delivered_bytes = bytearray()
        async for chunk in gen:
            delivered_bytes.extend(chunk)

        assert len(delivered_bytes) == length, f"Expected {length} bytes, got {len(delivered_bytes)}"
        assert bytes(delivered_bytes) == expected_payload, "Delivered byte stream does not match expected payload"


@pytest.mark.asyncio
async def test_website_probe_and_subtitles_use_ram_buffer_and_clean_fallback():
    import httpx
    from app.main import app
    from app.services.stream_buffer import _SLIDING_STREAM_BUFFER
    from app.routes.proxy_streaming import _STREAM_PROBE_CACHE
    from app.routes.proxy_subtitles import _SUBTITLE_CACHE

    _STREAM_PROBE_CACHE.clear()
    _SUBTITLE_CACHE.clear()
    _SLIDING_STREAM_BUFFER.clear()

    chat_id = "9876543"
    msg_id = 4455
    _SLIDING_STREAM_BUFFER.push(chat_id, msg_id, 0, b"FAKE_MP4_BYTES" * 100)

    mock_client = MagicMock()
    mock_client.is_connected.return_value = True
    mock_client.iter_download = MagicMock(side_effect=AssertionError("iter_download should not be called when RAM buffer hits"))
    fake_msg = MagicMock(media=MagicMock(), file=MagicMock(size=1400, name="movie.mkv"))

    fake_probe_stdout = (
        b'{"streams": ['
        b'{"index": 0, "codec_type": "video", "codec_name": "h264"},'
        b'{"index": 1, "codec_type": "audio", "codec_name": "aac", "channels": 2, "tags": {"language": "eng"}},'
        b'{"index": 2, "codec_type": "subtitle", "codec_name": "subrip", "tags": {"language": "tam"}}'
        b']}'
    )

    mock_probe_proc = AsyncMock()
    mock_probe_proc.communicate = AsyncMock(return_value=(fake_probe_stdout, b""))

    mock_sub_proc = AsyncMock()
    mock_sub_proc.communicate = AsyncMock(return_value=(b"", b""))

    async def fake_exec(*cmd, **kwargs):
        if cmd[0] == "ffprobe":
            return mock_probe_proc
        return mock_sub_proc

    with patch("app.routes.proxy_streaming.TelegramClientManager.get_client", AsyncMock(return_value=mock_client)), \
         patch("app.routes.proxy_subtitles.TelegramClientManager.get_client", AsyncMock(return_value=mock_client)), \
         patch("app.routes.proxy_streaming.get_streamable_message", AsyncMock(return_value=fake_msg)), \
         patch("app.routes.proxy_subtitles.get_streamable_message", AsyncMock(return_value=fake_msg)), \
         patch("app.routes.proxy_streaming.stream_cache_service.get_cached_file", return_value=None), \
         patch("app.routes.proxy_subtitles.stream_cache_service.get_cached_file", return_value=None), \
         patch("app.routes.proxy_subtitles.subtitle_service.get_cached_subtitle", return_value=None), \
         patch("asyncio.create_subprocess_exec", side_effect=fake_exec):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as ac:
            probe_res = await ac.get(f"/api/media/streams/{chat_id}/{msg_id}")
            assert probe_res.status_code == 200
            pdata = probe_res.json()
            assert pdata["audio_tracks"][0]["language"] == "eng"
            assert pdata["subtitle_tracks"][0]["language"] == "tam"

            sub_res = await ac.get(f"/api/media/subtitles/{chat_id}/{msg_id}/0.vtt")
            assert sub_res.status_code == 200
            assert sub_res.text == "WEBVTT\n\n"
            assert "[Subtitles Active]" not in sub_res.text


def test_video_player_modal_website_streaming_contract():
    root = Path(__file__).resolve().parent.parent.parent
    player_src = (root / "frontend" / "src" / "components" / "VideoPlayerModal.tsx").read_text(encoding="utf-8")
    assert "probeMediaStreams" in player_src
    assert "transmuxSeekSec" in player_src
    assert "handleWaitingOrStalled" in player_src
    assert "requestPictureInPicture" in player_src
    assert "PLAYBACK_RATES" in player_src


@pytest.mark.asyncio
async def test_proxy_streaming_single_account_probe_never_uses_account_1_and_auths_dc():
    import httpx
    from app.main import app
    import app.config as app_config

    stream_buffer.clear()
    stream_cache_service.clear_cache()

    chat_id = "123456"
    msg_id = 7788
    file_size = 10 * 1024 * 1024
    fake_doc = Document(
        id=msg_id,
        access_hash=554433,
        file_reference=b"ref_probe",
        date=None,
        mime_type="video/mp4",
        size=file_size,
        dc_id=4,
        thumbs=None,
        video_thumbs=None,
        attributes=[],
    )
    fake_msg = MagicMock(
        media=fake_doc,
        file=MagicMock(size=file_size, name="probe_single.mp4", mime_type="video/mp4"),
        date=None,
    )
    mock_client = MagicMock()
    mock_client.session = MagicMock(dc_id=5)
    mock_client.is_connected.return_value = True
    mock_client.is_user_authorized = AsyncMock(return_value=True)
    mock_client._turbo_slot = 1

    call_order = []

    async def fake_ensure_dc_authed(dc_id, account_idx=0, tenant_id=None, timeout=30.0):
        call_order.append(("ensure_dc_authed", dc_id, account_idx, tenant_id))
        return True

    async def fake_stream_chunk(**kwargs):
        call_order.append(("stream_chunk", kwargs["dc_id"], kwargs["account_idx"], kwargs.get("tenant_id")))
        return b"P" * (512 * 1024)

    with patch.object(app_config, "ENABLE_MULTI_ACCOUNT_TURBO", True), \
         patch("app.routes.proxy_streaming.TelegramClientManager.ensure_connected", AsyncMock(return_value=True)), \
         patch("app.routes.proxy_streaming.TelegramClientManager.get_client", AsyncMock(return_value=mock_client)), \
         patch("app.routes.proxy_streaming.TelegramClientManager.get_active_streaming_clients", AsyncMock(return_value=[mock_client])), \
         patch("app.routes.proxy_streaming.get_streamable_message", AsyncMock(return_value=fake_msg)), \
         patch("app.routes.proxy_streaming.stream_cache_service.get_cached_file", return_value=None), \
         patch("app.routes.proxy_streaming.stream_cache_service.get_slice", return_value=None), \
         patch("app.routes.proxy_streaming.rate_governor.is_client_cooling_down", return_value=True), \
         patch("app.services.rust_bridge.rust_bridge.is_healthy", AsyncMock(return_value=True)), \
         patch("app.services.rust_bridge.rust_bridge.is_dc_authed", return_value=False), \
         patch("app.services.rust_bridge.rust_bridge.ensure_dc_authed", side_effect=fake_ensure_dc_authed), \
         patch("app.services.rust_bridge.rust_bridge.stream_chunk", side_effect=fake_stream_chunk):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as ac:
            res = await ac.get(
                f"/dl/{chat_id}/{msg_id}",
                headers={"Range": "bytes=0-65535"},
            )
            assert res.status_code == 206
            assert len(res.content) == 65536
            assert call_order == [
                ("ensure_dc_authed", 4, 0, None),
                ("stream_chunk", 4, 0, None),
            ]


@pytest.mark.asyncio
async def test_rust_multi_tenant_disabled_skips_rust_for_non_default_tenant():
    import app.config as app_config

    stream_buffer.clear()
    stream_cache_service.clear_cache()

    fake_doc = Document(
        id=9922,
        access_hash=112233,
        file_reference=b"ref_mt",
        date=None,
        mime_type="video/mp4",
        size=4 * 1024 * 1024,
        dc_id=5,
        thumbs=None,
        video_thumbs=None,
        attributes=[],
    )
    fake_msg = MagicMock(
        media=fake_doc,
        file=MagicMock(size=4 * 1024 * 1024, name="mt.mp4", mime_type="video/mp4"),
        date=None,
    )

    mock_client = MagicMock(loop=asyncio.get_running_loop())
    mock_client.session = MagicMock(dc_id=5)

    async def mock_call(s, req, flood_sleep_threshold=0):
        res = MagicMock()
        res.bytes = b"M" * getattr(req, "limit", 1024 * 1024)
        return res

    mock_client._call = mock_call

    engine = StreamEngine()
    mock_rust_healthy = AsyncMock(return_value=True)
    mock_rust_stream = AsyncMock(return_value=b"R" * (1024 * 1024))
    mock_rust_cancel = AsyncMock(return_value=True)

    with patch.object(app_config, "RUST_MULTI_TENANT_ENABLED", False), \
         patch("app.services.rust_bridge.rust_bridge.is_healthy", mock_rust_healthy), \
         patch("app.services.rust_bridge.rust_bridge.stream_chunk", mock_rust_stream), \
         patch("app.services.rust_bridge.rust_bridge.cancel_session", mock_rust_cancel), \
         patch("app.services.stream_engine.sender_pool.borrow") as mock_borrow, \
         patch("app.telegram.turbo_pool.turbo_pool_manager.get_pool", AsyncMock(return_value=MagicMock(workers={}))):
        mock_borrow.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
        mock_borrow.return_value.__aexit__ = AsyncMock(return_value=None)

        out = bytearray()
        async for chunk in engine.stream_media(
            client=mock_client,
            chat_id="12345",
            message_id=9922,
            start=0,
            length=1024 * 1024,
            file_size=4 * 1024 * 1024,
            is_media_player=False,
            clean_name="mt.mp4",
            message=fake_msg,
            tenant_id="tenant-uuid-123",
            session_id="sess-mt-1",
        ):
            out.extend(chunk)

        assert len(out) == 1024 * 1024
        assert out[:16] == b"M" * 16


@pytest.mark.asyncio
async def test_rust_multi_tenant_disabled_vlc_fails_closed():
    import app.config as app_config
    from app.services.stream_engine import RustOnlyPlaybackError

    stream_buffer.clear()
    stream_cache_service.clear_cache()

    fake_doc = Document(
        id=9923,
        access_hash=112233,
        file_reference=b"ref_mt_vlc",
        date=None,
        mime_type="video/mp4",
        size=4 * 1024 * 1024,
        dc_id=5,
        thumbs=None,
        video_thumbs=None,
        attributes=[],
    )
    fake_msg = MagicMock(
        media=fake_doc,
        file=MagicMock(size=4 * 1024 * 1024, name="mt_vlc.mp4", mime_type="video/mp4"),
        date=None,
    )
    mock_client = MagicMock(loop=asyncio.get_running_loop())
    mock_client.session = MagicMock(dc_id=5)
    mock_client._call = AsyncMock(side_effect=AssertionError("Telethon MUST NOT be called for VLC when rust_allowed=False"))

    engine = StreamEngine()
    with patch.object(app_config, "RUST_MULTI_TENANT_ENABLED", False), \
         patch("app.services.rust_bridge.rust_bridge.is_healthy", AsyncMock(return_value=True)), \
         patch("app.services.rust_bridge.rust_bridge.stream_chunk", AsyncMock(side_effect=AssertionError("Rust must not be called when disabled for tenant"))), \
         patch("app.services.rust_bridge.rust_bridge.cancel_session", AsyncMock(return_value=True)), \
         patch("app.telegram.turbo_pool.turbo_pool_manager.get_pool", AsyncMock(return_value=MagicMock(workers={}))):
        with pytest.raises(RustOnlyPlaybackError, match="rust core disabled for tenant"):
            async for _ in engine.stream_media(
                client=mock_client,
                chat_id="12345",
                message_id=9923,
                start=0,
                length=512 * 1024,
                file_size=4 * 1024 * 1024,
                is_media_player=True,
                clean_name="mt_vlc.mp4",
                message=fake_msg,
                tenant_id="tenant-uuid-123",
                session_id="sess-mt-vlc-1",
            ):
                pass
        mock_client._call.assert_not_called()


def test_rust_session_id_isolates_restart_media_and_abort():
    engine1 = StreamEngine()
    engine2 = StreamEngine()

    s1_a = engine1._rust_session_id("sess_vlc", "-1006161427514", 15855)
    s1_a_same = engine1._rust_session_id("sess_vlc", "6161427514", 15855)
    s1_b = engine1._rust_session_id("sess_vlc", "6161427514", 15856)
    s2_a = engine2._rust_session_id("sess_vlc", "6161427514", 15855)

    assert s1_a == s1_a_same
    assert s1_a != s1_b
    assert s1_a != s2_a

    engine1.advance_seek_generation("6161427514", 15855, 1024 * 1024, session_id="sess_vlc")
    assert engine1.get_seek_generation("6161427514", 15855, session_id="sess_vlc") == 1
    engine1.abort_message_stream("6161427514", 15855)
    s1_a_after_abort = engine1._rust_session_id("sess_vlc", "6161427514", 15855)
    assert s1_a_after_abort != s1_a
    assert engine1.get_seek_generation("6161427514", 15855, session_id="sess_vlc") == 0


@pytest.mark.asyncio
async def test_rust_409_does_not_fallback_to_telethon_python():
    from app.services.rust_bridge import RustStreamCancelledError, rust_bridge

    fake_doc = Document(
        id=9933,
        access_hash=445566,
        file_reference=b"ref_409",
        date=None,
        mime_type="video/mp4",
        size=2 * 1024 * 1024,
        dc_id=4,
        thumbs=None,
        video_thumbs=None,
        attributes=[],
    )
    fake_msg = MagicMock(
        media=fake_doc,
        file=MagicMock(size=2 * 1024 * 1024, name="test409.mp4", mime_type="video/mp4"),
        date=None,
    )

    mock_client = MagicMock(loop=asyncio.get_running_loop())
    mock_client.session = MagicMock(dc_id=4)
    py_called = False

    async def mock_call(s, req, flood_sleep_threshold=0):
        nonlocal py_called
        py_called = True
        res = MagicMock()
        res.bytes = b"P" * getattr(req, "limit", 512 * 1024)
        return res

    mock_client._call = mock_call

    engine = StreamEngine()
    rust_calls = []

    async def fake_stream_chunk(**kwargs):
        rust_calls.append(kwargs.get("session_id"))
        raise RustStreamCancelledError("Stream request superseded")

    prev_fb = rust_bridge.python_fallback_chunks
    with patch("app.services.rust_bridge.rust_bridge.is_healthy", AsyncMock(return_value=True)), \
         patch("app.services.rust_bridge.rust_bridge.is_dc_authed", return_value=True), \
         patch("app.services.rust_bridge.rust_bridge.stream_chunk", side_effect=fake_stream_chunk), \
         patch("app.services.rust_bridge.rust_bridge.cancel_session", AsyncMock(return_value=True)), \
         patch("app.services.stream_engine.sender_pool.borrow") as mock_borrow, \
         patch("app.telegram.turbo_pool.turbo_pool_manager.get_pool", AsyncMock(return_value=MagicMock(workers={}))), \
         patch("app.telegram_client.TelegramClientManager.get_active_streaming_clients", AsyncMock(return_value=[mock_client])), \
         patch("app.telegram_client.TelegramClientManager.get_relay_channel_id", return_value=None):
        mock_borrow.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
        mock_borrow.return_value.__aexit__ = AsyncMock(return_value=None)

        with pytest.raises((asyncio.CancelledError, ConnectionResetError)):
            async for _ in engine.stream_media(
                client=mock_client,
                chat_id="6161427514",
                message_id=9933,
                start=0,
                length=512 * 1024,
                file_size=2 * 1024 * 1024,
                is_media_player=True,
                clean_name="test409.mp4",
                message=fake_msg,
                session_id="sess_409",
            ):
                pass

    assert py_called is False, "Superseded 409 Conflict must never fall back to Telethon Python"
    assert rust_bridge.python_fallback_chunks == prev_fb
    assert len(rust_calls) >= 1
    assert all(s.startswith("sess_409:") and ":6161427514:9933" in s for s in rust_calls)


# a 409 conflict from rust must be caught cleanly instead of spamming asyncio task warnings
@pytest.mark.asyncio
async def test_rust_409_no_unretrieved_future_exception():
    import gc
    from app.services.rust_bridge import RustStreamCancelledError

    loop = asyncio.get_running_loop()
    prev_handler = loop.get_exception_handler()
    loop_errors = []

    def _capture_handler(_loop, context):
        loop_errors.append(context)

    loop.set_exception_handler(_capture_handler)
    try:
        fake_doc = Document(
            id=9934,
            access_hash=445567,
            file_reference=b"ref_409_gc",
            date=None,
            mime_type="video/mp4",
            size=2 * 1024 * 1024,
            dc_id=4,
            thumbs=None,
            video_thumbs=None,
            attributes=[],
        )
        fake_msg = MagicMock(
            media=fake_doc,
            file=MagicMock(size=2 * 1024 * 1024, name="test409_gc.mp4", mime_type="video/mp4"),
            date=None,
        )
        mock_client = MagicMock(loop=loop)
        mock_client.session = MagicMock(dc_id=4)

        async def fake_stream_chunk(**kwargs):
            await asyncio.sleep(0.01)
            raise RustStreamCancelledError("Stream request superseded")

        engine = StreamEngine()
        with patch("app.services.rust_bridge.rust_bridge.is_healthy", AsyncMock(return_value=True)), \
             patch("app.services.rust_bridge.rust_bridge.is_dc_authed", return_value=True), \
             patch("app.services.rust_bridge.rust_bridge.stream_chunk", side_effect=fake_stream_chunk), \
             patch("app.services.rust_bridge.rust_bridge.cancel_session", AsyncMock(return_value=True)), \
             patch("app.services.stream_engine.sender_pool.borrow") as mock_borrow, \
             patch("app.telegram.turbo_pool.turbo_pool_manager.get_pool", AsyncMock(return_value=MagicMock(workers={}))), \
             patch("app.telegram_client.TelegramClientManager.get_active_streaming_clients", AsyncMock(return_value=[mock_client])):
            mock_borrow.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
            mock_borrow.return_value.__aexit__ = AsyncMock(return_value=None)

            with pytest.raises((asyncio.CancelledError, ConnectionResetError)):
                async for _ in engine.stream_media(
                    client=mock_client,
                    chat_id="6161427514",
                    message_id=9934,
                    start=0,
                    length=1024 * 1024,
                    file_size=2 * 1024 * 1024,
                    is_media_player=True,
                    clean_name="test409_gc.mp4",
                    message=fake_msg,
                    session_id="sess_409_gc",
                ):
                    pass

        await asyncio.sleep(0.05)
        gc.collect()
        await asyncio.sleep(0)

        unretrieved = [
            ctx for ctx in loop_errors
            if "never retrieved" in str(ctx.get("message", ""))
            or isinstance(ctx.get("exception"), RustStreamCancelledError)
        ]
        assert unretrieved == [], f"Unexpected unretrieved loop errors: {unretrieved}"
    finally:
        loop.set_exception_handler(prev_handler)


@pytest.mark.asyncio
async def test_permanent_chunk_failure_aborts_instead_of_emitting_empty_gap():
    chunk_size = 512 * 1024
    file_size = 3 * chunk_size
    fake_doc = Document(
        id=9935,
        access_hash=445568,
        file_reference=b"ref_gap",
        date=None,
        mime_type="video/x-matroska",
        size=file_size,
        dc_id=4,
        thumbs=None,
        video_thumbs=None,
        attributes=[],
    )
    fake_msg = MagicMock(
        media=fake_doc,
        file=MagicMock(size=file_size, name="test_gap.mkv", mime_type="video/x-matroska"),
        date=None,
    )
    mock_client = MagicMock(loop=asyncio.get_running_loop())
    mock_client.session = MagicMock(dc_id=4)

    async def mock_call(s, req, flood_sleep_threshold=0):
        offset = getattr(req, "offset", 0)
        limit = getattr(req, "limit", chunk_size)
        if offset == chunk_size:
            raise RuntimeError("Simulated permanent chunk failure")
        res = MagicMock()
        marker = b"A" if offset < chunk_size else b"C"
        res.bytes = marker * limit
        return res

    mock_client._call = mock_call

    engine = StreamEngine()
    received = bytearray()

    _orig_sleep = asyncio.sleep

    async def _fast_sleep(_delay):
        await _orig_sleep(0)

    with patch("app.services.rust_bridge.rust_bridge.is_healthy", AsyncMock(return_value=False)), \
         patch("app.services.stream_engine.sender_pool.borrow") as mock_borrow, \
         patch("app.telegram.turbo_pool.turbo_pool_manager.get_pool", AsyncMock(return_value=MagicMock(workers={}))), \
         patch("app.telegram_client.TelegramClientManager.get_active_streaming_clients", AsyncMock(return_value=[mock_client])), \
         patch("app.services.stream_engine.asyncio.sleep", side_effect=_fast_sleep):
        mock_borrow.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
        mock_borrow.return_value.__aexit__ = AsyncMock(return_value=None)

        with pytest.raises((RuntimeError, ConnectionResetError)):
            async for chunk in engine.stream_media(
                client=mock_client,
                chat_id="6161427514",
                message_id=9935,
                start=0,
                length=file_size,
                file_size=file_size,
                is_media_player=True,
                clean_name="test_gap.mkv",
                message=fake_msg,
                session_id="sess_gap",
            ):
                received.extend(chunk)

    assert b"C" not in received, "Chunk 2 bytes must never be shifted into chunk 1's offset after chunk 1 fails"
    assert len(received) < file_size
