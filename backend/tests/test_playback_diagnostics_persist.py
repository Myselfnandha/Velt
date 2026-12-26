import logging
import sqlite3
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.playback_diagnostics import PlaybackDiagnosticsRecorder


def test_incident_persists_across_reload(tmp_path, caplog):
    db_path = tmp_path / "history.db"
    rec1 = PlaybackDiagnosticsRecorder(max_incidents=10, db_path=db_path)
    rec1.record(chat_id="-100123456", message_id=42, event_type="play_clicked", player="vlc")
    rec1.record(
        chat_id="-100123456",
        message_id=42,
        event_type="first_http_request",
        token="secret-should-not-leak",  # noqa: S106
    )

    with caplog.at_level(logging.WARNING, logger="playback_diagnostics"):
        inc = rec1.capture_incident(
            trigger="slow_start",
            chat_id="-100123456",
            message_id=42,
            duration_ms=4200.5,
            note="timeout https://example.com/secret?token=abc",
        )

    assert inc is not None
    assert len(caplog.records) == 1
    msg = caplog.records[0].getMessage()
    assert caplog.records[0].levelno == logging.WARNING
    assert inc["incident_id"] in msg
    assert "slow_start" in msg
    assert "https://example.com" not in msg
    assert "token=abc" not in msg

    rec2 = PlaybackDiagnosticsRecorder(max_incidents=10, db_path=db_path)
    incidents = rec2.get_incidents(limit=10)
    assert len(incidents) == 1
    loaded = incidents[0]
    assert loaded["incident_id"] == inc["incident_id"]
    assert loaded["trigger"] == "slow_start"
    assert loaded["duration_ms"] == 4200.5
    assert loaded["session_key"] == inc["session_key"]
    assert len(loaded["events"]) == 2
    assert all("token" not in ev for ev in loaded["events"])


def test_retention_cap_prunes_older_rows(tmp_path):
    db_path = tmp_path / "history.db"
    rec = PlaybackDiagnosticsRecorder(max_incidents=20, db_path=db_path, max_persisted_incidents=5)

    captured_ids = []
    for i in range(8):
        rec.record(chat_id="-100999", message_id=i + 1, event_type="play_clicked", player="vlc")
        inc = rec.capture_incident(trigger=f"slow_{i}", chat_id="-100999", message_id=i + 1, duration_ms=1000 + i)
        assert inc is not None
        captured_ids.append(inc["incident_id"])

    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(
            "SELECT incident_id FROM playback_diagnostic_incidents ORDER BY id ASC"
        ).fetchall()
    finally:
        conn.close()

    stored_ids = [r[0] for r in rows]
    assert stored_ids == captured_ids[-5:]

    reloaded = PlaybackDiagnosticsRecorder(max_incidents=10, db_path=db_path, max_persisted_incidents=5)
    assert [x["incident_id"] for x in reloaded.get_incidents(limit=10)] == captured_ids[-5:]


def test_db_failure_is_fail_safe(tmp_path):
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("x", encoding="utf-8")
    bad_db_path = blocker / "history.db"

    rec = PlaybackDiagnosticsRecorder(max_incidents=5, db_path=bad_db_path)
    rec.record(chat_id="-1001", message_id=7, event_type="play_clicked")
    inc = rec.capture_incident(trigger="stream_error", chat_id="-1001", message_id=7, duration_ms=500.0)

    assert inc is not None
    assert len(rec.get_incidents(limit=5)) == 1
