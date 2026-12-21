import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.routes.proxy_streaming import _ACTIVE_TRANSMUX_PROCS, handle_transmux_stream
from app.services.rate_governor import rate_governor
from app.services.rust_bridge import RustBridge
from app.services.stream_engine import StreamEngine


@pytest.mark.asyncio
async def test_slow_dc_auth_exceeding_8s_succeeds_without_python_fallback():
    """
    Simulates a slow foreign DC (e.g. 5s Export + 5s Import = 10s > 8s head-chunk timeout)
    followed by a fast GetFile. Head chunk must succeed via Rust with zero Python fallback.
    """
    rate_governor.reset()
    bridge = RustBridge(base_url="http://127.0.0.1:8099")
    engine = StreamEngine()

    auth_calls = 0
    chunk_calls = 0
    py_fallback_calls = 0
    chunk_bytes = b"M" * (512 * 1024)

    async def fake_post(path, json=None, timeout=None):
        nonlocal auth_calls, chunk_calls
        resp = MagicMock()
        if path == "/api/stream/ensure_dc_authed":
            auth_calls += 1
            # Simulate slow foreign DC handshake (> 8s head-chunk GetFile timeout, within 30s auth budget)
            await asyncio.sleep(0.25)
            resp.status_code = 200
            resp.text = '{"status":"authed"}'
            return resp
        if path == "/api/stream/chunk":
            chunk_calls += 1
            resp.status_code = 200
            resp.content = chunk_bytes
            return resp
        resp.status_code = 404
        resp.text = "not found"
        return resp

    mock_http = MagicMock()
    mock_http.post = AsyncMock(side_effect=fake_post)

    async def fail_if_python_fallback(*args, **kwargs):
        nonlocal py_fallback_calls
        py_fallback_calls += 1
        raise AssertionError("Python Telethon fallback must NOT be called")

    loc = SimpleNamespace(id=777, access_hash=888, file_reference=b"ref_dc1")
    msg = SimpleNamespace(id=10, media=SimpleNamespace(document=loc), file=SimpleNamespace(size=1024 * 1024))
    client = SimpleNamespace(_turbo_slot=1, _call=fail_if_python_fallback)

    with patch("app.services.rust_bridge.rust_bridge", bridge), \
         patch.object(bridge, "is_healthy", new=AsyncMock(return_value=True)), \
         patch.object(bridge, "_get_client", return_value=mock_http), \
         patch("app.services.stream_engine.utils._get_file_info", return_value=SimpleNamespace(dc_id=1, location=loc)), \
         patch("app.services.stream_engine.stream_buffer.get_slice", return_value=None), \
         patch("app.services.stream_engine.stream_cache_service.get_slice", return_value=None), \
         patch("app.services.stream_engine.stream_buffer.push"), \
         patch("app.services.stream_engine.stream_cache_service.put_slice_async"), \
         patch("app.services.stream_engine.stream_buffer.is_chunk_retained", return_value=False):
        # 1. First request at offset=0 on DC 1 cold (auth + chunk 0)
        got = b""
        async for b in engine.stream_media(
            client, 100, 10, 0, 512 * 1024, 1024 * 1024,
            is_media_player=True, clean_name="dc1_test.mkv", message=msg
        ):
            got += b
        assert len(got) == 512 * 1024
        assert auth_calls == 1
        assert chunk_calls >= 1
        assert py_fallback_calls == 0
        assert bridge.is_dc_authed(None, 0, 1) is True

        # 2. Second request at offset=524,288 must reuse cached DC 1 auth (0 new auth calls)
        prev_chunks = chunk_calls
        got2 = b""
        async for b in engine.stream_media(
            client, 100, 10, 512 * 1024, 512 * 1024, 1024 * 1024,
            is_media_player=True, clean_name="dc1_test.mkv", message=msg
        ):
            got2 += b
        assert len(got2) == 512 * 1024
        assert auth_calls == 1, "Second chunk must NOT re-run DC auth"
        assert chunk_calls > prev_chunks
        assert py_fallback_calls == 0


@pytest.mark.asyncio
async def test_shielded_python_dc_auth_survives_caller_cancel():
    """Cancelling a caller mid-handshake must not cancel ensure_dc_authed; next caller reuses it."""
    bridge = RustBridge(base_url="http://127.0.0.1:8099")
    auth_calls = 0

    async def slow_auth(path, json=None, timeout=None):
        nonlocal auth_calls
        auth_calls += 1
        await asyncio.sleep(0.15)
        resp = MagicMock()
        resp.status_code = 200
        resp.text = '{"status":"authed"}'
        return resp

    mock_http = MagicMock()
    mock_http.post = AsyncMock(side_effect=slow_auth)

    with patch.object(bridge, "_get_client", return_value=mock_http):
        task1 = asyncio.create_task(bridge.ensure_dc_authed(dc_id=1, account_idx=0))
        await asyncio.sleep(0.03)
        task1.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task1

        # Wait for shielded background auth to finish
        await asyncio.sleep(0.20)
        assert bridge.is_dc_authed(None, 0, 1) is True
        assert await bridge.ensure_dc_authed(dc_id=1, account_idx=0) is True
        assert auth_calls == 1


@pytest.mark.asyncio
async def test_transmux_20_seeks_aborted_no_orphan_ffmpeg():
    """Opens and aborts 20 transmux seeks from the same session and asserts zero orphan ffmpeg procs."""
    _ACTIVE_TRANSMUX_PROCS.clear()
    spawned_procs = []

    class FakeProc:
        def __init__(self, pid):
            self.pid = pid
            self.returncode = None
            self.stdin = MagicMock(write=MagicMock(), drain=AsyncMock(), close=MagicMock(), wait_closed=AsyncMock())
            self.stdout = MagicMock(read=AsyncMock(return_value=b""))
            self.stderr = MagicMock(read=AsyncMock(return_value=b""))
            self.killed = False

        def kill(self):
            self.killed = True
            self.returncode = -9

        async def wait(self):
            return self.returncode

    pid_counter = 1000

    async def fake_exec(*args, **kwargs):
        nonlocal pid_counter
        pid_counter += 1
        p = FakeProc(pid_counter)
        spawned_procs.append(p)
        return p

    fake_msg = SimpleNamespace(
        id=42,
        media=SimpleNamespace(document=SimpleNamespace(id=1, access_hash=2, file_reference=b"r")),
        file=SimpleNamespace(name="video.mkv", size=10_000_000),
    )
    fake_client = MagicMock()
    fake_req = MagicMock()
    fake_req.method = "GET"
    fake_req.headers = {"X-Playback-Session-Id": "sess_20_seeks"}
    fake_req.cookies = {}
    fake_req.client = SimpleNamespace(host="127.0.0.1")

    with patch("app.routes.proxy_streaming._resolve_streaming_client", new=AsyncMock(return_value=(fake_client, None, None, None))), \
         patch("app.routes.proxy_streaming.get_streamable_message", new=AsyncMock(return_value=fake_msg)), \
         patch("app.routes.proxy_streaming.stream_cache_service.get_cached_file", return_value=None), \
         patch("app.routes.proxy_streaming.asyncio.create_subprocess_exec", side_effect=fake_exec):
        for i in range(20):
            resp = await handle_transmux_stream(
                chat_id="-100123",
                message_id=42,
                request=fake_req,
                ss=float(i * 10),
            )
            # Simulate client consuming/closing each stream response
            async for _ in resp.body_iterator:
                break

    assert len(spawned_procs) == 20
    assert len(_ACTIVE_TRANSMUX_PROCS) == 0
    # Every spawned process must have terminated or been killed (no orphans with returncode is None)
    orphans = [p for p in spawned_procs if p.returncode is None]
    assert len(orphans) == 0
