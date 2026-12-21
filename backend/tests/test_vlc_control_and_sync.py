import asyncio
import http.server
import json
import threading
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from app.routes import proxy_vlc
from app.services.playback_tracker import playback_tracker
from app.services.stream_engine import StreamEngine


@pytest.mark.asyncio
async def test_backward_seek_and_stale_session_protection():
    await playback_tracker.ainit_db()
    cid = "-10088801"
    mid = 5001
    fname = "BackwardSeek.mkv"
    await playback_tracker.aremove_progress(cid, mid)

    playback_tracker.register_playback_session(cid, mid, "sess_old", started_at=100.0)
    await playback_tracker.aupdate_progress(
        cid, mid, fname, last_position_seconds=120.0, duration_seconds=600.0, allow_backward=True, session_id="sess_old"
    )
    prog = await playback_tracker.aget_playback_progress(cid, mid)
    assert prog is not None
    assert prog["last_position_seconds"] == 120.0

    # Backward seek to 5s (< 10s) must persist when allow_backward=True
    await playback_tracker.aupdate_progress(
        cid, mid, fname, last_position_seconds=5.0, duration_seconds=600.0, allow_backward=True, session_id="sess_old"
    )
    prog2 = await playback_tracker.aget_playback_progress(cid, mid)
    assert prog2 is not None
    assert prog2["last_position_seconds"] == 5.0

    # Newer session supersedes sess_old -> stale updates from sess_old must be ignored
    playback_tracker.register_playback_session(cid, mid, "sess_new", started_at=200.0)
    await playback_tracker.aupdate_progress(
        cid, mid, fname, last_position_seconds=300.0, duration_seconds=600.0, allow_backward=True, session_id="sess_old"
    )
    prog3 = await playback_tracker.aget_playback_progress(cid, mid)
    assert prog3 is not None
    assert prog3["last_position_seconds"] == 5.0
    await playback_tracker.aremove_progress(cid, mid)


def test_resolve_vlc_resume_ignores_byte_offsets():
    prog = {
        "last_position_seconds": 0.0,
        "duration_seconds": 1000.0,
        "percent": 0.0,
        "last_byte_offset": 500_000_000,
    }
    start_sec, resume_sec = proxy_vlc._resolve_vlc_resume_seconds(prog, 1000, 1_000_000_000)
    assert start_sec == 0
    assert resume_sec == 0


@pytest.mark.asyncio
async def test_vlc_restore_after_init_and_buffering_preservation(monkeypatch):
    await playback_tracker.ainit_db()
    cid = "-10088802"
    mid = 5002
    fname = "RestoreAndBuffer.mkv"
    await playback_tracker.aremove_progress(cid, mid)
    await playback_tracker.aupdate_progress(cid, mid, fname, last_position_seconds=250.0, duration_seconds=1000.0)

    seek_commands = []
    polls = [
        # Startup before media init (len=-1, time=0) -> must NOT overwrite 250s
        {"state": "opening", "time": 0, "length": -1, "position": 0.0, "currentplid": 3},
        # Initialized at 0s -> monitor must issue seek&val=245
        {"state": "playing", "time": 0, "length": 1000, "position": 0.0, "currentplid": 3},
        # Seek settled at 245s
        {"state": "playing", "time": 245, "length": 1000, "position": 0.245, "currentplid": 3},
        # Buffering / transient 0 -> must preserve 245s
        {"state": "buffering", "time": 0, "length": 0, "position": 0.0, "currentplid": 3},
        # HTTP 500 temporary telemetry failure
        None,
        # Paused at 260s
        {"state": "paused", "time": 260, "length": 1000, "position": 0.26, "currentplid": 3},
    ]
    idx = {"i": 0}

    class MockVlcHttp(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/requests/playlist.json"):
                body = json.dumps({
                    "id": "0", "type": "node", "children": [
                        {"id": "3", "type": "leaf", "uri": f"http://127.0.0.1:8088/dl/{cid}/{mid}/{fname}?playback_token=t", "current": "current"}
                    ]
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if "command=seek" in self.path:
                seek_commands.append(self.path)
                body = json.dumps({"state": "playing", "time": 245, "length": 1000, "position": 0.245, "currentplid": 3}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            cur = polls[min(idx["i"], len(polls) - 1)]
            idx["i"] += 1
            if cur is None:
                self.send_response(500)
                self.end_headers()
                return
            body = json.dumps(cur).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockVlcHttp)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    try:
        class FakeProc:
            def poll(self):
                return None if idx["i"] < len(polls) else 0

            def wait(self):
                return 0

        orig_sleep = asyncio.sleep

        async def fast_sleep(_sec):
            await orig_sleep(0.005)

        monkeypatch.setattr(proxy_vlc.asyncio, "sleep", fast_sleep)

        await proxy_vlc._wait_and_notify_vlc_exit(
            FakeProc(),
            cid,
            mid,
            http_port=port,
            http_password="pw",
            items_meta={(cid, mid): {"filename": fname, "file_size": 500_000_000}},
            resume_targets={(cid, mid): 245},
        )
        assert any("val=245" in cmd for cmd in seek_commands)
        prog = await playback_tracker.aget_playback_progress(cid, mid)
        assert prog is not None
        assert prog["last_position_seconds"] == 260.0
        await playback_tracker.aremove_progress(cid, mid)
    finally:
        srv.shutdown()


@pytest.mark.asyncio
async def test_seek_generation_cancels_obsolete_wire_task_and_rust_session():
    engine = StreamEngine()
    from app.services.stream_engine import ChunkTask

    cancelled_wire = False

    async def slow_wire():
        nonlocal cancelled_wire
        try:
            await asyncio.sleep(10.0)
        except asyncio.CancelledError:
            cancelled_wire = True
            raise

    wt = asyncio.create_task(slow_wire())
    await asyncio.sleep(0)
    ckey = ("12345", 99, 0, "sess_seek_test", "default", "default")
    ct = ChunkTask(ckey, generation=0, is_urgent=True)
    ct.wire_task = wt
    engine._chunk_task_registry[ckey] = ct

    with patch("app.services.rust_bridge.rust_bridge.cancel_session", AsyncMock(return_value=True)) as mock_cancel:
        gen = engine.advance_seek_generation("12345", 99, 5_000_000, tenant_id="default", account_id="default", session_id="sess_seek_test")
        assert gen == 1
        await asyncio.sleep(0.02)
        assert cancelled_wire is True
        assert ct.future.cancelled()
        mock_cancel.assert_awaited_once()
