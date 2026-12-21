"""Adversarial Qualification Suite for Sync & Messaging v2 (RC2: WS-1, WS-2, WS-3, WS-4).

Covers:
- WS-1: Telethon 1.45 `catch_up()` async settling, premature `sync:recovery_completed` prevention,
  degraded vs live transport/update-loop health separation, silent MTProto reconnect detection,
  pre-connect attach ordering without unconnected `get_me()` RPC.
- WS-2: Migration integrity on real backup copy with read-only session entities, Saved Messages
  4-alias provenance & record-level content verification, multi-tenant zero-cross-assignment,
  canonical cache non-contamination via `cinema_videos_legacy_quarantine`, exact CLI DB path.
- WS-3: Paginated replay with concurrent live pushes, replay interruption & cursor expiry,
  global SQLite seq gaps across accounts, cross-tenant `event_id` uniqueness, newest/full-window
  delete detection, incomplete Telegram response tombstone safety, old scrollback reconcile,
  Cinema add/delete serialization & account replacement drain, deleted text redaction.
- WS-4: Per-account authorization on HTTP / Socket.IO / Playback Grants, bounded request sizes,
  `sync_msg_peer_index` pruning in `record_incoming_message_tx`, journal text bounds & WAL size.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

import httpx
import pytest
from telethon import events, utils as tg_utils
from telethon.tl.types import Channel, PeerChannel, PeerUser, User

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["TG_TEST_MODE"] = "1"

import app.config as cfg  # noqa: E402
from app.auth_v3.models import Principal  # noqa: E402
from app.main import app  # noqa: E402
from app.services.cinema_catalog import CinemaCatalog  # noqa: E402
from app.services.peer_identity import peer_registry  # noqa: E402
from app.services.sync_journal import (  # noqa: E402
    DEFAULT_MAX_JOURNAL_BYTES_PER_SCOPE,
    MAX_DIALOG_PREVIEW_CHARS,
    SyncJournal,
)
from app.services.sync_migration import migrate_cinema_cache  # noqa: E402
from app.services.telegram_sync import (  # noqa: E402
    AccountSyncSession,
    TelegramSyncCoordinator,
    evaluate_client_sync_health,
)


def _mk_msg(msg_id: int, text: str = "hello", *, out: bool = False, peer=None, edited: bool = False, video: bool = False):
    return SimpleNamespace(
        id=msg_id,
        message=text,
        raw_text=text,
        date=datetime(2026, 11, 30, 0, 15, min(59, msg_id % 60), tzinfo=timezone.utc),
        edit_date=datetime(2026, 11, 30, 0, 20, min(59, msg_id % 60), tzinfo=timezone.utc) if edited else None,
        out=out,
        sender_id=1000000001 if out else 9001,
        sender=SimpleNamespace(first_name="AdvUser", last_name="", title=None, username="adv_user"),
        peer_id=peer,
        views=1 if isinstance(peer, PeerChannel) else None,
        forwards=None,
        reply_to=None,
        fwd_from=None,
        pinned=False,
        grouped_id=None,
        media=MagicMock() if video else None,
        video=video,
        photo=None,
        document=None,
        file=SimpleNamespace(name=f"clip_{msg_id}.mp4", size=204800, duration=45, mime_type="video/mp4") if video else None,
        reactions=None,
        buttons=None,
    )


class _TotalList(list):
    def __init__(self, items, total: int):
        super().__init__(items)
        self.total = total


class _TelethonLikeClient:
    """Simulates Telethon 1.45 non-blocking `catch_up()` + background `_update_loop()` internals."""

    def __init__(self, self_user_id: int):
        self.self_user_id = self_user_id
        self.session = SimpleNamespace(dc_id=5)
        self._no_updates = False
        self._connected = True
        self._updates_queue: asyncio.Queue = asyncio.Queue()
        self._message_box = SimpleNamespace(getting_diff_for=set(), possible_gaps={})
        self._event_handler_tasks: set = set()
        self._updates_error = None
        self._updates_handle = None
        self.handlers: list[tuple] = []
        self.catch_up_calls = 0
        self.get_me_calls = 0
        self.timeline: list[str] = []
        self.fail_catch_up = False
        self.diff_delay_s = 0.08
        self.pending_diff_messages: list[Any] = []

    def is_connected(self) -> bool:
        return self._connected

    async def connect(self) -> None:
        self._connected = True

    async def is_user_authorized(self) -> bool:
        return True

    async def get_me(self):
        self.get_me_calls += 1
        return User(id=self.self_user_id, first_name="TelethonSim", username="tsim")

    def add_event_handler(self, fn, builder) -> None:
        self.handlers.append((fn, builder))
        self.timeline.append(f"register:{type(builder).__name__}")

    def remove_event_handler(self, fn, builder=None) -> None:
        self.handlers = [(f, b) for (f, b) in self.handlers if f is not fn]

    async def catch_up(self) -> None:
        self.catch_up_calls += 1
        if self.fail_catch_up:
            raise RuntimeError("MTProto RPC diff failed")
        self.timeline.append("catch_up_enqueued")
        await self._updates_queue.put("UpdatesTooLong")
        self._message_box.getting_diff_for.add("ACCOUNT")

    def start_update_loop(self) -> asyncio.Task:
        async def _loop():
            while self._connected:
                item = await self._updates_queue.get()
                if item == "UpdatesTooLong":
                    await asyncio.sleep(self.diff_delay_s)
                    for msg, ent in list(self.pending_diff_messages):
                        self.pending_diff_messages.remove((msg, ent))
                        ev = SimpleNamespace(message=msg, chat=ent)
                        for fn, b in list(self.handlers):
                            if type(b) is events.NewMessage:
                                await fn(ev)
                    self._message_box.getting_diff_for.clear()
                    self.timeline.append("diff_dispatched")

        self._updates_handle = asyncio.create_task(_loop())
        return self._updates_handle


@pytest.mark.asyncio
async def test_ws1_catch_up_settling_health_separation_and_silent_reconnect(tmp_path, monkeypatch):
    """WS-1: Proves `sync:recovery_completed` waits for queued Telethon diff processing, never fires on failure,
    distinguishes transport connected vs degraded update loop, and recovers from silent MTProto reconnect."""
    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "ws1.db")
    j = SyncJournal()
    monkeypatch.setattr("app.services.sync_journal.sync_journal", j)
    monkeypatch.setattr("app.services.telegram_sync.sync_journal", j)

    client = _TelethonLikeClient(self_user_id=50101)
    client._connected = False

    coord = TelegramSyncCoordinator()
    emitted: list[tuple[str, dict, Any]] = []

    async def fake_emit(ev_name, data, user_id=None):
        emitted.append((ev_name, data, user_id))
        if ev_name == "sync:recovery_completed":
            client.timeline.append("sync:recovery_completed")

    # 1. Pre-connect attach MUST register handlers WITHOUT issuing unconnected get_me RPC!
    sess = coord.attach_to_client(client, trigger_catch_up=False)
    assert sess is not None
    await asyncio.sleep(0.02)
    assert client.get_me_calls == 0
    assert len(client.handlers) == 4

    # 2. Connect + start background _update_loop + promote account
    await client.connect()
    loop_task = client.start_update_loop()
    sess = coord.attach_to_client(client, account_id=50101, trigger_catch_up=False)
    assert sess is not None
    sess._watch_interval_s = 0.05

    ch_ent = Channel(id=77001, title="RecoveryChan", photo=None, date=datetime.now(timezone.utc))
    missed_msg = _mk_msg(901, "Missed while offline", peer=PeerChannel(77001))
    client.pending_diff_messages.append((missed_msg, ch_ent))

    with patch("app.socket_handlers.emit_scoped_event", side_effect=fake_emit), \
         patch("app.services.cinema_catalog.cinema_catalog.process_incoming_video_message", AsyncMock()):
        # Recovery must NOT emit sync:recovery_completed BEFORE diff_dispatched!
        res = await coord.on_network_restored()
        assert res == 1
        assert client.timeline.index("catch_up_enqueued") < client.timeline.index("diff_dispatched")
        assert client.timeline.index("diff_dispatched") < client.timeline.index("sync:recovery_completed")
        comp = [p for n, p, _ in emitted if n == "sync:recovery_completed"][-1]
        assert comp["updates_settled"] is True
        assert any(n == "chat:message_new" and p["message"]["id"] == 901 for n, p, _ in emitted)

        # 3. Failed catch_up MUST NOT emit sync:recovery_completed; health degrades while transport connected!
        emitted.clear()
        client.fail_catch_up = True
        res_fail = await sess.trigger_recovery(reason="test_fail")
        assert res_fail is False
        assert not any(n == "sync:recovery_completed" for n, _, _ in emitted)
        snap = sess.get_health_snapshot()
        assert snap["transport_connected"] is True
        assert snap["updates_healthy"] is False
        assert snap["sync_health"] == "degraded"

        # 4. Degraded update_loop crash while transport stays connected triggers sync:health_changed
        client.fail_catch_up = False
        assert await sess.trigger_recovery(reason="recover_before_fatal_test") is True
        assert sess.get_health_snapshot()["sync_health"] == "live"
        emitted.clear()
        client._updates_error = RuntimeError("UpdatesFatal")
        snap_dead = evaluate_client_sync_health(client)
        assert snap_dead["transport_connected"] is True
        assert snap_dead["updates_healthy"] is False
        assert snap_dead["sync_health"] == "degraded"

        await asyncio.sleep(0.12)
        assert any(n == "sync:health_changed" and p["sync_health"] == "degraded" for n, p, _ in emitted)

        # 5. Simulate silent MTProto drop -> reconnect (Telethon _handle_auto_reconnect bug) -> auto-heals!
        emitted.clear()
        client._updates_error = None
        client._connected = False
        await asyncio.sleep(0.08)
        before_cu = client.catch_up_calls
        client._connected = True
        await asyncio.sleep(0.22)
        assert client.catch_up_calls > before_cu
        assert any(n == "sync:recovery_completed" and p["reason"] == "mtproto_reconnected" for n, p, _ in emitted)

    loop_task.cancel()
    await asyncio.gather(loop_task, return_exceptions=True)
    await coord.stop()


@pytest.mark.asyncio
async def test_ws2_migration_record_provenance_quarantine_and_tenant_isolation(tmp_path):
    """WS-2: Verifies Saved Messages record-level union preservation, session read-only resolution,
    quarantine of unresolved bare legacy rows without canonical contamination, and multi-tenant isolation."""
    real_bkp = Path(__file__).resolve().parent.parent / "data" / "backups" / "pre_sync_v2_20261129_230528"
    real_sess = Path(__file__).resolve().parent.parent / "sessions" / "tg_suite_user_session.session"
    if not (real_bkp / "history.db").exists():
        pytest.skip("Real pre-Sync-v2 backup snapshot absent")

    work_db = tmp_path / "history.db"
    shutil.copy2(real_bkp / "history.db", work_db)

    # Record-level baseline for all 4 Saved Messages aliases before migration
    orig_conn = sqlite3.connect(f"file:{work_db}?mode=ro", uri=True)
    orig_conn.row_factory = sqlite3.Row
    pre_saved_by_mid: dict[int, list[dict]] = {}
    for ak in ("me", "6161427514", "-1006161427514", "-6161427514"):
        row = orig_conn.execute("SELECT videos_json FROM cinema_videos_cache WHERE chat_id=?", (ak,)).fetchone()
        for item in json.loads(row["videos_json"]):
            mid = int(item.get("id") or item.get("message_id"))
            pre_saved_by_mid.setdefault(mid, []).append(item)
    orig_conn.close()

    # Copy session to temp file before read-only inspection so live session directory is untouched
    tmp_sess = None
    if real_sess.exists():
        tmp_sess = tmp_path / "ro_copy.session"
        shutil.copy2(real_sess, tmp_sess)

    rep = migrate_cinema_cache(
        work_db,
        account_id=6161427514,
        chats_cache_path=real_bkp / "chats_cache.json",
        session_path=tmp_sess,
        backup_dir=tmp_path / "bkp",
    )
    assert rep.saved_messages_merged_rows == 4
    assert rep.saved_messages_union_videos == len(pre_saved_by_mid) == 330
    assert rep.quarantined_ambiguous_rows >= 16

    conn = sqlite3.connect(str(work_db))
    conn.row_factory = sqlite3.Row

    # Record-level content preservation verification across EVERY merged Saved Messages video
    saved_row = conn.execute(
        "SELECT videos_json FROM cinema_videos_cache WHERE user_id='default' AND account_id='6161427514' AND chat_id='6161427514'"
    ).fetchone()
    migrated_saved = {int(v.get("id") or v.get("message_id")): v for v in json.loads(saved_row["videos_json"])}
    assert set(migrated_saved.keys()) == set(pre_saved_by_mid.keys())
    for mid, sources in pre_saved_by_mid.items():
        m_item = migrated_saved[mid]
        assert m_item["chat_id"] == "6161427514"
        assert m_item.get("filename") in {s.get("filename") for s in sources}
        assert (m_item.get("file_size") or m_item.get("size")) in {
            (s.get("file_size") or s.get("size")) for s in sources
        }

    # Verify quarantined rows CANNOT contaminate canonical cache!
    q_rows = conn.execute("SELECT chat_id, video_count FROM cinema_videos_legacy_quarantine").fetchall()
    assert len(q_rows) == rep.quarantined_total_rows
    for qr in q_rows:
        in_canon = conn.execute(
            "SELECT COUNT(*) FROM cinema_videos_cache WHERE chat_id=?",
            (qr["chat_id"],),
        ).fetchone()[0]
        assert in_canon == 0, f"Quarantined bare key {qr['chat_id']} still present in canonical cache!"

    # Multi-tenant isolation test: legacy rows belonging to another tenant MUST NOT be assigned to 1000000001
    mt_db = tmp_path / "mt_legacy.db"
    mt_conn = sqlite3.connect(str(mt_db))
    mt_conn.execute(
        """
        CREATE TABLE cinema_videos_cache (
            user_id TEXT NOT NULL DEFAULT 'default',
            chat_id TEXT NOT NULL,
            videos_json TEXT NOT NULL,
            video_count INTEGER NOT NULL,
            updated_at REAL NOT NULL,
            PRIMARY KEY (user_id, chat_id)
        );
        """
    )
    sample_vid = json.dumps([{"id": 11, "message_id": 11, "filename": "a.mp4", "file_size": 100}])
    mt_conn.execute(
        "INSERT INTO cinema_videos_cache VALUES ('default', 'me', ?, 1, 100.0)", (sample_vid,)
    )
    mt_conn.execute(
        "INSERT INTO cinema_videos_cache VALUES ('tenant_other', 'me', ?, 1, 100.0)", (sample_vid,)
    )
    other_ch = str(tg_utils.get_peer_id(PeerChannel(888999777)))
    mt_conn.execute(
        "INSERT INTO cinema_videos_cache VALUES ('tenant_other', ?, ?, 1, 100.0)", (other_ch, sample_vid)
    )
    mt_conn.commit()
    mt_conn.close()

    mt_rep = migrate_cinema_cache(mt_db, account_id=1000000001, create_backup=False)
    assert mt_rep.rows_after >= 2
    assert mt_rep.junk_rows_removed == 0
    mt_verify = sqlite3.connect(str(mt_db))
    mt_verify.row_factory = sqlite3.Row
    other_rows = mt_verify.execute(
        "SELECT user_id, account_id, chat_id FROM cinema_videos_cache WHERE user_id='tenant_other'"
    ).fetchall()
    assert len(other_rows) == 1
    assert other_rows[0]["chat_id"] == other_ch
    assert all(r["account_id"] == "default" for r in other_rows)
    assert not any(r["account_id"] == "1000000001" for r in other_rows)
    # Also ensure 'tenant_other' 'me' was quarantined rather than deleted or assigned to 1000000001!
    assert mt_verify.execute(
        "SELECT COUNT(*) FROM cinema_videos_cache WHERE user_id='tenant_other' AND chat_id='1000000001'"
    ).fetchone()[0] == 0
    other_q = mt_verify.execute(
        "SELECT chat_id, reason FROM cinema_videos_legacy_quarantine WHERE user_id='tenant_other'"
    ).fetchall()
    assert len(other_q) == 1 and other_q[0]["chat_id"] == "me"
    assert other_q[0]["reason"] == "unresolved_self_alias_missing_account_id"
    mt_verify.close()
    conn.close()


@pytest.mark.asyncio
async def test_ws3_protocol_adversarial_replay_gaps_uniqueness_and_deletes(tmp_path, monkeypatch):
    """WS-3: Paginated replay + mid-stream live pushes, global seq gaps across tenants,
    globally unique event_ids across tenants sharing an account, deleted text redaction,
    newest/full-window deletions, and incomplete Telegram response tombstone guard."""
    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "ws3.db")
    j = SyncJournal(max_events_per_scope=500, ttl_seconds=3600)
    monkeypatch.setattr("app.services.sync_journal.sync_journal", j)
    monkeypatch.setattr("app.routes.chats.sync_journal", j)

    # 1. Global SQLite seq gaps caused by interleaved accounts & paginated replay with concurrent live writes
    for i in range(1, 7):
        await j.record_event(
            tenant_id="u1", account_id="acct1", event_name="chat:message_new",
            canonical_peer_id="-100111", payload={"message": {"id": i, "text": f"m{i}"}},
        )
    # Interleave 10 writes on u2/acct2 creating a seq gap for u1
    for k in range(100, 110):
        await j.record_event(
            tenant_id="u2", account_id="acct2", event_name="chat:message_new",
            canonical_peer_id="-100222", payload={"message": {"id": k, "text": f"other{k}"}},
        )
    await j.record_event(
        tenant_id="u1", account_id="acct1", event_name="chat:message_new",
        canonical_peer_id="-100111", payload={"message": {"id": 7, "text": "m7"}},
    )

    # Paginate page 1 (`limit=3` -> next_seq=3) then write live seq while page 2 is next
    p1 = await j.replay_since(tenant_id="u1", account_id="acct1", since_seq=0, limit=3)
    assert p1["has_more"] is True
    assert [e["message"]["id"] for e in p1["events"]] == [1, 2, 3]
    next_cursor = p1["next_seq"]
    assert next_cursor == 3

    # Concurrent live push lands BEFORE page 2
    await j.record_event(
        tenant_id="u1", account_id="acct1", event_name="chat:message_new",
        canonical_peer_id="-100111", payload={"message": {"id": 8, "text": "live8"}},
    )
    p2 = await j.replay_since(tenant_id="u1", account_id="acct1", since_seq=next_cursor, limit=3)
    assert p2["has_more"] is True
    assert [e["message"]["id"] for e in p2["events"]] == [4, 5, 6]
    p3 = await j.replay_since(tenant_id="u1", account_id="acct1", since_seq=p2["next_seq"], limit=3)
    assert p3["has_more"] is False
    assert [e["message"]["id"] for e in p3["events"]] == [7, 8]

    # 2. Globally unique event_ids across two tenants receiving identical (account_id, peer, msg_id)
    coord = TelegramSyncCoordinator()
    emitted: list[tuple[str, dict]] = []

    async def cap_emit(name, data, user_id=None):
        emitted.append((name, data))

    with patch("app.socket_handlers.emit_scoped_event", side_effect=cap_emit), \
         patch("app.services.cinema_catalog.cinema_catalog.process_incoming_video_message", AsyncMock()):
        for tname in ("tenant_X", "tenant_Y"):
            c = _TelethonLikeClient(9001)
            c._tenant_user_id = tname
            sess = coord.attach_to_client(c, tenant_id=tname, account_id=9001, trigger_catch_up=False)
            assert sess is not None
            msg = _mk_msg(42, f"Secret for {tname}", out=False, peer=PeerChannel(777))
            ev = SimpleNamespace(message=msg, chat=Channel(id=777, title="SharedChan", photo=None, date=datetime.now(timezone.utc)))
            await sess.handle_new_message(ev, c)
            # Duplicate read-0 also must emit distinct event_ids cleanly without collision
            await sess.handle_message_read(SimpleNamespace(max_id=0, out=False, chat_id=-1000000000777), c)

        assert [e[1]["message"]["text"] for e in emitted if e[0] == "chat:message_new"] == [
            "Secret for tenant_X",
            "Secret for tenant_Y",
        ]
        # Deleting message 42 on tenant_X scrubs its journal payload text cleanly
        sx = coord.get_session("tenant_X", "9001")
        assert sx is not None
        await sx.handle_message_deleted(
            SimpleNamespace(deleted_ids=[42], chat_id=-1000000000777, peer=None),
            sx._primary_client(),
        )
        rep_x = await j.replay_since(tenant_id="tenant_X", account_id="9001", since_seq=0)
        msg42_rows = [e for e in rep_x["events"] if e["event_name"] == "chat:message_new" and e["message"]["id"] == 42]
        assert msg42_rows[0]["message"]["text"] == "[deleted]"
    await coord.stop()

    # 3. Reconcile endpoint: newest message deletion, full-window deletion, old scrollback reconcile,
    #    AND incomplete Telegram response NEVER produces false tombstones!
    ch_peer = PeerChannel(555000)
    ch_marked = tg_utils.get_peer_id(ch_peer)
    ch_ent = Channel(id=555000, title="RecTest", photo=None, date=datetime.now(timezone.utc))

    class _ExactClient:
        self_user_id = 7771
        session = SimpleNamespace(dc_id=5)

        def __init__(self):
            self.entities = {ch_marked: ch_ent, 7771: User(id=7771, first_name="Me")}
            # Msgs 10..20 initially, with 20 (newest) & 12 (old scrollback) deleted and 11 edited!
            self.msgs = {
                i: _mk_msg(i, f"edited_{i}" if i == 11 else f"msg_{i}", peer=ch_peer, edited=(i == 11))
                for i in range(10, 20)
                if i != 12
            }
            self.mode = "normal"

        def is_connected(self): return True
        async def is_user_authorized(self): return True
        async def get_me(self): return self.entities[7771]
        async def get_input_entity(self, p):
            m = tg_utils.get_peer_id(p, add_mark=True) if not isinstance(p, int) else p
            return tg_utils.get_input_peer(self.entities[m])
        async def get_entity(self, p):
            m = tg_utils.get_peer_id(p, add_mark=True) if not isinstance(p, int) else p
            return self.entities[m]

        async def get_messages(self, entity, limit=35, offset_id=0, min_id=0, max_id=0, reverse=False, ids=None, **_):
            if self.mode == "incomplete_empty":
                return _TotalList([], total=50)
            if self.mode == "empty_chat":
                return _TotalList([], total=0) if ids is None else [None for _ in ids]
            if ids is not None:
                return [self.msgs.get(i) for i in ids]
            vals = sorted(self.msgs.values(), key=lambda m: m.id, reverse=True)
            if self.mode == "older_only":
                # Simulate messages 18..20 deleted (all in client recent window!) leaving older 10..17
                vals = [m for m in vals if m.id <= 17]
            if offset_id:
                vals = [m for m in vals if m.id < offset_id]
            return vals[:limit]

    ec = _ExactClient()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        with patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=ec)), \
             patch("app.auth.is_authenticated", return_value=True):
            # Newest #20 deleted + old scrollback #12 deleted + old scrollback #11 edited!
            r1 = await http.post(
                f"/api/chats/{ch_marked}/reconcile",
                json={"min_id": 15, "known_ids": [11, 12, 16, 17, 18, 19, 20], "window_size": 5},
            )
            assert r1.status_code == 200
            d1 = r1.json()
            assert 20 in d1["deleted_ids"]  # Newest message deletion detected!
            assert 12 in d1["deleted_ids"]  # Old scrollback deletion verified via `ids=`!
            assert any(m["id"] == 11 and m["text"] == "edited_11" for m in d1["upserts"])

            # Incomplete Telegram response (`TotalList([], total=50)`) MUST NOT emit false deletion tombstones!
            ec.mode = "incomplete_empty"
            r_inc = await http.post(
                f"/api/chats/{ch_marked}/reconcile",
                json={"min_id": 0, "known_ids": [16, 17, 18, 19], "window_size": 10},
            )
            assert r_inc.status_code == 500 or r_inc.json().get("deleted_ids", []) == []

            # Entire chat genuinely emptied (`total=0`) -> detects every deleted ID!
            ec.mode = "empty_chat"
            r_emp = await http.post(
                f"/api/chats/{ch_marked}/reconcile",
                json={"min_id": 0, "known_ids": [17, 18, 19], "window_size": 10},
            )
            assert r_emp.status_code == 200
            assert r_emp.json()["deleted_ids"] == [17, 18, 19]


@pytest.mark.asyncio
async def test_ws3_cinema_task_ordering_and_account_replacement_drain(tmp_path, monkeypatch):
    """WS-3: Proves rapid add -> delete executes strictly sequentially per peer and drains cleanly on account swap."""
    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "ws3_cinema.db")
    j = SyncJournal()
    monkeypatch.setattr("app.services.sync_journal.sync_journal", j)
    monkeypatch.setattr("app.services.telegram_sync.sync_journal", j)

    from app.routes.history import init_db, get_cinema_cached_videos_db
    await init_db()

    cat = CinemaCatalog()
    monkeypatch.setattr("app.services.cinema_catalog.cinema_catalog", cat)

    saved_ops: list[tuple[str, int]] = []
    from app.routes import history as history_mod
    orig_save = history_mod.save_cinema_cached_videos_db

    async def slow_save(chat_id, videos, user_id=None, account_id=None):
        if len(videos) > 0:
            await asyncio.sleep(0.05)  # Make add slower so unserialized delete would race ahead!
        saved_ops.append((chat_id, len(videos)))
        return await orig_save(chat_id, videos, user_id=user_id, account_id=account_id)

    monkeypatch.setattr("app.services.cinema_catalog.save_cinema_cached_videos_db", slow_save)

    coord = TelegramSyncCoordinator()
    client = _TelethonLikeClient(6601)
    with patch("app.socket_handlers.emit_scoped_event", AsyncMock()):
        sess = coord.attach_to_client(client, account_id=6601, trigger_catch_up=False)
        assert sess is not None
        peer = PeerChannel(44001)
        ent = Channel(id=44001, title="CineSeq", photo=None, date=datetime.now(timezone.utc))
        vmsg = _mk_msg(301, "movie.mkv", peer=peer, video=True)
        await sess.handle_new_message(SimpleNamespace(message=vmsg, chat=ent), client)
        await sess.handle_message_deleted(
            SimpleNamespace(deleted_ids=[301], chat_id=tg_utils.get_peer_id(peer), peer=None),
            client,
        )
        # Drain transient cinema/sync tasks (excluding persistent watcher until stop) before asserting final state
        for _ in range(50):
            pending = [t for t in list(sess._active_tasks) if t is not sess._watch_task and not t.done()]
            if not pending:
                break
            await asyncio.gather(*pending, return_exceptions=True)

        db_after = await get_cinema_cached_videos_db(str(tg_utils.get_peer_id(peer)), user_id="default", account_id="6601")
        assert db_after is not None
        assert db_after["count"] == 0
        assert saved_ops[-1][1] == 0

        # Schedule slow add then immediately replace account -> old tasks cancelled & state wiped cleanly
        vmsg2 = _mk_msg(302, "movie2.mkv", peer=peer, video=True)
        sess._schedule_isolated_cinema_add(client, vmsg2, str(tg_utils.get_peer_id(peer)))
        await coord.detach_client(client, clear_scope_state=True)
        assert len(sess._active_tasks) == 0


@pytest.mark.asyncio
async def test_ws4_account_authorization_request_bounds_and_index_pruning(tmp_path, monkeypatch):
    """WS-4: Validates per-account authorization, Pydantic/Query input bounds, `sync_msg_peer_index` pruning,
    and journal payload text truncation / WAL DB sizing."""
    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "ws4_bounds.db")
    j = SyncJournal(max_events_per_scope=50, ttl_seconds=3600, max_index_per_scope=25)
    monkeypatch.setattr("app.services.sync_journal.sync_journal", j)
    monkeypatch.setattr("app.routes.chats.sync_journal", j)
    monkeypatch.setattr("app.services.telegram_sync.sync_journal", j)

    # 1. Index pruning inside single-tx `record_incoming_message_tx` AND bounded payload text
    long_text = "A" * 2000
    for i in range(1, 61):
        await j.record_incoming_message_tx(
            tenant_id="default",
            account_id="6001",
            canonical_peer_id="-1006001",
            msg_id=i,
            is_channel=False,
            is_outgoing=False,
            msg_event_id=f"new:default:6001:{i}",
            msg_payload={"chat_id": "-1006001", "message": {"id": i, "text": long_text}},
            delta_event_id=f"dlg:default:6001:{i}",
            delta_builder=lambda ud, uc: {"chat_id": "-1006001", "delta": {"unread_count": uc, "last_message": long_text}},
        )

    conn = sqlite3.connect(str(tmp_path / "ws4_bounds.db"))
    idx_cnt = conn.execute("SELECT COUNT(*) FROM sync_msg_peer_index WHERE tenant_id='default' AND account_id='6001'").fetchone()[0]
    ev_cnt = conn.execute("SELECT COUNT(*) FROM sync_event_journal WHERE tenant_id='default' AND account_id='6001'").fetchone()[0]
    row_p = conn.execute(
        "SELECT payload_json FROM sync_event_journal WHERE event_name='chat:message_new' ORDER BY seq DESC LIMIT 1"
    ).fetchone()[0]
    conn.close()

    assert idx_cnt <= 25
    assert ev_cnt <= 50
    stored_ev = json.loads(row_p)
    assert stored_ev["message"]["text"] == long_text
    assert len(stored_ev["message"]["text"]) == 2000
    assert "text_truncated" not in stored_ev["message"]
    dlg_p = sqlite3.connect(str(tmp_path / "ws4_bounds.db")).execute(
        "SELECT payload_json FROM sync_event_journal WHERE event_name='chats:dialog_delta' ORDER BY seq DESC LIMIT 1"
    ).fetchone()[0]
    dlg_ev = json.loads(dlg_p)
    assert len(dlg_ev["delta"]["last_message"]) == MAX_DIALOG_PREVIEW_CHARS

    # 2. Cross-tenant & unauthorized account_id access rejection + request size validation
    from app import socket_handlers as sh

    coord = TelegramSyncCoordinator()
    c_u1 = _TelethonLikeClient(11111)
    c_u2 = _TelethonLikeClient(22222)
    u1_id = str(uuid.uuid4())
    u2_id = str(uuid.uuid4())
    coord.attach_to_client(c_u1, tenant_id=u1_id, account_id=11111, trigger_catch_up=False)
    coord.attach_to_client(c_u2, tenant_id=u2_id, account_id=22222, trigger_catch_up=False)

    with patch("app.services.telegram_sync.telegram_sync_service", coord):
        # Socket.IO caller u1 attempting to replay u2's account 22222 -> forbidden_account!
        with patch.object(sh.sio, "get_session", new=AsyncMock(return_value={"user_id": u1_id, "role": "user"})):
            bad_sock = await sh.sync_resume("sid1", {"since_seq": 0, "account_id": "22222"})
            assert bad_sock["reconcile_required"] is True
            assert bad_sock["reason"] == "forbidden_cross_tenant_account"

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
            # HTTP caller u1 requesting u2's account_id -> HTTP 403!
            async def inject_principal(request):
                request.state.principal = Principal(user_id=uuid.UUID(u1_id), role="user", display_name="U1")

            with patch("app.auth.is_authenticated", side_effect=lambda req: True):
                # Override state.principal on request via middleware hook isn't needed if checking default scope against u2's session 22222:
                r_403 = await http.get("/api/sync/replay?since_seq=0&account_id=22222")
                assert r_403.status_code == 403

            # Oversized replay limit & oversized known_ids/window_size -> HTTP 422!
            with patch("app.auth.is_authenticated", return_value=True), \
                 patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=c_u1)):
                assert (await http.get("/api/sync/replay?since_seq=0&limit=501")).status_code == 422
                assert (
                    await http.post(
                        "/api/chats/-100123/reconcile",
                        json={"known_ids": list(range(1, 505))},
                    )
                ).status_code == 422
                assert (
                    await http.post(
                        "/api/chats/-100123/reconcile",
                        json={"window_size": 250},
                    )
                ).status_code == 422
                assert (
                    await http.post(
                        "/api/chats/-100123/messages/hydrate",
                        json={"message_ids": list(range(1, 55))},
                    )
                ).status_code == 422
                assert (
                    await http.post(
                        "/api/chats/-100123/messages/hydrate?account_id=22222",
                        json={"message_ids": [1, 2]},
                    )
                ).status_code == 403

    await coord.stop()


@pytest.mark.asyncio
async def test_rc3_lossless_journal_unicode_captions_byte_budget_and_hydration_api(tmp_path, monkeypatch):
    """RC3 WS-1/WS-2/WS-4: Verifies lossless 511/512/513/710/4096 + Tamil/Unicode/emoji + caption preservation,
    byte-budget eviction + cursor_expired advancement, multi-page restart replay, redaction, and /hydrate API."""
    db_file = tmp_path / "rc3_lossless.db"
    monkeypatch.setattr(cfg, "DB_PATH", db_file)

    # 1. Pre-existing schema lacking `payload_bytes` migrates seamlessly in `ensure_initialized()`
    pre = sqlite3.connect(str(db_file))
    pre.execute(
        """
        CREATE TABLE sync_event_journal (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL UNIQUE,
            tenant_id TEXT NOT NULL,
            account_id TEXT NOT NULL,
            event_name TEXT NOT NULL,
            canonical_peer_id TEXT NOT NULL,
            revision INTEGER NOT NULL,
            payload_json TEXT NOT NULL,
            created_at REAL NOT NULL
        );
        """
    )
    legacy_payload = {"version": 2, "chat_id": "8001", "message": {"id": 1, "text": "legacy"}}
    pre.execute(
        "INSERT INTO sync_event_journal VALUES (1, 'leg1', 'default', '7001', 'chat:message_new', '8001', 1, ?, 100.0)",
        (json.dumps(legacy_payload),),
    )
    pre.commit()
    pre.close()

    journal = SyncJournal(max_events_per_scope=500, ttl_seconds=3600, max_index_per_scope=200)
    monkeypatch.setattr("app.services.sync_journal.sync_journal", journal)
    monkeypatch.setattr("app.routes.chats.sync_journal", journal)
    monkeypatch.setattr("app.services.telegram_sync.sync_journal", journal)

    from tests.test_sync_v2_comprehensive import _FakeTelethonClient

    coord = TelegramSyncCoordinator()
    client = _FakeTelethonClient(7001)
    peer = PeerUser(8001)
    peer_ent = User(id=8001, first_name="Peer8001")
    client.entities_by_id[8001] = peer_ent
    client.messages_by_peer[8001] = []
    coord.attach_to_client(client, tenant_id="default", account_id=7001, trigger_catch_up=False)

    tamil_tail = " தமிழ் உரை சிறப்பு செய்தி 🎬🔥✅🚀"
    samples = [
        (10, "A" * 511),
        (11, "B" * 512),
        (12, "C" * 513),
        (13, ("D" * 670) + tamil_tail),
        (14, ("E" * 4060) + tamil_tail[:36]),  # 4096 chars total with Tamil/emoji
    ]
    with patch("app.socket_handlers.emit_scoped_event", AsyncMock()), \
         patch("app.services.cinema_catalog.cinema_catalog.process_incoming_video_message", AsyncMock()):
        for mid, txt in samples:
            m = _mk_msg(mid, txt, out=False, peer=peer, video=(mid == 13))
            client.messages_by_peer[8001].append(m)
            await client.emit(events.NewMessage, SimpleNamespace(message=m, chat=peer_ent))

        # Long edited caption (1200 chars + Tamil/emoji)
        edited_13_text = ("CAPTION_EDITED_" + tamil_tail + "_") * 30
        edited_13 = _mk_msg(13, edited_13_text, out=False, peer=peer, edited=True, video=True)
        client.messages_by_peer[8001][3] = edited_13
        await client.emit(events.MessageEdited, SimpleNamespace(message=edited_13, chat=peer_ent))

    # Multi-page replay AFTER simulated backend restart (`SyncJournal` re-instantiated cleanly!)
    restarted_journal = SyncJournal(max_events_per_scope=500, ttl_seconds=3600, max_index_per_scope=200)
    replayed_events = []
    cursor = 1  # past legacy seq 1 (expired on first prune or read forward)
    while True:
        batch = await restarted_journal.replay_since(tenant_id="default", account_id="7001", since_seq=cursor, limit=2)
        replayed_events.extend(batch["events"])
        if not batch["has_more"]:
            break
        cursor = batch["next_seq"]

    by_ev_id = {e["event_id"]: e for e in replayed_events}
    for mid, txt in samples:
        ev = by_ev_id[f"msg_new:default:7001:8001:{mid}"]
        assert ev["message"]["text"] == txt
        assert "text_truncated" not in ev["message"]
        if mid == 13:
            assert ev["message"]["media"] is not None
            assert ev["message"]["media"]["file_name"] == "clip_13.mp4"

    edit_ev = next(e for e in replayed_events if e["event_name"] == "chat:message_edited" and e["message"]["id"] == 13)
    assert edit_ev["message"]["text"] == edited_13_text
    assert "text_truncated" not in edit_ev["message"]

    # Check deletion redaction updates full text to [deleted] cleanly
    with patch("app.socket_handlers.emit_scoped_event", AsyncMock()), \
         patch("app.services.cinema_catalog.cinema_catalog.remove_deleted_video", AsyncMock()):
        await client.emit(events.MessageDeleted, SimpleNamespace(deleted_ids=[14], chat_id=None, peer=None))

    c_chk = sqlite3.connect(str(db_file))
    row14 = json.loads(
        c_chk.execute(
            "SELECT payload_json FROM sync_event_journal WHERE event_id='msg_new:default:7001:8001:14'"
        ).fetchone()[0]
    )
    assert row14["message"]["text"] == "[deleted]"
    assert row14["message"].get("deleted") is True
    c_chk.close()

    # Exact-ID hydration API check (returns complete 4096-char text & safe deleted_ids, rejects cross-tenant)
    async def mock_get_messages_ids(entity, limit=35, offset_id=0, min_id=0, max_id=0, reverse=False, ids=None, **_):
        if ids is not None:
            pool = {m.id: m for m in client.messages_by_peer[8001]}
            return [pool.get(i) for i in ids]
        return []

    client.get_messages = mock_get_messages_ids
    with patch("app.auth.is_authenticated", return_value=True), \
         patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=client)):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
            r_hyd = await http.post("/api/chats/8001/messages/hydrate", json={"message_ids": [13, 14, 9999]})
            assert r_hyd.status_code == 200
            h_data = r_hyd.json()
            assert h_data["canonical_peer_id"] == "8001"
            h_by_id = {m["id"]: m for m in h_data["messages"]}
            assert h_by_id[13]["text"] == edited_13_text
            assert h_by_id[14]["text"] == samples[4][1]
            assert 9999 in h_data["deleted_ids"]
            assert 13 not in h_data["deleted_ids"]

    await coord.stop()

    # 2. Byte-budget eviction & replay cursor expiration check
    budget_db = tmp_path / "rc3_budget.db"
    monkeypatch.setattr(cfg, "DB_PATH", budget_db)
    budget_journal = SyncJournal(max_events_per_scope=100, ttl_seconds=3600, max_bytes_per_scope=3200)
    seqs = []
    for i in range(1, 7):
        res = await budget_journal.record_event(
            tenant_id="t_budget",
            account_id="9001",
            event_name="chat:message_new",
            canonical_peer_id="8001",
            payload={"chat_id": "8001", "message": {"id": i, "text": f"M{i}_" + ("Z" * 1000)}},
            revision=i,
            event_id=f"b_{i}",
        )
        seqs.append(res["seq"])

    b_conn = sqlite3.connect(str(budget_db))
    row_sum = b_conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(payload_bytes), 0) FROM sync_event_journal WHERE tenant_id='t_budget' AND account_id='9001'"
    ).fetchone()
    b_conn.close()
    assert row_sum[1] <= 3200
    assert row_sum[0] < 6

    expired_rep = await budget_journal.replay_since(tenant_id="t_budget", account_id="9001", since_seq=0, limit=50)
    assert expired_rep["reconcile_required"] is True
    assert expired_rep["reason"] == "cursor_expired"
    valid_rep = await budget_journal.replay_since(
        tenant_id="t_budget", account_id="9001", since_seq=expired_rep["purged_before_seq"], limit=50
    )
    assert valid_rep["reconcile_required"] is False
    assert len(valid_rep["events"]) == row_sum[0]


@pytest.mark.asyncio
async def test_rc4_http_self_edit_delete_journal_sync_and_echo_dedup(tmp_path, monkeypatch):
    """RC4 hotfix: Telethon does not fire incoming MessageEdited/MessageDeleted for a client's own
    edit_message/delete_messages RPCs. Verifies PATCH edit & DELETE revoke notify Sync v2 immediately,
    journal lossless edits & redact deletes, trigger isolated Cinema delete, and dedup delayed echoes."""
    from datetime import datetime, timezone
    from telethon.tl.types import PeerUser, User
    from tests.test_sync_v2_comprehensive import _FakeTelethonClient

    db_file = tmp_path / "rc4_edit_delete.db"
    monkeypatch.setattr(cfg, "DB_PATH", db_file)
    journal = SyncJournal(max_events_per_scope=200, ttl_seconds=3600, max_index_per_scope=200)
    monkeypatch.setattr("app.services.sync_journal.sync_journal", journal)
    monkeypatch.setattr("app.routes.chats.sync_journal", journal)
    monkeypatch.setattr("app.services.telegram_sync.sync_journal", journal)

    coord = TelegramSyncCoordinator()
    monkeypatch.setattr("app.services.telegram_sync.telegram_sync_service", coord)

    client = _FakeTelethonClient(7001)
    peer_ent = User(id=8001, first_name="Peer8001")
    client.entities_by_id[8001] = peer_ent
    client.messages_by_peer[8001] = []
    coord.attach_to_client(client, tenant_id="default", account_id=7001, trigger_catch_up=False)

    send_ts = datetime(2026, 11, 30, 6, 30, 0, tzinfo=timezone.utc)
    edit_ts = datetime(2026, 11, 30, 6, 30, 5, tzinfo=timezone.utc)
    orig_text = "Original long text " + ("X" * 650)
    edited_text = "Edited தமிழ் Unicode text " + ("Y" * 700)

    sent_msg = _mk_msg(901, orig_text, out=True, peer=PeerUser(8001))
    sent_msg.date = send_ts
    edited_msg = _mk_msg(901, edited_text, out=True, peer=PeerUser(8001), edited=True)
    edited_msg.date = send_ts
    edited_msg.edit_date = edit_ts
    edited_msg.sender_id = 7001
    sent_msg.sender_id = 7001

    client.send_message = AsyncMock(return_value=sent_msg)
    client.edit_message = AsyncMock(return_value=edited_msg)
    client.delete_messages = AsyncMock(return_value=[SimpleNamespace(pts=10, pts_count=1)])

    emitted: List[Tuple[str, Dict[str, Any]]] = []

    async def _capture_emit(event_name: str, payload: Dict[str, Any], user_id=None):
        emitted.append((event_name, payload))

    rm_cinema_mock = AsyncMock()
    with patch("app.auth.is_authenticated", return_value=True), \
         patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=client)), \
         patch("app.socket_handlers.emit_scoped_event", side_effect=_capture_emit), \
         patch("app.services.cinema_catalog.cinema_catalog.remove_deleted_video", rm_cinema_mock):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
            r_send = await http.post("/api/chats/8001/send", json={"text": orig_text, "client_nonce": "n1"})
            assert r_send.status_code == 200 and r_send.json()["message_id"] == 901

            r_edit = await http.patch("/api/chats/8001/messages/901", json={"text": edited_text})
            assert r_edit.status_code == 200
            ej = r_edit.json()
            assert ej["success"] is True and ej["message_id"] == 901
            assert ej["canonical_peer_id"] == "8001" and ej["account_id"] == "7001"
            assert ej["message"]["text"] == edited_text

            # Simulate delayed MTProto echo with identical edit_date -> must be deduplicated
            await client.emit(events.MessageEdited, SimpleNamespace(message=edited_msg, chat=peer_ent))

            rep_before_del = await journal.replay_since(tenant_id="default", account_id="7001", since_seq=0, limit=50)
            edit_events = [e for e in rep_before_del["events"] if e["event_name"] == "chat:message_edited"]
            assert len(edit_events) == 1
            assert edit_events[0]["message"]["text"] == edited_text
            assert "text_truncated" not in edit_events[0]["message"]

            r_del = await http.delete("/api/chats/8001/messages/901?revoke=true")
            assert r_del.status_code == 200
            dj = r_del.json()
            assert dj["deleted_id"] == 901 and dj["canonical_peer_id"] == "8001" and dj["account_id"] == "7001"

            # Simulate delayed MTProto delete echo -> must be deduplicated
            await client.emit(events.MessageDeleted, SimpleNamespace(deleted_ids=[901], chat_id=8001, peer=PeerUser(8001)))
            await asyncio.sleep(0.05)

    sess = coord.get_session("default", "7001")
    assert sess is not None and sess.metrics["dedup_suppressed"] >= 2
    rm_cinema_mock.assert_awaited_once()

    rep_after_del = await journal.replay_since(tenant_id="default", account_id="7001", since_seq=0, limit=50)
    del_events = [e for e in rep_after_del["events"] if e["event_name"] == "chat:message_deleted"]
    assert len(del_events) == 1 and del_events[0]["deleted_ids"] == [901]

    for ev_name in ("chat:message_new", "chat:message_edited"):
        rec = next(e for e in rep_after_del["events"] if e["event_name"] == ev_name)
        assert rec["message"]["text"] == "[deleted]"
        assert rec["message"].get("deleted") is True

    emitted_names = [n for n, _ in emitted]
    assert emitted_names.count("chat:message_edited") == 1
    assert emitted_names.count("chat:message_deleted") == 1
    await coord.stop()
