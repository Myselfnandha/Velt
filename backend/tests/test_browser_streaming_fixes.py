import asyncio
import inspect
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.routes import proxy_streaming, proxy_subtitles


# wait for the old ffmpeg process to exit on supersede so two encoders dont fight
@pytest.mark.asyncio
async def test_transmux_supersede_waits_and_reaps_previous_process():
    """Superseding a transmux stream must set stop_event, kill prev_proc, and await wait()."""
    proxy_streaming._ACTIVE_TRANSMUX_PROCS.clear()
    procs = []

    class FakeProc:
        def __init__(self, pid: int):
            self.pid = pid
            self.returncode = None
            self.stdin = MagicMock(write=MagicMock(), drain=AsyncMock(), close=MagicMock())
            self.stdout = MagicMock(read=AsyncMock(return_value=b""))
            self.stderr = MagicMock(read=AsyncMock(return_value=b""))
            self.kill_calls = 0
            self.wait_calls = 0

        def kill(self):
            self.kill_calls += 1

        async def wait(self):
            self.wait_calls += 1
            self.returncode = -9
            return -9

    pid_seq = 2000

    async def fake_exec(*args, **kwargs):
        nonlocal pid_seq
        pid_seq += 1
        p = FakeProc(pid_seq)
        procs.append(p)
        return p

    fake_msg = SimpleNamespace(
        id=101,
        media=SimpleNamespace(document=SimpleNamespace(id=1, access_hash=2, file_reference=b"r")),
        file=SimpleNamespace(name='movie"bad\n.mkv', size=10_000_000),
    )
    fake_client = MagicMock()
    fake_req = MagicMock()
    fake_req.method = "GET"
    fake_req.headers = {"X-Playback-Session-Id": "sess_reap_test"}
    fake_req.cookies = {}
    fake_req.query_params = {}
    fake_req.scope = {"server": ("127.0.0.1", 8088)}
    fake_req.url = SimpleNamespace(hostname="testserver")
    fake_req.client = SimpleNamespace(host="127.0.0.1")

    with patch("app.routes.proxy_streaming._resolve_streaming_client", new=AsyncMock(return_value=(fake_client, None, None, None))), \
         patch("app.routes.proxy_streaming.get_streamable_message", new=AsyncMock(return_value=fake_msg)), \
         patch("app.routes.proxy_streaming.stream_cache_service.get_cached_file", return_value=None), \
         patch("app.routes.proxy_streaming.asyncio.create_subprocess_exec", side_effect=fake_exec):
        resp1 = await proxy_streaming.handle_transmux_stream(chat_id="-100555", message_id=101, request=fake_req, ss=0.0)
        assert '"' not in resp1.headers["Content-Disposition"].split("filename=")[1].strip('"')

        resp2 = await proxy_streaming.handle_transmux_stream(chat_id="-100555", message_id=101, request=fake_req, ss=30.0)
        assert procs[0].kill_calls == 1
        assert procs[0].wait_calls >= 1
        assert procs[0].returncode == -9

        async for _ in resp2.body_iterator:
            break
        async for _ in resp1.body_iterator:
            break

    assert len(proxy_streaming._ACTIVE_TRANSMUX_PROCS) == 0
    assert all(p.wait_calls >= 1 for p in procs)


@pytest.mark.asyncio
async def test_cleanup_transmux_entry_reaps_even_if_kill_raises_process_lookup():
    class AlreadyExitedProc:
        returncode = None
        wait_called = False

        def kill(self):
            raise ProcessLookupError("already dead")

        async def wait(self):
            self.wait_called = True
            self.returncode = 0
            return 0

    proc = AlreadyExitedProc()
    stop_ev = asyncio.Event()
    await proxy_streaming._cleanup_transmux_entry((proc, stop_ev, None, None))
    assert stop_ev.is_set()
    assert proc.wait_called is True
    assert proc.returncode == 0


@pytest.mark.asyncio
async def test_stream_iterator_handle_close_closes_async_generator():
    closed = False

    async def sample_gen():
        nonlocal closed
        try:
            yield b"abc"
            await asyncio.sleep(10)
        finally:
            closed = True

    gen = sample_gen()
    first = await gen.__anext__()
    assert first == b"abc"
    assert inspect.getasyncgenstate(gen) == inspect.AGEN_SUSPENDED

    handle = proxy_streaming.StreamIteratorHandle(stop_event=asyncio.Event(), it=gen)
    await handle.close()
    assert closed is True


# closing the client socket mid-stream must aclose the fallback generator to free dc leases
@pytest.mark.asyncio
async def test_dl_fallback_gen_is_aclosed_on_disconnect():
    """If turbo_pool fails and /dl/ falls back to stream_engine, fallback_gen must be aclosed on disconnect."""
    fallback_closed = False

    async def failing_turbo_gen():
        yield b"a" * 5
        raise RuntimeError("turbo pool interrupted")

    async def fallback_stream_gen(**kwargs):
        nonlocal fallback_closed
        try:
            yield b"b" * 10
            await asyncio.sleep(10)
        finally:
            fallback_closed = True

    fake_pool = MagicMock()
    fake_pool.stream_byte_range = MagicMock(return_value=failing_turbo_gen())
    fake_pool.workers = {}

    fake_msg = SimpleNamespace(
        id=202,
        media=SimpleNamespace(document=SimpleNamespace(id=1, access_hash=2, file_reference=b"r")),
        file=SimpleNamespace(name="video.mp4", size=1000, mime_type="video/mp4"),
        date=None,
    )
    fake_client = MagicMock()
    fake_client.is_user_authorized = AsyncMock(return_value=True)
    fake_client.is_connected = MagicMock(return_value=True)
    tenant_uid = uuid.uuid4()
    fake_principal = SimpleNamespace(user_id=tenant_uid)

    fake_req = MagicMock()
    fake_req.method = "GET"
    fake_req.headers = {"User-Agent": "Mozilla/5.0", "Range": "bytes=0-999"}
    fake_req.cookies = {}
    fake_req.query_params = {}
    fake_req.state = SimpleNamespace(principal=fake_principal, grant=None)
    fake_req.client = SimpleNamespace(host="127.0.0.1")

    with patch("app.auth._get_verified_principal", return_value=fake_principal), \
         patch("app.telegram.client_manager.multi_tenant_manager.get_client", new=AsyncMock(return_value=fake_client)), \
         patch("app.routes.proxy_streaming.get_streamable_message", new=AsyncMock(return_value=fake_msg)), \
         patch("app.routes.proxy_streaming.utils._get_file_info", return_value=SimpleNamespace(dc_id=2, location=None)), \
         patch("app.routes.proxy_streaming.stream_cache_service.get_cached_file", return_value=None), \
         patch("app.routes.proxy_streaming._SLIDING_STREAM_BUFFER.get_slice", return_value=None), \
         patch("app.config.ADAPTIVE_MULTI_TURBO_ENABLED", True), \
         patch("app.telegram.turbo_pool.turbo_pool_manager.get_pool", new=AsyncMock(return_value=fake_pool)), \
         patch("app.routes.proxy_streaming.stream_engine.stream_media", side_effect=fallback_stream_gen):
        resp = await proxy_streaming.handle_proxy_download(chat_id="-100999", message_id=202, request=fake_req)
        assert resp.status_code == 206
        chunks = []
        async for chunk in resp.body_iterator:
            chunks.append(chunk)
            if len(chunks) >= 2:
                break
        await resp.body_iterator.aclose()

    assert fallback_closed is True


@pytest.mark.asyncio
async def test_prewarm_media_stream_deduplicates_and_avoids_double_tail():
    """Concurrent prewarm_media_stream calls should only spawn one prewarm_media task and no duplicate tail task."""
    proxy_streaming._ACTIVE_PREFETCH_TASKS.clear()
    spawned_names = []

    async def slow_prewarm(*args, **kwargs):
        await asyncio.sleep(0.05)

    def capture_spawn(coro, name="", task_logger=None):
        spawned_names.append(name)
        return asyncio.create_task(coro)

    fake_msg = SimpleNamespace(
        id=303,
        media=SimpleNamespace(document=SimpleNamespace(id=1, access_hash=2, file_reference=b"r", dc_id=2)),
        file=SimpleNamespace(size=10_000_000),
    )
    fake_client = MagicMock(_tenant_user_id=None, _turbo_slot=1)

    with patch("app.routes.proxy_streaming._SLIDING_STREAM_BUFFER.get_slice", return_value=None), \
         patch("app.routes.proxy_streaming._SLIDING_STREAM_BUFFER.get_tail_entry", return_value=None), \
         patch("app.routes.proxy_streaming.stream_buffer.prewarm_media", side_effect=slow_prewarm), \
         patch("app.task_utils.spawn_background_task", side_effect=capture_spawn):
        await asyncio.gather(
            proxy_streaming.prewarm_media_stream(fake_client, -100777, 303, fake_msg),
            proxy_streaming.prewarm_media_stream(fake_client, -100777, 303, fake_msg),
        )
        await asyncio.sleep(0.08)

    head_tasks = [n for n in spawned_names if n.startswith("prewarm_head_")]
    tail_tasks = [n for n in spawned_names if n.startswith("prewarm_tail_")]
    assert len(head_tasks) == 1
    assert len(tail_tasks) == 0


@pytest.mark.asyncio
async def test_probe_media_streams_coalesces_concurrent_requests_and_handles_empty_ffprobe():
    proxy_streaming._STREAM_PROBE_CACHE.clear()
    proxy_streaming._PROBE_INFLIGHT.clear()

    ffprobe_calls = 0
    gen_closed = False

    async def fake_stream_gen(**kwargs):
        nonlocal gen_closed
        try:
            yield b"\x00" * 1024
            await asyncio.sleep(0.05)
            yield b"\x00" * (2000 * 1024)
        finally:
            gen_closed = True

    class FakeProbeProc:
        returncode = 0

        async def communicate(self, input=None):
            return b'{"streams": [{"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080}], "format": {"duration": "120.0"}}', b""

    async def fake_ffprobe(*args, **kwargs):
        nonlocal ffprobe_calls
        ffprobe_calls += 1
        await asyncio.sleep(0.02)
        return FakeProbeProc()

    fake_msg = SimpleNamespace(
        id=404,
        media=SimpleNamespace(document=SimpleNamespace(id=1, access_hash=2, file_reference=b"r")),
        file=SimpleNamespace(name="movie.mkv", size=10_000_000),
    )
    fake_client = MagicMock()
    fake_req = MagicMock()

    with patch("app.routes.proxy_streaming._resolve_streaming_client", new=AsyncMock(return_value=(fake_client, None, None, None))), \
         patch("app.routes.proxy_streaming.get_streamable_message", new=AsyncMock(return_value=fake_msg)), \
         patch("app.routes.proxy_streaming.stream_cache_service.get_cached_file", return_value=None), \
         patch("app.routes.proxy_streaming._SLIDING_STREAM_BUFFER.get_slice", return_value=None), \
         patch("app.routes.proxy_streaming.stream_engine.stream_media", side_effect=fake_stream_gen), \
         patch("app.routes.proxy_streaming.asyncio.create_subprocess_exec", side_effect=fake_ffprobe):
        r1, r2 = await asyncio.gather(
            proxy_streaming.probe_media_streams("-100888", 404, fake_req),
            proxy_streaming.probe_media_streams("-100888", 404, fake_req),
        )

    assert ffprobe_calls == 1
    assert gen_closed is True
    assert r1["duration"] == 120.0
    assert r2["duration"] == 120.0


@pytest.mark.asyncio
async def test_v3_grant_token_valid_even_when_request_state_grant_missing():
    """If verify_auth returned early on tg_session cookie, ?grant=<v3_token> must still validate via playback_grant_service."""
    from app.services.playback_grants import playback_grant_service

    uid = uuid.uuid4()
    v3_token = playback_grant_service.issue_grant(
        user_id=uid,
        chat_id="-1001234",
        message_id=505,
        operation="stream",
        ttl_seconds=300,
    )
    fake_req = MagicMock()
    fake_req.query_params = {"grant": v3_token}
    fake_req.state = SimpleNamespace(principal=None, grant=None)
    fake_client = MagicMock()
    fake_client.is_connected = MagicMock(return_value=True)

    with patch("app.auth._get_verified_principal", return_value=None), \
         patch("app.telegram.client_manager.multi_tenant_manager.get_client", new=AsyncMock(return_value=fake_client)):
        client, _p, grant, tenant_uid = await proxy_streaming._resolve_streaming_client(
            fake_req, chat_id="-1001234", message_id=505, enforce_mt_guard=True
        )
        assert client is fake_client
        assert tenant_uid == uid
        assert grant is not None

        sub_client, sub_uid = await proxy_subtitles._resolve_subtitle_client(
            fake_req, chat_id="-1001234", message_id=505, enforce_mt_guard=True
        )
        assert sub_client is fake_client
        assert sub_uid == uid


@pytest.mark.asyncio
async def test_subtitle_client_enforces_mt_guard_and_rejects_invalid_grant():
    fake_req = MagicMock()
    fake_req.query_params = {"grant": "invalid.token.here"}
    fake_req.state = SimpleNamespace(principal=None, grant=None)

    with patch("app.auth._get_verified_principal", return_value=None):
        with pytest.raises(HTTPException) as exc_bad:
            await proxy_subtitles._resolve_subtitle_client(
                fake_req, chat_id="-1001234", message_id=505, enforce_mt_guard=True
            )
        assert exc_bad.value.status_code == 403

    fake_req_no_auth = MagicMock()
    fake_req_no_auth.query_params = {}
    fake_req_no_auth.state = SimpleNamespace(principal=None, grant=None)
    with patch("app.auth._get_verified_principal", return_value=None), \
         patch("app.config.MULTI_TENANT_STREAMING_ENABLED", True):
        with pytest.raises(HTTPException) as exc_401:
            await proxy_subtitles._resolve_subtitle_client(
                fake_req_no_auth, chat_id="-1001234", message_id=505, enforce_mt_guard=True
            )
        assert exc_401.value.status_code == 401
