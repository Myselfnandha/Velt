"""Security tests for short-lived VLC/mobile playback capabilities."""
import asyncio
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException
from unittest.mock import AsyncMock, MagicMock, patch
from starlette.requests import Request

sys.path.insert(0, str(Path(__file__).parent.parent))

import app.auth as auth
from app.services.vlc_playback import PlaybackGrantStore, playback_grants


def _request(path: str, token: str = "", method: str = "GET", peer: str = "192.168.1.50") -> Request:
    query = f"playback_token={token}".encode() if token else b""
    return Request({
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
        "query_string": query, "headers": [], "client": (peer, 43210),
        "server": ("192.168.1.10", 8088),
    })


def test_grant_is_bound_to_one_media_item():
    store = PlaybackGrantStore(ttl_seconds=60)
    token = store.issue("-100123", 42)
    assert store.allows(token, "-100123", 42)
    assert not store.allows(token, "-100123", 43)
    assert not store.allows(token, "-100999", 42)
    assert not store.allows("invalid", "-100123", 42)


def test_grant_channel_id_normalization():
    store = PlaybackGrantStore(ttl_seconds=60)
    token1 = store.issue("-1002372906767", 886)
    assert store.allows(token1, "2372906767", 886)
    assert store.allows(token1, -1002372906767, 886)

    token2 = store.issue("-100100456", 10)
    assert store.allows(token2, "100456", 10)
    assert store.allows(token2, -100100456, 10)

    token3 = store.issue("-987654", 5)
    assert store.allows(token3, "987654", 5)
    assert store.allows(token3, -987654, 5)


def test_grant_expires():
    store = PlaybackGrantStore(ttl_seconds=0)
    token = store.issue("-100123", 42)
    assert not store.allows(token, "-100123", 42)


def test_grant_individual_revocation():
    store = PlaybackGrantStore(ttl_seconds=3600)
    token = store.issue("-100123", 42)
    assert store.allows(token, "-100123", 42) is True
    assert store.revoke(token) is True
    assert store.allows(token, "-100123", 42) is False


def test_grant_media_revocation():
    store = PlaybackGrantStore(ttl_seconds=3600)
    token1 = store.issue("-100123", 42)
    token2 = store.issue("-100123", 42)
    token_other = store.issue("-100123", 99)
    assert store.allows(token1, "-100123", 42) is True
    assert store.allows(token2, "-100123", 42) is True
    assert store.allows(token_other, "-100123", 99) is True

    revoked_count = store.revoke_media("-100123", 42)
    assert revoked_count == 2
    assert store.allows(token1, "-100123", 42) is False
    assert store.allows(token2, "-100123", 42) is False
    # Unrelated media grant remains valid
    assert store.allows(token_other, "-100123", 99) is True


def test_grant_elimination_of_static_signature_bypass():
    import hmac, hashlib
    store = PlaybackGrantStore(ttl_seconds=3600)
    # Fabricate legacy static HMAC token: hmac(secret, norm_chat:message_id)
    legacy_static_sig = hmac.new(store.secret, b"123:42", hashlib.sha256).hexdigest()
    # In old code, this passed. In hardened code, this MUST be rejected!
    assert store.allows(legacy_static_sig, "-100123", 42) is False


def test_grant_stateless_post_restart_capability():
    shared_secret = b"test_dedicated_secret_123456789012"
    store1 = PlaybackGrantStore(ttl_seconds=3600, secret=shared_secret)
    token = store1.issue("-100123", 42)
    assert store1.allows(token, "-100123", 42) is True

    # Simulate fresh server process after restart with empty memory
    store2 = PlaybackGrantStore(ttl_seconds=3600, secret=shared_secret)
    assert len(store2._grants) == 0
    # Cryptographic capability token verifies successfully
    assert store2.allows(token, "-100123", 42) is True
    # But revoking it in store2 immediately blocks it
    store2.revoke(token)
    assert store2.allows(token, "-100123", 42) is False


def test_remote_vlc_media_link_works_without_permanent_api_token():
    token = playback_grants.issue("-100123", 42)
    asyncio.run(auth.verify_auth(_request(f"/dl/-100123/42/movie.mkv", token)))


def test_media_grant_cannot_authorize_other_routes_or_media():
    token = playback_grants.issue("-100123", 42)
    with pytest.raises(HTTPException) as other_media:
        asyncio.run(auth.verify_auth(_request("/dl/-100123/43/movie.mkv", token)))
    assert other_media.value.status_code == 403
    with pytest.raises(HTTPException) as api_route:
        asyncio.run(auth.verify_auth(_request("/api/system/stats", token)))
    assert api_route.value.status_code == 403


def test_grant_can_authorize_its_matching_subtitle_only():
    token = playback_grants.issue("-100123", 42)
    asyncio.run(auth.verify_auth(_request("/api/media/subtitles/download/-100123/42", token)))
    with pytest.raises(HTTPException):
        asyncio.run(auth.verify_auth(_request("/api/media/subtitles/download/-100123/43", token)))


def test_grant_supports_only_get_and_head():
    token = playback_grants.issue("-100123", 42)
    with pytest.raises(HTTPException):
        asyncio.run(auth.verify_auth(_request("/dl/-100123/42/movie.mkv", token, method="POST")))


def test_remove_deleted_video_prunes_cache(monkeypatch):
    from app.services.cinema_catalog import cinema_catalog
    
    # Setup dummy in-memory catalog
    cinema_catalog._videos_cache["12345_0"] = {
        "data": {
            "chat_id": "12345",
            "count": 2,
            "videos": [
                {"message_id": 101, "filename": "v1.mp4"},
                {"message_id": 102, "filename": "v2.mp4"}
            ]
        },
        "timestamp": 123456789.0
    }
    
    asyncio.run(cinema_catalog.remove_deleted_video("12345", 101))
    remaining = cinema_catalog._videos_cache["12345_0"]["data"]["videos"]
    assert len(remaining) == 1
    assert remaining[0]["message_id"] == 102


@pytest.mark.asyncio
async def test_launch_desktop_vlc_flags(monkeypatch):
    """Verifies that launch_desktop_vlc uses correct flags without --http-continuous and with --no-spdif."""
    from app.routes.proxy import launch_desktop_vlc
    from unittest.mock import MagicMock, AsyncMock, patch

    mock_client = MagicMock()
    mock_msg = MagicMock()
    mock_msg.media = MagicMock()
    mock_msg.file = MagicMock(size=1024*1024, name="movie.mkv")

    spawned_args = []
    spawned_kwargs = {}
    class MockPopen:
        def __init__(self, args, **kwargs):
            nonlocal spawned_args, spawned_kwargs
            spawned_args = args
            spawned_kwargs = kwargs
            self.pid = 99999

    req = _request("/api/media/vlc/launch/test_chat/1", method="POST", peer="127.0.0.1")

    with patch("app.telegram_client.TelegramClientManager.get_client", new_callable=AsyncMock) as mock_get_c, \
         patch("app.routes.proxy.get_streamable_message", new_callable=AsyncMock) as mock_get_m, \
         patch("shutil.which", return_value="/usr/bin/vlc"), \
         patch("subprocess.Popen", side_effect=MockPopen):
        mock_get_c.return_value = mock_client
        mock_get_m.return_value = mock_msg

        res = await launch_desktop_vlc("test_chat", 1, req, filename="movie.mkv")
        assert res["success"] is True
        assert "--http-continuous" not in spawned_args
        assert "--no-spdif" in spawned_args
        assert "--network-caching=1000" in spawned_args
        assert "--extraintf=http" in spawned_args
        assert "--http-host=127.0.0.1" in spawned_args
        assert any(a.startswith("--http-port=") for a in spawned_args)
        assert "--meta-title=movie.mkv" in spawned_args
        assert not any("playback_token=" in a for a in spawned_args)
        playlist_arg = next((a for a in spawned_args if a.endswith(".m3u")), None)
        assert playlist_arg is not None
        assert "env" in spawned_kwargs
        assert "DISPLAY" in spawned_kwargs["env"]


@pytest.mark.asyncio
async def test_get_streamable_message_cross_client_resolution():
    """Verifies that get_streamable_message resolves public channel usernames across primary and secondary clients."""
    from app.services.cinema_catalog import cinema_catalog
    from unittest.mock import MagicMock, AsyncMock, patch

    primary_client = MagicMock()
    primary_entity = MagicMock(username="my_cool_channel")
    primary_client.get_entity = AsyncMock(return_value=primary_entity)

    sec_client = MagicMock()
    sec_client._is_secondary_client = True
    sec_entity = MagicMock()
    sec_msg = MagicMock()
    sec_msg.media = MagicMock()
    async def mock_get_messages(entity, **kwargs):
        if entity is sec_entity:
            return sec_msg
        raise Exception("Unknown channel")
    sec_client.get_messages = AsyncMock(side_effect=mock_get_messages)
    sec_client.get_entity = AsyncMock(side_effect=[Exception("Unknown"), Exception("Unknown"), Exception("Unknown"), sec_entity])
    sec_client.get_dialogs = AsyncMock(return_value=[])

    async def mock_iter_dialogs(limit=400):
        if False:
            yield None
    sec_client.iter_dialogs = mock_iter_dialogs

    with patch("app.telegram_client.TelegramClientManager.get_client", new_callable=AsyncMock) as mock_get_primary:
        mock_get_primary.return_value = primary_client

        res = await cinema_catalog.get_streamable_message(sec_client, -100999888, 555, force_refresh=True)
        assert res is sec_msg
        assert any(c.args == ("my_cool_channel",) for c in sec_client.get_entity.await_args_list)


def test_grant_durable_revocation_persistence(tmp_path):
    persistence_file = tmp_path / "revocations.json"
    shared_secret = b"test_dedicated_secret_123456789012"
    store1 = PlaybackGrantStore(ttl_seconds=3600, secret=shared_secret, persistence_file=persistence_file)

    token1 = store1.issue("-100123", 42)
    token2 = store1.issue("-100123", 43)

    assert store1.allows(token1, "-100123", 42) is True
    assert store1.allows(token2, "-100123", 43) is True

    # Revoke token1
    store1.revoke(token1)
    assert store1.allows(token1, "-100123", 42) is False

    # Simulate restart by creating fresh instance loading from persistence file
    store2 = PlaybackGrantStore(ttl_seconds=3600, secret=shared_secret, persistence_file=persistence_file)
    assert store2.allows(token1, "-100123", 42) is False  # Persisted revocation!
    assert store2.allows(token2, "-100123", 43) is True   # Token 2 remains valid!


def test_grant_tenant_isolation():
    shared_secret = b"test_dedicated_secret_123456789012"
    store = PlaybackGrantStore(ttl_seconds=3600, secret=shared_secret)

    # Issue grant bound to tenant-A
    token_tenant_a = store.issue("-100123", 42, tenant_id="tenant-A")

    # Access by tenant-A succeeds
    assert store.allows(token_tenant_a, "-100123", 42, tenant_id="tenant-A") is True

    # Access by tenant-B fails
    assert store.allows(token_tenant_a, "-100123", 42, tenant_id="tenant-B") is False


def test_playback_secret_production_fail_closed(monkeypatch):
    from app.services.vlc_playback import _get_signing_secret
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("PLAYBACK_SIGNING_SECRET", raising=False)

    # In production without secret or existing persistent secret, must fail closed
    with patch("app.config.DATA_DIR") as mock_dir:
        mock_file = MagicMock()
        mock_file.exists.return_value = False
        mock_dir.__truediv__.return_value = mock_file

        with pytest.raises(RuntimeError, match="CRITICAL: PLAYBACK_SIGNING_SECRET"):
            _get_signing_secret()


def test_loopback_rejects_invalid_and_revoked_tokens():
    # Loopback request with invalid token must fail with 403
    loopback_req_invalid = _request("/dl/-100123/42/movie.mkv", "invalid_garbage_token", peer="127.0.0.1")
    assert auth.is_authenticated(loopback_req_invalid) is False

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(auth.verify_auth(loopback_req_invalid))
    assert exc_info.value.status_code == 403

    # Valid token works on loopback
    valid_token = playback_grants.issue("-100123", 42)
    loopback_req_valid = _request("/dl/-100123/42/movie.mkv", valid_token, peer="127.0.0.1")
    assert auth.is_authenticated(loopback_req_valid) is True
    asyncio.run(auth.verify_auth(loopback_req_valid))

    # Revoked token fails on loopback with 403
    playback_grants.revoke(valid_token)
    assert auth.is_authenticated(loopback_req_valid) is False
    with pytest.raises(HTTPException) as exc_info2:
        asyncio.run(auth.verify_auth(loopback_req_valid))
    assert exc_info2.value.status_code == 403


@pytest.mark.asyncio
async def test_launch_vlc_batch_nonblocking_flags():
    """Verifies launch_vlc_batch passes non-blocking prefetch/caching flags and queues all items."""
    from app.routes.proxy_vlc import launch_vlc_batch

    spawned_args = []

    class MockPopen:
        def __init__(self, args, **kwargs):
            nonlocal spawned_args
            spawned_args = args
            self.pid = 88888

    req = _request("/api/media/vlc/launch_batch", method="POST", peer="127.0.0.1")
    payload = {
        "title": "Show - Season 1",
        "items": [
            {"chat_id": "-100123", "message_id": 10, "filename": "Show.S01E01.mkv"},
            {"chat_id": "-100123", "message_id": 11, "filename": "Show.S01E02.mkv"},
        ],
    }

    with patch("shutil.which", return_value="/usr/bin/vlc"), \
         patch("subprocess.Popen", side_effect=MockPopen):
        res = await launch_vlc_batch(payload, req)
        assert res["success"] is True
        assert res["queued_items"] == 2
        assert "--no-spdif" in spawned_args
        assert "--network-caching=1000" in spawned_args
        assert "--extraintf=http" in spawned_args
        assert not any("playback_token=" in a for a in spawned_args)
        playlist_arg = next((a for a in spawned_args if a.endswith(".m3u")), None)
        assert playlist_arg is not None
        with open(playlist_arg, "r", encoding="utf-8") as fh:
            m3u_text = fh.read()
        assert "#EXTINF:-1,Show.S01E01.mkv" in m3u_text
        assert "#EXTINF:-1,Show.S01E02.mkv" in m3u_text
        assert "#EXTVLCOPT:meta-title=Show.S01E01.mkv" in m3u_text
        assert m3u_text.count("http://127.0.0.1") == 2
        assert m3u_text.count("playback_token=") == 2



