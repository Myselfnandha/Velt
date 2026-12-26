import logging
from logging.handlers import RotatingFileHandler
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from telethon import errors as tg_errors

from app.routes.chats import _raise_chat_telegram_error
from app.services.cinema_catalog import CinemaCatalog
from app.telegram_client import MTProtoSenderPool, TelegramClientManager


def test_telegram_client_manager_state_mutated_for_isolation_check():
    TelegramClientManager._client = object()
    TelegramClientManager._is_ready = True
    TelegramClientManager._cached_me = {"id": 999}
    assert TelegramClientManager._client is not None


def test_telegram_client_manager_state_reset_between_tests():
    assert TelegramClientManager._client is None
    assert TelegramClientManager._is_ready is False
    assert TelegramClientManager._cached_me is None


@pytest.mark.asyncio
async def test_sender_pool_disconnect_all_clears_dc_circuits():
    pool = MTProtoSenderPool(max_per_dc=4)
    dummy_client = object()
    for _ in range(3):
        pool._record_dc_failure(dummy_client, 1)
    assert pool._is_dc_circuit_open(dummy_client, 1) is True
    pool._export_auth_cooldowns[(id(dummy_client), 1)] = 9999999999.0

    await pool.disconnect_all()

    assert pool._is_dc_circuit_open(dummy_client, 1) is False
    assert pool._dc_circuits == {}
    assert pool._dc_failures == {}
    assert pool._export_auth_cooldowns == {}


def test_main_suppresses_httpx_info_and_skips_prod_file_handler_under_pytest():
    import app.main as app_main

    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("httpcore").level == logging.WARNING
    assert app_main._is_running_under_pytest() is True
    assert app_main.file_handler is None
    assert not any(isinstance(h, RotatingFileHandler) for h in logging.getLogger().handlers)


@pytest.mark.parametrize(
    "exc,expected_status,expect_relogin",
    [
        (tg_errors.SessionRevokedError(request=None), 401, True),
        (tg_errors.AuthKeyUnregisteredError(request=None), 401, True),
        (ConnectionError("Cannot send requests while disconnected"), 503, False),
    ],
)
def test_chats_raise_error_handles_revoked_and_disconnected_without_traceback(
    caplog, exc, expected_status, expect_relogin
):
    with caplog.at_level(logging.WARNING, logger="chats"):
        with pytest.raises(HTTPException) as exc_info:
            _raise_chat_telegram_error(exc, "fetching messages", "6161427514")

    assert exc_info.value.status_code == expected_status
    if expect_relogin:
        assert "relogin_required" in str(exc_info.value.detail)
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert warnings[0].exc_info is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "exc,expected_status,expect_relogin",
    [
        (tg_errors.SessionRevokedError(request=None), 401, True),
        (tg_errors.AuthKeyUnregisteredError(request=None), 401, True),
        (ConnectionError("Cannot send requests while disconnected"), 503, False),
    ],
)
async def test_cinema_catalog_handles_revoked_and_disconnected_without_traceback(
    caplog, exc, expected_status, expect_relogin
):
    catalog = CinemaCatalog()
    fake_client = SimpleNamespace(
        is_connected=MagicMock(return_value=True),
        is_user_authorized=AsyncMock(return_value=True),
    )
    with caplog.at_level(logging.WARNING, logger="cinema_catalog"), \
         patch("app.services.cinema_catalog.resolve_authorized_account_id", AsyncMock(return_value=12345)), \
         patch("app.services.cinema_catalog.peer_resolver.resolve_peer", AsyncMock(side_effect=exc)):
        with pytest.raises(HTTPException) as exc_info:
            await catalog._fetch_and_cache(fake_client, "-100123456", limit=10, offset_id=0)

    assert exc_info.value.status_code == expected_status
    if expect_relogin:
        assert "relogin_required" in str(exc_info.value.detail)
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert warnings[0].exc_info is None
