"""Targeted tests for #3 (StreamEngine DC-to-file routing cache) and #4 (reconcile_chat_state guards)."""

import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from telethon import errors as tg_errors

from app.routes.chats import ReconcileChatRequest, reconcile_chat_state
from app.services.stream_engine import StreamEngine


def _make_request():
    return SimpleNamespace(state=SimpleNamespace(principal=None))


@pytest.mark.asyncio
async def test_reconcile_skips_when_client_is_none():
    req = _make_request()
    payload = ReconcileChatRequest(min_id=1, known_ids=[])
    with patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=None)):
        res = await reconcile_chat_state("-100123456", payload, req)
    assert res["skipped"] is True
    assert res["reason"] == "client_unavailable"
    assert res["upserts"] == []
    assert res["deleted_ids"] == []


@pytest.mark.asyncio
async def test_reconcile_skips_when_client_disconnected():
    req = _make_request()
    payload = ReconcileChatRequest(min_id=1, known_ids=[])
    fake_client = SimpleNamespace(
        is_connected=MagicMock(return_value=False),
        is_user_authorized=AsyncMock(return_value=True),
    )
    with patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=fake_client)):
        res = await reconcile_chat_state("-100123456", payload, req)
    assert res["skipped"] is True
    assert res["reason"] == "disconnected"
    fake_client.is_user_authorized.assert_not_called()


@pytest.mark.asyncio
async def test_reconcile_skips_when_unauthorized():
    req = _make_request()
    payload = ReconcileChatRequest(min_id=1, known_ids=[])
    fake_client = SimpleNamespace(
        is_connected=MagicMock(return_value=True),
        is_user_authorized=AsyncMock(return_value=False),
    )
    with patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=fake_client)):
        res = await reconcile_chat_state("-100123456", payload, req)
    assert res["skipped"] is True
    assert res["reason"] == "unauthorized"


@pytest.mark.asyncio
async def test_reconcile_skips_on_auth_key_unregistered_during_auth_check():
    req = _make_request()
    payload = ReconcileChatRequest(min_id=1, known_ids=[])
    fake_client = SimpleNamespace(
        is_connected=MagicMock(return_value=True),
        is_user_authorized=AsyncMock(side_effect=tg_errors.AuthKeyUnregisteredError(request=None)),
    )
    with patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=fake_client)):
        res = await reconcile_chat_state("-100123456", payload, req)
    assert res["skipped"] is True
    assert res["reason"] == "AuthKeyUnregisteredError"


@pytest.mark.asyncio
async def test_reconcile_skips_on_mid_rpc_disconnect():
    req = _make_request()
    payload = ReconcileChatRequest(min_id=1, known_ids=[])
    fake_client = SimpleNamespace(
        is_connected=MagicMock(return_value=True),
        is_user_authorized=AsyncMock(return_value=True),
    )
    with patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=fake_client)), \
         patch("app.routes.chats._resolve_chat_target", AsyncMock(side_effect=ConnectionError("Cannot send requests while disconnected"))):
        res = await reconcile_chat_state("-100123456", payload, req)
    assert res["skipped"] is True
    assert res["reason"] == "ConnectionError"


@pytest.mark.asyncio
async def test_reconcile_skips_on_mid_rpc_auth_key_unregistered():
    req = _make_request()
    payload = ReconcileChatRequest(min_id=1, known_ids=[])
    fake_client = SimpleNamespace(
        is_connected=MagicMock(return_value=True),
        is_user_authorized=AsyncMock(return_value=True),
    )
    with patch("app.routes.chats._resolve_chat_client", AsyncMock(return_value=fake_client)), \
         patch("app.routes.chats._resolve_chat_target", AsyncMock(side_effect=tg_errors.AuthKeyUnregisteredError(request=None))):
        res = await reconcile_chat_state("-100123456", payload, req)
    assert res["skipped"] is True
    assert res["reason"] == "AuthKeyUnregisteredError"


def test_stream_engine_dc_cache_by_media_key_and_doc_id():
    engine = StreamEngine()
    mk1 = ("12345", 99)
    mk2 = ("67890", 42)

    assert engine._get_cached_dc_id(mk1) is None

    engine._set_cached_dc_id(mk1, 4, doc_id=777001, ttl=60.0)
    assert engine._get_cached_dc_id(mk1) == 4
    assert engine._get_cached_dc_id(mk2, doc_id=777001) == 4

    engine._set_cached_dc_id(mk2, 0)
    engine._set_cached_dc_id(mk2, -2)
    engine._set_cached_dc_id(mk2, None)
    assert engine._get_cached_dc_id(mk2) is None

    engine._file_dc_cache[mk1] = (4, time.monotonic() - 1.0)
    engine._file_dc_cache[("doc", 777001)] = (4, time.monotonic() - 1.0)
    assert engine._get_cached_dc_id(mk1, doc_id=777001) is None
    assert mk1 not in engine._file_dc_cache
    assert ("doc", 777001) not in engine._file_dc_cache
