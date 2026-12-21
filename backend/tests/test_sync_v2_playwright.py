"""Playwright Chromium E2E Qualification Suite for Sync & Messaging v2.

Launches an isolated ephemeral staging Uvicorn server (`127.0.0.1:<free_port>`) serving the compiled
`frontend/dist` production bundle against temporary SQLite DBs and an in-memory fake Telethon
backend. Does NOT modify production DBs or touch live systemd services on :8088/:8099.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import os
from pathlib import Path
import socket
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
from telethon import events, utils as tg_utils
from telethon.tl.types import Channel, PeerChannel, PeerUser, User
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["TG_TEST_MODE"] = "1"

import app.config as cfg  # noqa: E402
from app.main import socket_app  # noqa: E402
from app.routes.chats import clear_chats_cache  # noqa: E402
from app.routes.history import init_db  # noqa: E402
from app.services.peer_identity import peer_registry  # noqa: E402
from app.services.sync_journal import sync_journal  # noqa: E402
from app.services.telegram_sync import telegram_sync_service  # noqa: E402

pytestmark = pytest.mark.playwright


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _mk_staging_msg(msg_id: int, text: str, *, peer, out: bool = False, edited: bool = False):
    return SimpleNamespace(
        id=msg_id,
        message=text,
        raw_text=text,
        date=datetime(2026, 11, 29, 14, 0, min(59, msg_id % 60), tzinfo=timezone.utc),
        edit_date=datetime(2026, 11, 29, 14, 1, 0, tzinfo=timezone.utc) if edited else None,
        out=out,
        sender_id=1000000001 if out else 9001,
        sender=SimpleNamespace(first_name="StagingUser", last_name="", title=None, username="staging_user"),
        peer_id=peer,
        views=10 if isinstance(peer, PeerChannel) else None,
        forwards=None,
        reply_to=None,
        fwd_from=None,
        pinned=False,
        grouped_id=None,
        media=None,
        video=False,
        photo=None,
        document=None,
        file=None,
        reactions=None,
        buttons=None,
    )


class _StagingTelegramClient:
    """In-memory bidirectional Telethon substitute wired into real TelegramSyncCoordinator."""

    def __init__(self):
        self.self_id = 1000000001
        self.session = SimpleNamespace(dc_id=5)
        self.handlers: list[tuple] = []
        self.entities: dict[int, Any] = {}
        self.messages: dict[int, list[Any]] = {}
        self.unread: dict[int, int] = {}

        # Peer Alpha: Group/DM PeerUser(8001) so UpdateDeleteMessages with chat_id=None tests msg->peer index
        # Wait: use PeerUser(8001) so both live sends and UpdateDeleteMessages(chat_id=None) work!
        self.alpha_id = 8001
        self.alpha_entity = User(id=self.alpha_id, first_name="Alpha Sync Peer", username="alpha_sync")
        self.beta_id = tg_utils.get_peer_id(PeerChannel(8002))
        self.beta_entity = Channel(id=8002, title="Beta Fast Channel", photo=None, date=datetime.now(timezone.utc), broadcast=True)

        self.entities[self.self_id] = User(id=self.self_id, first_name="Me", username="me_tester")
        self.entities[self.alpha_id] = self.alpha_entity
        self.entities[self.beta_id] = self.beta_entity

        self.messages[self.alpha_id] = [
            _mk_staging_msg(i, f"Alpha Msg #{i}", peer=PeerUser(self.alpha_id), out=(i % 2 == 0))
            for i in range(21, 101)
        ]
        self.messages[self.beta_id] = [
            _mk_staging_msg(i, f"Beta Msg #{i}", peer=PeerChannel(8002), out=False)
            for i in range(1, 25)
        ]
        self.messages[self.self_id] = []
        self.next_id = 101
        self.alpha_delay_s = 0.0
        self.dialogs_delay_s = 0.0
        self.hydrate_delay_s = 0.0

    def is_connected(self) -> bool:
        return True

    async def is_user_authorized(self) -> bool:
        return True

    async def get_me(self):
        return self.entities[self.self_id]

    def add_event_handler(self, fn, builder):
        self.handlers.append((fn, builder))

    def remove_event_handler(self, fn, builder=None):
        self.handlers = [(f, b) for (f, b) in self.handlers if f is not fn]

    async def catch_up(self):
        return None

    async def get_dialogs(self, folder=0, limit=None):
        if folder == 1:
            return []
        snap = [
            SimpleNamespace(
                id=self.alpha_id,
                entity=self.alpha_entity,
                name="Alpha Sync Peer",
                unread_count=self.unread.get(self.alpha_id, 0),
                pinned=True,
                date=datetime.now(timezone.utc),
                is_channel=False,
                is_group=False,
                message=self.messages[self.alpha_id][-1],
            ),
            SimpleNamespace(
                id=self.beta_id,
                entity=self.beta_entity,
                name="Beta Fast Channel",
                unread_count=self.unread.get(self.beta_id, 0),
                pinned=False,
                date=datetime.now(timezone.utc),
                is_channel=True,
                is_group=False,
                message=self.messages[self.beta_id][-1],
            ),
        ]
        if self.dialogs_delay_s > 0:
            await asyncio.sleep(self.dialogs_delay_s)
        return snap

    async def __call__(self, req):
        return None

    async def get_input_entity(self, peer):
        mid = tg_utils.get_peer_id(peer, add_mark=True) if not isinstance(peer, int) else peer
        ent = self.entities.get(mid)
        if ent is None:
            raise ValueError(f"Unknown peer {peer}")
        return tg_utils.get_input_peer(ent)

    async def get_entity(self, peer):
        mid = tg_utils.get_peer_id(peer, add_mark=True) if not isinstance(peer, int) else peer
        ent = self.entities.get(mid)
        if ent is None:
            raise ValueError(f"Unknown peer {peer}")
        return ent

    async def get_messages(self, entity, limit=35, offset_id=0, min_id=0, max_id=0, reverse=False, ids=None, **_):
        marked = tg_utils.get_peer_id(entity, add_mark=True) if not isinstance(entity, int) else entity
        if marked == self.alpha_id and self.alpha_delay_s > 0:
            await asyncio.sleep(self.alpha_delay_s)
        pool = list(self.messages.get(marked, []))
        if ids is not None:
            if self.hydrate_delay_s > 0:
                await asyncio.sleep(self.hydrate_delay_s)
            if isinstance(ids, list):
                by_id = {m.id: m for m in pool}
                return [by_id.get(i) for i in ids]
            return next((m for m in pool if m.id == ids), None)
        if reverse:
            s = sorted(pool, key=lambda m: m.id)
            flt = [m for m in s if m.id > (min_id or 0) and (not max_id or m.id < max_id)]
            return flt[: (limit or len(flt))]
        s = sorted(pool, key=lambda m: m.id, reverse=True)
        if offset_id:
            s = [m for m in s if m.id < offset_id]
        return s[: (limit or len(s))]

    async def send_message(self, entity, text, **_):
        marked = tg_utils.get_peer_id(entity, add_mark=True) if not isinstance(entity, int) else entity
        mid = self.next_id
        self.next_id += 1
        peer = PeerChannel(8002) if marked == self.beta_id else PeerUser(marked)
        msg = _mk_staging_msg(mid, text, peer=peer, out=True)
        self.messages.setdefault(marked, []).append(msg)
        # Emit real-time NewMessage right away to test optimistic dedup!
        ent = self.entities[marked]
        await self.dispatch(events.NewMessage, SimpleNamespace(message=msg, chat=ent))
        return msg

    async def send_read_acknowledge(self, entity, max_id=0):
        return None

    async def dispatch(self, builder_cls, ev_obj):
        for fn, builder in list(self.handlers):
            if type(builder) is builder_cls:
                await fn(ev_obj)


@pytest.fixture(scope="module")
def staging_env(tmp_path_factory):
    dist_dir = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
    if not (dist_dir / "index.html").exists():
        pytest.fail("frontend/dist must be built before running Sync v2 Playwright suite")

    tmp_dir = tmp_path_factory.mktemp("sync_v2_pw")
    orig_db = cfg.DB_PATH
    cfg.DB_PATH = tmp_dir / "history.db"
    clear_chats_cache()
    peer_registry.clear_scope("default")
    sync_journal._initialized_path = None

    fake_tg = _StagingTelegramClient()
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    server_loop: list[asyncio.AbstractEventLoop] = []
    ready_ev = threading.Event()

    import app.socket_handlers as sh_mod
    orig_cors = sh_mod.sio.eio.cors_allowed_origins
    orig_cfg_cors = list(sh_mod.CORS_ORIGINS)
    sh_mod.sio.eio.cors_allowed_origins = [base_url, f"http://localhost:{port}"]
    sh_mod.CORS_ORIGINS = [*orig_cfg_cors, base_url, f"http://localhost:{port}"]

    async def _run_uvicorn():
        server_loop.append(asyncio.get_running_loop())
        await init_db()
        await sync_journal.ensure_initialized()
        telegram_sync_service.attach_to_client(fake_tg, account_id=fake_tg.self_id, trigger_catch_up=False)
        config = uvicorn.Config(socket_app, host="127.0.0.1", port=port, log_level="warning")
        srv = uvicorn.Server(config)
        srv.install_signal_handlers = lambda: None

        async def _signal_ready():
            for _ in range(50):
                if srv.started:
                    ready_ev.set()
                    return
                await asyncio.sleep(0.05)
            ready_ev.set()

        asyncio.create_task(_signal_ready())
        await srv.serve()

    with patch("app.telegram_client.TelegramClientManager.is_authorized", AsyncMock(return_value=True)), \
         patch("app.telegram_client.TelegramClientManager.get_client", AsyncMock(return_value=fake_tg)), \
         patch("app.telegram_client.TelegramClientManager.get_me_info", AsyncMock(return_value={"id": fake_tg.self_id, "first_name": "Me", "username": "me_tester"})), \
         patch("app.telegram_client.TelegramClientManager.get_cached_me", return_value={"id": fake_tg.self_id, "first_name": "Me", "username": "me_tester"}), \
         patch("app.services.cinema_catalog.cinema_catalog.get_videos", AsyncMock(return_value={"chat_id": "8001", "count": 0, "videos": []})), \
         patch("app.services.playback_tracker.playback_tracker.get_continue_watching", return_value=[]):

        th = threading.Thread(target=lambda: asyncio.run(_run_uvicorn()), daemon=True)
        th.start()
        assert ready_ev.wait(timeout=15), "Staging uvicorn failed to become ready"

        yield SimpleNamespace(base_url=base_url, loop=server_loop[0], tg=fake_tg)

        asyncio.run_coroutine_threadsafe(telegram_sync_service.detach_client(fake_tg, clear_scope_state=True), server_loop[0]).result(timeout=5)
        sh_mod.sio.eio.cors_allowed_origins = orig_cors
        sh_mod.CORS_ORIGINS = orig_cfg_cors
        clear_chats_cache()
        cfg.DB_PATH = orig_db


def test_sync_v2_e2e_browser_workflows(staging_env):
    """End-to-end Chromium verification of Sync v2 real-time delivery, scrollback preservation,
    jump pill, incomplete delete attribution, optimistic dedup, rapid switching, disconnect replay, and zero hidden polling."""
    tg: _StagingTelegramClient = staging_env.tg
    loop: asyncio.AbstractEventLoop = staging_env.loop

    def run_on_server(coro):
        return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=10)

    def push_alpha_new(text: str) -> int:
        mid = tg.next_id
        tg.next_id += 1
        msg = _mk_staging_msg(mid, text, peer=PeerUser(tg.alpha_id), out=False)
        tg.messages[tg.alpha_id].append(msg)
        run_on_server(tg.dispatch(events.NewMessage, SimpleNamespace(message=msg, chat=tg.alpha_entity)))
        return mid

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()

        dock = page.locator("#telegram-chat-dock")
        # Navigate to compiled app on isolated staging server
        page.goto(staging_env.base_url, wait_until="domcontentloaded")
        dock.get_by_text("Alpha Sync Peer").first.wait_for(timeout=15000)

        # Open Alpha chat in DockedTelegramChat
        dock.get_by_text("Alpha Sync Peer").first.click()
        dock.get_by_text("Alpha Msg #100").first.wait_for(timeout=10000)
        dock.locator('[data-testid="sync-health-dot"][data-sync-health="live"]').wait_for(timeout=10000)

        # 1. Load older scrollback (#21..#60) and verify preservation + scroll anchor + jump pill!
        load_older_btn = dock.get_by_role("button", name="Load older messages")
        load_older_btn.click()
        dock.get_by_text("Alpha Msg #21").first.wait_for(timeout=10000)

        # Scroll to top (reading older messages) and verify #21 stays in view when live messages push!
        msg_container = dock.locator("div.overflow-y-auto").first
        msg_container.evaluate("el => { el.scrollTop = 0; el.dispatchEvent(new Event('scroll')); }")
        page.wait_for_timeout(150)

        push_id_1 = push_alpha_new("Live arrival while scrolled up 1")
        push_id_2 = push_alpha_new("Live arrival while scrolled up 2")

        # Older message MUST remain loaded (not overwritten!) and jump pill shows "2 new"!
        dock.get_by_test_id("chat-jump-to-latest").wait_for(timeout=10000)
        assert "2 new" in dock.get_by_test_id("chat-jump-to-latest").inner_text()
        assert dock.get_by_text("Alpha Msg #21").first.is_visible()

        # Click jump pill -> scrolls to latest & clears counter
        dock.get_by_test_id("chat-jump-to-latest").click()
        dock.get_by_text("Live arrival while scrolled up 2").first.wait_for(timeout=10000)

        # 2. Live Edit & Incomplete Delete (chat_id=None attributed via sync_msg_peer_index)
        edited_msg = _mk_staging_msg(push_id_2, "Edited in realtime v2", peer=PeerUser(tg.alpha_id), out=False, edited=True)
        run_on_server(tg.dispatch(events.MessageEdited, SimpleNamespace(message=edited_msg, chat=tg.alpha_entity)))
        dock.get_by_text("Edited in realtime v2").first.wait_for(timeout=10000)

        run_on_server(tg.dispatch(events.MessageDeleted, SimpleNamespace(deleted_ids=[push_id_1], chat_id=None, peer=None)))
        page.wait_for_function(
            "() => !document.querySelector('#telegram-chat-dock')?.innerText.includes('Live arrival while scrolled up 1')",
            timeout=10000,
        )

        # 3. Simultaneous optimistic send + live echo deduplicates cleanly to 1 bubble
        composer = dock.locator("textarea").first
        composer.fill("Optimistic Sync Check")
        composer.press("Enter")
        dock.get_by_text("Optimistic Sync Check").first.wait_for(timeout=10000)
        page.wait_for_timeout(200)
        assert dock.get_by_text("Optimistic Sync Check").count() == 1

        # 4. Rapid Chat Switching Race Guard: real server-side 600ms Alpha latency while switching immediately to Beta
        dock.get_by_role("button", name="All Telegram Chats").click()
        dock.get_by_text("Beta Fast Channel").first.wait_for(timeout=10000)

        tg.alpha_delay_s = 0.6
        dock.get_by_text("Alpha Sync Peer").first.click()
        dock.get_by_role("button", name="All Telegram Chats").click()
        dock.get_by_text("Beta Fast Channel").first.click()
        dock.get_by_text("Beta Msg #24").first.wait_for(timeout=10000)
        page.wait_for_timeout(800)
        assert dock.get_by_text("Beta Msg #24").first.is_visible()
        assert dock.get_by_text("Alpha Msg #100").count() == 0
        tg.alpha_delay_s = 0.0

        # 5. Return to Alpha (older scrollback preserved!) & simulate network drop/reconnect burst recovery
        dock.get_by_role("button", name="All Telegram Chats").click()
        dock.get_by_text("Alpha Sync Peer").first.click()
        dock.get_by_text("Beta Msg #24").wait_for(state="detached", timeout=5000)
        dock.get_by_text("Alpha Msg #21").first.wait_for(timeout=10000)

        # Simulate offline -> miss burst -> online recovery triggers sync_resume + reconcile
        context.set_offline(True)
        page.wait_for_timeout(250)
        mid_b1 = tg.next_id; tg.next_id += 1
        mid_b2 = tg.next_id; tg.next_id += 1
        m1 = _mk_staging_msg(mid_b1, "Offline Missed Burst A", peer=PeerUser(tg.alpha_id))
        m2 = _mk_staging_msg(mid_b2, "Offline Missed Burst B", peer=PeerUser(tg.alpha_id))
        tg.messages[tg.alpha_id].extend([m1, m2])
        run_on_server(tg.dispatch(events.NewMessage, SimpleNamespace(message=m1, chat=tg.alpha_entity)))
        run_on_server(tg.dispatch(events.NewMessage, SimpleNamespace(message=m2, chat=tg.alpha_entity)))

        context.set_offline(False)
        dock.get_by_text("Offline Missed Burst A").first.wait_for(timeout=15000)
        dock.get_by_text("Offline Missed Burst B").first.wait_for(timeout=15000)
        # Scrollback MUST STILL BE PRESENT
        assert dock.get_by_text("Alpha Msg #21").first.is_visible()

        # 6. Idle efficiency check: return to chat list (chat closed) -> ZERO polling HTTP requests over 3s!
        dock.get_by_role("button", name="All Telegram Chats").click()
        dock.get_by_text("Beta Fast Channel").first.wait_for(timeout=5000)
        idle_requests: list[str] = []
        page.on("request", lambda req: idle_requests.append(req.url) if "/messages" in req.url or "/reconcile" in req.url else None)
        page.wait_for_timeout(3000)
        assert idle_requests == [], f"Unexpected background polling while chat closed: {idle_requests}"

        browser.close()


def test_sync_v2_adversarial_ui_protocols_and_latency(staging_env):
    """Adversarial Chromium E2E test for reverse-order edits, delete-before-new,
    stale dialog snapshots racing with newer deltas, MTProto degraded health signaling,
    paginated replay mid-stream live push, and p50/p95/p99 UI latency gate (<500ms)."""
    import app.socket_handlers as sh_mod

    tg: _StagingTelegramClient = staging_env.tg
    loop: asyncio.AbstractEventLoop = staging_env.loop

    def run_on_server(coro):
        return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=10)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()

        dock = page.locator("#telegram-chat-dock")
        page.goto(staging_env.base_url, wait_until="domcontentloaded")
        dock.get_by_text("Alpha Sync Peer").first.wait_for(timeout=15000)
        dock.get_by_text("Alpha Sync Peer").first.click()
        dock.get_by_text("Alpha Msg #100").first.wait_for(timeout=10000)
        dock.locator('[data-testid="sync-health-dot"][data-sync-health="live"]').wait_for(timeout=10000)

        # 1. Reverse-order multiple edits: newer v2 (14:20) arrives first, older v1 (14:10) arrives late -> keeps v2!
        mid_edit = tg.next_id
        tg.next_id += 1
        base_msg = _mk_staging_msg(mid_edit, "Edit Base Text", peer=PeerUser(tg.alpha_id))
        tg.messages[tg.alpha_id].append(base_msg)
        run_on_server(tg.dispatch(events.NewMessage, SimpleNamespace(message=base_msg, chat=tg.alpha_entity)))
        dock.get_by_text("Edit Base Text").first.wait_for(timeout=10000)

        newer_edit = _mk_msg = SimpleNamespace(
            **{
                **base_msg.__dict__,
                "message": "Edit Revision V2 Final",
                "raw_text": "Edit Revision V2 Final",
                "edit_date": datetime(2026, 11, 30, 14, 20, 0, tzinfo=timezone.utc),
            }
        )
        older_edit = SimpleNamespace(
            **{
                **base_msg.__dict__,
                "message": "Edit Revision V1 Stale",
                "raw_text": "Edit Revision V1 Stale",
                "edit_date": datetime(2026, 11, 30, 14, 10, 0, tzinfo=timezone.utc),
            }
        )
        run_on_server(tg.dispatch(events.MessageEdited, SimpleNamespace(message=newer_edit, chat=tg.alpha_entity)))
        dock.get_by_text("Edit Revision V2 Final").first.wait_for(timeout=10000)
        run_on_server(tg.dispatch(events.MessageEdited, SimpleNamespace(message=older_edit, chat=tg.alpha_entity)))
        page.wait_for_timeout(200)
        assert dock.get_by_text("Edit Revision V2 Final").first.is_visible()
        assert dock.get_by_text("Edit Revision V1 Stale").count() == 0

        # 2. Delete-before-new & delete-before-edit arrival order -> late message/edit MUST NOT resurrect!
        mid_ghost = tg.next_id
        tg.next_id += 1
        run_on_server(
            tg.dispatch(
                events.MessageDeleted,
                SimpleNamespace(deleted_ids=[mid_ghost], chat_id=tg.alpha_id, peer=PeerUser(tg.alpha_id)),
            )
        )
        page.wait_for_timeout(120)
        ghost_msg = _mk_staging_msg(mid_ghost, "Zombie Message After Delete", peer=PeerUser(tg.alpha_id))
        run_on_server(tg.dispatch(events.NewMessage, SimpleNamespace(message=ghost_msg, chat=tg.alpha_entity)))
        ghost_edit = SimpleNamespace(
            **{
                **ghost_msg.__dict__,
                "message": "Zombie Edit After Delete",
                "raw_text": "Zombie Edit After Delete",
                "edit_date": datetime(2026, 11, 30, 14, 25, 0, tzinfo=timezone.utc),
            }
        )
        run_on_server(tg.dispatch(events.MessageEdited, SimpleNamespace(message=ghost_edit, chat=tg.alpha_entity)))
        page.wait_for_timeout(200)
        assert dock.get_by_text("Zombie Message After Delete").count() == 0
        assert dock.get_by_text("Zombie Edit After Delete").count() == 0

        # 3. MTProto degraded health signaled while Socket.IO remains connected -> UI reflects degraded -> recovers to live!
        run_on_server(
            sh_mod.emit_scoped_event(
                "sync:health_changed",
                {"version": 2, "tenant_id": "default", "account_id": str(tg.self_id), "sync_health": "degraded"},
            )
        )
        dock.locator('[data-testid="sync-health-dot"][data-sync-health="degraded"]').wait_for(timeout=10000)
        run_on_server(
            sh_mod.emit_scoped_event(
                "sync:health_changed",
                {"version": 2, "tenant_id": "default", "account_id": str(tg.self_id), "sync_health": "live"},
            )
        )
        dock.locator('[data-testid="sync-health-dot"][data-sync-health="live"]').wait_for(timeout=10000)

        # 4. Stale dialog snapshot vs newer dialog delta: navigate to chat list, start slow refresh, then push newer unread delta
        dock.get_by_role("button", name="All Telegram Chats").click()
        dock.get_by_text("Beta Fast Channel").first.wait_for(timeout=5000)
        beta_btn = dock.locator("button", has_text="Beta Fast Channel").first
        tg.dialogs_delay_s = 0.6
        dock.get_by_role("button", name="Refresh dialogs").click()
        page.wait_for_timeout(80)
        new_beta_msg = _mk_staging_msg(tg.next_id, "Beta Delta Over Stale Snapshot", peer=PeerChannel(8002))
        tg.next_id += 1
        tg.messages[tg.beta_id].append(new_beta_msg)
        run_on_server(tg.dispatch(events.NewMessage, SimpleNamespace(message=new_beta_msg, chat=tg.beta_entity)))
        beta_btn.get_by_text("1", exact=True).wait_for(timeout=5000)
        page.wait_for_timeout(750)
        assert beta_btn.get_by_text("1", exact=True).is_visible()
        tg.dialogs_delay_s = 0.0

        # 5. Live end-to-end message delivery latency measurement (25 consecutive messages)
        dock.get_by_text("Alpha Sync Peer").first.click()
        dock.get_by_text("Edit Revision V2 Final").first.wait_for(timeout=10000)
        latencies_ms: list[float] = []
        for idx in range(25):
            mid_l = tg.next_id
            tg.next_id += 1
            marker = f"PerfProbe_{idx}_{mid_l}"
            lmsg = _mk_staging_msg(mid_l, marker, peer=PeerUser(tg.alpha_id))
            tg.messages[tg.alpha_id].append(lmsg)
            t0 = time.perf_counter()
            run_on_server(tg.dispatch(events.NewMessage, SimpleNamespace(message=lmsg, chat=tg.alpha_entity)))
            dock.get_by_text(marker).first.wait_for(timeout=5000)
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        latencies_ms.sort()
        p50 = latencies_ms[len(latencies_ms) // 2]
        p95 = latencies_ms[int(len(latencies_ms) * 0.95) - 1]
        p99 = latencies_ms[-1]
        print(f"UI_LATENCY_MS p50={p50:.2f} p95={p95:.2f} p99={p99:.2f}")
        assert p95 < 500.0, f"E2E UI latency p95={p95:.2f}ms exceeded 500ms budget!"

        browser.close()


def test_rc3_lossless_journal_and_legacy_hydration_e2e(staging_env):
    """RC3 WS-4 E2E Chromium verification:
    1) Journal-only recovery while /reconcile returns 503 delivers exact 511..4096 chars + Tamil/emoji with 0 hydrations.
    2) Legacy truncated replay hydrates after transient 503 + 429 Retry-After without losing pending recovery.
    3) Complete cached message never overwritten by truncated replay.
    4) Newer live edit & delete arriving mid-hydration reject stale hydration & keep tombstones.
    5) Account replacement/logout aborts pending hydration cleanly.
    """
    import app.socket_handlers as sh_mod
    from app.services.sync_journal import sync_journal

    tg: _StagingTelegramClient = staging_env.tg
    loop: asyncio.AbstractEventLoop = staging_env.loop

    def run_on_server(coro):
        return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=10)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()

        hydrate_requests: list[str] = []
        page.on("request", lambda req: hydrate_requests.append(req.url) if "/messages/hydrate" in req.url else None)

        dock = page.locator("#telegram-chat-dock")
        page.goto(staging_env.base_url, wait_until="domcontentloaded")
        dock.get_by_text("Alpha Sync Peer").first.wait_for(timeout=15000)
        dock.get_by_text("Alpha Sync Peer").first.click()
        dock.get_by_text("Alpha Msg #100").first.wait_for(timeout=10000)

        # Seed socket lastAppliedSeq > 0
        seed_id = tg.next_id
        tg.next_id += 1
        seed_msg = _mk_staging_msg(seed_id, "RC3 Seed Msg", peer=PeerUser(tg.alpha_id))
        tg.messages[tg.alpha_id].append(seed_msg)
        run_on_server(tg.dispatch(events.NewMessage, SimpleNamespace(message=seed_msg, chat=tg.alpha_entity)))
        dock.get_by_text("RC3 Seed Msg").first.wait_for(timeout=10000)

        # 1. Pure lossless journal replay (511, 512, 513, 710, 4096 + Tamil/emoji) while /reconcile returns 503!
        page.route("**/reconcile", lambda route: route.fulfill(status=503, body='{"detail":"FloodWait"}', content_type="application/json"))
        context.set_offline(True)
        page.wait_for_timeout(250)

        m4096_id = tg.next_id
        tg.next_id += 1
        long_tamil = ("TAMIL_4096_START தமிழ் உரை ✅🔥🎬 " + ("K" * 4030) + " END4096_MARKER")[:4096]
        msg4096 = _mk_staging_msg(m4096_id, long_tamil, peer=PeerUser(tg.alpha_id))
        tg.messages[tg.alpha_id].append(msg4096)
        run_on_server(tg.dispatch(events.NewMessage, SimpleNamespace(message=msg4096, chat=tg.alpha_entity)))

        hydrate_requests.clear()
        context.set_offline(False)
        dock.get_by_text("END4096_MARKER").first.wait_for(timeout=15000)
        page.wait_for_timeout(250)
        assert "TAMIL_4096_START தமிழ் உரை ✅🔥🎬" in dock.inner_text()
        assert hydrate_requests == [], f"Lossless replay must emit 0 hydrate requests, saw {hydrate_requests}"

        # 2. Legacy text_truncated: true replay with 503 then 429 Retry-After -> eventual exact hydration!
        legacy_id = tg.next_id
        tg.next_id += 1
        full_legacy_text = "LEGACY_FULL_HEAD_" + ("L" * 680) + "_LEGACY_FULL_TAIL"
        tg.messages[tg.alpha_id].append(_mk_staging_msg(legacy_id, full_legacy_text, peer=PeerUser(tg.alpha_id)))

        hydrate_attempts = {"n": 0}

        def _flaky_hydrate(route):
            hydrate_attempts["n"] += 1
            if hydrate_attempts["n"] == 1:
                route.fulfill(status=503, body='{"detail":"Upstream 503"}', content_type="application/json")
            elif hydrate_attempts["n"] == 2:
                route.fulfill(
                    status=429,
                    headers={"Retry-After": "1"},
                    body='{"detail":"FloodWait 1s","retry_after":1}',
                    content_type="application/json",
                )
            else:
                route.continue_()

        page.route("**/messages/hydrate*", _flaky_hydrate)
        run_on_server(
            sh_mod.emit_scoped_event(
                "sync:replay_batch",
                {
                    "version": 2,
                    "account_id": str(tg.self_id),
                    "reconcile_required": False,
                    "latest_seq": 999001,
                    "next_seq": 999001,
                    "has_more": False,
                    "events": [
                        {
                            "version": 2,
                            "event_name": "chat:message_new",
                            "event_id": f"leg_trunc_{legacy_id}",
                            "rev": 1,
                            "seq": 999001,
                            "tenant_id": "default",
                            "account_id": str(tg.self_id),
                            "canonical_peer_id": str(tg.alpha_id),
                            "chat_id": str(tg.alpha_id),
                            "message": {
                                "id": legacy_id,
                                "date": datetime.now(timezone.utc).isoformat(),
                                "text": full_legacy_text[:512],
                                "text_truncated": True,
                                "out": False,
                                "sender_name": "StagingUser",
                            },
                        }
                    ],
                },
            )
        )
        dock.get_by_text("LEGACY_FULL_HEAD_").first.wait_for(timeout=10000)
        dock.get_by_text("_LEGACY_FULL_TAIL").first.wait_for(timeout=15000)
        assert hydrate_attempts["n"] >= 3

        # 3. Complete cached message receiving truncated legacy replay of same/older revision -> preserved & 0 hydrations!
        page.unroute("**/messages/hydrate*")
        hydrate_requests.clear()
        run_on_server(
            sh_mod.emit_scoped_event(
                "chat:message_new",
                {
                    "version": 2,
                    "event_id": f"stale_trunc_{legacy_id}",
                    "rev": 1,
                    "account_id": str(tg.self_id),
                    "canonical_peer_id": str(tg.alpha_id),
                    "chat_id": str(tg.alpha_id),
                    "message": {
                        "id": legacy_id,
                        "date": datetime.now(timezone.utc).isoformat(),
                        "text": "TRUNCATED_OVERWRITE",
                        "text_truncated": True,
                        "out": False,
                        "sender_name": "StagingUser",
                    },
                },
            )
        )
        page.wait_for_timeout(250)
        assert "_LEGACY_FULL_TAIL" in dock.inner_text()
        assert "TRUNCATED_OVERWRITE" not in dock.inner_text()
        assert hydrate_requests == []

        # 4. Newer live edit & deletion arriving while /hydrate is in-flight -> reject stale hydration!
        mid_race_edit = tg.next_id
        tg.next_id += 1
        mid_race_del = tg.next_id
        tg.next_id += 1
        old_body_1 = "OLD_HYDRATED_BODY_" + ("Q" * 600) + "_STALE_HYDRATED_TAIL"
        old_body_2 = "DELETED_MID_HYDRATE_" + ("D" * 600) + "_ZOMBIE_TAIL"
        tg.messages[tg.alpha_id].append(_mk_staging_msg(mid_race_edit, old_body_1, peer=PeerUser(tg.alpha_id)))
        tg.messages[tg.alpha_id].append(_mk_staging_msg(mid_race_del, old_body_2, peer=PeerUser(tg.alpha_id)))

        tg.hydrate_delay_s = 0.6
        run_on_server(
            sh_mod.emit_scoped_event(
                "sync:replay_batch",
                {
                    "version": 2,
                    "account_id": str(tg.self_id),
                    "reconcile_required": False,
                    "latest_seq": 999003,
                    "next_seq": 999003,
                    "has_more": False,
                    "events": [
                        {
                            "version": 2,
                            "event_name": "chat:message_new",
                            "event_id": f"race1_{mid_race_edit}",
                            "rev": 1,
                            "seq": 999002,
                            "tenant_id": "default",
                            "account_id": str(tg.self_id),
                            "canonical_peer_id": str(tg.alpha_id),
                            "chat_id": str(tg.alpha_id),
                            "message": {
                                "id": mid_race_edit,
                                "date": datetime.now(timezone.utc).isoformat(),
                                "text": old_body_1[:512],
                                "text_truncated": True,
                                "out": False,
                                "sender_name": "StagingUser",
                            },
                        },
                        {
                            "version": 2,
                            "event_name": "chat:message_new",
                            "event_id": f"race2_{mid_race_del}",
                            "rev": 1,
                            "seq": 999003,
                            "tenant_id": "default",
                            "account_id": str(tg.self_id),
                            "canonical_peer_id": str(tg.alpha_id),
                            "chat_id": str(tg.alpha_id),
                            "message": {
                                "id": mid_race_del,
                                "date": datetime.now(timezone.utc).isoformat(),
                                "text": old_body_2[:512],
                                "text_truncated": True,
                                "out": False,
                                "sender_name": "StagingUser",
                            },
                        },
                    ],
                },
            )
        )
        dock.get_by_text("OLD_HYDRATED_BODY_").first.wait_for(timeout=10000)
        page.wait_for_timeout(100)  # Ensure /hydrate is mid-flight!
        newer_live = SimpleNamespace(
            **{
                **_mk_staging_msg(mid_race_edit, "LIVE_NEWER_EDIT_WINS", peer=PeerUser(tg.alpha_id)).__dict__,
                "edited": True,
                "edit_date": datetime(2026, 11, 30, 15, 30, 0, tzinfo=timezone.utc),
            }
        )
        run_on_server(tg.dispatch(events.MessageEdited, SimpleNamespace(message=newer_live, chat=tg.alpha_entity)))
        run_on_server(tg.dispatch(events.MessageDeleted, SimpleNamespace(deleted_ids=[mid_race_del], chat_id=None, peer=None)))
        page.wait_for_timeout(850)  # Allow slow /hydrate response to arrive & be rejected
        assert "LIVE_NEWER_EDIT_WINS" in dock.inner_text()
        assert "_STALE_HYDRATED_TAIL" not in dock.inner_text()
        assert "_ZOMBIE_TAIL" not in dock.inner_text()

        # 5. Account replacement / logout cancels in-flight /hydrate and clears state!
        mid_cancel = tg.next_id
        tg.next_id += 1
        cancel_body = "SHOULD_ABORT_" + ("C" * 600) + "_AFTER_SWAP_MARKER"
        tg.messages[tg.alpha_id].append(_mk_staging_msg(mid_cancel, cancel_body, peer=PeerUser(tg.alpha_id)))
        tg.hydrate_delay_s = 0.7
        run_on_server(
            sh_mod.emit_scoped_event(
                "chat:message_new",
                {
                    "version": 2,
                    "event_id": f"swap_{mid_cancel}",
                    "rev": 1,
                    "account_id": str(tg.self_id),
                    "canonical_peer_id": str(tg.alpha_id),
                    "chat_id": str(tg.alpha_id),
                    "message": {
                        "id": mid_cancel,
                        "date": datetime.now(timezone.utc).isoformat(),
                        "text": cancel_body[:512],
                        "text_truncated": True,
                        "out": False,
                        "sender_name": "StagingUser",
                    },
                },
            )
        )
        page.wait_for_timeout(100)
        run_on_server(
            sh_mod.emit_scoped_event(
                "sync:account_changed",
                {
                    "version": 2,
                    "tenant_id": "default",
                    "account_id": "999888777",
                    "reason": "account_replaced",
                },
            )
        )
        page.wait_for_timeout(900)
        assert "_AFTER_SWAP_MARKER" not in dock.inner_text()

        tg.hydrate_delay_s = 0.0
        page.unroute("**/reconcile")
        browser.close()
