import stat
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient


@pytest.mark.asyncio
async def test_localhost_only_mode_no_app_token_file(tmp_path: Path):
    import app.auth as auth_mod

    assert not hasattr(auth_mod, "_get_or_create_local_app_token")
    assert not hasattr(auth_mod, "API_AUTH_TOKEN")
    assert not (tmp_path / ".app_auth_token").exists()


@pytest.mark.asyncio
async def test_loopback_device_status_without_token_gating(monkeypatch):
    from app.main import app

    monkeypatch.setattr("app.config.MULTI_TENANT_STREAMING_ENABLED", False)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        res = await ac.get("/api/auth/device/status")
        assert res.status_code == 200
        data = res.json()
        assert data["authenticated"] is True
        assert data["auto_authenticated"] is True
        assert data["is_loopback"] is True
        assert data["auth_required"] is False
        assert data["has_token_configured"] is False
        assert "tg_api_token" not in res.cookies

    # Forwarded/remote requests from a fresh client never get auto-authenticated
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as remote_ac:
        remote = await remote_ac.get("/api/auth/device/status", headers={"X-Forwarded-For": "203.0.113.10"})
        assert remote.status_code == 200
        assert remote.json()["authenticated"] is False
        assert remote.json()["auth_required"] is True
        assert "tg_api_token" not in remote.cookies


@pytest.mark.asyncio
async def test_scoped_revocable_lan_pairing_and_rate_limit(tmp_path: Path, monkeypatch):
    import app.config as cfg
    import app.routes.auth as auth_route
    from app.main import app

    monkeypatch.setattr(cfg, "DATA_DIR", tmp_path)
    monkeypatch.setattr("app.config.MULTI_TENANT_STREAMING_ENABLED", False)
    auth_route._failed_attempts.clear()
    auth_route._lan_pair_codes.clear()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        # Generate two pairing codes on local host
        code1 = (await ac.post("/api/auth/lan/pair-code")).json()["code"]
        code2 = (await ac.post("/api/auth/lan/pair-code")).json()["code"]

        # Pair device 1
        p1 = await ac.post(
            "/api/auth/lan/pair",
            headers={"X-Forwarded-For": "192.168.1.50"},
            json={"code": code1},
        )
        assert p1.status_code == 200
        dev1_cookie = p1.cookies.get("tg_lan_device")
        assert dev1_cookie and dev1_cookie.startswith("tvlan_")
        dev1_id = p1.json()["device"]["device_id"]

        # Pair device 2
        p2 = await ac.post(
            "/api/auth/lan/pair",
            headers={"X-Forwarded-For": "192.168.1.51"},
            json={"code": code2},
        )
        assert p2.status_code == 200
        dev2_cookie = p2.cookies.get("tg_lan_device")
        assert dev2_cookie and dev2_cookie != dev1_cookie

        # One-time code reuse fails
        reuse = await ac.post(
            "/api/auth/lan/pair",
            headers={"X-Forwarded-For": "192.168.1.52"},
            json={"code": code1},
        )
        assert reuse.status_code == 401

        # Paired tvlan_ device token is scoped out of admin /api/auth/lan/devices (403)
        # while admin loopback caller gets 200, and tvlan_ works on /api/library/status (200)
        denied_scope = await ac.get(
            "/api/auth/lan/devices",
            headers={"X-Forwarded-For": "192.168.1.50"},
            cookies={"tg_lan_device": dev1_cookie},
        )
        assert denied_scope.status_code == 403

        # Use a clean admin client without the paired device cookie in ac's cookie jar
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as admin_ac:
            admin_ok = await admin_ac.get("/api/auth/lan/devices")
            assert admin_ok.status_code == 200

        ok1 = await ac.get(
            "/api/library/status",
            headers={"X-Forwarded-For": "192.168.1.50"},
            cookies={"tg_lan_device": dev1_cookie},
        )
        assert ok1.status_code == 200

        # Revoke device 1 from clean admin localhost client
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as admin_ac:
            rev = await admin_ac.post(f"/api/auth/lan/devices/{dev1_id}/revoke")
            assert rev.status_code == 200

        # Device 1 is now rejected (401), Device 2 still works on /api/library/status (200)
        denied1 = await ac.get(
            "/api/library/status",
            headers={"X-Forwarded-For": "192.168.1.50"},
            cookies={"tg_lan_device": dev1_cookie},
        )
        assert denied1.status_code == 401

        still_ok2 = await ac.get(
            "/api/library/status",
            headers={"X-Forwarded-For": "192.168.1.51"},
            cookies={"tg_lan_device": dev2_cookie},
        )
        assert still_ok2.status_code == 200

        # Rate limit check after 5 failed attempts
        auth_route._failed_attempts.clear()
        for _ in range(5):
            r = await ac.post(
                "/api/auth/lan/pair",
                headers={"X-Forwarded-For": "192.168.1.99"},
                json={"code": "000000"},
            )
            assert r.status_code == 401
        locked = await ac.post(
            "/api/auth/lan/pair",
            headers={"X-Forwarded-For": "192.168.1.99"},
            json={"code": "000000"},
        )
        assert locked.status_code == 429


def test_writable_user_data_root_resolution(tmp_path: Path, monkeypatch):
    import app.config as cfg

    monkeypatch.setenv("tpot.g_DATA_DIR", str(tmp_path / "custom_data"))
    assert cfg._resolve_user_data_root() == (tmp_path / "custom_data").resolve()

    monkeypatch.delenv("tpot.g_DATA_DIR", raising=False)
    monkeypatch.setattr(cfg, "IS_FROZEN", True)
    resolved = cfg._resolve_user_data_root()
    assert resolved != cfg.BACKEND_DIR
