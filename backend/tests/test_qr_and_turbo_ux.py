"""
Unit tests for QR expiry timer, instant QR scanned state via UpdateLoginToken,
and automatic Multi-Account Turbo enablement on account login.
"""

from __future__ import annotations

import asyncio
import datetime
import os
import sys
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["TG_TEST_MODE"] = "1"

import app.config as app_config
from app.telegram.turbo_pool import TurboMode, turbo_pool_manager
from app.telegram_client import TelegramClientManager


def test_qr_expiry_computation_and_enrichment():
    future_dt = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=28)
    qr = SimpleNamespace(expires=future_dt)
    exp_at, exp_in = TelegramClientManager._compute_qr_expiry(qr)
    assert exp_at > time.time()
    assert 25 <= exp_in <= 30

    waiting = TelegramClientManager._enrich_qr_status({"status": "waiting"}, exp_at)
    assert waiting["expires_at"] == pytest.approx(exp_at)
    assert 25 <= waiting["expires_in"] <= 30

    scanned = TelegramClientManager._enrich_qr_status({"status": "scanned"}, exp_at)
    assert scanned["expires_in"] >= 0

    authorized = TelegramClientManager._enrich_qr_status({"status": "authorized"}, exp_at)
    assert "expires_in" not in authorized


def test_qr_scan_observer_flips_waiting_to_scanned():
    async def _run():
        registered = []
        client = MagicMock()
        client.add_event_handler = MagicMock(side_effect=lambda h, m: registered.append((h, m)))
        client.remove_event_handler = MagicMock()

        TelegramClientManager._client = client
        TelegramClientManager._qr_status = {"status": "waiting"}

        detach = TelegramClientManager._attach_qr_scan_observer(client, "_qr_status", "_client")
        try:
            assert len(registered) == 1
            handler, _ = registered[0]
            await handler(SimpleNamespace())
            assert TelegramClientManager._qr_status["status"] == "scanned"
            assert "scanned" in TelegramClientManager._qr_status["message"].lower()
        finally:
            detach()
            assert client.remove_event_handler.called
            TelegramClientManager._client = None
            TelegramClientManager._qr_status = {"status": "idle"}

    asyncio.run(_run())


def test_auto_enable_multi_account_turbo_on_account_login():
    async def _run():
        prev_turbo = app_config.ENABLE_MULTI_ACCOUNT_TURBO
        try:
            app_config.set_multi_account_turbo(False)
            assert app_config.ENABLE_MULTI_ACCOUNT_TURBO is False

            fake_client = MagicMock()
            fake_client.session = MagicMock()
            fake_client.session.save = MagicMock(return_value="1BQAN_mock_session")

            with patch.object(TelegramClientManager, "_persist_authorized_session"), \
                 patch.object(TelegramClientManager, "sync_tier_limits"), \
                 patch.object(TelegramClientManager, "_save_persisted_extra_slots"), \
                 patch.object(TelegramClientManager, "_load_persisted_extra_slots", return_value=[]):
                res = await TelegramClientManager._activate_turbo_slot(
                    2,
                    fake_client,
                    {"id": 8888, "first_name": "Turbo2", "name": "Turbo2", "is_premium": False},
                )
                assert res["slot"] == 2
                assert app_config.ENABLE_MULTI_ACCOUNT_TURBO is True
        finally:
            app_config.set_multi_account_turbo(prev_turbo)
            TelegramClientManager._secondary_client = None
            TelegramClientManager._cached_secondary_me = None
            TelegramClientManager._is_secondary_ready = False

    asyncio.run(_run())


def test_v3_qr_lifecycle_auto_enables_turbo_pool():
    from app.telegram.link_service import (
        STATE_LINKED,
        STATE_QR_PENDING,
        STATE_TELEGRAM_AUTHENTICATING,
        LinkAttempt,
        TelegramLinkService,
    )

    async def _run():
        uid = uuid.uuid4()
        pool = await turbo_pool_manager.get_pool(uid)
        await turbo_pool_manager.set_user_mode(uid, TurboMode.OFF)
        assert pool.mode == TurboMode.OFF

        attempt = LinkAttempt(
            id=uuid.uuid4(),
            user_id=uid,
            role="turbo",
            state=STATE_QR_PENDING,
            created_at=time.time(),
            expires_at=time.time() + 180,
            qr_expires_at=time.time() + 30,
        )
        registered = []
        client = MagicMock()
        client.is_connected = MagicMock(return_value=True)
        client.disconnect = AsyncMock()
        client.session = MagicMock()
        client.session.save = MagicMock(return_value="1BQAN_v3_mock")
        client.add_event_handler = MagicMock(side_effect=lambda h, m: registered.append((h, m)))
        client.remove_event_handler = MagicMock()
        attempt._client = client

        async def _qr_wait(timeout=None):
            if registered:
                await registered[0][0](SimpleNamespace())
                assert attempt.state == STATE_TELEGRAM_AUTHENTICATING
            return SimpleNamespace(id=77701, username="v3user", first_name="V3", phone=None)

        qr_login = MagicMock()
        qr_login.wait = AsyncMock(side_effect=_qr_wait)

        mock_tg_repo = MagicMock()
        mock_tg_repo.get_by_telegram_user_id = AsyncMock(return_value=None)
        mock_tg_repo.count_user_accounts = AsyncMock(return_value=1)
        mock_tg_repo.create_account = AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4()))
        mock_audit_repo = MagicMock()
        mock_audit_repo.log_event = AsyncMock()
        mock_vault_repo = MagicMock()
        mock_vault_repo.save_session = AsyncMock()
        mock_vault_repo.load_session = AsyncMock(return_value="1BQAN_v3_mock")
        mock_db_cm = MagicMock()
        mock_db_cm.__aenter__ = AsyncMock(return_value=SimpleNamespace(commit=AsyncMock(), flush=AsyncMock()))
        mock_db_cm.__aexit__ = AsyncMock(return_value=None)

        with patch("app.telegram.link_service.get_sessionmaker", return_value=lambda: mock_db_cm), \
             patch("app.telegram.link_service.TelegramAccountRepository", return_value=mock_tg_repo), \
             patch("app.telegram.link_service.AuditRepository", return_value=mock_audit_repo), \
             patch("app.telegram.link_service.SessionVaultRepository", return_value=mock_vault_repo), \
             patch.object(pool, "sync_accounts", new=AsyncMock(return_value=1)):
            await TelegramLinkService._run_qr_lifecycle(attempt, qr_login, 180)

        assert attempt.state == STATE_LINKED
        assert pool.mode == TurboMode.ADAPTIVE

    asyncio.run(_run())
