import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest
from fastapi.testclient import TestClient
from app.main import app
import app.auth as auth_mod


from starlette.requests import Request


def make_req(headers=None, query_string="", client_host="127.0.0.1", path="/api/library"):
    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "client": (client_host, 50000),
        "headers": [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (headers or {}).items()],
        "query_string": query_string.encode("latin-1"),
    }
    return Request(scope)


def test_auth_verification_modes():
    """Verify is_authenticated behavior in localhost-only mode and with paired LAN device tokens."""
    from app.services.lan_devices import issue_device_token, revoke_device

    assert auth_mod.is_authenticated(make_req()) is True

    assert auth_mod.is_authenticated(make_req(client_host="203.0.113.10")) is False

    assert auth_mod.is_authenticated(make_req(headers={"X-Forwarded-For": "203.0.113.10"})) is False

    dev_tok, meta = issue_device_token(label="Test Phone", ip="203.0.113.10")
    try:
        assert auth_mod.is_authenticated(
            make_req(client_host="203.0.113.10", headers={"Authorization": f"Bearer {dev_tok}"})
        ) is True
        assert auth_mod.is_authenticated(
            make_req(client_host="203.0.113.10", headers={"X-API-Key": dev_tok})
        ) is True
        assert auth_mod.is_authenticated(
            make_req(client_host="203.0.113.10", headers={"Cookie": f"tg_lan_device={dev_tok}"})
        ) is True
    finally:
        revoke_device(meta["device_id"])


def test_protected_routes_require_auth():
    """Verify localhost access is allowed without token while non-loopback requires pairing."""
    from app.services.lan_devices import issue_device_token, revoke_device

    client = TestClient(app)

    r = client.post("/api/media/cache/clear")
    assert r.status_code == 200
    assert r.json().get("success") is True

    r_unauth = client.post("/api/media/cache/clear", headers={"X-Forwarded-For": "203.0.113.10"})
    assert r_unauth.status_code == 401
    assert "bearer" in r_unauth.headers.get("www-authenticate", "").lower()

    dev_tok, meta = issue_device_token(label="Test Device", ip="203.0.113.10")
    try:
        r_lib = client.get(
            "/api/library/status",
            headers={"X-Forwarded-For": "203.0.113.10", "Authorization": f"Bearer {dev_tok}"}
        )
        assert r_lib.status_code == 200
        r_denied = client.post(
            "/api/media/cache/clear",
            headers={"X-Forwarded-For": "203.0.113.10", "Authorization": f"Bearer {dev_tok}"}
        )
        assert r_denied.status_code == 403
    finally:
        revoke_device(meta["device_id"])


def test_tunnel_start_localhost_and_remote_guard():
    """Verify Cloudflare tunnel start is allowed on localhost and blocked for unauthenticated remote callers."""
    client = TestClient(app)

    r_remote = client.post("/api/system/tunnel/start", headers={"X-Forwarded-For": "203.0.113.10"}, json={})
    assert r_remote.status_code == 401

    r_local = client.post("/api/system/tunnel/start", json={})
    assert r_local.status_code in (200, 400)


def test_non_loopback_auth_requirement():
    """Verify non-loopback or forwarded proxy requests strictly require authentication."""
    from app.services.lan_devices import issue_device_token, revoke_device

    client = TestClient(app)

    r_fwd = client.post(
        "/api/media/cache/clear",
        headers={"X-Forwarded-For": "203.0.113.195"}
    )
    assert r_fwd.status_code == 401

    r_cf = client.post(
        "/api/media/cache/clear",
        headers={"CF-Connecting-IP": "198.51.100.1"}
    )
    assert r_cf.status_code == 401

    dev_tok, meta = issue_device_token(label="Remote LAN", ip="203.0.113.195")
    try:
        r_fwd_auth = client.get(
            "/api/library/status",
            headers={
                "X-Forwarded-For": "203.0.113.195",
                "Authorization": f"Bearer {dev_tok}"
            }
        )
        assert r_fwd_auth.status_code == 200
    finally:
        revoke_device(meta["device_id"])


def test_socket_io_auth_verification():
    """Verify WebSocket authentication logic for loopback, remote, and paired LAN device auth."""
    from app.socket_handlers import verify_socket_auth
    from app.services.lan_devices import issue_device_token, revoke_device

    assert verify_socket_auth({"REMOTE_ADDR": "127.0.0.1"}) is True

    assert verify_socket_auth({"REMOTE_ADDR": "192.168.1.50"}) is False
    assert verify_socket_auth({"REMOTE_ADDR": "127.0.0.1", "HTTP_X_FORWARDED_FOR": "1.2.3.4"}) is False

    dev_tok, meta = issue_device_token(label="WS LAN", ip="192.168.1.50")
    try:
        assert verify_socket_auth({"REMOTE_ADDR": "192.168.1.50"}, auth={"token": dev_tok}) is True
        assert verify_socket_auth({"REMOTE_ADDR": "192.168.1.50", "QUERY_STRING": f"token={dev_tok}"}) is True
        assert verify_socket_auth({
            "REMOTE_ADDR": "192.168.1.50",
            "HTTP_AUTHORIZATION": f"Bearer {dev_tok}"
        }) is True
        assert verify_socket_auth({
            "REMOTE_ADDR": "192.168.1.50",
            "HTTP_COOKIE": f"tg_lan_device={dev_tok}; other=val"
        }) is True
    finally:
        revoke_device(meta["device_id"])


def test_device_auth_and_render_csrf(monkeypatch):
    """Verify localhost device status, CSRF origin rejection, and remote device login block."""
    import app.config as cfg_mod

    monkeypatch.setattr(
        cfg_mod,
        "CORS_ORIGINS",
        [*cfg_mod.CORS_ORIGINS, "https://telegram-pcu.onrender.com"],
    )

    client = TestClient(app)

    r_status = client.get("/api/auth/device/status")
    assert r_status.status_code == 200
    assert r_status.json()["auth_required"] is False
    assert r_status.json()["authenticated"] is True
    assert r_status.json()["has_token_configured"] is False

    r_rogue = client.post(
        "/api/auth/device/login",
        json={"token": "any-token"},
        headers={"Origin": "https://evil.example.com"},
    )
    assert r_rogue.status_code == 403

    r_local = client.post("/api/auth/device/login", json={"token": ""})
    assert r_local.status_code == 200
    assert r_local.json()["success"] is True

    r_logout = client.post("/api/auth/device/logout")
    assert r_logout.status_code == 200

    r_no_token = client.post(
        "/api/auth/device/login",
        json={"token": "some-token"},
        headers={"X-Forwarded-For": "203.0.113.195"}
    )
    assert r_no_token.status_code == 403
