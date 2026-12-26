"""Focused tests for chat avatar cache-busting (?v=photo_id) and forum topic APIs."""

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from telethon.tl.types import Channel, Chat, User

from app.routes import chats as chats_route


def _make_request(user_id=None):
    principal = SimpleNamespace(user_id=user_id) if user_id is not None else None
    return SimpleNamespace(state=SimpleNamespace(principal=principal))


def _make_real_channel(cid: int, title: str, *, photo_id=None, forum: bool = False):
    from telethon.tl.types import ChatPhoto, ChatPhotoEmpty

    if photo_id is not None:
        photo = ChatPhoto(photo_id=photo_id, dc_id=1, has_video=False)
    else:
        photo = ChatPhotoEmpty()
    return Channel(
        id=cid,
        title=title,
        photo=photo,
        date=datetime(2025, 1, 1, tzinfo=timezone.utc),
        megagroup=True,
        broadcast=False,
        forum=forum,
    )


# bump photo_version only when the avatar actually changes so clients bust cache properly
@pytest.mark.asyncio
async def test_fetch_dialogs_sets_photo_version_and_is_forum_and_updates_on_change():
    me = User(id=1001, first_name="Me", username="me_user")
    ch_v1 = _make_real_channel(1555001001, "Old Forum Title", photo_id=111222333, forum=True)
    ch_non_forum = _make_real_channel(1555002002, "Regular Group", photo_id=444555666, forum=False)

    d1 = SimpleNamespace(
        entity=ch_v1,
        id=-1001555001001,
        name="Old Forum Title",
        is_channel=True,
        is_group=True,
        unread_count=3,
        pinned=False,
        date=datetime(2025, 1, 2, tzinfo=timezone.utc),
        message=SimpleNamespace(message="hi"),
    )
    d2 = SimpleNamespace(
        entity=ch_non_forum,
        id=-1001555002002,
        name="Regular Group",
        is_channel=True,
        is_group=True,
        unread_count=0,
        pinned=False,
        date=datetime(2025, 1, 1, tzinfo=timezone.utc),
        message=None,
    )

    fake_client = SimpleNamespace(
        is_user_authorized=AsyncMock(return_value=True),
        get_me=AsyncMock(return_value=me),
        get_dialogs=AsyncMock(side_effect=[[d1, d2], [], []]),
        __call__=AsyncMock(return_value=SimpleNamespace(users=[])),
    )

    with patch("app.routes.chats.asyncio.to_thread", AsyncMock(return_value=None)), \
         patch("app.routes.chats.asyncio.sleep", AsyncMock(return_value=None)):
        items_v1 = await chats_route.fetch_dialogs_from_telegram(tenant_uid="t-avatar-1", client=fake_client)

    by_id_v1 = {str(item.id): item for item in items_v1}
    forum_v1 = by_id_v1["-1001555001001"]
    regular_v1 = by_id_v1["-1001555002002"]

    assert forum_v1.photo_id == "111222333"
    assert forum_v1.photo_url == "/api/chats/-1001555001001/avatar?v=111222333"
    assert forum_v1.has_avatar is True
    assert forum_v1.is_forum is True
    assert regular_v1.photo_id == "444555666"
    assert regular_v1.photo_url == "/api/chats/-1001555002002/avatar?v=444555666"
    assert regular_v1.is_forum is False

    ch_v2 = _make_real_channel(1555001001, "Renamed Forum", photo_id=999888777, forum=True)
    d1_v2 = SimpleNamespace(
        entity=ch_v2,
        id=-1001555001001,
        name="Renamed Forum",
        is_channel=True,
        is_group=True,
        unread_count=3,
        pinned=False,
        date=datetime(2025, 1, 3, tzinfo=timezone.utc),
        message=SimpleNamespace(message="updated"),
    )
    fake_client.get_dialogs = AsyncMock(side_effect=[[d1_v2], []])
    req = _make_request(user_id="t-avatar-1")

    with patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=fake_client)), \
         patch("app.routes.chats.asyncio.to_thread", AsyncMock(return_value=None)), \
         patch("app.routes.chats.asyncio.sleep", AsyncMock(return_value=None)):
        items_v2 = await chats_route.list_chats(request=req, force_refresh=True, search=None, account_id=None)

    forum_v2 = {str(item.id): item for item in items_v2}["-1001555001001"]
    assert forum_v2.name == "Renamed Forum"
    assert forum_v2.photo_id == "999888777"
    assert forum_v2.photo_url == "/api/chats/-1001555001001/avatar?v=999888777"
    assert forum_v2.photo_url != forum_v1.photo_url
    assert forum_v2.has_avatar is True
    assert forum_v2.is_forum is True


def test_entity_to_chat_item_includes_photo_id_and_is_forum():
    ent = _make_real_channel(1777001001, "Dev Forum", photo_id=123456, forum=True)
    item = chats_route._entity_to_chat_item(ent)
    assert item.photo_id == "123456"
    assert item.photo_url == "/api/chats/-1001777001001/avatar?v=123456"
    assert item.has_avatar is True
    assert item.is_forum is True

    ent_no_photo = _make_real_channel(1777002002, "No Photo", photo_id=None, forum=False)
    item_np = chats_route._entity_to_chat_item(ent_no_photo)
    assert item_np.photo_id is None
    assert item_np.photo_url is None
    assert item_np.has_avatar is False
    assert item_np.is_forum is False


@pytest.mark.asyncio
async def test_avatar_cache_busts_on_new_version_and_clears_none_marker(tmp_path):
    req = _make_request()
    chat_id = "-100999111"
    jpg_path = tmp_path / "-100999111.jpg"
    none_path = tmp_path / "-100999111.none"
    ver_path = tmp_path / "-100999111.jpg.ver"

    none_path.write_text("none")
    ver_path.write_text("old_ver")

    entity_new = SimpleNamespace(photo=SimpleNamespace(photo_id="new_id"))
    fake_client = SimpleNamespace(
        is_connected=MagicMock(return_value=True),
        get_entity=AsyncMock(return_value=entity_new),
        download_profile_photo=AsyncMock(return_value=b"JPEG_NEW_BYTES"),
    )

    with patch.object(chats_route, "_AVATAR_CACHE_DIR", str(tmp_path)), \
         patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=fake_client)):
        resp1 = await chats_route.get_chat_avatar(chat_id, req, v="new_id", refresh=False)
        assert resp1.body == b"JPEG_NEW_BYTES"
        assert resp1.media_type == "image/jpeg"
        assert resp1.headers["cache-control"] == "public, max-age=604800, immutable"
        assert not none_path.exists()
        assert jpg_path.read_bytes() == b"JPEG_NEW_BYTES"
        assert ver_path.read_text().strip() == "new_id"
        assert fake_client.download_profile_photo.await_count == 1

        resp_hit = await chats_route.get_chat_avatar(chat_id, req, v="new_id", refresh=False)
        assert resp_hit.body == b"JPEG_NEW_BYTES"
        assert resp_hit.headers["cache-control"] == "public, max-age=604800, immutable"
        assert fake_client.download_profile_photo.await_count == 1

        fake_client.download_profile_photo = AsyncMock(return_value=b"JPEG_V3_BYTES")
        resp_v3 = await chats_route.get_chat_avatar(chat_id, req, v="v3", refresh=False)
        assert resp_v3.body == b"JPEG_V3_BYTES"
        assert resp_v3.headers["cache-control"] == "public, max-age=604800, immutable"
        assert ver_path.read_text().strip() == "v3"
        assert fake_client.download_profile_photo.await_count == 1

        resp_unver = await chats_route.get_chat_avatar(chat_id, req, v=None, refresh=False)
        assert resp_unver.body == b"JPEG_V3_BYTES"
        assert resp_unver.headers["cache-control"] == "public, max-age=300"

        fake_client.download_profile_photo = AsyncMock(return_value=b"JPEG_REFRESHED")
        resp_ref = await chats_route.get_chat_avatar(chat_id, req, v=None, refresh=True)
        assert resp_ref.body == b"JPEG_REFRESHED"
        assert resp_ref.headers["cache-control"] == "public, max-age=300"
        assert fake_client.download_profile_photo.await_count == 1


# non-forum chats and telegram rpc errors should return clean empty/error payloads
@pytest.mark.asyncio
async def test_list_chat_topics_forum_non_forum_and_errors():
    req = _make_request()
    t1_dt = datetime(2025, 2, 1, 12, 0, tzinfo=timezone.utc)
    t1_top_dt = datetime(2025, 2, 5, 15, 30, tzinfo=timezone.utc)
    t2_dt = datetime(2025, 2, 3, 9, 0, tzinfo=timezone.utc)

    forum_ent = _make_real_channel(888111, "My Forum", forum=True)
    resolved_forum = SimpleNamespace(
        entity=forum_ent,
        input_entity=forum_ent,
        canonical_peer_id="-100888111",
        peer_type="channel",
        aliases=("-100888111",),
        account_id=None,
    )

    class ForumTopicDeleted:
        id = 99

    fake_topics_resp = SimpleNamespace(
        topics=[
            SimpleNamespace(id=1, title="General", unread_count=4, icon_color=7322096, date=t1_dt, top_message=50),
            ForumTopicDeleted(),
            SimpleNamespace(id=42, title="Releases", unread_count=0, icon_color=16766590, date=t2_dt, top_message=88),
        ],
        messages=[
            SimpleNamespace(id=50, date=t1_top_dt),
        ],
    )
    fake_client = AsyncMock()
    fake_client.is_user_authorized = AsyncMock(return_value=True)
    fake_client.return_value = fake_topics_resp

    with patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=fake_client)), \
         patch("app.routes.chats._resolve_chat_target", AsyncMock(return_value=(resolved_forum, "default", "default"))):
        topics = await chats_route.list_chat_topics("-100888111", req)

    assert topics == [
        {
            "id": 1,
            "title": "General",
            "unread_count": 4,
            "icon_color": 7322096,
            "last_date": int(t1_top_dt.timestamp()),
        },
        {
            "id": 42,
            "title": "Releases",
            "unread_count": 0,
            "icon_color": 16766590,
            "last_date": int(t2_dt.timestamp()),
        },
    ]

    non_forum_ent = _make_real_channel(888112, "Plain Channel", forum=False)
    resolved_plain = SimpleNamespace(
        entity=non_forum_ent,
        input_entity=non_forum_ent,
        canonical_peer_id="-100888112",
        peer_type="channel",
        aliases=("-100888112",),
        account_id=None,
    )
    fake_client.reset_mock()
    with patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=fake_client)), \
         patch("app.routes.chats._resolve_chat_target", AsyncMock(return_value=(resolved_plain, "default", "default"))):
        assert await chats_route.list_chat_topics("-100888112", req) == []
    assert fake_client.await_count == 0

    fake_client.side_effect = asyncio.TimeoutError()
    with patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=fake_client)), \
         patch("app.routes.chats._resolve_chat_target", AsyncMock(return_value=(resolved_forum, "default", "default"))):
        assert await chats_route.list_chat_topics("-100888111", req) == []

    class ChannelForumMissingError(Exception):
        pass

    fake_client.side_effect = ChannelForumMissingError("CHANNEL_FORUM_MISSING")
    with patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=fake_client)), \
         patch("app.routes.chats._resolve_chat_target", AsyncMock(return_value=(resolved_forum, "default", "default"))):
        assert await chats_route.list_chat_topics("-100888111", req) == []


@pytest.mark.asyncio
async def test_get_chat_messages_supports_topic_id_without_mutating_watermarks():
    req = _make_request()
    forum_ent = _make_real_channel(888222, "Topic Group", forum=True)
    resolved = SimpleNamespace(
        entity=forum_ent,
        input_entity=forum_ent,
        canonical_peer_id="-100888222",
        peer_type="channel",
        aliases=("-100888222",),
        account_id=None,
    )
    msg = SimpleNamespace(
        id=10,
        message="Topic message",
        date=datetime(2025, 2, 1, tzinfo=timezone.utc),
        out=False,
        sender=None,
        media=None,
        reply_to=None,
    )
    fake_client = SimpleNamespace(
        is_user_authorized=AsyncMock(return_value=True),
        get_messages=AsyncMock(return_value=[msg]),
    )
    base_wm = {
        "highest_observed_id": 500,
        "reconciled_boundary_id": 500,
        "next_reconcile_cursor": 500,
        "unread_count": 0,
        "read_inbox_max_id": 0,
        "read_outbox_max_id": 0,
        "revision": 1,
    }
    update_wm_mock = AsyncMock(return_value=base_wm)

    with patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=fake_client)), \
         patch("app.routes.chats._resolve_chat_target", AsyncMock(return_value=(resolved, "default", "default"))), \
         patch("app.routes.chats.sync_journal.index_messages_batch", AsyncMock()), \
         patch("app.routes.chats.sync_journal.get_watermarks", AsyncMock(return_value=base_wm)), \
         patch("app.routes.chats.sync_journal.update_watermarks", update_wm_mock):
        res_topic = await chats_route.get_chat_messages("-100888222", req, limit=20, topic_id=42)
        assert res_topic["count"] == 1
        assert fake_client.get_messages.call_args.kwargs["reply_to"] == 42
        update_wm_mock.assert_not_awaited()

        fake_client.get_messages.reset_mock()
        res_all = await chats_route.get_chat_messages("-100888222", req, limit=20, topic_id=None)
        assert res_all["count"] == 1
        assert "reply_to" not in fake_client.get_messages.call_args.kwargs
        update_wm_mock.assert_awaited_once()
