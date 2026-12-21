import sys
import asyncio
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from datetime import datetime, timezone
import httpx
from app.main import app

@pytest.mark.asyncio
async def test_chat_messages_unauthorized():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        with patch("app.telegram_client.TelegramClientManager.get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_client.is_user_authorized = AsyncMock(return_value=False)
            mock_get_client.return_value = mock_client

            res = await client.get("/api/chats/12345/messages")
            assert res.status_code == 401
            assert "not authorized" in res.json()["detail"]


@pytest.mark.asyncio
async def test_chat_messages_mocked_feed():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        with patch("app.telegram_client.TelegramClientManager.get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_client.is_user_authorized = AsyncMock(return_value=True)

            # Mock messages
            mock_msg_text = MagicMock()
            mock_msg_text.id = 101
            mock_msg_text.date = datetime(2026, 10, 22, 12, 0, 0, tzinfo=timezone.utc)
            mock_msg_text.message = "Hello from Mobile Telegram!"
            mock_msg_text.out = False
            mock_msg_text.media = None
            mock_msg_text.sender = MagicMock(first_name="Alice", last_name="Smith", title=None, username="alice")
            mock_msg_text.views = 42
            mock_msg_text.forwards = 2

            mock_msg_video = MagicMock()
            mock_msg_video.id = 102
            mock_msg_video.date = datetime(2026, 10, 22, 12, 5, 0, tzinfo=timezone.utc)
            mock_msg_video.message = "Check out this movie!"
            mock_msg_video.out = True
            mock_msg_video.media = MagicMock()
            mock_msg_video.video = True
            mock_file = MagicMock()
            mock_file.name = "Inception.2010.1080p.mkv"
            mock_file.size = 1500000000
            mock_file.duration = 8880
            mock_file.mime_type = "video/x-matroska"
            mock_msg_video.file = mock_file
            mock_msg_video.sender = None
            mock_msg_video.views = None
            mock_msg_video.forwards = None

            mock_client.get_entity = AsyncMock(return_value="mock_entity")
            mock_client.get_messages = AsyncMock(return_value=[mock_msg_video, mock_msg_text])
            mock_get_client.return_value = mock_client

            res = await client.get("/api/chats/123456789/messages?limit=20")
            assert res.status_code == 200
            data = res.json()
            assert data["chat_id"] == "123456789"
            assert data["count"] == 2
            msgs = data["messages"]
            assert msgs[0]["id"] == 102
            assert msgs[0]["out"] is True
            assert msgs[0]["sender_name"] == "You"
            assert msgs[0]["media"]["type"] == "video"
            assert msgs[0]["media"]["file_name"] == "Inception.2010.1080p.mkv"
            assert "/stream/123456789/102/Inception.2010.1080p.mkv" in msgs[0]["media"]["stream_url"]

            assert msgs[1]["id"] == 101
            assert msgs[1]["text"] == "Hello from Mobile Telegram!"
            assert msgs[1]["sender_name"] == "Alice Smith"
            assert msgs[1]["out"] is False


@pytest.mark.asyncio
async def test_send_chat_message_validation():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        with patch("app.telegram_client.TelegramClientManager.get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_client.is_user_authorized = AsyncMock(return_value=True)
            mock_get_client.return_value = mock_client

            # Empty text error
            res = await client.post("/api/chats/123456/send", json={"text": "   "})
            assert res.status_code == 400
            assert "cannot be empty" in res.json()["detail"]


@pytest.mark.asyncio
async def test_send_chat_message_success():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        with patch("app.telegram_client.TelegramClientManager.get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_client.is_user_authorized = AsyncMock(return_value=True)
            mock_sent_msg = MagicMock(id=999)
            mock_client.send_message = AsyncMock(return_value=mock_sent_msg)
            mock_get_client.return_value = mock_client

            res = await client.post("/api/chats/123456/send", json={"text": "Hello world!"})
            assert res.status_code == 200
            data = res.json()
            assert data["success"] is True
            assert data["message_id"] == 999
            mock_client.send_message.assert_awaited_once_with(123456, "Hello world!")


@pytest.mark.asyncio
async def test_list_chats_telegram_ordering_and_contact_separation():
    from telethon.tl.types import User as TgUser, Channel as TgChannel
    from app.routes.chats import clear_chats_cache

    clear_chats_cache()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        with patch("app.telegram_client.TelegramClientManager.get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_client.is_user_authorized = AsyncMock(return_value=True)

            me_mock = MagicMock(spec=TgUser)
            me_mock.id = 1000000001
            me_mock.username = "demo_user"
            mock_client.get_me = AsyncMock(return_value=me_mock)

            dialog_pinned = MagicMock()
            dialog_pinned.entity = MagicMock(spec=TgChannel, id=2001, username="pinned_chan", photo=None)
            dialog_pinned.id = 2001
            dialog_pinned.name = "Pinned Channel"
            dialog_pinned.pinned = True
            dialog_pinned.unread_count = 0
            dialog_pinned.is_channel = True
            dialog_pinned.is_group = False
            dialog_pinned.date = datetime(2026, 11, 10, 10, 0, 0, tzinfo=timezone.utc)

            dialog_recent = MagicMock()
            dialog_recent.entity = MagicMock(spec=TgUser, id=3001, username="recent_friend", bot=False, photo=None)
            dialog_recent.id = 3001
            dialog_recent.name = "Recent Friend"
            dialog_recent.pinned = False
            dialog_recent.unread_count = 2
            dialog_recent.date = datetime(2026, 11, 12, 18, 0, 0, tzinfo=timezone.utc)

            dialog_older = MagicMock()
            dialog_older.entity = MagicMock(spec=TgChannel, id=2002, username="older_chan", photo=None)
            dialog_older.id = 2002
            dialog_older.name = "Older Channel"
            dialog_older.pinned = False
            dialog_older.unread_count = 0
            dialog_older.is_channel = True
            dialog_older.is_group = False
            dialog_older.date = datetime(2026, 11, 8, 12, 0, 0, tzinfo=timezone.utc)

            dialog_me_dup = MagicMock()
            dialog_me_dup.entity = MagicMock(spec=TgUser, id=1000000001, username="demo_user", bot=False, photo=None)
            dialog_me_dup.id = 1000000001
            dialog_me_dup.name = "Demo User"
            dialog_me_dup.pinned = False
            dialog_me_dup.unread_count = 0
            dialog_me_dup.date = datetime(2026, 11, 12, 20, 0, 0, tzinfo=timezone.utc)

            mock_client.get_dialogs = AsyncMock(side_effect=[
                [dialog_older, dialog_pinned, dialog_me_dup, dialog_recent],
                []
            ])

            contact_user = MagicMock(spec=TgUser)
            contact_user.id = 4001
            contact_user.first_name = "Phone"
            contact_user.last_name = "Contact"
            contact_user.username = None
            contact_user.bot = False
            contact_user.photo = None

            contacts_res_mock = MagicMock()
            contacts_res_mock.users = [contact_user]
            mock_client.return_value = contacts_res_mock
            mock_get_client.return_value = mock_client

            res = await client.get("/api/chats?force_refresh=true")
            assert res.status_code == 200
            data = res.json()

            assert data[0]["type"] == "saved_messages"
            assert data[0]["id"] == 1000000001
            assert data[0]["pinned"] is True

            me_occurrences = [c for c in data if c["id"] == 1000000001]
            assert len(me_occurrences) == 1

            assert data[1]["id"] == 2001
            assert data[1]["name"] == "Pinned Channel"
            assert data[1]["pinned"] is True

            assert data[2]["id"] == 3001
            assert data[2]["name"] == "Recent Friend"
            assert data[2]["type"] == "user"
            assert data[2]["is_contact"] is False

            assert data[3]["id"] == 2002
            assert data[3]["name"] == "Older Channel"
            assert data[3]["type"] == "channel"
            assert data[3]["is_contact"] is False

            contact_items = [c for c in data if c["id"] == 4001]
            assert len(contact_items) == 1
            assert contact_items[0]["type"] == "contact"
            assert contact_items[0]["is_contact"] is True


@pytest.mark.asyncio
async def test_chat_dock_multi_tenant_principal_forwarding():
    from types import SimpleNamespace
    from app.routes.chats import _resolve_chat_client

    fake_principal = SimpleNamespace(user_id="tenant-1")
    fake_request = SimpleNamespace(state=SimpleNamespace(principal=fake_principal))

    with patch("app.telegram_client.TelegramClientManager.get_client", new_callable=AsyncMock) as mock_get_client:
        mock_get_client.return_value = "tenant_client"
        client = await _resolve_chat_client(fake_request)
        assert client == "tenant_client"
        mock_get_client.assert_awaited_once_with(principal=fake_principal)

    with patch("app.telegram_client.TelegramClientManager.get_client", new_callable=AsyncMock) as mock_get_client:
        mock_get_client.return_value = "default_client"
        client = await _resolve_chat_client(SimpleNamespace(state=SimpleNamespace()))
        assert client == "default_client"
        mock_get_client.assert_awaited_once_with()


def test_telegram_integrated_into_chat_dock_contract():
    root = Path(__file__).resolve().parent.parent.parent
    tg_dock = root / "frontend" / "src" / "components" / "DockedTelegramChat.tsx"
    channel_dock = root / "frontend" / "src" / "components" / "DockedChannelPicker.tsx"
    cinema_view = root / "frontend" / "src" / "views" / "CinemaView.tsx"

    assert tg_dock.exists()
    tg_src = tg_dock.read_text(encoding="utf-8")
    assert "api.getChatMessages" in tg_src
    assert "api.sendChatMessage" in tg_src
    assert "onPlayVideo" in tg_src
    assert "onPlayVlc" in tg_src

    picker_src = channel_dock.read_text(encoding="utf-8")
    assert "DockedTelegramChat" in picker_src
    assert "/api/tgweb/" not in picker_src
    assert "TG Web" not in picker_src
    assert 'role="tablist"' not in picker_src
    assert "w-[21%]" in picker_src
    assert "min-w-[240px]" in picker_src
    assert "max-w-[310px]" in picker_src
    assert "cinema_channel_dock_width" in picker_src

    cinema_src = cinema_view.read_text(encoding="utf-8")
    assert "onPlayVideo={handleStartPlay}" in cinema_src
    assert "onPlayVlc={handlePlayInVlc}" in cinema_src


@pytest.mark.asyncio
async def test_chat_dock_extended_telegram_actions_and_turbo_defaults():
    """Verifies reply, edit, delete, forward, react, pin, mark-read, resolve, and Multi-Turbo defaults."""
    import app.config as cfg

    assert cfg.ENABLE_MULTI_ACCOUNT_TURBO is True
    assert cfg.ADAPTIVE_MULTI_TURBO_ENABLED is True

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        with patch("app.telegram_client.TelegramClientManager.get_client") as mock_get_client:
            mock_client = AsyncMock()
            mock_client.is_user_authorized = AsyncMock(return_value=True)
            mock_client.get_entity = AsyncMock(return_value="peer_entity")
            mock_client.send_message = AsyncMock(return_value=MagicMock(id=501))
            mock_client.edit_message = AsyncMock(return_value=MagicMock(id=501))
            mock_client.delete_messages = AsyncMock(return_value=None)
            mock_client.forward_messages = AsyncMock(return_value=MagicMock(id=777))
            mock_client.pin_message = AsyncMock(return_value=None)
            mock_client.unpin_message = AsyncMock(return_value=None)
            mock_client.send_read_acknowledge = AsyncMock(return_value=None)
            mock_client.return_value = None
            mock_get_client.return_value = mock_client

            # Reply message forwards reply_to kwarg cleanly
            res_reply = await client.post("/api/chats/123456/send", json={"text": "Replying!", "reply_to_msg_id": 42})
            assert res_reply.status_code == 200
            mock_client.send_message.assert_awaited_with(123456, "Replying!", reply_to=42)

            # Edit message
            res_edit = await client.patch("/api/chats/123456/messages/501", json={"text": "Edited text"})
            assert res_edit.status_code == 200
            assert res_edit.json()["text"] == "Edited text"

            # Delete message
            res_del = await client.delete("/api/chats/123456/messages/501")
            assert res_del.status_code == 200
            assert res_del.json()["deleted_id"] == 501

            # Forward message
            res_fwd = await client.post("/api/chats/123456/messages/501/forward", json={"target_chat_id": "me"})
            assert res_fwd.status_code == 200
            assert res_fwd.json()["forwarded_message_id"] == 777

            # React
            res_react = await client.post("/api/chats/123456/messages/501/react", json={"emoji": "🔥"})
            assert res_react.status_code == 200
            assert res_react.json()["emoji"] == "🔥"

            # Pin & unpin
            res_pin = await client.post("/api/chats/123456/messages/501/pin", json={"unpin": False})
            assert res_pin.status_code == 200 and res_pin.json()["pinned"] is True
            res_unpin = await client.post("/api/chats/123456/messages/501/pin", json={"unpin": True})
            assert res_unpin.status_code == 200 and res_unpin.json()["pinned"] is False

            # Mark read
            res_read = await client.post("/api/chats/123456/read", json={"max_id": 501})
            assert res_read.status_code == 200 and res_read.json()["success"] is True

            # Empty edit rejected
            res_bad_edit = await client.patch("/api/chats/123456/messages/501", json={"text": "  "})
            assert res_bad_edit.status_code == 400

            # Inline bot button returns alert text + updated_message payload
            clicked_msg = MagicMock()
            clicked_msg.click = AsyncMock(return_value="Page 2")
            updated_msg = MagicMock()
            updated_msg.id = 501
            updated_msg.message = "Page 2 content"
            updated_msg.out = False
            updated_msg.media = None
            updated_msg.sender = None
            updated_msg.buttons = None
            updated_msg.reactions = None
            mock_client.get_messages = AsyncMock(side_effect=[clicked_msg, updated_msg])
            res_btn = await client.post("/api/chats/123456/messages/501/button", json={"row": 0, "col": 1})
            assert res_btn.status_code == 200
            btn_data = res_btn.json()
            assert btn_data["success"] is True
            assert btn_data["message"] == "Page 2"
            assert btn_data["updated_message"]["id"] == 501
            assert btn_data["updated_message"]["text"] == "Page 2 content"

