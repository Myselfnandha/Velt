"""Unit tests for ShowBotDiscoveryService and link extraction."""

from __future__ import annotations

import asyncio
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest
from telethon.tl.functions.channels import JoinChannelRequest, LeaveChannelRequest
from telethon.tl.functions.messages import CheckChatInviteRequest, ImportChatInviteRequest
from telethon.tl.types import DocumentAttributeFilename, DocumentAttributeVideo

from app.services.show_bot_discovery import (
    ShowBotDiscoveryService,
    extract_tme_candidates,
)


def _make_video_msg(msg_id: int, filename: str, resolution_h: int = 1080, width: int = 1920) -> SimpleNamespace:
    return SimpleNamespace(
        id=msg_id,
        out=False,
        raw_text=filename,
        message=filename,
        media=True,
        video=True,
        document=SimpleNamespace(
            size=500_000_000,
            mime_type="video/mp4",
            attributes=[
                DocumentAttributeFilename(file_name=filename),
                DocumentAttributeVideo(duration=2400, w=width, h=resolution_h),
            ],
        ),
        file=SimpleNamespace(name=filename, size=500_000_000, mime_type="video/mp4"),
        buttons=None,
    )


def _make_bot_reply(msg_id: int, text: str, buttons: Any = None) -> SimpleNamespace:
    return SimpleNamespace(
        id=msg_id,
        out=False,
        raw_text=text,
        message=text,
        buttons=buttons,
    )


# minimal fake telegram client so discovery tests never touch the network
class FakeTelethonClient:
    """Minimal mock of a Telethon client for testing ShowBotDiscoveryService."""

    def __init__(
        self,
        bot_replies: Dict[str, List[SimpleNamespace]],
        entities: Dict[str, SimpleNamespace],
        chat_messages: Dict[str, List[SimpleNamespace]],
        invite_info: Dict[str, SimpleNamespace] | None = None,
        import_chats: Dict[str, SimpleNamespace] | None = None,
    ):
        self.bot_replies = bot_replies
        self.entities = entities
        self.chat_messages = chat_messages
        self.invite_info = invite_info or {}
        self.import_chats = import_chats or {}
        self.calls: List[tuple[str, Any]] = []
        self._next_msg_id = 1

    async def get_entity(self, ref: Any) -> SimpleNamespace:
        key = str(ref)
        if key in self.entities:
            return self.entities[key]
        return SimpleNamespace(id=hash(key) % 100000, username=key, title=key)

    async def send_message(self, peer: Any, text: str) -> SimpleNamespace:
        self.calls.append(("send_message", (getattr(peer, "username", str(peer)), text)))
        mid = self._next_msg_id
        self._next_msg_id += 1
        return SimpleNamespace(id=mid, out=True, message=text)

    async def iter_messages(self, peer: Any, limit: int = 40, min_id: int = 0):
        key = str(getattr(peer, "username", None) or getattr(peer, "title", None) or getattr(peer, "id", peer))
        if key in self.bot_replies:
            for msg in self.bot_replies[key]:
                if getattr(msg, "id", 0) > min_id:
                    yield msg
            return
        if key in self.chat_messages:
            for msg in self.chat_messages[key][:limit]:
                yield msg

    async def __call__(self, request: Any) -> Any:
        if isinstance(request, CheckChatInviteRequest):
            self.calls.append(("CheckChatInviteRequest", request.hash))
            return self.invite_info.get(
                request.hash,
                SimpleNamespace(request_needed=False, title=f"Invite {request.hash}"),
            )
        if isinstance(request, ImportChatInviteRequest):
            self.calls.append(("ImportChatInviteRequest", request.hash))
            chat = self.import_chats.get(
                request.hash,
                SimpleNamespace(id=999, title=f"Private {request.hash}", username=None),
            )
            return SimpleNamespace(chats=[chat])
        if isinstance(request, JoinChannelRequest):
            self.calls.append(("JoinChannelRequest", getattr(request.channel, "username", getattr(request.channel, "title", ""))))
            return SimpleNamespace(chats=[request.channel])
        if isinstance(request, LeaveChannelRequest):
            self.calls.append(("LeaveChannelRequest", getattr(request.channel, "title", getattr(request.channel, "username", ""))))
            return SimpleNamespace()
        raise AssertionError(f"Unexpected request: {request!r}")


def _create_episodes_table(db_path: Path) -> None:
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tracked_episode_releases (
                id TEXT PRIMARY KEY,
                rule_id TEXT NOT NULL,
                user_id TEXT NOT NULL DEFAULT 'default',
                posted_at REAL DEFAULT 0,
                detected_at REAL DEFAULT 0
            );
            """
        )
        conn.commit()


def test_extract_tme_candidates_plain_and_buttons():
    text = (
        "Check @SomeShowChannel and https://t.me/AnotherShow_HD/123 "
        "or private https://t.me/+AbC_123-xyz and t.me/joinchat/OldHash99 "
        "skip https://t.me/share/url"
    )
    buttons = [
        [SimpleNamespace(url="https://t.me/BtnShowChan")],
        [{"url": "https://t.me/+BtnPrivateHash"}],
        [SimpleNamespace(url="https://t.me/SomeShowChannel")],
    ]
    cands = extract_tme_candidates(text, buttons=buttons, source_bot="finder_bot")
    pairs = [(c.kind, c.value) for c in cands]

    assert ("private_invite", "AbC_123-xyz") in pairs
    assert ("private_invite", "OldHash99") in pairs
    assert ("private_invite", "BtnPrivateHash") in pairs
    assert ("public_username", "anothershow_hd") in pairs
    assert ("public_username", "someshowchannel") in pairs
    assert ("public_username", "btnshowchan") in pairs
    assert all(v != "share" for _, v in pairs)
    assert len(pairs) == len(set(pairs))


def test_skips_request_needed_private_invite(tmp_path: Path):
    svc = ShowBotDiscoveryService(db_path=tmp_path / "test.db", delay_scale=0.0)
    rule = {"id": "r1", "title": "Severance", "aliases": [], "preferred_quality": 1080}

    async def _run():
        await svc.update_config(user_id="default", bot_ids=["finder_bot"])
        client = FakeTelethonClient(
            bot_replies={
                "finder_bot": [_make_bot_reply(10, "https://t.me/+ReqHash1")],
            },
            entities={"finder_bot": SimpleNamespace(id=1, username="finder_bot", bot=True)},
            chat_messages={},
            invite_info={"ReqHash1": SimpleNamespace(request_needed=True, title="Approval Only")},
        )
        res = await svc.discover_for_rule(rule, client, reply_wait_secs=0.01)
        return res, client

    res, client = asyncio.run(_run())
    assert res["status"] == "completed"
    assert res["joined_count"] == 0
    assert ("CheckChatInviteRequest", "ReqHash1") in client.calls
    assert not any(name == "ImportChatInviteRequest" for name, _ in client.calls)
    assert any(log["action"] == "skipped_request_needed" for log in res["logs"])


def test_public_chat_inspected_before_join(tmp_path: Path):
    svc = ShowBotDiscoveryService(db_path=tmp_path / "test.db", delay_scale=0.0)
    rule = {"id": "r2", "title": "Severance", "aliases": [], "preferred_quality": 1080}

    async def _run():
        await svc.update_config(user_id="default", bot_ids=["finder_bot"])
        client = FakeTelethonClient(
            bot_replies={
                "finder_bot": [_make_bot_reply(10, "t.me/NoMatchPub t.me/GoodMatchPub")],
            },
            entities={
                "finder_bot": SimpleNamespace(id=1, username="finder_bot", bot=True),
                "nomatchpub": SimpleNamespace(id=20, username="nomatchpub", title="No Match Pub"),
                "goodmatchpub": SimpleNamespace(id=21, username="goodmatchpub", title="Good Match Pub"),
            },
            chat_messages={
                "nomatchpub": [_make_video_msg(1, "Other.Show.S01E01.1080p.mkv")],
                "goodmatchpub": [_make_video_msg(2, "Severance.S02E01.720p.mkv", resolution_h=720, width=1280)],
            },
        )
        res = await svc.discover_for_rule(rule, client, reply_wait_secs=0.01)
        return res, client

    res, client = asyncio.run(_run())
    joined = [arg for name, arg in client.calls if name == "JoinChannelRequest"]
    assert joined == ["goodmatchpub"]
    assert "nomatchpub" not in joined
    assert res["joined_count"] == 1
    assert res["best_resolution"] == 720
    assert res["met_target_quality"] is False


def test_private_invite_joined_inspected_and_left_on_no_match(tmp_path: Path):
    svc = ShowBotDiscoveryService(db_path=tmp_path / "test.db", delay_scale=0.0)
    rule = {"id": "r3", "title": "Severance", "aliases": [], "preferred_quality": 1080}

    async def _run():
        await svc.update_config(user_id="default", bot_ids=["finder_bot"])
        priv_chat = SimpleNamespace(id=300, title="Empty Private Chat", username=None)
        client = FakeTelethonClient(
            bot_replies={
                "finder_bot": [_make_bot_reply(10, "https://t.me/+PrivNoMatch")],
            },
            entities={"finder_bot": SimpleNamespace(id=1, username="finder_bot", bot=True)},
            chat_messages={
                "Empty Private Chat": [_make_video_msg(1, "Random.Movie.2024.1080p.mp4")],
            },
            invite_info={"PrivNoMatch": SimpleNamespace(request_needed=False, title="Empty Private Chat")},
            import_chats={"PrivNoMatch": priv_chat},
        )
        res = await svc.discover_for_rule(rule, client, reply_wait_secs=0.01)
        return res, client

    res, client = asyncio.run(_run())
    assert ("CheckChatInviteRequest", "PrivNoMatch") in client.calls
    assert ("ImportChatInviteRequest", "PrivNoMatch") in client.calls
    assert ("LeaveChannelRequest", "Empty Private Chat") in client.calls
    assert res["joined_count"] == 0
    assert any(log["action"] == "left_no_match" for log in res["logs"])


def test_stops_when_target_quality_met(tmp_path: Path):
    svc = ShowBotDiscoveryService(db_path=tmp_path / "test.db", delay_scale=0.0)
    rule = {"id": "r4", "title": "Severance", "aliases": []}

    async def _run():
        await svc.update_config(user_id="default", bot_ids=["finder_bot"])
        client = FakeTelethonClient(
            bot_replies={
                "finder_bot": [_make_bot_reply(10, "t.me/Chan1080 t.me/ChanExtra")],
            },
            entities={
                "finder_bot": SimpleNamespace(id=1, username="finder_bot", bot=True),
                "chan1080": SimpleNamespace(id=41, username="chan1080", title="Chan 1080"),
                "chanextra": SimpleNamespace(id=42, username="chanextra", title="Chan Extra"),
            },
            chat_messages={
                "chan1080": [_make_video_msg(1, "Severance.S02E01.1080p.WEB-DL.mkv", resolution_h=1080)],
                "chanextra": [_make_video_msg(2, "Severance.S02E02.2160p.WEB-DL.mkv", resolution_h=2160, width=3840)],
            },
        )
        res = await svc.discover_for_rule(rule, client, reply_wait_secs=0.01)
        return res, client

    res, client = asyncio.run(_run())
    joined = [arg for name, arg in client.calls if name == "JoinChannelRequest"]
    assert joined == ["chan1080"]
    assert res["met_target_quality"] is True
    assert res["best_resolution"] == 1080
    assert "target_quality_met" in res["last_reason"]


# cap joins at 3 matching chats so we dont spam telegram or hit floodwaits
def test_stops_when_three_matching_chats_joined(tmp_path: Path):
    svc = ShowBotDiscoveryService(db_path=tmp_path / "test.db", delay_scale=0.0)
    rule = {"id": "r5", "title": "Severance", "aliases": [], "preferred_quality": 1080}

    async def _run():
        await svc.update_config(user_id="default", bot_ids=["finder_bot"])
        client = FakeTelethonClient(
            bot_replies={
                "finder_bot": [_make_bot_reply(10, "t.me/PubOne t.me/PubTwo t.me/PubThree t.me/PubFour")],
            },
            entities={
                "finder_bot": SimpleNamespace(id=1, username="finder_bot", bot=True),
                "pubone": SimpleNamespace(id=51, username="pubone", title="Pub One"),
                "pubtwo": SimpleNamespace(id=52, username="pubtwo", title="Pub Two"),
                "pubthree": SimpleNamespace(id=53, username="pubthree", title="Pub Three"),
                "pubfour": SimpleNamespace(id=54, username="pubfour", title="Pub Four"),
            },
            chat_messages={
                "pubone": [_make_video_msg(1, "Severance.S02E01.720p.mkv", resolution_h=720, width=1280)],
                "pubtwo": [_make_video_msg(2, "Severance.S02E02.720p.mkv", resolution_h=720, width=1280)],
                "pubthree": [_make_video_msg(3, "Severance.S02E03.720p.mkv", resolution_h=720, width=1280)],
                "pubfour": [_make_video_msg(4, "Severance.S02E04.1080p.mkv", resolution_h=1080, width=1920)],
            },
        )
        res = await svc.discover_for_rule(rule, client, reply_wait_secs=0.01)
        return res, client

    res, client = asyncio.run(_run())
    joined = [arg for name, arg in client.calls if name == "JoinChannelRequest"]
    assert joined == ["pubone", "pubtwo", "pubthree"]
    assert res["joined_count"] == 3
    assert "max_joined_reached" in res["last_reason"]


# re-run discovery once the cached result ages past the 5 day ttl
def test_stale_rediscovery_triggers_after_5_days(tmp_path: Path):
    db_path = tmp_path / "test.db"
    _create_episodes_table(db_path)
    svc = ShowBotDiscoveryService(db_path=db_path, delay_scale=0.0)

    now = time.time()
    six_days_ago = now - (6 * 86400)
    two_days_ago = now - (2 * 86400)

    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            "INSERT INTO tracked_episode_releases (id, rule_id, user_id, posted_at, detected_at) VALUES (?, ?, ?, ?, ?);",
            ("ep1", "stale_rule", "default", six_days_ago, six_days_ago),
        )
        conn.execute(
            "INSERT INTO tracked_episode_releases (id, rule_id, user_id, posted_at, detected_at) VALUES (?, ?, ?, ?, ?);",
            ("ep2", "fresh_rule", "default", two_days_ago, two_days_ago),
        )
        conn.commit()

    rules = [
        {"id": "stale_rule", "title": "Stale Show", "enabled": True, "created_at": six_days_ago},
        {"id": "fresh_rule", "title": "Fresh Show", "enabled": True, "created_at": six_days_ago},
    ]

    async def _run():
        await svc.update_config(user_id="default", bot_ids=["finder_bot"], stale_days=5)
        client = FakeTelethonClient(
            bot_replies={"finder_bot": []},
            entities={"finder_bot": SimpleNamespace(id=1, username="finder_bot", bot=True)},
            chat_messages={},
        )
        results = await svc.check_and_rediscover_stale(rules, client, user_id="default", now=now)
        return results, client

    results, client = asyncio.run(_run())
    assert [r["rule_id"] for r in results] == ["stale_rule"]
    sent_texts = [arg[1] for name, arg in client.calls if name == "send_message"]
    assert sent_texts == ["Stale Show"]
