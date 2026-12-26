"""Targeted tests for stream_engine, MTProtoSenderPool, and pytest log isolation fixes."""

import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from telethon import errors as tg_errors

from app.services.stream_engine import StreamEngine
from app.telegram_client import MTProtoSenderPool, TelegramClientManager


def _make_fake_message(doc_id: int, access_hash: int, file_ref: bytes, dc_id: int = 1):
    loc = SimpleNamespace(id=doc_id, access_hash=access_hash, file_reference=file_ref)
    media = SimpleNamespace(document=loc)
    return SimpleNamespace(media=media, _dc_id=dc_id)


@pytest.mark.asyncio
async def test_stream_wire_progress_logs_delta_and_global_separately(caplog, monkeypatch):
    """Progress log must distinguish per-stream delta from process-global cumulative Wire counters."""
    engine = StreamEngine()
    fake_client = MagicMock()
    fake_client.session = SimpleNamespace(dc_id=1)
    primary_loc = SimpleNamespace(id=101, access_hash=202, file_reference=b"ref-primary")
    fake_msg = _make_fake_message(101, 202, b"ref-primary", dc_id=1)

    telemetry_seq = [
        {"chunks_served": 100, "bytes_delivered_mb": 50.0, "avg_latency_ms": 900.0, "python_fallback_chunks": 25},
        {"chunks_served": 103, "bytes_delivered_mb": 51.5, "avg_latency_ms": 950.0, "python_fallback_chunks": 26},
    ]
    call_idx = {"i": 0}

    def fake_get_telemetry():
        idx = min(call_idx["i"], len(telemetry_seq) - 1)
        call_idx["i"] += 1
        return dict(telemetry_seq[idx])

    fake_rb = SimpleNamespace(
        get_telemetry=fake_get_telemetry,
        is_healthy=AsyncMock(return_value=True),
        _is_account_circuit_open=lambda *a, **kw: False,
        is_dc_authed=lambda *a, **kw: True,
        stream_chunk=AsyncMock(return_value=b"x" * (512 * 1024)),
        python_fallback_chunks=25,
    )

    chunk_fetched = {"done": False}

    async def fake_stream_chunk(**_kwargs):
        chunk_fetched["done"] = True
        return b"x" * (512 * 1024)

    fake_rb.stream_chunk = AsyncMock(side_effect=fake_stream_chunk)

    def fake_time():
        return 1006.0 if chunk_fetched["done"] else 1000.0

    with (
        patch.object(TelegramClientManager, "get_relay_channel_id", return_value=None),
        patch.object(TelegramClientManager, "get_active_streaming_clients", new=AsyncMock(return_value=[fake_client])),
        patch("app.services.stream_engine.utils._get_file_info", return_value=SimpleNamespace(location=primary_loc, dc_id=1)),
        patch("app.services.stream_engine.stream_buffer.get_slice", return_value=None),
        patch("app.services.stream_engine.stream_buffer.push"),
        patch("app.services.stream_engine.stream_buffer.is_chunk_retained", return_value=False),
        patch("app.services.stream_engine.stream_cache_service.get_slice", return_value=None),
        patch("app.services.stream_engine.stream_cache_service.put_slice_async"),
        patch("app.services.stream_engine.rate_governor.is_client_cooling_down", return_value=False),
        patch("app.services.stream_engine.rate_governor.acquire_chunk_slot", new=AsyncMock()),
        patch("app.services.rust_bridge.rust_bridge", fake_rb),
        patch("app.services.stream_engine.time.time", side_effect=fake_time),
        caplog.at_level(logging.INFO, logger="stream_engine"),
    ):
        chunks = []
        async for ch in engine.stream_media(
            client=fake_client,
            chat_id=12345,
            message_id=1,
            start=0,
            length=512 * 1024,
            file_size=512 * 1024,
            clean_name="wire_delta_test.mkv",
            message=fake_msg,
        ):
            chunks.append(ch)

    assert len(b"".join(chunks)) == 512 * 1024
    progress_lines = [r.message for r in caplog.records if "Progress:" in r.message]
    assert len(progress_lines) >= 1
    line = progress_lines[0]
    assert "StreamWire(delta): Rust=+3 (+1.50MB) / PyFallback=+1" in line
    assert "GlobalWire(proc): Rust=103 (51.50MB, avg 950.0ms) / PyFallback=26" in line


# one worker hitting ChannelPrivate should refresh the file loc without tearing down healthy peers
@pytest.mark.asyncio
async def test_channel_private_error_resets_file_loc_and_keeps_healthy_third_worker():
    """When worker #2 hits ChannelPrivateError, retry on primary must use primary's file_loc
    and worker #3 must remain in the pool."""
    engine = StreamEngine()
    primary = MagicMock(name="primary")
    primary.session = SimpleNamespace(dc_id=1)
    sec_bad = MagicMock(name="sec_bad")
    sec_bad.session = SimpleNamespace(dc_id=1)
    sec_good = MagicMock(name="sec_good")
    sec_good.session = SimpleNamespace(dc_id=1)

    primary_loc = SimpleNamespace(id=1, access_hash=11, file_reference=b"primary-ref")
    sec_bad_loc = SimpleNamespace(id=2, access_hash=22, file_reference=b"bad-ref")
    sec_good_loc = SimpleNamespace(id=3, access_hash=33, file_reference=b"good-ref")
    msg = _make_fake_message(1, 11, b"primary-ref", dc_id=1)

    seen_locs = []

    async def fake_primary_call(_sender, req, flood_sleep_threshold=0):
        seen_locs.append(("primary", req.location.id))
        return SimpleNamespace(bytes=b"P" * (512 * 1024))

    async def fake_bad_call(_sender, req, flood_sleep_threshold=0):
        seen_locs.append(("sec_bad", req.location.id))
        raise tg_errors.ChannelPrivateError(request=None)

    async def fake_good_call(_sender, req, flood_sleep_threshold=0):
        seen_locs.append(("sec_good", req.location.id))
        return SimpleNamespace(bytes=b"G" * (512 * 1024))

    primary._call = AsyncMock(side_effect=fake_primary_call)
    sec_bad._call = AsyncMock(side_effect=fake_bad_call)
    sec_good._call = AsyncMock(side_effect=fake_good_call)

    async def fake_get_fresh_msg(c, _cid, _mid, force_refresh=False):
        if c is sec_bad:
            return _make_fake_message(2, 22, b"bad-ref", dc_id=1)
        if c is sec_good:
            return _make_fake_message(3, 33, b"good-ref", dc_id=1)
        return msg

    fake_rb = SimpleNamespace(
        get_telemetry=lambda: {"chunks_served": 0, "bytes_delivered_mb": 0.0, "avg_latency_ms": 0.0, "python_fallback_chunks": 0},
        is_healthy=AsyncMock(return_value=False),
        _is_account_circuit_open=lambda *a, **kw: False,
        is_dc_authed=lambda *a, **kw: False,
        python_fallback_chunks=0,
    )

    class _FakeBorrowCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return False

    with (
        patch.object(TelegramClientManager, "get_relay_channel_id", return_value=None),
        patch.object(TelegramClientManager, "get_active_streaming_clients", new=AsyncMock(return_value=[primary, sec_bad, sec_good])),
        patch("app.services.stream_engine.utils._get_file_info", side_effect=lambda m: SimpleNamespace(location=m.document, dc_id=1)),
        patch("app.services.stream_engine.sender_pool.borrow", return_value=_FakeBorrowCtx()),
        patch("app.services.stream_engine.stream_buffer.get_slice", return_value=None),
        patch("app.services.stream_engine.stream_buffer.push"),
        patch("app.services.stream_engine.stream_buffer.is_chunk_retained", return_value=False),
        patch("app.services.stream_engine.stream_cache_service.get_slice", return_value=None),
        patch("app.services.stream_engine.stream_cache_service.put_slice_async"),
        patch("app.services.stream_engine.rate_governor.is_client_cooling_down", return_value=False),
        patch("app.services.stream_engine.rate_governor.acquire_chunk_slot", new=AsyncMock()),
        patch("app.services.rust_bridge.rust_bridge", fake_rb),
    ):
        total_bytes = b""
        async for ch in engine.stream_media(
            client=primary,
            chat_id=99999,
            message_id=42,
            start=0,
            length=3 * 512 * 1024,
            file_size=3 * 512 * 1024,
            clean_name="pool_drop_test.mkv",
            message=msg,
            get_fresh_message_fn=fake_get_fresh_msg,
        ):
            total_bytes += ch

    assert len(total_bytes) == 3 * 512 * 1024
    assert ("primary", 1) in seen_locs
    assert ("primary", 2) not in seen_locs
    assert ("sec_good", 3) in seen_locs


@pytest.mark.asyncio
async def test_sender_pool_acquire_respects_export_auth_cooldown_and_records_floodwait():
    """MTProtoSenderPool.acquire() must record FloodWait from _borrow_exported_sender
    into _export_auth_cooldowns and skip repeated borrow calls during cooldown."""
    pool = MTProtoSenderPool(max_per_dc=4)
    fake_client = MagicMock()
    fake_client.session = SimpleNamespace(dc_id=5)
    fake_client._borrowed_senders = {}
    fake_client.is_connected = lambda: True

    borrow_mock = AsyncMock(side_effect=tg_errors.FloodWaitError(request=None, capture=120))
    fake_client._borrow_exported_sender = borrow_mock

    with (
        patch.object(pool, "_ensure_keepalive"),
        patch.object(pool, "_create_sender", new=AsyncMock(side_effect=RuntimeError("skip create"))),
    ):
        with pytest.raises(RuntimeError, match="Unable to establish MTProto connection for DC 1"):
            await pool.acquire(fake_client, 1, priority=True)
        first_calls = borrow_mock.await_count
        assert first_calls >= 1
        assert (id(fake_client), 1) in pool._export_auth_cooldowns

        with pytest.raises(RuntimeError, match="Unable to establish MTProto connection for DC 1"):
            await pool.acquire(fake_client, 1, priority=True)
        assert borrow_mock.await_count == first_calls


def test_conftest_strips_live_data_dir_file_handlers():
    """Verify live backend/data/tg_power_suite.log is never left attached on the root logger."""
    live_data_dir = (Path(__file__).resolve().parents[1] / "data").resolve()
    for h in logging.getLogger().handlers:
        base_fn = getattr(h, "baseFilename", None)
        if base_fn:
            rp = Path(base_fn).resolve()
            assert rp != live_data_dir and live_data_dir not in rp.parents
