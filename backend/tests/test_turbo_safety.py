import time
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.telegram.turbo_pool import (
    AccountWorker,
    MAX_FORWARDED_CACHE_ENTRIES,
    TurboMode,
    TurboPoolManager,
    UserTurboPool,
)


def _make_worker(account_id, tg_uid, role, has_media=True):
    client = MagicMock()
    client.is_connected.return_value = True
    client.get_me = AsyncMock(return_value=SimpleNamespace(id=tg_uid))
    client.forward_messages = AsyncMock(return_value=SimpleNamespace(id=777))

    if has_media:
        doc = SimpleNamespace(id=1, access_hash=2, file_reference=b"ref", dc_id=5, size=1024)
        media = SimpleNamespace(document=doc)
        msg = SimpleNamespace(id=100, media=media)
        client.get_messages = AsyncMock(return_value=msg)
    else:
        client.get_messages = AsyncMock(return_value=None)

    return AccountWorker(
        account_id=account_id,
        telegram_user_id=tg_uid,
        role=role,
        client=client,
    )


@pytest.mark.asyncio
async def test_duplicate_forward_skipped():
    uid = uuid.uuid4()
    pool = UserTurboPool(uid)
    pool.set_mode(TurboMode.ADAPTIVE)

    w1 = _make_worker(uuid.uuid4(), 1001, "primary", has_media=True)
    w2 = _make_worker(uuid.uuid4(), 1002, "secondary", has_media=False)
    # After forwarding once, w2's Saved Messages ("me") returns the forwarded media
    fwd_doc = SimpleNamespace(id=1, access_hash=2, file_reference=b"ref", dc_id=5, size=1024)
    fwd_msg = SimpleNamespace(id=777, media=SimpleNamespace(document=fwd_doc))
    w2.client.get_messages = AsyncMock(side_effect=lambda peer, ids=None: fwd_msg if peer == "me" else None)

    pool.workers = {w1.account_id: w1, w2.account_id: w2}
    pool.sync_accounts = AsyncMock(return_value=2)

    fake_loc = SimpleNamespace(id=1, access_hash=2, file_reference=b"ref")
    with patch("app.telegram.turbo_pool.utils.get_input_location", return_value=fake_loc), \
         patch("app.telegram.turbo_pool.utils._get_file_info", return_value=SimpleNamespace(dc_id=5)):
        await pool.check_media_eligibility("12345", 100)
        await pool.check_media_eligibility("12345", 100)

    assert w1.client.forward_messages.await_count == 1
    assert len(pool._forwarded_cache) == 1


@pytest.mark.asyncio
async def test_turbo_mode_off_skips_forwarding():
    uid = uuid.uuid4()
    pool = UserTurboPool(uid)
    pool.set_mode(TurboMode.OFF)

    w1 = _make_worker(uuid.uuid4(), 1001, "primary", has_media=True)
    w2 = _make_worker(uuid.uuid4(), 1002, "secondary", has_media=False)
    pool.workers = {w1.account_id: w1, w2.account_id: w2}
    pool.sync_accounts = AsyncMock(return_value=2)

    fake_loc = SimpleNamespace(id=1, access_hash=2, file_reference=b"ref")
    with patch("app.telegram.turbo_pool.utils.get_input_location", return_value=fake_loc), \
         patch("app.telegram.turbo_pool.utils._get_file_info", return_value=SimpleNamespace(dc_id=5)):
        eligible = await pool.check_media_eligibility("12345", 100)

    assert len(eligible) == 1
    assert eligible[0] is w1
    assert w1.client.forward_messages.await_count == 0


def test_forwarded_cache_lru_bound_enforced():
    pool = UserTurboPool(uuid.uuid4())
    acct_id = uuid.uuid4()
    assert pool._forwarded_cache_max == 5000

    for i in range(MAX_FORWARDED_CACHE_ENTRIES + 50):
        # Touch key 0 before it would be evicted to verify true LRU behavior
        if i == MAX_FORWARDED_CACHE_ENTRIES:
            assert pool._get_cached_forwarded_msg(("chat", 0, acct_id)) == 1000
        pool._cache_forwarded_msg(("chat", i, acct_id), 1000 + i)

    assert len(pool._forwarded_cache) == MAX_FORWARDED_CACHE_ENTRIES
    # Key 0 was touched at i=5000 so it survived; key 1 was evicted
    assert ("chat", 0, acct_id) in pool._forwarded_cache
    assert ("chat", 1, acct_id) not in pool._forwarded_cache


def test_global_turbo_rate_cap_default_and_configurable():
    mgr = TurboPoolManager()
    assert mgr.global_max_mbs == 60.0
    mgr.set_global_max_mbs(45.0)
    assert mgr.global_max_mbs == 45.0
