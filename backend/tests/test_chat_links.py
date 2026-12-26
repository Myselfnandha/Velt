from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from telethon.tl.functions.messages import CheckChatInviteRequest, ImportChatInviteRequest
from telethon.tl.types import (
    Channel,
    ChatPhotoEmpty,
    MessageEntityEmail,
    MessageEntityMention,
    MessageEntityTextUrl,
    MessageEntityUrl,
)


# stub matching telethons entity shape for utf-16 offset parsing tests
class MessageEntityTextMention:
    """Minimal stand-in matching Telethon entity attributes expected by serialize_message."""

    def __init__(self, offset: int, length: int, user_id: int):
        self.offset = offset
        self.length = length
        self.user_id = user_id

from app.routes.chats import ResolveChatRequest, resolve_or_join_chat
from app.services.message_serializer import extract_entities, serialize_message


# mimics telethons already-joined error so invite flows stay idempotent
class UserAlreadyParticipantError(Exception):
    pass


def test_serialize_message_extracts_utf16_entities():
    text = "🎬 Click link and ping @moviebot or help@example.com plus https://site.test/x"
    msg = SimpleNamespace(
        id=101,
        date=datetime(2026, 11, 30, tzinfo=timezone.utc),
        message=text,
        out=False,
        sender=None,
        sender_id=42,
        entities=[
            MessageEntityTextUrl(offset=3, length=10, url="https://watch.example.org/hd"),
            MessageEntityMention(offset=23, length=9),
            MessageEntityEmail(offset=36, length=16),
            MessageEntityUrl(offset=58, length=18),
            MessageEntityTextMention(offset=0, length=1, user_id=777),
        ],
    )

    payload = serialize_message(msg, "-100123456")
    entities = payload.get("entities")
    assert isinstance(entities, list)
    assert len(entities) == 5

    by_type = {e["type"]: e for e in entities}
    assert by_type["text_url"]["offset"] == 3
    assert by_type["text_url"]["length"] == 10
    assert by_type["text_url"]["url"] == "https://watch.example.org/hd"
    assert by_type["mention"] == {"type": "mention", "offset": 23, "length": 9}
    assert by_type["email"] == {"type": "email", "offset": 36, "length": 16}
    assert by_type["url"] == {"type": "url", "offset": 58, "length": 18}
    assert by_type["text_mention"]["user_id"] == 777


def test_serialize_message_omits_entities_for_plain_or_mock_messages():
    plain = SimpleNamespace(
        id=1,
        date=datetime(2026, 11, 30, tzinfo=timezone.utc),
        message="hello world",
        out=True,
    )
    mock_msg = MagicMock()
    mock_msg.id = 2
    mock_msg.date = datetime(2026, 11, 30, tzinfo=timezone.utc)
    mock_msg.message = "mock message"
    mock_msg.raw_text = "mock message"
    mock_msg.out = False
    mock_msg.reply_to = None
    mock_msg.fwd_from = None
    mock_msg.edit_date = None
    mock_msg.media = None

    assert "entities" not in serialize_message(plain, "me")
    assert extract_entities(mock_msg, "mock message") == []


# tg links come in half a dozen shapes; already-joined invites shouldnt fail the call
@pytest.mark.asyncio
async def test_resolve_or_join_chat_handles_tg_links_message_ids_and_already_joined_invites():
    channel = Channel(
        id=1234567,
        title="Cinema Channel",
        photo=ChatPhotoEmpty(),
        date=datetime(2026, 1, 1, tzinfo=timezone.utc),
        broadcast=True,
        username="cinemachannel",
    )

    async def fake_rpc(req):
        if isinstance(req, ImportChatInviteRequest):
            raise UserAlreadyParticipantError("already joined")
        if isinstance(req, CheckChatInviteRequest):
            return SimpleNamespace(chat=channel)
        return SimpleNamespace(chats=[channel])

    fake_client = AsyncMock(side_effect=fake_rpc)
    fake_client.get_entity = AsyncMock(return_value=channel)
    fake_client.is_user_authorized = AsyncMock(return_value=True)
    req = SimpleNamespace(state=SimpleNamespace(principal=None))

    with patch("app.routes.chats._require_authorized_chat_client", return_value=fake_client):
        res_preview = await resolve_or_join_chat(
            ResolveChatRequest(query="https://t.me/s/cinemachannel/42", join=False),
            req,
        )
        assert res_preview["success"] is True
        assert res_preview["message_id"] == 42
        fake_client.get_entity.assert_awaited_with("cinemachannel")

        res_priv = await resolve_or_join_chat(
            ResolveChatRequest(query="https://t.me/c/1234567/89", join=False),
            req,
        )
        assert res_priv["success"] is True
        assert res_priv["message_id"] == 89

        res_tg = await resolve_or_join_chat(
            ResolveChatRequest(query="tg://resolve?domain=cinemachannel&post=15", join=False),
            req,
        )
        assert res_tg["success"] is True
        assert res_tg["message_id"] == 15

        res_inv = await resolve_or_join_chat(
            ResolveChatRequest(query="https://t.me/+AbCdEf123", join=False),
            req,
        )
        assert res_inv["success"] is True
        assert res_inv["chat"]["username"] == "cinemachannel"

        with pytest.raises(HTTPException) as exc_info:
            await resolve_or_join_chat(
                ResolveChatRequest(query="https://t.me/addstickers/MyPack", join=False),
                req,
            )
        assert exc_info.value.status_code == 400
