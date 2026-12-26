import asyncio
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.telegram_client import (
    SESSION_REVOKED_ERRORS,
    TelegramClientManager,
    _format_exc,
)


def test_format_exc_includes_type_for_empty_timeout_error():
    assert _format_exc(asyncio.TimeoutError()) == "TimeoutError"
    assert _format_exc(ConnectionError("reset by peer")) == "ConnectionError: reset by peer"


@pytest.mark.asyncio
async def test_reconnect_primary_returns_false_when_connected_but_unauthorized():
    fake_client = MagicMock()
    fake_client.is_connected.return_value = True
    fake_client.is_user_authorized = AsyncMock(return_value=False)

    with patch.object(
        TelegramClientManager,
        "get_client",
        new=AsyncMock(return_value=fake_client),
    ) as mock_get:
        result = await TelegramClientManager.reconnect_primary(timeout=2.0)

    assert result is False
    assert TelegramClientManager._is_ready is False
    assert mock_get.await_count == 1
    assert fake_client.is_user_authorized.await_count == 1


@pytest.mark.asyncio
async def test_reconnect_primary_returns_false_on_session_revoked_error():
    revoked_cls = SESSION_REVOKED_ERRORS[0]
    try:
        revoked_err = revoked_cls(request=None)
    except TypeError:
        revoked_err = revoked_cls("revoked")

    fake_client = MagicMock()
    fake_client.is_connected.return_value = True
    fake_client.is_user_authorized = AsyncMock(side_effect=revoked_err)

    with patch.object(
        TelegramClientManager,
        "get_client",
        new=AsyncMock(return_value=fake_client),
    ) as mock_get:
        result = await TelegramClientManager.reconnect_primary(timeout=2.0)

    assert result is False
    assert TelegramClientManager._is_ready is False
    assert mock_get.await_count == 1


@pytest.mark.asyncio
async def test_reconnect_primary_returns_true_when_connected_and_authorized():
    fake_client = MagicMock()
    fake_client.is_connected.return_value = True
    fake_client.is_user_authorized = AsyncMock(return_value=True)

    with patch.object(
        TelegramClientManager,
        "get_client",
        new=AsyncMock(return_value=fake_client),
    ) as mock_get:
        result = await TelegramClientManager.reconnect_primary(timeout=2.0)

    assert result is True
    assert TelegramClientManager._is_ready is True
    assert mock_get.await_count == 1


@pytest.mark.asyncio
async def test_reconnect_primary_retries_on_transient_auth_check_error():
    fake_client = MagicMock()
    fake_client.is_connected.return_value = True
    fake_client.is_user_authorized = AsyncMock(
        side_effect=[asyncio.TimeoutError(), True]
    )

    with patch.object(
        TelegramClientManager,
        "get_client",
        new=AsyncMock(return_value=fake_client),
    ) as mock_get:
        result = await TelegramClientManager.reconnect_primary(timeout=3.0)

    assert result is True
    assert TelegramClientManager._is_ready is True
    assert mock_get.await_count == 2


# bound is_user_authorized() so a half-open socket cant wedge reconnect forever
@pytest.mark.asyncio
async def test_reconnect_primary_times_out_when_is_user_authorized_stalls(caplog):
    fake_client = MagicMock()
    fake_client.is_connected.return_value = True

    async def _stalled_auth():
        await asyncio.Event().wait()

    fake_client.is_user_authorized = AsyncMock(side_effect=_stalled_auth)

    loop = asyncio.get_running_loop()
    start = loop.time()
    with patch.object(
        TelegramClientManager,
        "get_client",
        new=AsyncMock(return_value=fake_client),
    ), caplog.at_level(logging.DEBUG, logger="telegram_client"):
        result = await asyncio.wait_for(
            TelegramClientManager.reconnect_primary(timeout=0.6),
            timeout=3.0,
        )
    elapsed = loop.time() - start

    assert result is False
    assert TelegramClientManager._is_ready is False
    assert elapsed < 2.5
    assert fake_client.is_user_authorized.await_count >= 1
    assert "reconnect_primary auth check timed out: TimeoutError" in caplog.text


@pytest.mark.asyncio
async def test_secondary_connect_timeout_logs_exception_type(caplog):
    fake_sec = MagicMock()
    fake_sec.is_connected.return_value = False
    fake_sec.disconnect = AsyncMock()
    fake_sec.loop = asyncio.get_running_loop()

    TelegramClientManager._secondary_client = fake_sec
    TelegramClientManager._secondary_connect_backoff_until = 0.0

    with patch.object(
        TelegramClientManager,
        "_bounded_connect",
        new=AsyncMock(side_effect=asyncio.TimeoutError()),
    ), patch.object(
        TelegramClientManager,
        "_close_client_safely",
        new=AsyncMock(),
    ), patch.dict(
        "os.environ", {"TG_SESSION_STRING_2": "fake-session"}, clear=False
    ), caplog.at_level(logging.WARNING, logger="telegram_client"):
        result = await TelegramClientManager.get_secondary_client()

    assert result is None
    assert "Secondary MTProto connect error: TimeoutError" in caplog.text


def test_extract_invalid_buffer_code_handles_http_429_and_8byte_neg_429():
    import struct
    from telethon.errors import InvalidBufferError
    from app.telegram_client import _extract_invalid_buffer_code

    err_429 = InvalidBufferError(struct.pack("<i", -429))
    assert err_429.code == 429
    assert _extract_invalid_buffer_code(err_429) == 429

    err_neg_429_8b = InvalidBufferError(b"S\xfe\xff\xffd\x00\x00\x00")
    assert err_neg_429_8b.code is None
    assert _extract_invalid_buffer_code(err_neg_429_8b) == 429

    err_404 = InvalidBufferError(struct.pack("<i", -404))
    assert _extract_invalid_buffer_code(err_404) == 404

    err_other = InvalidBufferError(b"\x01\x02\x03\x04\x05\x06\x07\x08")
    assert _extract_invalid_buffer_code(err_other) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        b"S\xfe\xff\xff",
        b"S\xfe\xff\xffd\x00\x00\x00",
    ],
)
async def test_safe_conn_recv_loop_disconnects_and_backs_off_on_429(payload):
    from telethon.errors import InvalidBufferError
    from app.telegram_client import _safe_conn_recv_loop, _TRANSPORT_429_BACKOFF_SECONDS

    conn = MagicMock()
    conn._connected = True
    conn._log = MagicMock()
    conn._recv_queue = asyncio.Queue()
    conn._recv = AsyncMock(side_effect=InvalidBufferError(payload))

    async def _disc():
        conn._connected = False

    conn.disconnect = AsyncMock(side_effect=_disc)

    with patch("app.telegram_client.asyncio.sleep", new=AsyncMock()) as mock_sleep:
        await _safe_conn_recv_loop(conn)

    item, err = conn._recv_queue.get_nowait()
    assert item is None
    assert isinstance(err, InvalidBufferError)
    assert err.code == 429
    assert conn.disconnect.await_count == 1
    mock_sleep.assert_awaited_once_with(_TRANSPORT_429_BACKOFF_SECONDS)


@pytest.mark.asyncio
async def test_safe_conn_recv_loop_disconnects_without_backoff_on_non_429_invalid_buffer():
    import struct
    from telethon.errors import InvalidBufferError
    from app.telegram_client import _safe_conn_recv_loop

    conn = MagicMock()
    conn._connected = True
    conn._log = MagicMock()
    conn._recv_queue = asyncio.Queue()
    conn._recv = AsyncMock(side_effect=InvalidBufferError(struct.pack("<i", -404)))

    async def _disc():
        conn._connected = False

    conn.disconnect = AsyncMock(side_effect=_disc)

    with patch("app.telegram_client.asyncio.sleep", new=AsyncMock()) as mock_sleep:
        await _safe_conn_recv_loop(conn)

    item, err = conn._recv_queue.get_nowait()
    assert item is None
    assert isinstance(err, InvalidBufferError)
    assert err.code == 404
    assert conn.disconnect.await_count == 1
    mock_sleep.assert_not_awaited()


@pytest.mark.asyncio
async def test_safe_sender_connect_guards_none_connection():
    from app.telegram_client import _safe_sender_connect

    sender = MagicMock()
    sender._log = MagicMock()
    sender._connection = None

    with patch("app.telegram_client._orig_sender_connect", new=AsyncMock()) as mock_orig:
        res = await _safe_sender_connect(sender, None)
        assert res is False
        mock_orig.assert_not_awaited()

        res_kw = await _safe_sender_connect(sender, connection=None)
        assert res_kw is False
        mock_orig.assert_not_awaited()

        fake_conn = object()
        res_post = await _safe_sender_connect(sender, fake_conn)
        assert res_post is False
        mock_orig.assert_awaited_once_with(sender, fake_conn)


# set busy_timeout before other pragmas so concurrent writers dont instantly hit SQLITE_BUSY
@pytest.mark.asyncio
async def test_sync_journal_connect_sets_busy_timeout_first_and_handles_pragma_io_error(tmp_path, caplog):
    import sqlite3
    from app.services.sync_journal import SyncJournal

    executed = []

    class FakeDB:
        row_factory = None

        async def execute(self, sql):
            executed.append(sql)
            if "synchronous=NORMAL" in sql:
                raise sqlite3.OperationalError("disk I/O error")

    class FakeCtx:
        async def __aenter__(self):
            return FakeDB()

        async def __aexit__(self, *exc):
            return False

    journal = SyncJournal()
    with patch("app.services.sync_journal.aiosqlite.connect", return_value=FakeCtx()), \
         caplog.at_level(logging.WARNING, logger="sync_journal"):
        async with journal._connect() as db:
            assert db is not None

    assert executed == ["PRAGMA busy_timeout=10000;", "PRAGMA synchronous=NORMAL;"]
    assert "PRAGMA synchronous=NORMAL failed" in caplog.text
    assert "disk I/O error" in caplog.text
