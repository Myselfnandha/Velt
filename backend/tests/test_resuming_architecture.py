"""Unit tests verifying end-to-end resuming architecture."""
import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.services.playback_tracker import playback_tracker


def test_resume_dual_schema_normalization():
    """Verify Continue Watching returns dual backend/frontend schema keys."""
    chat_id = "test_resume_chat"
    msg_id = 998877

    playback_tracker.update_progress(
        chat_id=chat_id,
        message_id=msg_id,
        filename="Test.Movie.2026.1080p.mkv",
        last_position_seconds=1500.0,
        duration_seconds=3000.0,
        file_size=1000000000,
        thumbnail_url=f"/dl/{chat_id}/{msg_id}/thumb"
    )

    items = playback_tracker.get_continue_watching(limit=50)
    matched = [it for it in items if str(it["chat_id"]) == chat_id and it["message_id"] == msg_id]
    assert len(matched) == 1
    item = matched[0]

    assert item["last_position_seconds"] == 1500.0
    assert item["duration_seconds"] == 3000.0
    assert item["progress_percent"] == 50.0

    assert item["playback_seconds"] == 1500.0
    assert item["total_seconds"] == 3000.0
    assert item["percent"] == 50.0
    assert item["thumb_url"] == f"/dl/{chat_id}/{msg_id}/thumb"
    assert "last_watched" in item

    playback_tracker.remove_progress(chat_id, msg_id)


def test_resume_prevents_accidental_initial_overwrite():
    """Verify that playing 5s from the start does NOT wipe out a 1-hour watched position."""
    chat_id = "test_guard_chat"
    msg_id = 112233

    playback_tracker.update_progress(
        chat_id=chat_id,
        message_id=msg_id,
        filename="Guarded.Episode.S01E01.mkv",
        last_position_seconds=2700.0,
        duration_seconds=3600.0,
        file_size=2000000000
    )

    playback_tracker.update_progress(
        chat_id=chat_id,
        message_id=msg_id,
        filename="Guarded.Episode.S01E01.mkv",
        last_position_seconds=5.0,
        duration_seconds=3600.0,
        file_size=2000000000,
        is_reset=False
    )

    prog = playback_tracker.get_playback_progress(chat_id, msg_id)
    assert prog is not None
    assert prog["last_position_seconds"] == 2700.0
    assert prog["playback_seconds"] == 2700.0

    playback_tracker.update_progress(
        chat_id=chat_id,
        message_id=msg_id,
        filename="Guarded.Episode.S01E01.mkv",
        last_position_seconds=0.0,
        duration_seconds=3600.0,
        file_size=2000000000,
        is_reset=True
    )
    prog_reset = playback_tracker.get_playback_progress(chat_id, msg_id)
    assert prog_reset["last_position_seconds"] == 0.0

    playback_tracker.remove_progress(chat_id, msg_id)


def test_resume_byte_progress_infers_seconds_and_percent():
    """Verify that external players streaming byte ranges update inferred seconds and appear in Continue Watching."""
    chat_id = "test_byte_chat"
    msg_id = 445566
    file_size = 1000 * 1024 * 1024
    streamed_offset = 500 * 1024 * 1024

    playback_tracker.update_byte_progress(
        chat_id=chat_id,
        message_id=msg_id,
        filename="VLC.Streamed.Movie.2026.mkv",
        streamed_byte_offset=streamed_offset,
        total_file_size=file_size
    )

    prog = playback_tracker.get_playback_progress(chat_id, msg_id)
    assert prog is not None
    assert prog["last_byte_offset"] == streamed_offset
    assert prog["progress_percent"] == 50.0
    assert prog["percent"] == 50.0
    assert prog["last_position_seconds"] > 0
    assert prog["playback_seconds"] > 0

    playback_tracker.remove_progress(chat_id, msg_id)


def test_resume_canonical_deduplication_and_prefix_safety(tmp_path, monkeypatch):
    """Verify chat_id aliases consolidate to a single row and IDs starting with 100 are not corrupted."""
    from app.services.playback_tracker import PlaybackTracker, _strip_chat_prefix

    assert _strip_chat_prefix("-100123456") == "123456"
    assert _strip_chat_prefix("100555") == "100555"

    test_db = tmp_path / "test_resume_dedup.db"
    monkeypatch.setattr("app.services.playback_tracker.DB_PATH", test_db)
    tracker = PlaybackTracker()

    tracker.update_progress("100555", 42, "Show.S01E01.mkv", last_position_seconds=120.0, duration_seconds=600.0)
    tracker.update_progress("-100100555", 42, "Show.S01E01.mkv", last_position_seconds=240.0, duration_seconds=600.0)

    cw = tracker.get_continue_watching(limit=20)
    assert len(cw) == 1
    assert cw[0]["last_position_seconds"] == 240.0
    assert tracker.get_playback_progress("100555", 42)["last_position_seconds"] == 240.0
    assert tracker.get_playback_progress("-100100555", 42)["last_position_seconds"] == 240.0


@pytest.mark.asyncio
async def test_resume_live_player_heartbeat_protects_against_readahead_overwrite(tmp_path, monkeypatch):
    """Verify active browser heartbeats prevent byte-range prefetch from overwriting exact position."""
    from app.services.playback_tracker import PlaybackTracker

    test_db = tmp_path / "test_resume_hb.db"
    monkeypatch.setattr("app.services.playback_tracker.DB_PATH", test_db)
    tracker = PlaybackTracker()
    await tracker.ainit_db()

    tracker.mark_player_heartbeat("-1009911", 77)
    await tracker.aupdate_progress(
        chat_id="-1009911",
        message_id=77,
        filename="Feature.Film.2026.mp4",
        last_position_seconds=1800.0,
        duration_seconds=3600.0,
        file_size=1024 * 1024 * 1024,
    )

    await tracker.aupdate_byte_progress(
        chat_id="-1009911",
        message_id=77,
        filename="Feature.Film.2026.mp4",
        streamed_byte_offset=50 * 1024 * 1024,
        total_file_size=1024 * 1024 * 1024,
    )

    prog = await tracker.aget_playback_progress("-1009911", 77)
    assert prog is not None
    assert prog["last_position_seconds"] == 1800.0
    assert prog["percent"] == 50.0
