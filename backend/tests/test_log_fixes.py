import pytest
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
