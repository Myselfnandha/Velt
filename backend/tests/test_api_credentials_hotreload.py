import os

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.config as app_config
import app.routes.settings as settings_route
import app.services.rust_bridge as rust_bridge_mod
import app.telegram.client_manager as client_manager_mod
import app.telegram.link_service as link_service_mod
import app.telegram_client as telegram_client_mod
from app.auth import verify_admin_auth


def _make_client():
    test_app = FastAPI()
    test_app.include_router(settings_route.router)
    test_app.dependency_overrides[verify_admin_auth] = lambda: True
    return TestClient(test_app)


def test_post_settings_hot_reloads_telegram_api_credentials(monkeypatch):
    saved_env = {}
    saved_db = {}

    monkeypatch.setattr(settings_route, "save_env_dict", lambda updates: saved_env.update(updates))
    monkeypatch.setattr(settings_route, "get_env_dict", lambda: dict(saved_env))

    import app.services.app_settings_store as store_mod
    import app.services.sniffer_service as sniffer_mod

    monkeypatch.setattr(store_mod, "set_many_settings", lambda updates: saved_db.update(updates))
    monkeypatch.setattr(store_mod, "get_all_settings", lambda: dict(saved_db))
    monkeypatch.setattr(sniffer_mod.sniffer_service, "reload_config", lambda: None)

    orig_env = {k: os.environ.get(k) for k in ("TG_API_ID", "API_ID", "TG_API_HASH", "API_HASH")}
    orig_cfg_id, orig_cfg_hash = app_config.API_ID, app_config.API_HASH
    orig_tc_id, orig_tc_hash = telegram_client_mod.API_ID, telegram_client_mod.API_HASH
    orig_rb_id = rust_bridge_mod.API_ID
    orig_ls_id, orig_ls_hash = link_service_mod.API_ID, link_service_mod.API_HASH
    orig_cm_id, orig_cm_hash = client_manager_mod.API_ID, client_manager_mod.API_HASH

    try:
        app_config.reload_telegram_api_credentials(api_id=0, api_hash="")
        assert app_config.API_ID == 0
        assert app_config.API_HASH == ""
        assert telegram_client_mod.API_ID == 0
        assert telegram_client_mod.API_HASH == ""

        client = _make_client()
        new_hash = "0123456789abcdef0123456789abcdef"
        resp = client.post(
            "/api/settings",
            json={"settings": {"TG_API_ID": "1234567", "TG_API_HASH": new_hash}},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True

        # env, config, and all already-imported consumer modules must update immediately
        assert os.environ["TG_API_ID"] == "1234567"
        assert os.environ["API_ID"] == "1234567"
        assert os.environ["TG_API_HASH"] == new_hash
        assert os.environ["API_HASH"] == new_hash
        assert app_config.API_ID == 1234567
        assert app_config.API_HASH == new_hash
        assert telegram_client_mod.API_ID == 1234567
        assert telegram_client_mod.API_HASH == new_hash
        assert rust_bridge_mod.API_ID == 1234567
        assert link_service_mod.API_ID == 1234567
        assert link_service_mod.API_HASH == new_hash
        assert client_manager_mod.API_ID == 1234567
        assert client_manager_mod.API_HASH == new_hash

        # masked hash placeholder must not overwrite live API_HASH
        resp2 = client.post(
            "/api/settings",
            json={"settings": {"TG_API_ID": "7654321", "TG_API_HASH": "01••••••ef"}},
        )
        assert resp2.status_code == 200
        assert app_config.API_ID == 7654321
        assert app_config.API_HASH == new_hash
        assert telegram_client_mod.API_ID == 7654321
        assert telegram_client_mod.API_HASH == new_hash

        # GET /api/settings reflects updated state without restart
        get_resp = client.get("/api/settings")
        assert get_resp.status_code == 200
        data = get_resp.json()
        assert data["TG_API_ID"] == "7654321"
        assert data["TG_API_HASH"] == "01••••••ef"
    finally:
        for k, v in orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        app_config.API_ID = orig_cfg_id
        app_config.API_HASH = orig_cfg_hash
        telegram_client_mod.API_ID = orig_tc_id
        telegram_client_mod.API_HASH = orig_tc_hash
        rust_bridge_mod.API_ID = orig_rb_id
        link_service_mod.API_ID = orig_ls_id
        link_service_mod.API_HASH = orig_ls_hash
        client_manager_mod.API_ID = orig_cm_id
        client_manager_mod.API_HASH = orig_cm_hash


@pytest.mark.parametrize("alias_id,alias_hash", [("API_ID", "API_HASH")])
def test_post_settings_alias_keys_mirror_and_hot_reload(monkeypatch, alias_id, alias_hash):
    saved_env = {}
    saved_db = {}

    monkeypatch.setattr(settings_route, "save_env_dict", lambda updates: saved_env.update(updates))
    monkeypatch.setattr(settings_route, "get_env_dict", lambda: dict(saved_env))

    import app.services.app_settings_store as store_mod
    import app.services.sniffer_service as sniffer_mod

    monkeypatch.setattr(store_mod, "set_many_settings", lambda updates: saved_db.update(updates))
    monkeypatch.setattr(store_mod, "get_all_settings", lambda: dict(saved_db))
    monkeypatch.setattr(sniffer_mod.sniffer_service, "reload_config", lambda: None)

    orig_cfg_id, orig_cfg_hash = app_config.API_ID, app_config.API_HASH
    orig_tc_id, orig_tc_hash = telegram_client_mod.API_ID, telegram_client_mod.API_HASH
    orig_rb_id = rust_bridge_mod.API_ID
    orig_ls_id, orig_ls_hash = link_service_mod.API_ID, link_service_mod.API_HASH
    orig_cm_id, orig_cm_hash = client_manager_mod.API_ID, client_manager_mod.API_HASH
    orig_env = {k: os.environ.get(k) for k in ("TG_API_ID", "API_ID", "TG_API_HASH", "API_HASH")}

    try:
        client = _make_client()
        val_hash = "abcdef0123456789abcdef0123456789"
        resp = client.post(
            "/api/settings",
            json={"settings": {alias_id: "987654", alias_hash: val_hash}},
        )
        assert resp.status_code == 200
        assert app_config.API_ID == 987654
        assert app_config.API_HASH == val_hash
        assert telegram_client_mod.API_ID == 987654
        assert telegram_client_mod.API_HASH == val_hash
        assert saved_db["TG_API_ID"] == "987654"
        assert saved_db["TG_API_HASH"] == val_hash
    finally:
        for k, v in orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        app_config.API_ID = orig_cfg_id
        app_config.API_HASH = orig_cfg_hash
        telegram_client_mod.API_ID = orig_tc_id
        telegram_client_mod.API_HASH = orig_tc_hash
        rust_bridge_mod.API_ID = orig_rb_id
        link_service_mod.API_ID = orig_ls_id
        link_service_mod.API_HASH = orig_ls_hash
        client_manager_mod.API_ID = orig_cm_id
        client_manager_mod.API_HASH = orig_cm_hash
