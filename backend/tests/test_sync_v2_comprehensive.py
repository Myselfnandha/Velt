"""Comprehensive qualification test suite for TPot.G Sync & Messaging v2.

Covers Phases 1-7:
- Identity unification via Telethon `utils.get_peer_id` / `resolve_id`
- Zero reliance on `client.session.user_id`
- Saved Messages resolution & real `history.db` union migration / idempotency / rollback
- User / Chat / Channel numeric collisions & ambiguous legacy ID rejection (HTTP 400)
- Cold entity cache auto-warmup
- Account-scoped Sync Coordinator lifecycle, handler-before-catch-up ordering, single-flight catch-up,
  bounded exponential backoff, FloodWait recovery, download-only client suppression
- Duplicate suppression across primary & secondary sessions
- Isolated Cinema failures never blocking message delivery
- Persistent event journal replay, cursor expiry (`reconcile_required`), message->peer delete index
- Accurate unread reconciliation (no increment on edits/duplicates/outgoing)
- Forward incremental HTTP pagination over multi-page bursts + independent observed vs reconciled boundaries
- Multi-tenant & multi-account Socket/API/Journal isolation + NetworkMonitor recovery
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
from telethon.errors import FloodWaitError
from telethon.tl.types import (
    Channel,
    Chat,
    PeerChannel,
    PeerChat,
    PeerUser,
    User,
)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ["TG_TEST_MODE"] = "1"

import app.config as cfg  # noqa: E402
from app.auth_v3.models import Principal  # noqa: E402
from app.main import app  # noqa: E402
from app.services.peer_identity import (  # noqa: E402
    AmbiguousPeerIdError,
    PeerRegistry,
    PeerResolver,
    peer_registry,
    resolve_authorized_account_id,
)
from app.services.sync_journal import SyncJournal, sync_journal  # noqa: E402
from app.services.sync_migration import (  # noqa: E402
    migrate_cinema_cache,
    rollback_from_backup,
)
from app.services.telegram_sync import TelegramSyncCoordinator  # noqa: E402


class _FakeTelethonClient:
    """In-memory mock Telethon client simulating real handler dispatch and catch-up ordering."""

    def __init__(self, self_user_id: int, *, tenant_user_id: str | None = None):
        self.self_user_id = self_user_id
        if tenant_user_id:
            self._tenant_user_id = tenant_user_id
        # Explicitly omit `.user_id` on `.session` to match real Telethon SQLiteSession/StringSession
        self.session = SimpleNamespace(dc_id=5)
        self.handlers: list[tuple] = []
        self.events_timeline: list[str] = []
        self.dialogs: list[Any] = []
        self.entities_by_id: dict[int, Any] = {}
        self.messages_by_peer: dict[int, list[Any]] = {}
        self.catch_up_calls = 0
        self.catch_up_side_effects: list[Any] = []
        self._connected = True
        self._catch_up = False

    def is_connected(self) -> bool:
        return self._connected

    async def connect(self) -> None:
        self._connected = True

    async def is_user_authorized(self) -> bool:
        return True

    async def get_me(self) -> User:
        return User(id=self.self_user_id, first_name="Tester", username=f"u_{self.self_user_id}")

    def add_event_handler(self, fn, builder) -> None:
        self.handlers.append((fn, builder))
        self.events_timeline.append(f"register:{type(builder).__name__}")

    def remove_event_handler(self, fn, builder=None) -> None:
        self.handlers = [(f, b) for (f, b) in self.handlers if f is not fn]

    async def catch_up(self) -> None:
        self.catch_up_calls += 1
        self.events_timeline.append("catch_up")
        if self.catch_up_side_effects:
            eff = self.catch_up_side_effects.pop(0)
            if isinstance(eff, BaseException):
                raise eff

    async def get_dialogs(self, limit=None):
        return list(self.dialogs)

    async def get_input_entity(self, peer):
        mid = tg_utils.get_peer_id(peer, add_mark=True) if not isinstance(peer, int) else peer
        if mid not in self.entities_by_id:
            raise ValueError(f"Cannot find any entity corresponding to {peer}")
        ent = self.entities_by_id[mid]
        return tg_utils.get_input_peer(ent)

    async def get_entity(self, peer):
        mid = tg_utils.get_peer_id(peer, add_mark=True) if not isinstance(peer, int) else peer
        if mid not in self.entities_by_id:
            raise ValueError(f"Cannot find any entity corresponding to {peer}")
        return self.entities_by_id[mid]

    async def get_messages(self, entity, limit=35, offset_id=0, min_id=0, max_id=0, reverse=False, **_):
        if entity is None:
            return []
        marked = tg_utils.get_peer_id(entity, add_mark=True)
        msgs = list(self.messages_by_peer.get(marked, []))
        if reverse:
            msgs = sorted(msgs, key=lambda m: m.id)
            filtered = [m for m in msgs if m.id > (min_id or 0) and (not max_id or m.id < max_id)]
            return filtered[: (limit or len(filtered))]
        msgs = sorted(msgs, key=lambda m: m.id, reverse=True)
        if offset_id:
            msgs = [m for m in msgs if m.id < offset_id]
        return msgs[: (limit or len(msgs))]

    async def emit(self, builder_cls, event_obj) -> None:
        for fn, builder in list(self.handlers):
            if type(builder) is builder_cls:
                await fn(event_obj)


def _mk_msg(msg_id: int, text: str = "hello", *, out: bool = False, peer=None, edited: bool = False, video: bool = False):
    m = SimpleNamespace(
        id=msg_id,
        message=text,
        raw_text=text,
        date=datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc),
        edit_date=datetime(2026, 11, 29, 12, 5, 0, tzinfo=timezone.utc) if edited else None,
        out=out,
        sender_id=1000000001 if out else 9001,
        sender=SimpleNamespace(first_name="Alice", last_name="", title=None, username="alice"),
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
        file=SimpleNamespace(name=f"clip_{msg_id}.mp4", size=123456, duration=30, mime_type="video/mp4") if video else None,
        reactions=None,
        buttons=None,
    )
    return m


@pytest.mark.asyncio
async def test_phase1_peer_identity_official_utils_and_collisions(tmp_path):
    """Verifies Telethon utils conversion, Saved Messages self resolution, cold cache warmup, and collision rejection."""
    reg = PeerRegistry()
    resolver = PeerResolver(reg)
    client = _FakeTelethonClient(self_user_id=5550001)

    # Zero dependence on client.session.user_id
    assert not hasattr(client.session, "user_id")
    acct = await resolve_authorized_account_id(client)
    assert acct == 5550001

    # Saved messages 'me' & 'self' resolve through authorized account ID
    saved = await resolver.resolve_peer(client, "me", tenant_id="t1")
    assert saved.canonical_peer_id == "5550001"
    assert saved.is_saved_messages is True
    assert saved.peer_type == "saved_messages"
    assert "me" in saved.aliases

    # Channel uses Telethon official utils.get_peer_id (-100 prefix via PeerChannel)
    ch = Channel(id=4430877014, title="Movies", photo=None, date=datetime.now(timezone.utc))
    ch_marked = tg_utils.get_peer_id(PeerChannel(4430877014))
    assert ch_marked == -1004430877014

    # Cold cache test: entity missing locally until get_dialogs warms registry!
    client.dialogs = [SimpleNamespace(id=ch_marked, entity=ch)]
    # Make get_entity succeed AFTER dialogs warm-up
    orig_get_entity = client.get_entity

    async def get_ent_after_warm(peer):
        if tg_utils.get_peer_id(peer, add_mark=True) == ch_marked and reg.recently_warmed("t1", "5550001"):
            return ch
        return await orig_get_entity(peer)

    client.get_entity = get_ent_after_warm
    cold_res = await resolver.resolve_peer(client, ch_marked, tenant_id="t1")
    assert cold_res.canonical_peer_id == str(ch_marked)
    assert cold_res.peer_type == "channel"

    # Numeric collision between PeerUser(777888) and PeerChannel(777888):
    reg.register_marked_peer(tenant_id="t1", account_id=5550001, marked_id=tg_utils.get_peer_id(PeerUser(777888)))
    reg.register_marked_peer(tenant_id="t1", account_id=5550001, marked_id=tg_utils.get_peer_id(PeerChannel(777888)))
    reg.register_marked_peer(tenant_id="t1", account_id=5550001, marked_id=tg_utils.get_peer_id(PeerChat(777888)))

    with pytest.raises(AmbiguousPeerIdError):
        await resolver.resolve_peer(client, "777888", tenant_id="t1")

    with pytest.raises(AmbiguousPeerIdError):
        await resolver.resolve_peer(client, "-777888", tenant_id="t1")

    # HTTP route must reject ambiguous numeric ID with HTTP 400 instead of guessing!
    client.entities_by_id[tg_utils.get_peer_id(PeerChannel(777888))] = Channel(
        id=777888, title="Col", photo=None, date=datetime.now(timezone.utc)
    )
    client.entities_by_id[tg_utils.get_peer_id(PeerUser(777888))] = User(id=777888, first_name="U")
    # Sync reg with shared global peer_registry used by HTTP route
    peer_registry.register_marked_peer(tenant_id="default", account_id=5550001, marked_id=777888)
    peer_registry.register_marked_peer(tenant_id="default", account_id=5550001, marked_id=-1000000777888)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
            with patch("app.telegram_client.TelegramClientManager.get_client", AsyncMock(return_value=client)):
                bad = await http.get("/api/chats/777888/messages")
                assert bad.status_code == 400
                # Explicit canonical marked channel ID resolves unambiguously!
                good = await http.get(f"/api/chats/{tg_utils.get_peer_id(PeerChannel(777888))}/messages")
                assert good.status_code == 200
                assert good.json()["canonical_peer_id"] == str(tg_utils.get_peer_id(PeerChannel(777888)))
    finally:
        peer_registry.clear_scope("default", 5550001)


@pytest.mark.asyncio
async def test_phase1_migration_on_real_backup_copy_idempotency_and_rollback(tmp_path):
    """Tests atomic union migration, junk purge, idempotency, interrupt rollback, and backup restore."""
    real_bkp = Path(__file__).resolve().parent.parent / "data" / "backups" / "pre_sync_v2_20261129_230528"
    if not (real_bkp / "history.db").exists():
        pytest.skip("Real pre-Sync-v2 backup snapshot absent in CI environment")

    work_db = tmp_path / "history.db"
    shutil.copy2(real_bkp / "history.db", work_db)

    # 1. Interrupted migration rolls back completely without corrupting original DB
    with pytest.raises(RuntimeError):
        migrate_cinema_cache(
            work_db,
            account_id=6161427514,
            chats_cache_path=real_bkp / "chats_cache.json",
            backup_dir=tmp_path / "bkp",
            inject_failure_before_commit=True,
        )
    conn = sqlite3.connect(str(work_db))
    assert conn.execute("SELECT COUNT(*) FROM cinema_videos_cache").fetchone()[0] == 255
    conn.close()

    # 2. Full transactional union migration
    rep1 = migrate_cinema_cache(
        work_db,
        account_id=6161427514,
        chats_cache_path=real_bkp / "chats_cache.json",
        backup_dir=tmp_path / "bkp",
    )
    assert rep1.rows_before == 255
    assert rep1.rows_after < rep1.rows_before
    assert rep1.saved_messages_merged_rows == 4
    assert rep1.saved_messages_union_videos == 330  # Union > 308 and > 288
    assert rep1.junk_rows_removed >= 2

    conn = sqlite3.connect(str(work_db))
    saved_cnt = conn.execute(
        "SELECT video_count FROM cinema_videos_cache WHERE user_id='default' AND account_id='6161427514' AND chat_id='6161427514'"
    ).fetchone()[0]
    assert saved_cnt == 330
    assert conn.execute("SELECT COUNT(*) FROM cinema_videos_cache WHERE chat_id='me'").fetchone()[0] == 0
    conn.close()

    # 3. Re-running migration is strictly idempotent no-op
    rep2 = migrate_cinema_cache(
        work_db,
        account_id=6161427514,
        chats_cache_path=real_bkp / "chats_cache.json",
        create_backup=False,
    )
    assert rep2.idempotent_noop is True
    assert rep2.rows_after == rep1.rows_after

    # 4. Rollback restores exact pre-migration state
    rollback_from_backup(work_db, Path(rep1.backup_path))
    conn = sqlite3.connect(str(work_db))
    assert conn.execute("SELECT COUNT(*) FROM cinema_videos_cache").fetchone()[0] == 255
    conn.close()


@pytest.mark.asyncio
async def test_phase2_coordinator_ordering_retry_dedup_download_skip_and_cinema_isolation(tmp_path, monkeypatch):
    """Tests startup handler ordering, single-flight catch_up + FloodWait retry, download-only exclusion,
    duplicate suppression across primary/secondary, accurate unread counts, and Cinema isolation."""
    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "sync_test.db")
    journal = SyncJournal(max_events_per_scope=500)
    monkeypatch.setattr("app.services.sync_journal.sync_journal", journal)
    monkeypatch.setattr("app.services.telegram_sync.sync_journal", journal)

    coord = TelegramSyncCoordinator()
    emitted: list[tuple[str, dict, Any]] = []

    async def fake_emit(ev_name, data, user_id=None):
        emitted.append((ev_name, data, user_id))

    # Primary client with transient Failure -> FloodWait(1) -> Success in catch_up
    primary = _FakeTelethonClient(self_user_id=1001)
    primary.catch_up_side_effects = [RuntimeError("Transient DC reset"), FloodWaitError(request=None, capture=1), None]

    # Download-only client MUST NOT attach update receivers
    dl_client = _FakeTelethonClient(self_user_id=1002)
    dl_client._download_only = True
    assert coord.attach_to_client(dl_client) is None
    assert len(dl_client.handlers) == 0

    with patch("app.socket_handlers.emit_scoped_event", side_effect=fake_emit), \
         patch("app.services.cinema_catalog.cinema_catalog.process_incoming_video_message", side_effect=RuntimeError("Cinema DB failed")):
        sess = coord.attach_to_client(primary, account_id=1001, trigger_catch_up=False)
        assert sess is not None
        # Idempotent re-attach does not duplicate Telethon handlers
        coord.attach_to_client(primary, account_id=1001, trigger_catch_up=False)
        assert len(primary.handlers) == 4  # NewMessage, MessageEdited, MessageDeleted, MessageRead

        # Concurrent single-flight catch_up triggers collapse into 1 active run despite retries
        r1, r2 = await asyncio.gather(
            sess.run_catch_up_single_flight(reason="t1", max_retries=3, base_backoff=0.05),
            sess.run_catch_up_single_flight(reason="t2", max_retries=3, base_backoff=0.05),
        )
        assert r1 is True and r2 is True
        assert primary.events_timeline[0].startswith("register:")
        assert "catch_up" in primary.events_timeline
        assert primary.events_timeline.index("catch_up") > max(
            i for i, x in enumerate(primary.events_timeline) if x.startswith("register:")
        )

        # Attach an active secondary session under the same account scope (with update flag)
        secondary = _FakeTelethonClient(self_user_id=1001)
        secondary._is_secondary_client = True
        secondary._enable_sync_updates = True
        coord.attach_to_client(secondary, account_id=1001, trigger_catch_up=False, allow_secondary=True)

        ch_peer = PeerChannel(888999)
        ch_marked = str(tg_utils.get_peer_id(ch_peer))

        # Incoming message arrives from primary AND secondary -> deduplicated & unread incremented by 1 ONLY!
        msg_v = _mk_msg(501, "Release Ep1.mkv", out=False, peer=ch_peer, video=True)
        ev_new = SimpleNamespace(message=msg_v, chat=Channel(id=888999, title="Ch", photo=None, date=datetime.now(timezone.utc)))
        await primary.emit(events.NewMessage, ev_new)
        await secondary.emit(events.NewMessage, ev_new)

        # Outgoing message MUST NOT increment unread_count
        msg_out = _mk_msg(502, "Thanks!", out=True, peer=ch_peer)
        await primary.emit(events.NewMessage, SimpleNamespace(message=msg_out, chat=ev_new.chat))

        # Edit message MUST NOT increment unread_count
        msg_edit = _mk_msg(501, "Release Ep1 Fixed.mkv", out=False, peer=ch_peer, edited=True)
        await primary.emit(events.MessageEdited, SimpleNamespace(message=msg_edit, chat=ev_new.chat))

        # Allow isolated failing Cinema background task to surface & settle cleanly without blocking chat
        await asyncio.sleep(0.05)

        wm = await journal.get_watermarks("default", "1001", ch_marked)
        assert wm["unread_count"] == 1
        assert wm["highest_observed_id"] == 502
        assert sess.metrics["dedup_suppressed"] >= 1
        assert sess.metrics["cinema_isolated_errors"] >= 1

        # Verify emitted v2 events (chat:message_new, chats:dialog_delta, chat:message_edited — NO full dialog list!)
        ev_names = [n for n, _, _ in emitted]
        assert ev_names.count("chat:message_new") == 2  # 501 once + 502 once
        assert ev_names.count("chat:message_edited") == 1
        assert "chats:dialog_updated" not in ev_names
        domain_events = [(n, p, c) for n, p, c in emitted if n.startswith(("chat:", "chats:"))]
        assert len(domain_events) >= 4
        assert all(p.get("version") == 2 and p.get("canonical_peer_id") == ch_marked for _, p, _ in domain_events)

        # Test incomplete UpdateDeleteMessages lacking chat_id attributes private peer via index!
        dm_peer = PeerUser(4242)
        dm_msg = _mk_msg(777, "Private secret", out=False, peer=dm_peer)
        await primary.emit(events.NewMessage, SimpleNamespace(message=dm_msg, chat=User(id=4242, first_name="Bob")))
        await primary.emit(events.MessageDeleted, SimpleNamespace(deleted_ids=[777], chat_id=None, peer=None))

        del_events = [p for n, p, _ in emitted if n == "chat:message_deleted"]
        assert len(del_events) == 1
        assert del_events[0]["canonical_peer_id"] == "4242"
        assert del_events[0]["deleted_ids"] == [777]

        # Test network restoration triggers single-flight catch_up + sync:recovery_completed
        before_cu = primary.catch_up_calls
        restored = await coord.on_network_restored()
        assert restored == 1
        assert primary.catch_up_calls == before_cu + 1
        assert any(n == "sync:recovery_completed" for n, _, _ in emitted)

        # Clean detach & logout cleanup removes handlers and clears account state
        await coord.detach_client(primary, clear_scope_state=True)
        await coord.detach_client(secondary, clear_scope_state=True)
        assert len(primary.handlers) == 0
        await coord.stop()


@pytest.mark.asyncio
async def test_phase3_and_4_journal_replay_expiry_burst_pagination_and_tenant_isolation(tmp_path, monkeypatch):
    """Tests bounded journal replay, restart survival, cursor expiry, multi-page bursts, boundary separation,
    incomplete delete attribution during reconcile, and strict multi-tenant HTTP/Socket isolation."""
    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "journal_phase4.db")
    j = SyncJournal(max_events_per_scope=5, ttl_seconds=3600)
    monkeypatch.setattr("app.services.sync_journal.sync_journal", j)
    monkeypatch.setattr("app.routes.chats.sync_journal", j)

    # Multi-tenant isolation across journal events
    u1 = str(uuid.uuid4())
    u2 = str(uuid.uuid4())
    for i in range(1, 9):
        await j.record_event(
            tenant_id=u1,
            account_id="acctA",
            event_name="chat:message_new",
            canonical_peer_id="-100555",
            payload={"chat_id": "-100555", "message": {"id": i}},
        )
    await j.record_event(
        tenant_id=u2,
        account_id="acctB",
        event_name="chat:message_new",
        canonical_peer_id="-100999",
        payload={"chat_id": "-100999", "message": {"id": 99}},
    )

    # Simulate backend restart by opening fresh SyncJournal over the SAME DB
    j_restarted = SyncJournal(max_events_per_scope=5, ttl_seconds=3600)
    expired = await j_restarted.replay_since(tenant_id=u1, account_id="acctA", since_seq=1)
    assert expired["reconcile_required"] is True
    assert expired["reason"] == "cursor_expired"

    # Valid recent cursor returns retained events ONLY for u1, zero cross-tenant leakage of u2!
    ahead = await j_restarted.replay_since(tenant_id=u1, account_id="acctA", since_seq=9999)
    assert ahead["reconcile_required"] is True
    assert ahead["reason"] == "cursor_ahead_of_server"

    valid = await j_restarted.replay_since(tenant_id=u1, account_id="acctA", since_seq=3)
    assert valid["reconcile_required"] is False
    assert [ev["message"]["id"] for ev in valid["events"]] == [4, 5, 6, 7, 8]
    assert all(ev["tenant_id"] == u1 for ev in valid["events"])

    # Verify u2 cannot read u1's journal events even if guessing account_id="acctA"
    cross = await j_restarted.replay_since(tenant_id=u2, account_id="acctA", since_seq=0)
    assert len(cross["events"]) == 0

    # Test forward incremental HTTP pagination with 135-message burst across limit=50 pages
    client = _FakeTelethonClient(self_user_id=7001, tenant_user_id=u1)
    ch = Channel(id=333444, title="BurstChannel", photo=None, date=datetime.now(timezone.utc))
    ch_marked = tg_utils.get_peer_id(PeerChannel(333444))
    client.entities_by_id[ch_marked] = ch

    # Burst messages IDs 101..235 (with message 155 deleted in Telegram, message 160 edited)
    peer_ch = PeerChannel(333444)
    client.messages_by_peer[ch_marked] = [
        _mk_msg(i, f"edited_{i}" if i == 160 else f"msg_{i}", peer=peer_ch, edited=(i == 160))
        for i in range(101, 236)
        if i != 155
    ]

    # Simulate newer WS push #235 already bumping highest_observed_id BEFORE HTTP reconciles from 100
    await j.update_watermarks(tenant_id=u1, account_id="7001", canonical_peer_id=str(ch_marked), observed_id=235)

    req_principal = Principal(user_id=uuid.UUID(u1), role="user", display_name="User1")

    async def inject_u1(request, call_next):
        request.state.principal = req_principal
        return await call_next(request)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        with patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=client)), \
             patch("app.auth.is_authenticated", return_value=True):
            # Single-page forward from min_id=100 (limit=50): MUST NOT advance reconciled_boundary_id to 235!
            page1 = await http.get(f"/api/chats/{ch_marked}/messages?min_id=100&limit=50&direction=forward")
            assert page1.status_code == 200
            p1_data = page1.json()
            assert p1_data["count"] == 50
            assert p1_data["messages"][0]["id"] == 101
            assert p1_data["messages"][-1]["id"] == 150
            assert p1_data["sync_meta"]["highest_observed_id"] == 235
            assert p1_data["sync_meta"]["reconciled_boundary_id"] == 150
            assert p1_data["sync_meta"]["next_cursor"] == 150
            assert p1_data["sync_meta"]["has_more_forward"] is True

            # Multi-page burst forward from next_cursor=150 with fetch_all=true recovers all 84 remaining IDs
            rest = await http.get(f"/api/chats/{ch_marked}/messages?min_id=150&limit=50&direction=forward&fetch_all=true")
            assert rest.status_code == 200
            r_data = rest.json()
            assert r_data["count"] == 84  # 151..235 excluding deleted 155
            assert r_data["messages"][0]["id"] == 151
            assert r_data["messages"][-1]["id"] == 235
            assert r_data["sync_meta"]["reconciled_boundary_id"] == 235

            # Reconcile endpoint detects deleted #155 when client sends known_ids=[154,155,156,160] + refreshes edit #160!
            rec = await http.post(
                f"/api/chats/{ch_marked}/reconcile",
                json={"min_id": 230, "known_ids": [154, 155, 156, 160, 234], "window_size": 100},
            )
            assert rec.status_code == 200
            rec_json = rec.json()
            assert 155 in rec_json["deleted_ids"]
            up160 = next(m for m in rec_json["upserts"] if m["id"] == 160)
            assert up160["text"] == "edited_160" and up160["edited"] is True


@pytest.mark.asyncio
async def test_phase2_client_manager_role_receivers():
    """Verifies MultiTenantTelegramManager passes receive_updates=False/catch_up=False on Turbo clients and True on Primary."""
    from app.telegram.client_manager import MultiTenantTelegramManager

    captured_kwargs: list[dict] = []

    class _FakeInitClient:
        def __init__(self, *args, **kwargs):
            captured_kwargs.append(kwargs)
            self.session = SimpleNamespace(dc_id=5)
            self._handlers = []

        def add_event_handler(self, fn, b):
            self._handlers.append((fn, b))

        def remove_event_handler(self, fn, b=None):
            pass

        async def connect(self):
            pass

        async def is_user_authorized(self):
            return True

        def is_connected(self):
            return True

        async def disconnect(self):
            pass

    mgr = MultiTenantTelegramManager()
    u_id = uuid.uuid4()
    acc_primary = SimpleNamespace(id=uuid.uuid4(), role="primary", status="linked", telegram_user_id=501)
    acc_turbo = SimpleNamespace(id=uuid.uuid4(), role="turbo", status="linked", telegram_user_id=502)

    mock_tg_repo = MagicMock()
    mock_tg_repo.get_primary_account = AsyncMock(return_value=acc_primary)
    mock_tg_repo.get_scoped = AsyncMock(return_value=acc_turbo)
    mock_tg_repo.list_user_accounts = AsyncMock(return_value=[acc_primary, acc_turbo])

    mock_vault_repo = MagicMock()
    mock_vault_repo.load_session = AsyncMock(return_value="1ApWapzMB...")

    mock_db = MagicMock()
    mock_session_maker = MagicMock()
    mock_session_maker.return_value.__aenter__ = AsyncMock(return_value=mock_db)
    mock_session_maker.return_value.__aexit__ = AsyncMock(return_value=False)

    principal = Principal(user_id=u_id, role="user", display_name="MTUser")

    with patch("app.telegram.client_manager.get_sessionmaker", return_value=mock_session_maker), \
         patch("app.telegram.client_manager.TelegramAccountRepository", return_value=mock_tg_repo), \
         patch("app.telegram.client_manager.SessionVaultRepository", return_value=mock_vault_repo), \
         patch("app.telegram.client_manager.TelegramClient", side_effect=_FakeInitClient), \
         patch("app.telegram.client_manager.StringSession", side_effect=lambda s: s), \
         patch("app.services.series_tracker.series_tracker.attach_to_client"):
        c_primary = await mgr.get_client(principal)
        c_turbo = await mgr.get_client(principal, account_id=acc_turbo.id)

        assert captured_kwargs[0]["receive_updates"] is True
        assert captured_kwargs[0]["catch_up"] is True
        assert getattr(c_primary, "_download_only", False) is False

        assert captured_kwargs[1]["receive_updates"] is False
        assert captured_kwargs[1]["catch_up"] is False
        assert getattr(c_turbo, "_download_only", False) is True
        await mgr.stop()


@pytest.mark.asyncio
async def test_phase7_socket_and_http_security_isolation(tmp_path, monkeypatch):
    """Verifies Socket.IO sync_resume and HTTP replay enforce strict server-authoritative tenant isolation and reject ambiguous legacy IDs."""
    from app import socket_handlers as sh
    from app.services.peer_identity import peer_registry

    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "sec_sync.db")
    j = SyncJournal()
    sync_journal.MAX_EVENTS_PER_SCOPE = 500
    monkeypatch.setattr("app.services.sync_journal.sync_journal", j)
    monkeypatch.setattr("app.routes.chats.sync_journal", j)

    u1 = str(uuid.uuid4())
    u2 = str(uuid.uuid4())

    await j.record_event(
        tenant_id=u1,
        account_id="acct1",
        event_name="chat:message_new",
        canonical_peer_id="-1009001001001",
        payload={"version": 2, "chat_id": "-1009001001001", "message": {"id": 10, "text": "u1_secret"}},
    )
    await j.record_event(
        tenant_id=u2,
        account_id="acct1",
        event_name="chat:message_new",
        canonical_peer_id="-1009001001001",
        payload={"version": 2, "chat_id": "-1009001001001", "message": {"id": 11, "text": "u2_secret"}},
    )

    # 1. Forged sync_resume trying to spoof tenant_id / user_id / room MUST be ignored; server binds strictly to sess["user_id"].
    with patch.object(sh.sio, "get_session", new=AsyncMock(return_value={"user_id": u2, "role": "user"})), \
         patch.object(sh.sio, "emit", new=AsyncMock()) as mock_emit:
        replay = await sh.sync_resume(
            "sid_u2",
            {"since_seq": 0, "account_id": "acct1", "tenant_id": u1, "user_id": u1, "room": f"user_{u1}"},
        )
        assert replay["tenant_id"] == u2
        assert len(replay["events"]) == 1
        assert replay["events"][0]["message"]["text"] == "u2_secret"
        mock_emit.assert_awaited_once_with("sync:replay_batch", replay, room="sid_u2")

    # 2. Unauthenticated socket calling sync_resume MUST be rejected cleanly.
    with patch.object(sh.sio, "get_session", new=AsyncMock(return_value=None)), \
         patch.object(sh.sio, "emit", new=AsyncMock()) as mock_emit:
        unauth_res = await sh.sync_resume("sid_anon", {"since_seq": 0, "tenant_id": u1})
        assert unauth_res["reason"] == "unauthorized"
        assert unauth_res["events"] == []
        mock_emit.assert_not_called()

    # 3. HTTP /api/sync/replay rejects unauthorized non-loopback caller + HTTP 400 on AmbiguousPeerIdError.
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        r_unauth = await http.get(
            "/api/sync/replay?since_seq=0&account_id=acct1",
            headers={"X-Forwarded-For": "203.0.113.10"},
        )
        assert r_unauth.status_code == 401
        assert "bearer" in r_unauth.headers.get("www-authenticate", "").lower()

        from app.services.lan_devices import issue_device_token, revoke_device
        dev_tok, dev_meta = issue_device_token(label="NonAdmin", ip="203.0.113.10")
        try:
            r_forbidden = await http.get(
                "/api/sync/replay?since_seq=0&account_id=acct1",
                headers={"X-Forwarded-For": "203.0.113.10", "Authorization": f"Bearer {dev_tok}"},
            )
            assert r_forbidden.status_code == 403
        finally:
            revoke_device(dev_meta["device_id"])

        ambig_client = _FakeTelethonClient(self_user_id=7777, tenant_user_id=u1)
        peer_registry.register_marked_peer(tenant_id=u1, account_id=7777, marked_id=555555, account_num_id=7777)
        peer_registry.register_marked_peer(
            tenant_id=u1,
            account_id=7777,
            marked_id=tg_utils.get_peer_id(PeerChannel(555555)),
            account_num_id=7777,
        )
        with patch("app.auth.is_authenticated", return_value=True), \
             patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=ambig_client)):
            bad_chat = await http.get("/api/chats/555555/messages?limit=10")
            assert bad_chat.status_code == 400
        peer_registry.clear_scope(u1, 7777)


@pytest.mark.asyncio
async def test_phase7_account_replacement_suspend_resume_and_optimistic_race(tmp_path, monkeypatch):
    """Verifies account replacement cleanup, suspend/resume gap recovery, and simultaneous optimistic send + live echo dedup."""
    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "acct_switch.db")
    j = SyncJournal()
    coord = TelegramSyncCoordinator()
    emitted: list[tuple[str, dict, str | None]] = []

    async def fake_emit(ev: str, data: dict, user_id: str | None = None):
        emitted.append((ev, data, user_id))

    tenant = str(uuid.uuid4())
    ch = Channel(id=777888, title="SwitchRoom", photo=None, date=datetime.now(timezone.utc))
    ch_marked = tg_utils.get_peer_id(PeerChannel(777888))
    peer_ch = PeerChannel(777888)

    c_acct1 = _FakeTelethonClient(self_user_id=1001, tenant_user_id=tenant)
    c_acct1.entities_by_id[ch_marked] = ch
    c_acct2 = _FakeTelethonClient(self_user_id=1002, tenant_user_id=tenant)
    c_acct2.entities_by_id[ch_marked] = ch

    with patch("app.services.sync_journal.sync_journal", j), \
         patch("app.services.telegram_sync.sync_journal", j), \
         patch("app.socket_handlers.emit_scoped_event", fake_emit), \
         patch("app.services.cinema_catalog.cinema_catalog.process_incoming_video_message", AsyncMock()), \
         patch("app.routes.chats.apply_dialog_delta_cache", return_value={"canonical_peer_id": str(ch_marked), "unread_count": 0}):
        sess1 = coord.attach_to_client(c_acct1, tenant_id=tenant, account_id=1001, trigger_catch_up=False)
        assert sess1 is not None
        await sess1.run_catch_up_single_flight(reason="startup")

        # Simultaneous optimistic local outgoing send + live MTProto NewMessage echo for the same msg ID #501
        out_msg = _mk_msg(501, "Hello race!", out=True, peer=peer_ch)
        await sess1.notify_local_outgoing(
            canon_cid=str(ch_marked),
            aliases=[str(ch_marked)],
            msg=out_msg,
            is_channel=True,
        )
        ev_live = SimpleNamespace(message=out_msg, chat_id=ch_marked, peer_id=peer_ch, get_chat=AsyncMock(return_value=ch))
        await c_acct1.emit(events.NewMessage, ev_live)

        msg_new_events = [e for e in emitted if e[0] == "chat:message_new"]
        assert len(msg_new_events) == 1  # Live echo suppressed after local optimistic ack
        assert msg_new_events[0][1]["is_outgoing"] is True
        wm1 = await j.get_watermarks(tenant, "1001", str(ch_marked))
        assert wm1["unread_count"] == 0

        # Account replacement with clear_scope_state=True tears down handlers + journal for acct1 cleanly
        await coord.detach_client(c_acct1, clear_scope_state=True)
        assert len(c_acct1.handlers) == 0
        acct1_replay = await j.replay_since(tenant_id=tenant, account_id="1001", since_seq=0)
        assert len(acct1_replay["events"]) == 0

        # Attach replacement account acct2 + simulate suspend/resume triggering network restoration catch_up
        sess2 = coord.attach_to_client(c_acct2, tenant_id=tenant, account_id=1002, trigger_catch_up=False)
        assert sess2 is not sess1
        await sess2.run_catch_up_single_flight(reason="startup")
        recovered_count = await coord.on_network_restored()
        assert recovered_count == 1
        assert c_acct2.catch_up_calls >= 2
        assert any(e[0] == "sync:recovery_completed" and e[1]["account_id"] == "1002" for e in emitted)

        await coord.stop()

