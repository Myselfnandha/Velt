import asyncio
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from telethon.errors import FloodWaitError
from telethon.tl.types import (
    DocumentAttributeFilename,
    DocumentAttributeVideo,
    InputMessagesFilterDocument,
    InputMessagesFilterVideo,
)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.db.session as db_session
from app.db.models.media_index import MediaIndex, MediaIndexCursor
from app.main import app
from app.services.media_indexer import (
    MediaIndexerService,
    PARSER_VERSION,
    upsert_media_rows,
)


def _make_fake_msg(
    msg_id: int,
    filename: str = "Movie.2024.1080p.mkv",
    *,
    doc_id: int | None = None,
    size: int = 1_500_000_000,
    duration: int = 5400,
    width: int = 1920,
    height: int = 1080,
    has_thumb: bool = True,
    ts: int = 1_700_000_000,
):
    attrs = [
        DocumentAttributeVideo(duration=duration, w=width, h=height),
        DocumentAttributeFilename(file_name=filename),
    ]
    doc = SimpleNamespace(
        id=doc_id if doc_id is not None else (900000 + msg_id),
        size=size,
        mime_type="video/x-matroska" if filename.endswith(".mkv") else "video/mp4",
        attributes=attrs,
        thumbs=[SimpleNamespace(type="m")] if has_thumb else [],
    )
    media = SimpleNamespace(document=doc, photo=None)
    file_obj = SimpleNamespace(
        name=filename,
        size=size,
        mime_type=doc.mime_type,
    )
    return SimpleNamespace(
        id=msg_id,
        date=datetime.fromtimestamp(ts + msg_id, tz=timezone.utc),
        media=media,
        file=file_obj,
        video=doc,
    )


@pytest_asyncio.fixture
async def isolated_db(tmp_path, monkeypatch):
    db_path = tmp_path / "test_media_index.db"
    monkeypatch.setattr(db_session, "DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    await db_session.close_db()
    await db_session.init_db()
    yield db_path
    await db_session.close_db()


@pytest.mark.asyncio
async def test_backfill_interrupted_resumes_from_oldest_msg_id(isolated_db, tmp_path):
    """(a) Backfill interrupted mid-chat resets scanning->idle and resumes from oldest_msg_id."""
    indexer = MediaIndexerService(thumb_dir=tmp_path / "thumbs")
    msgs = [_make_fake_msg(i, f"Film.{i}.1080p.mp4", doc_id=1000 + i) for i in range(1, 7)]

    class InterruptingClient:
        def __init__(self):
            self.calls = []
            self.fail_on_page = 2
            self.page_calls = 0

        async def iter_messages(self, entity, **kwargs):
            self.calls.append((type(kwargs.get("filter")).__name__, kwargs.get("offset_id", 0), kwargs.get("reverse", False)))
            if isinstance(kwargs.get("filter"), InputMessagesFilterDocument):
                return
            self.page_calls += 1
            if self.page_calls == self.fail_on_page:
                raise RuntimeError("Simulated mid-chat crash")
            offset_id = kwargs.get("offset_id", 0) or 10**9
            limit = kwargs.get("limit", 2)
            # Newest -> oldest (no reverse)
            matching = [m for m in sorted(msgs, key=lambda x: x.id, reverse=True) if m.id < offset_id][:limit]
            for m in matching:
                yield m

        async def get_messages(self, entity, ids=None):
            return [_make_fake_msg(i) for i in (ids or [])]

    client = InterruptingClient()
    with pytest.raises(RuntimeError, match="Simulated mid-chat crash"):
        await indexer.scan_chat(client, SimpleNamespace(id=-1001, title="Movies"), chat_id="-1001", chat_title="Movies", batch_size=2)

    # Verify crash left cursor in 'scanning' -> 'error' or simulate crash leaving 'scanning'
    sm = db_session.get_sessionmaker()
    async with sm() as s:
        cur = (await s.execute(select(MediaIndexCursor).where(MediaIndexCursor.chat_id == "-1001"))).scalar_one()
        assert cur.oldest_msg_id == 5  # First batch of 2 fetched IDs 6 and 5
        assert cur.backfill_done is False
        cur.status = "scanning"  # Simulate hard process kill mid-scan
        await s.commit()

    recovered = await indexer.recover_crashed_scans()
    assert recovered == 1

    # Verify exponential retry backoff was scheduled, then simulate backoff expiry for immediate resume
    async with sm() as s:
        cur = (await s.execute(select(MediaIndexCursor).where(MediaIndexCursor.chat_id == "-1001"))).scalar_one()
        assert cur.flood_wait_until is not None and cur.flood_wait_until > time.time()
        cur.flood_wait_until = None
        await s.commit()

    # Resume with healthy client: Pass 2 must start at offset_id=5 without reverse=True
    client.fail_on_page = 999
    client.calls.clear()
    res = await indexer.scan_chat(client, SimpleNamespace(id=-1001, title="Movies"), chat_id="-1001", chat_title="Movies", batch_size=2)
    assert res["status"] == "complete"

    # First backward call must use offset_id=5 and reverse=False
    backward_video_calls = [c for c in client.calls if c[0] == "InputMessagesFilterVideo" and not c[2]]
    assert backward_video_calls[0][1] == 5

    async with sm() as s:
        rows = (await s.execute(select(MediaIndex).where(MediaIndex.chat_id == "-1001"))).scalars().all()
        assert len(rows) == 6
        assert all(r.parser_version == PARSER_VERSION for r in rows)


@pytest.mark.asyncio
async def test_flood_wait_global_gate_pauses_concurrent_task(isolated_db, tmp_path):
    """(b) FloodWaitError on one scan task pauses the other concurrent task via global gate."""
    indexer = MediaIndexerService(thumb_dir=tmp_path / "thumbs")
    gate_timestamps = []

    class FloodClient:
        def __init__(self):
            self.flood_triggered = False

        async def iter_messages(self, entity, **kwargs):
            cid = getattr(entity, "id", entity)
            gate_timestamps.append((cid, time.monotonic()))
            if isinstance(kwargs.get("filter"), InputMessagesFilterDocument):
                return
            if cid == 1 and not self.flood_triggered and kwargs.get("offset_id", 0) == 0:
                self.flood_triggered = True
                err = FloodWaitError(request=None, capture=0)
                err.seconds = 0.35
                raise err
            if kwargs.get("offset_id", 0) == 0:
                yield _make_fake_msg(10 + cid, f"Video.{cid}.mp4", doc_id=500 + cid)

        async def get_messages(self, entity, ids=None):
            return [_make_fake_msg(i) for i in (ids or [])]

    client = FloodClient()
    start = time.monotonic()
    await asyncio.gather(
        indexer.scan_chat(client, SimpleNamespace(id=1, title="Chat1"), chat_id="1", account_key="acct1", batch_size=10),
        indexer.scan_chat(client, SimpleNamespace(id=2, title="Chat2"), chat_id="2", account_key="acct1", batch_size=10),
    )
    elapsed = time.monotonic() - start
    assert elapsed >= 0.30
    assert indexer.get_flood_until("acct1") > 0


@pytest.mark.asyncio
async def test_thumbnails_on_demand_and_disk_cached(isolated_db, tmp_path):
    """(c) Thumbnails are never fetched during scan, fetched only on demand, and disk-cached."""
    thumb_dir = tmp_path / "thumbs"
    indexer = MediaIndexerService(thumb_dir=thumb_dir, thumb_rate_delay=0.0)

    class ThumbClient:
        def __init__(self):
            self.download_calls = 0

        async def iter_messages(self, entity, **kwargs):
            if isinstance(kwargs.get("filter"), InputMessagesFilterVideo) and kwargs.get("offset_id", 0) == 0:
                yield _make_fake_msg(101, "Thumb.Test.2024.mp4", doc_id=777)

        async def get_messages(self, entity, ids=None):
            if isinstance(ids, list):
                return [_make_fake_msg(i) for i in ids]
            return _make_fake_msg(int(ids))

        async def download_media(self, msg, file=None, thumb=None):
            self.download_calls += 1
            if int(msg.id) == 999:
                return None
            return b"\xff\xd8\xff\xe0FAKEJPEG"

    client = ThumbClient()
    await indexer.scan_chat(client, SimpleNamespace(id=42, title="C42"), chat_id="42", batch_size=10)
    assert client.download_calls == 0  # Zero thumb fetches during scan

    # First on-demand request fetches from Telegram and caches to disk
    data1 = await indexer.get_thumbnail("42", 101, client=client)
    assert data1 == b"\xff\xd8\xff\xe0FAKEJPEG"
    assert client.download_calls == 1

    # Second request hits disk cache without calling download_media
    data2 = await indexer.get_thumbnail("42", 101, client=client)
    assert data2 == b"\xff\xd8\xff\xe0FAKEJPEG"
    assert client.download_calls == 1

    # Missing thumb writes negative-cache marker so it is not re-requested
    missing1 = await indexer.get_thumbnail("42", 999, client=client)
    assert missing1 is None
    assert client.download_calls == 2
    missing2 = await indexer.get_thumbnail("42", 999, client=client)
    assert missing2 is None
    assert client.download_calls == 2
    await indexer.stop()


@pytest.mark.asyncio
async def test_coalesce_collapse_and_series_over_500(isolated_db, tmp_path):
    """(d) COALESCE(document_id, 'row:' || id) collapse + category=series > 500 items + shows endpoints."""
    sm = db_session.get_sessionmaker()
    now = time.time()
    rows = []

    # 2 rows with SAME document_id across 2 chats -> should collapse to 1 item with source_count=2
    rows.append({
        "user_id": "default", "chat_id": "10", "chat_title": "Alpha", "message_id": 1,
        "document_id": "doc_shared_1", "filename": "Inception.2010.1080p.mkv", "title": "Inception",
        "file_size": 1000, "duration": 7200, "width": 1920, "height": 1080, "resolution": "1080p",
        "mime_type": "video/x-matroska", "is_series": False, "series_name": None, "show_key": None,
        "season": None, "episode": None, "year": 2010, "date": 1700000100, "has_thumb": True,
        "is_mkv": True, "parser_version": 1, "created_at": now, "updated_at": now,
    })
    rows.append({
        "user_id": "default", "chat_id": "20", "chat_title": "Beta", "message_id": 2,
        "document_id": "doc_shared_1", "filename": "Inception.2010.1080p.mkv", "title": "Inception",
        "file_size": 1000, "duration": 7200, "width": 1920, "height": 1080, "resolution": "1080p",
        "mime_type": "video/x-matroska", "is_series": False, "series_name": None, "show_key": None,
        "season": None, "episode": None, "year": 2010, "date": 1700000090, "has_thumb": True,
        "is_mkv": True, "parser_version": 1, "created_at": now, "updated_at": now,
    })
    # 2 rows with NULL document_id -> must NOT collapse with each other (row:<id>)
    rows.append({
        "user_id": "default", "chat_id": "10", "chat_title": "Alpha", "message_id": 3,
        "document_id": None, "filename": "NoDocA.mp4", "title": "NoDocA",
        "file_size": 500, "duration": 60, "width": 1280, "height": 720, "resolution": "720p",
        "mime_type": "video/mp4", "is_series": False, "series_name": None, "show_key": None,
        "season": None, "episode": None, "year": None, "date": 1700000080, "has_thumb": False,
        "is_mkv": False, "parser_version": 1, "created_at": now, "updated_at": now,
    })
    rows.append({
        "user_id": "default", "chat_id": "20", "chat_title": "Beta", "message_id": 4,
        "document_id": None, "filename": "NoDocB.mp4", "title": "NoDocB",
        "file_size": 500, "duration": 60, "width": 1280, "height": 720, "resolution": "720p",
        "mime_type": "video/mp4", "is_series": False, "series_name": None, "show_key": None,
        "season": None, "episode": None, "year": None, "date": 1700000070, "has_thumb": False,
        "is_mkv": False, "parser_version": 1, "created_at": now, "updated_at": now,
    })

    # 520 series episodes -> category=series must NOT be capped at 500
    for ep in range(1, 521):
        rows.append({
            "user_id": "default", "chat_id": "30", "chat_title": "AnimeHub", "message_id": 100 + ep,
            "document_id": f"ep_doc_{ep}", "filename": f"Long.Show.S01E{ep:03d}.720p.mp4", "title": "Long Show",
            "file_size": 200, "duration": 1400, "width": 1280, "height": 720, "resolution": "720p",
            "mime_type": "video/mp4", "is_series": True, "series_name": "Long Show", "show_key": "long-show",
            "season": 1, "episode": ep, "year": None, "date": 1700000000 + ep, "has_thumb": True,
            "is_mkv": False, "parser_version": 1, "created_at": now, "updated_at": now,
        })

    async with sm() as s:
        await upsert_media_rows(s, rows)
        await s.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        movies_resp = await ac.get("/api/library?scope=all&category=movies")
        assert movies_resp.status_code == 200
        movies_data = movies_resp.json()
        assert movies_data["api_version"] == "1.0"
        # 2 collapsed shared + 2 distinct null-doc = 3 items
        assert movies_data["total"] == 3
        inception = next(i for i in movies_data["items"] if i["title"] == "Inception")
        assert inception["source_count"] == 2
        assert len(inception["source_chats"]) == 2
        assert inception["stream_url"].startswith("/dl/")
        assert "download=1" in inception["download_url"]
        assert inception["thumb_url"].startswith("/api/library/thumb/")

        series_resp = await ac.get("/api/library?scope=all&category=series")
        assert series_resp.status_code == 200
        series_data = series_resp.json()
        assert len(series_data["items"]) == 520

        shows_resp = await ac.get("/api/library/shows?scope=all")
        assert shows_resp.status_code == 200
        shows_data = shows_resp.json()
        assert shows_data["total"] == 1
        assert shows_data["shows"][0]["show_key"] == "long-show"
        assert shows_data["shows"][0]["episode_count"] == 520

        eps_resp = await ac.get("/api/library/shows/long-show/episodes?scope=all")
        assert eps_resp.status_code == 200
        assert eps_resp.json()["total"] == 520


@pytest.mark.asyncio
async def test_concurrent_new_message_and_backfill_same_message(isolated_db, tmp_path):
    """(e) Live NewMessage handler + backward backfill hitting the same message concurrently -> 1 row, no IntegrityError."""
    indexer = MediaIndexerService(thumb_dir=tmp_path / "thumbs")
    shared_msg = _make_fake_msg(555, "Concurrent.Movie.2024.1080p.mp4", doc_id=55555)

    class SlowBackfillClient:
        async def iter_messages(self, entity, **kwargs):
            if isinstance(kwargs.get("filter"), InputMessagesFilterVideo) and kwargs.get("offset_id", 0) == 0:
                await asyncio.sleep(0.02)
                yield shared_msg

        async def get_messages(self, entity, ids=None):
            return [shared_msg for _ in (ids or [])]

    client = SlowBackfillClient()
    res_scan, res_live = await asyncio.gather(
        indexer.scan_chat(client, SimpleNamespace(id=77, title="LiveChat"), chat_id="77", batch_size=10),
        indexer.handle_new_message(shared_msg, chat_id="77", chat_title="LiveChat"),
    )
    assert res_live is True
    assert res_scan["status"] == "complete"

    sm = db_session.get_sessionmaker()
    async with sm() as s:
        rows = (await s.execute(select(MediaIndex).where(MediaIndex.chat_id == "77", MediaIndex.message_id == 555))).scalars().all()
        assert len(rows) == 1


@pytest.mark.asyncio
async def test_pause_and_auto_resume_preserves_cursor_progress(isolated_db, tmp_path):
    """Pausing mid-scan suspends cleanly after current batch and resumes from exact cursor."""
    indexer = MediaIndexerService(thumb_dir=tmp_path / "thumbs")
    msgs = [_make_fake_msg(i, f"Paused.Movie.{i}.1080p.mp4", doc_id=2000 + i) for i in range(1, 5)]
    first_batch_done = asyncio.Event()
    second_batch_started = asyncio.Event()

    class PausableClient:
        def __init__(self):
            self.video_calls = 0

        async def get_dialogs(self):
            return [SimpleNamespace(id=-2001, name="Movies", entity=SimpleNamespace(id=-2001, title="Movies"))]

        async def iter_messages(self, entity, **kwargs):
            if isinstance(kwargs.get("filter"), InputMessagesFilterDocument):
                return
            self.video_calls += 1
            if self.video_calls == 2:
                second_batch_started.set()
            offset_id = kwargs.get("offset_id", 0) or 10**9
            limit = kwargs.get("limit", 2)
            matching = [m for m in sorted(msgs, key=lambda x: x.id, reverse=True) if m.id < offset_id][:limit]
            for m in matching:
                yield m
            if self.video_calls == 1:
                first_batch_done.set()
                await asyncio.sleep(0.05)

        async def get_messages(self, entity, ids=None):
            return [next((m for m in msgs if m.id == i), None) for i in (ids or [])]

    client = PausableClient()
    start_res = indexer.trigger_scan(client, user_id="default", account_key="default", force=True)
    assert start_res["started"] is True

    await asyncio.wait_for(first_batch_done.wait(), timeout=2.0)
    pause_res = await indexer.pause_sync(user_id="default")
    assert pause_res["paused"] is True
    assert indexer.is_paused("default") is True

    # While paused, trigger_scan (non-force) must not start a competing scan
    assert indexer.trigger_scan(client, user_id="default", force=False) == {"started": False, "reason": "paused"}

    # Give event loop time to ensure second batch does not run while paused
    await asyncio.sleep(0.1)
    assert not second_batch_started.is_set()

    # Resume and verify scan completes from preserved cursor
    resume_res = await indexer.resume_sync(user_id="default", client=client, account_key="default")
    assert resume_res["paused"] is False
    assert indexer.is_paused("default") is False

    active = indexer._active_scans.get("default")
    if active is not None:
        await asyncio.wait_for(active, timeout=3.0)

    sm = db_session.get_sessionmaker()
    async with sm() as s:
        rows = (await s.execute(select(MediaIndex).where(MediaIndex.chat_id == "-2001"))).scalars().all()
        assert {r.message_id for r in rows} == {1, 2, 3, 4}
        cur = (await s.execute(select(MediaIndexCursor).where(MediaIndexCursor.chat_id == "-2001"))).scalar_one()
        assert cur.backfill_done is True


@pytest.mark.asyncio
async def test_library_sync_pause_resume_endpoints_and_status(isolated_db, monkeypatch):
    """Idempotent POST /api/library/sync/pause & resume update status endpoints accurately."""
    from app.services.media_indexer import media_indexer

    # Ensure clean state for default user
    await media_indexer.resume_sync(user_id="default")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        st0 = await ac.get("/api/library/status")
        assert st0.status_code == 200
        assert st0.json()["paused"] is False

        sync0 = await ac.get("/api/sync/status")
        assert sync0.status_code == 200
        assert sync0.json()["paused"] is False

        # Pause (idempotent)
        p1 = await ac.post("/api/library/sync/pause")
        p2 = await ac.post("/api/library/sync/pause")
        assert p1.status_code == 200 and p1.json()["paused"] is True
        assert p2.status_code == 200 and p2.json()["paused"] is True

        st1 = await ac.get("/api/library/status")
        assert st1.status_code == 200 and st1.json()["paused"] is True
        sync1 = await ac.get("/api/sync/status")
        assert sync1.status_code == 200 and sync1.json()["paused"] is True

        # Resume (idempotent)
        r1 = await ac.post("/api/library/sync/resume")
        r2 = await ac.post("/api/library/sync/resume")
        assert r1.status_code == 200 and r1.json()["paused"] is False
        assert r2.status_code == 200 and r2.json()["paused"] is False

        st2 = await ac.get("/api/library/status")
        assert st2.status_code == 200 and st2.json()["paused"] is False
        sync2 = await ac.get("/api/sync/status")
        assert sync2.status_code == 200 and sync2.json()["paused"] is False
