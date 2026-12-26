import json
import logging
import os
import re
import sqlite3
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Union

logger = logging.getLogger("playback_diagnostics")

_DEFAULT_MAX_PERSISTED_INCIDENTS = 200
_SQLITE_TIMEOUT_SECONDS = 2.0
_REDACT_RE = re.compile(
    r"(https?://\S+|(?:token|playback_token|grant|cookie|authorization|session_string|auth_key)\s*[=:]\s*\S+)",
    re.IGNORECASE,
)


def _resolve_db_path(explicit: Optional[Union[str, Path]] = None) -> Optional[Path]:
    if explicit is not None:
        return Path(explicit)
    try:
        from app import config as app_config

        return Path(app_config.DB_PATH)
    except Exception:
        return None


def _sanitize_note(note: Optional[str], max_len: int = 160) -> str:
    if not note:
        return ""
    cleaned = _REDACT_RE.sub("[redacted]", str(note))
    cleaned = " ".join(cleaned.split())
    if ".session" in cleaned or "rust_session_" in cleaned:
        return "[redacted]"
    return cleaned[:max_len]


def get_slow_threshold_ms() -> float:
    try:
        return max(500.0, float(os.getenv("TV_SLOW_DIAG_THRESHOLD_MS", "3500")))
    except ValueError:
        return 3500.0


class PlaybackDiagnosticsRecorder:
    """
    Bounded in-memory ring-buffer diagnostics for VLC startup and seeking.
    Never stores tokens, cookies, or session credentials.
    """

    def __init__(
        self,
        max_sessions: int = 16,
        max_events_per_session: int = 120,
        max_incidents: int = 20,
        db_path: Optional[Union[str, Path]] = None,
        max_persisted_incidents: int = _DEFAULT_MAX_PERSISTED_INCIDENTS,
    ):
        self.max_sessions = max_sessions
        self.max_events_per_session = max_events_per_session
        self.max_incidents = max_incidents
        self.max_persisted_incidents = max(1, int(max_persisted_incidents))
        self._explicit_db_path: Optional[Path] = Path(db_path) if db_path is not None else None
        self._db_lock = threading.Lock()
        self._sessions: Dict[str, Dict[str, Any]] = {}
        self._session_order: Deque[str] = deque()
        self._incidents: Deque[Dict[str, Any]] = deque(maxlen=max_incidents)
        self._latest_session_key: Optional[str] = None
        self._load_persisted_incidents()

    def _connect_db(self) -> Optional[sqlite3.Connection]:
        db_path = _resolve_db_path(self._explicit_db_path)
        if db_path is None:
            return None
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path), timeout=_SQLITE_TIMEOUT_SECONDS)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS playback_diagnostic_incidents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                incident_id TEXT UNIQUE NOT NULL,
                trigger TEXT NOT NULL,
                captured_at REAL NOT NULL,
                session_key TEXT,
                action TEXT,
                duration_ms REAL,
                note TEXT,
                events_json TEXT NOT NULL
            )
            """
        )
        return conn

    def _load_persisted_incidents(self) -> None:
        if self.max_incidents <= 0:
            return
        conn: Optional[sqlite3.Connection] = None
        try:
            with self._db_lock:
                conn = self._connect_db()
                if conn is None:
                    return
                rows = conn.execute(
                    """
                    SELECT incident_id, trigger, captured_at, session_key, action, duration_ms, note, events_json
                    FROM playback_diagnostic_incidents
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (self.max_incidents,),
                ).fetchall()
            for row in reversed(rows):
                try:
                    events = json.loads(row[7]) if row[7] else []
                    if not isinstance(events, list):
                        events = []
                except Exception:
                    events = []
                self._incidents.append(
                    {
                        "incident_id": row[0],
                        "trigger": row[1],
                        "captured_at": row[2],
                        "session_key": row[3],
                        "action": row[4],
                        "duration_ms": row[5],
                        "note": row[6],
                        "events": events,
                    }
                )
        except Exception as exc:
            logger.debug("playback_diagnostics load skipped: %s", exc)
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def _persist_incident(self, incident: Dict[str, Any]) -> None:
        conn: Optional[sqlite3.Connection] = None
        try:
            events_json = json.dumps(incident.get("events") or [], default=str)
            with self._db_lock:
                conn = self._connect_db()
                if conn is None:
                    return
                conn.execute(
                    """
                    INSERT OR REPLACE INTO playback_diagnostic_incidents
                    (incident_id, trigger, captured_at, session_key, action, duration_ms, note, events_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        incident["incident_id"],
                        incident["trigger"],
                        incident["captured_at"],
                        incident.get("session_key"),
                        incident.get("action"),
                        incident.get("duration_ms"),
                        incident.get("note"),
                        events_json,
                    ),
                )
                conn.execute(
                    """
                    DELETE FROM playback_diagnostic_incidents
                    WHERE id NOT IN (
                        SELECT id FROM playback_diagnostic_incidents
                        ORDER BY id DESC
                        LIMIT ?
                    )
                    """,
                    (self.max_persisted_incidents,),
                )
                conn.commit()
        except Exception as exc:
            logger.debug("playback_diagnostics persist skipped: %s", exc)
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    @staticmethod
    def make_key(chat_id: Any, message_id: int, session_id: str = "default") -> str:
        norm_cid = str(chat_id).lstrip("-").replace("100", "", 1)
        return f"{norm_cid}:{int(message_id)}:{session_id or 'default'}"

    def _ensure_session(self, key: str, action: str = "unknown", media: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        sess = self._sessions.get(key)
        if sess is None:
            while len(self._sessions) >= self.max_sessions and self._session_order:
                old_k = self._session_order.popleft()
                if old_k != key:
                    self._sessions.pop(old_k, None)
            sess = {
                "key": key,
                "action": action,
                "media": media or {},
                "started_mono": time.monotonic(),
                "started_wall": round(time.time(), 3),
                "events": deque(maxlen=self.max_events_per_session),
                "summary": {
                    "player": None,
                    "filename": None,
                    "play_clicked_mono": None,
                    "first_request_mono": None,
                    "first_byte_mono": None,
                    "play_to_first_request_ms": None,
                    "first_request_to_first_byte_ms": None,
                    "first_source": None,
                    "last_seek_request_mono": None,
                    "seek_to_first_byte_ms": None,
                    "seek_source": None,
                    "seek_range_start": None,
                    "first_byte_to_resumed_ms": None,
                    "player_telemetry_confirmed": False,
                    "accounts_serving": None,
                    "updated_at": round(time.time(), 3),
                },
            }
            self._sessions[key] = sess
            self._session_order.append(key)
        elif media:
            sess["media"].update(media)
        self._latest_session_key = key
        return sess

    def record(
        self,
        chat_id: Any,
        message_id: int,
        event_type: str,
        session_id: str = "default",
        action: Optional[str] = None,
        **fields: Any,
    ) -> None:
        key = self.make_key(chat_id, message_id, session_id)
        sess = self._ensure_session(key, action=action or "playback")
        if action:
            sess["action"] = action
        now_mono = time.monotonic()
        ev: Dict[str, Any] = {
            "t_rel_ms": round((now_mono - sess["started_mono"]) * 1000.0, 1),
            "ts_wall": round(time.time(), 3),
            "event": event_type,
        }
        for k, v in fields.items():
            if k in (
                "token",
                "playback_token",
                "grant",
                "cookie",
                "authorization",
                "session_string",
                "auth_key",
                "session_file",
                "session_path",
                "rust_session",
                "tg_session",
                "session_data",
            ):
                continue
            if isinstance(v, str) and (".session" in v or "rust_session_" in v):
                continue
            ev[k] = v
        sess["events"].append(ev)
        self._update_summary(sess, event_type, now_mono, fields)

    def _update_summary(
        self,
        sess: Dict[str, Any],
        event_type: str,
        now_mono: float,
        fields: Dict[str, Any],
    ) -> None:
        summary = sess.setdefault("summary", {})
        summary["updated_at"] = round(time.time(), 3)
        if fields.get("player"):
            summary["player"] = fields["player"]
        if fields.get("filename"):
            summary["filename"] = fields["filename"]
        if isinstance(fields.get("accounts_serving"), int) and fields["accounts_serving"] > 0:
            summary["accounts_serving"] = fields["accounts_serving"]

        if event_type == "play_clicked":
            summary["play_clicked_mono"] = now_mono
            summary["first_request_mono"] = None
            summary["first_byte_mono"] = None
            summary["play_to_first_request_ms"] = None
            summary["first_request_to_first_byte_ms"] = None
            summary["first_source"] = None
            summary["first_byte_to_resumed_ms"] = None
            summary["player_telemetry_confirmed"] = False
        elif event_type == "first_http_request":
            if summary.get("first_request_mono") is None:
                req_mono = fields.get("t_admission_mono") or now_mono
                summary["first_request_mono"] = req_mono
                if summary.get("play_clicked_mono") is not None:
                    summary["play_to_first_request_ms"] = round(max(0.0, (req_mono - summary["play_clicked_mono"]) * 1000.0), 1)
        elif event_type == "first_response_byte":
            if summary.get("first_byte_mono") is None:
                summary["first_byte_mono"] = now_mono
                req_mono = fields.get("t_admission_mono") or summary.get("first_request_mono")
                if req_mono is not None:
                    summary["first_request_to_first_byte_ms"] = round(max(0.0, (now_mono - req_mono) * 1000.0), 1)
                if fields.get("source"):
                    summary["first_source"] = fields["source"]
        elif event_type == "seek_request":
            summary["last_seek_request_mono"] = fields.get("t_admission_mono") or now_mono
            if fields.get("range_start") is not None:
                summary["seek_range_start"] = fields["range_start"]
        elif event_type == "seek_first_byte":
            req_mono = fields.get("t_admission_mono") or summary.get("last_seek_request_mono")
            if req_mono is not None:
                summary["seek_to_first_byte_ms"] = round(max(0.0, (now_mono - req_mono) * 1000.0), 1)
            if fields.get("source"):
                summary["seek_source"] = fields["source"]
            if fields.get("range_start") is not None:
                summary["seek_range_start"] = fields["range_start"]
        elif event_type == "playback_resumed":
            summary["player_telemetry_confirmed"] = True
            if summary.get("first_byte_mono") is not None and summary.get("first_byte_to_resumed_ms") is None:
                summary["first_byte_to_resumed_ms"] = round(max(0.0, (now_mono - summary["first_byte_mono"]) * 1000.0), 1)

    def get_last_playback_summary(self) -> Optional[Dict[str, Any]]:
        key = self._latest_session_key
        if not key or key not in self._sessions:
            return None
        sess = self._sessions[key]
        s = sess.get("summary") or {}
        return {
            "session_key": key,
            "player": s.get("player"),
            "filename": s.get("filename"),
            "play_to_first_request_ms": s.get("play_to_first_request_ms"),
            "first_request_to_first_byte_ms": s.get("first_request_to_first_byte_ms"),
            "first_source": s.get("first_source"),
            "seek_to_first_byte_ms": s.get("seek_to_first_byte_ms"),
            "seek_source": s.get("seek_source"),
            "seek_range_start": s.get("seek_range_start"),
            "first_byte_to_resumed_ms": s.get("first_byte_to_resumed_ms"),
            "player_telemetry_confirmed": bool(s.get("player_telemetry_confirmed")),
            "accounts_serving": s.get("accounts_serving"),
            "updated_at": s.get("updated_at"),
        }

    def capture_incident(
        self,
        trigger: str,
        chat_id: Optional[Any] = None,
        message_id: Optional[int] = None,
        session_id: str = "default",
        duration_ms: Optional[float] = None,
        note: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        key = None
        if chat_id is not None and message_id is not None:
            cand = self.make_key(chat_id, message_id, session_id)
            if cand in self._sessions:
                key = cand
            else:
                prefix = f"{str(chat_id).lstrip('-').replace('100', '', 1)}:{int(message_id)}:"
                for k in reversed(list(self._session_order)):
                    if k.startswith(prefix) and k in self._sessions:
                        key = k
                        break
        if key is None:
            key = self._latest_session_key
        sess = self._sessions.get(key) if key else None
        if not sess:
            return None

        incident = {
            "incident_id": f"inc_{uuid.uuid4().hex[:8]}",
            "trigger": trigger,
            "captured_at": round(time.time(), 3),
            "session_key": key,
            "action": sess.get("action"),
            "duration_ms": round(duration_ms, 1) if duration_ms is not None else None,
            "note": note,
            "events": list(sess["events"]),
        }
        self._incidents.append(incident)
        self._persist_incident(incident)
        logger.warning(
            "playback_incident id=%s trigger=%s session=%s action=%s duration_ms=%s note=%s",
            incident["incident_id"],
            trigger,
            key,
            incident["action"] or "unknown",
            incident["duration_ms"],
            _sanitize_note(note),
        )
        return incident

    def get_incidents(self, limit: int = 10) -> List[Dict[str, Any]]:
        items = list(self._incidents)
        return items[-max(1, min(limit, self.max_incidents)) :]

    def clear(self) -> None:
        self._sessions.clear()
        self._session_order.clear()
        self._incidents.clear()
        self._latest_session_key = None


playback_diagnostics = PlaybackDiagnosticsRecorder()
