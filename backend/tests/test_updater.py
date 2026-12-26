"""Unit tests for GitHub auto-update check and platform-aware installer."""

import hashlib
import io
import json
import os
import tarfile
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import config
from app.routes.system import router as system_router
from app.services import updater


SAMPLE_ASSETS = [
    {"name": "TPotG-1.2.0-linux-amd64.AppImage", "browser_download_url": "https://example.com/TPotG-1.2.0-linux-amd64.AppImage", "size": 100},
    {"name": "TPotG-1.2.0-linux-amd64.deb", "browser_download_url": "https://example.com/TPotG-1.2.0-linux-amd64.deb", "size": 100},
    {"name": "TPotG-1.2.0-linux-arm64.deb", "browser_download_url": "https://example.com/TPotG-1.2.0-linux-arm64.deb", "size": 100},
    {"name": "TPotG-1.2.0-linux-amd64-portable.tar.gz", "browser_download_url": "https://example.com/TPotG-1.2.0-linux-amd64-portable.tar.gz", "size": 100},
    {"name": "TPotG-1.2.0-win-amd64-setup.exe", "browser_download_url": "https://example.com/TPotG-1.2.0-win-amd64-setup.exe", "size": 100},
    {"name": "TPotG-1.2.0-win-amd64-portable.zip", "browser_download_url": "https://example.com/TPotG-1.2.0-win-amd64-portable.zip", "size": 100},
    {"name": "TPotG-1.2.0-macos-arm64.dmg", "browser_download_url": "https://example.com/TPotG-1.2.0-macos-arm64.dmg", "size": 100},
    {"name": "TPotG-1.2.0-macos-amd64.dmg", "browser_download_url": "https://example.com/TPotG-1.2.0-macos-amd64.dmg", "size": 100},
    {"name": "SHA256SUMS.txt", "browser_download_url": "https://example.com/SHA256SUMS.txt", "size": 50},
]


@pytest.fixture(autouse=True)
def _reset_updater_cache():
    updater.clear_update_cache()
    updater.clear_pending_restart()
    yield
    updater.clear_update_cache()
    updater.clear_pending_restart()


def test_config_defaults():
    assert config.GITHUB_REPO == "Myselfnandha/TPot.G"
    assert isinstance(config.APP_VERSION, str) and len(config.APP_VERSION) > 0


@pytest.mark.parametrize(
    ("latest", "current", "expected"),
    [
        ("v1.2.0", "1.1.0", True),
        ("1.10.0", "1.2.0", True),
        ("1.1.0", "1.1.0", False),
        ("v1.1.0", "1.1.0", False),
        ("1.0.9", "1.1.0", False),
        ("1.2.0-beta.1", "1.2.0", False),
        ("1.2.0", "1.2.0-beta.1", True),
        ("1.2.0-beta.2", "1.2.0-beta.1", True),
    ],
)
def test_semver_comparison(latest, current, expected):
    assert updater.is_newer_version(latest, current) is expected


def test_select_asset_linux_appimage():
    asset, sums_url = updater.select_asset(
        SAMPLE_ASSETS, "linux", "amd64", is_appimage=True, has_dpkg=True, in_docker=False
    )
    assert asset["name"] == "TPotG-1.2.0-linux-amd64.AppImage"
    assert sums_url == "https://example.com/SHA256SUMS.txt"


def test_select_asset_linux_deb_and_arm64():
    asset_amd64, _ = updater.select_asset(
        SAMPLE_ASSETS, "linux", "amd64", is_appimage=False, has_dpkg=True, in_docker=False
    )
    asset_arm64, _ = updater.select_asset(
        SAMPLE_ASSETS, "linux", "arm64", is_appimage=False, has_dpkg=True, in_docker=False
    )
    assert asset_amd64["name"] == "TPotG-1.2.0-linux-amd64.deb"
    assert asset_arm64["name"] == "TPotG-1.2.0-linux-arm64.deb"


def test_select_asset_linux_portable_fallback():
    asset, _ = updater.select_asset(
        SAMPLE_ASSETS, "linux", "amd64", is_appimage=False, has_dpkg=False, in_docker=False
    )
    assert asset["name"] == "TPotG-1.2.0-linux-amd64-portable.tar.gz"


def test_select_asset_windows():
    asset, _ = updater.select_asset(SAMPLE_ASSETS, "windows", "amd64", in_docker=False)
    assert asset["name"] == "TPotG-1.2.0-win-amd64-setup.exe"

    portable_only = [a for a in SAMPLE_ASSETS if not a["name"].endswith(".exe")]
    asset_zip, _ = updater.select_asset(portable_only, "windows", "amd64", in_docker=False)
    assert asset_zip["name"] == "TPotG-1.2.0-win-amd64-portable.zip"


def test_select_asset_macos():
    asset_arm, _ = updater.select_asset(SAMPLE_ASSETS, "darwin", "arm64", in_docker=False)
    asset_x64, _ = updater.select_asset(SAMPLE_ASSETS, "darwin", "amd64", in_docker=False)
    assert asset_arm["name"] == "TPotG-1.2.0-macos-arm64.dmg"
    assert asset_x64["name"] == "TPotG-1.2.0-macos-amd64.dmg"


def test_select_asset_docker():
    asset, sums_url = updater.select_asset(SAMPLE_ASSETS, "linux", "amd64", in_docker=True)
    assert asset is None
    assert sums_url == "https://example.com/SHA256SUMS.txt"


@pytest.mark.asyncio
async def test_check_for_update_and_ttl_cache(monkeypatch):
    monkeypatch.setattr(config, "APP_VERSION", "1.1.0")
    monkeypatch.setattr(updater, "is_docker", lambda: False)
    monkeypatch.setattr(updater, "detect_platform", lambda: "linux")
    monkeypatch.setattr(updater, "detect_arch", lambda: "amd64")

    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "tag_name": "v1.2.0",
        "name": "v1.2.0",
        "body": "Release notes",
        "html_url": "https://github.com/Myselfnandha/TPot.G/releases/tag/v1.2.0",
        "published_at": "2026-12-01T00:00:00Z",
        "assets": SAMPLE_ASSETS,
    }
    mock_resp.raise_for_status = MagicMock()

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)

    with patch("app.services.updater.httpx.AsyncClient", return_value=mock_client):
        res_default = await updater.check_for_update(force=False)
        assert res_default["update_available"] is False

        res1 = await updater.check_for_update(force=False, include_minor=True)
        res2 = await updater.check_for_update(force=False, include_minor=True)
        assert mock_client.get.call_count == 2
        assert res1["update_available"] is True
        assert res1["latest_version"] == "1.2.0"
        assert res2["latest_version"] == "1.2.0"

        await updater.check_for_update(force=True, include_minor=True)
        assert mock_client.get.call_count == 3


def test_release_channel_eligibility():
    assert updater.is_release_eligible("v2.0.0", "1.1.0", is_prerelease=False, include_minor=False, include_beta=False) is True
    assert updater.is_release_eligible("v1.2.0", "1.1.0", is_prerelease=False, include_minor=False, include_beta=False) is False
    assert updater.is_release_eligible("v1.2.0", "1.1.0", is_prerelease=False, include_minor=True, include_beta=False) is True
    assert updater.is_release_eligible("v2.0.0-beta.1", "1.1.0", is_prerelease=True, include_minor=False, include_beta=False) is False
    assert updater.is_release_eligible("v2.0.0-beta.1", "1.1.0", is_prerelease=True, include_minor=False, include_beta=True) is False


@pytest.mark.asyncio
async def test_install_update_docker_manual(monkeypatch):
    monkeypatch.setattr(updater, "is_docker", lambda: True)
    res = await updater.install_update()
    assert res["status"] == "docker_manual"
    assert "docker pull ghcr.io/myselfnandha/tpot.g:latest && docker compose up -d" in res["message"]


def _make_download_client(payload: bytes, sums_text: str):
    class _FakeStreamResp:
        def raise_for_status(self):
            pass

        async def aiter_bytes(self, chunk_size=65536):
            yield payload

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    sums_resp = MagicMock()
    sums_resp.text = sums_text
    sums_resp.raise_for_status = MagicMock()

    client = MagicMock()
    client.stream = MagicMock(return_value=_FakeStreamResp())
    client.get = AsyncMock(return_value=sums_resp)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    return client


@pytest.mark.asyncio
async def test_install_update_sha256_mismatch_fails_closed(monkeypatch, tmp_path):
    monkeypatch.setattr(updater, "is_docker", lambda: False)
    monkeypatch.setattr(tempfile, "mkdtemp", lambda prefix="": str(tmp_path))

    check_payload = {
        "current_version": "1.1.0",
        "latest_version": "1.2.0",
        "update_available": True,
        "platform": "linux",
        "arch": "amd64",
        "is_docker": False,
        "asset": {"name": "TPotG-1.2.0-linux-amd64.deb", "url": "https://example.com/app.deb", "size": 10},
        "sha256sums_url": "https://example.com/SHA256SUMS.txt",
    }
    monkeypatch.setattr(updater, "check_for_update", AsyncMock(return_value=check_payload))

    client = _make_download_client(b"corrupted-deb-bytes", "deadbeef  TPotG-1.2.0-linux-amd64.deb\n")
    with patch("app.services.updater.httpx.AsyncClient", return_value=client):
        with pytest.raises(ValueError, match="SHA256 verification failed"):
            await updater.install_update()

    assert not (tmp_path / "TPotG-1.2.0-linux-amd64.deb").exists()


@pytest.mark.asyncio
async def test_install_update_linux_deb_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr(updater, "is_docker", lambda: False)
    monkeypatch.setattr(tempfile, "mkdtemp", lambda prefix="": str(tmp_path))

    payload = b"valid-deb-bytes"
    digest = hashlib.sha256(payload).hexdigest()
    sums_text = f"{digest}  TPotG-1.2.0-linux-amd64.deb\n"

    check_payload = {
        "current_version": "1.1.0",
        "latest_version": "1.2.0",
        "update_available": True,
        "platform": "linux",
        "arch": "amd64",
        "is_docker": False,
        "asset": {"name": "TPotG-1.2.0-linux-amd64.deb", "url": "https://example.com/app.deb", "size": len(payload)},
        "sha256sums_url": "https://example.com/SHA256SUMS.txt",
    }
    monkeypatch.setattr(updater, "check_for_update", AsyncMock(return_value=check_payload))

    client = _make_download_client(payload, sums_text)
    failed_proc = MagicMock(returncode=1)
    with patch("app.services.updater.httpx.AsyncClient", return_value=client), \
         patch("app.services.updater.subprocess.run", return_value=failed_proc):
        res = await updater.install_update()

    assert res["status"] == "downloaded_only"
    assert "sudo dpkg -i" in res["command"]
    assert Path(res["path"]).exists()


@pytest.mark.asyncio
async def test_install_update_linux_appimage_atomic_replace(monkeypatch, tmp_path):
    monkeypatch.setattr(updater, "is_docker", lambda: False)
    dl_dir = tmp_path / "dl"
    dl_dir.mkdir()
    monkeypatch.setattr(tempfile, "mkdtemp", lambda prefix="": str(dl_dir))

    current_appimage = tmp_path / "TPotG.AppImage"
    current_appimage.write_bytes(b"old-appimage")
    monkeypatch.setenv("APPIMAGE", str(current_appimage))

    new_bytes = b"new-appimage-binary"
    digest = hashlib.sha256(new_bytes).hexdigest()
    check_payload = {
        "current_version": "1.1.0",
        "latest_version": "1.2.0",
        "update_available": True,
        "platform": "linux",
        "arch": "amd64",
        "is_docker": False,
        "asset": {"name": "TPotG-1.2.0-linux-amd64.AppImage", "url": "https://example.com/app.AppImage", "size": len(new_bytes)},
        "sha256sums_url": "https://example.com/SHA256SUMS.txt",
    }
    monkeypatch.setattr(updater, "check_for_update", AsyncMock(return_value=check_payload))

    client = _make_download_client(new_bytes, f"{digest}  TPotG-1.2.0-linux-amd64.AppImage\n")
    with patch("app.services.updater.httpx.AsyncClient", return_value=client):
        res = await updater.install_update()

    assert res["status"] == "installed"
    assert current_appimage.read_bytes() == new_bytes
    assert os.access(current_appimage, os.X_OK)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("plat", "asset_name", "expected_cmd_prefix"),
    [
        ("windows", "TPotG-1.2.0-win-amd64-setup.exe", "/SILENT"),
        ("darwin", "TPotG-1.2.0-macos-arm64.dmg", "open"),
    ],
)
async def test_install_update_windows_and_macos(monkeypatch, tmp_path, plat, asset_name, expected_cmd_prefix):
    monkeypatch.setattr(updater, "is_docker", lambda: False)
    monkeypatch.setattr(tempfile, "mkdtemp", lambda prefix="": str(tmp_path))

    payload = b"installer-bytes"
    digest = hashlib.sha256(payload).hexdigest()
    check_payload = {
        "current_version": "1.1.0",
        "latest_version": "1.2.0",
        "update_available": True,
        "platform": plat,
        "arch": "amd64",
        "is_docker": False,
        "asset": {"name": asset_name, "url": f"https://example.com/{asset_name}", "size": len(payload)},
        "sha256sums_url": "https://example.com/SHA256SUMS.txt",
    }
    monkeypatch.setattr(updater, "check_for_update", AsyncMock(return_value=check_payload))

    client = _make_download_client(payload, f"{digest}  {asset_name}\n")
    with patch("app.services.updater.httpx.AsyncClient", return_value=client), \
         patch("app.services.updater.subprocess.Popen") as mock_popen:
        res = await updater.install_update()

    assert res["status"] == "installing"
    args = mock_popen.call_args[0][0]
    assert expected_cmd_prefix in args


def test_system_update_routes(monkeypatch):
    app = FastAPI()
    app.include_router(system_router)

    from app.auth import verify_auth, verify_admin_auth
    app.dependency_overrides[verify_auth] = lambda: {"is_admin": True}
    app.dependency_overrides[verify_admin_auth] = lambda: {"is_admin": True}

    monkeypatch.setattr(
        updater,
        "check_for_update",
        AsyncMock(return_value={"current_version": "1.1.0", "latest_version": "1.2.0", "update_available": True}),
    )
    monkeypatch.setattr(
        updater,
        "install_update",
        AsyncMock(return_value={"status": "docker_manual", "message": "Run: docker pull ghcr.io/myselfnandha/tpot.g:latest && docker compose up -d"}),
    )

    client = TestClient(app)
    r1 = client.get("/api/system/update/check?force=true")
    assert r1.status_code == 200
    assert r1.json()["update_available"] is True

    r2 = client.post("/api/system/update/install")
    assert r2.status_code == 200
    assert r2.json()["status"] == "docker_manual"


def test_detect_install_method_non_debian_linux(monkeypatch):
    monkeypatch.setattr(updater, "_is_debian_like_linux", lambda: False)
    monkeypatch.setattr(updater, "_is_source_git_checkout", lambda: False)
    monkeypatch.delenv("APPIMAGE", raising=False)
    monkeypatch.delenv("TPOTG_INSTALL_MANIFEST", raising=False)
    assert updater.detect_install_method("linux", in_docker=False) == "portable"


# unknown install methods must stay notify-only so we never overwrite a custom setup
@pytest.mark.asyncio
async def test_check_for_update_unknown_install_disables_auto_install(monkeypatch):
    monkeypatch.setattr(config, "APP_VERSION", "1.1.0")
    monkeypatch.setattr(updater, "is_docker", lambda: False)
    monkeypatch.setattr(updater, "detect_platform", lambda: "linux")
    monkeypatch.setattr(updater, "detect_arch", lambda: "amd64")
    monkeypatch.setattr(updater, "_is_debian_like_linux", lambda: False)
    monkeypatch.setattr(updater, "_is_source_git_checkout", lambda: False)
    monkeypatch.delenv("APPIMAGE", raising=False)

    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "tag_name": "v1.2.0",
        "name": "v1.2.0",
        "body": "**Full Changelog**: https://github.com/Myselfnandha/TPot.G/compare/v1.1.0...v1.2.0",
        "html_url": "https://github.com/Myselfnandha/TPot.G/releases/tag/v1.2.0",
        "published_at": "2026-12-01T00:00:00Z",
        "assets": SAMPLE_ASSETS,
    }
    mock_resp.raise_for_status = MagicMock()

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)

    with patch("app.services.updater.httpx.AsyncClient", return_value=mock_client):
        res = await updater.check_for_update(force=True)
    assert res["install_method"] == "portable"
    assert res["can_auto_install"] is True

    deb_only_assets = [a for a in SAMPLE_ASSETS if a["name"].endswith(".deb")]
    mock_resp.json.return_value["assets"] = deb_only_assets
    updater.clear_update_cache()
    with patch("app.services.updater.httpx.AsyncClient", return_value=mock_client):
        res_deb = await updater.check_for_update(force=True)
    assert res_deb["install_method"] == "portable"
    assert res_deb["asset"] is None
    assert res_deb["can_auto_install"] is False


@pytest.mark.asyncio
async def test_check_for_update_debian_portable_fallback_enables_auto_install(monkeypatch):
    monkeypatch.setattr(config, "APP_VERSION", "1.1.0")
    monkeypatch.setattr(updater, "is_docker", lambda: False)
    monkeypatch.setattr(updater, "detect_platform", lambda: "linux")
    monkeypatch.setattr(updater, "detect_arch", lambda: "amd64")
    monkeypatch.setattr(updater, "_is_debian_like_linux", lambda: True)
    monkeypatch.setattr(updater, "_is_source_git_checkout", lambda: False)
    monkeypatch.setattr(updater.shutil, "which", lambda cmd: "/usr/bin/dpkg" if cmd == "dpkg" else None)
    monkeypatch.delenv("APPIMAGE", raising=False)

    portable_assets = [a for a in SAMPLE_ASSETS if a["name"].endswith("-portable.tar.gz")]
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "tag_name": "v1.2.0",
        "name": "v1.2.0",
        "body": "",
        "html_url": "https://github.com/Myselfnandha/TPot.G/releases/tag/v1.2.0",
        "published_at": "2026-12-01T00:00:00Z",
        "assets": portable_assets,
    }
    mock_resp.raise_for_status = MagicMock()

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)

    updater.clear_update_cache()
    with patch("app.services.updater.httpx.AsyncClient", return_value=mock_client):
        res = await updater.check_for_update(force=True)
    assert res["install_method"] == "portable"
    assert res["can_auto_install"] is True
    assert res["asset"]["url"].endswith("-portable.tar.gz")


def test_playback_diagnostics_summary_and_route(monkeypatch):
    from app.services.playback_diagnostics import PlaybackDiagnosticsRecorder

    rec = PlaybackDiagnosticsRecorder()
    rec.record("-100123", 42, "play_clicked", player="vlc", filename="movie.mkv")
    rec.record("-100123", 42, "first_http_request")
    rec.record("-100123", 42, "first_response_byte", source="telegram", accounts_serving=2)
    rec.record("-100123", 42, "seek_request", range_start=1048576)
    rec.record("-100123", 42, "seek_first_byte", source="cache", range_start=1048576)
    rec.record("-100123", 42, "playback_resumed", player="vlc")

    summary = rec.get_last_playback_summary()
    assert summary is not None
    assert summary["player"] == "vlc"
    assert summary["filename"] == "movie.mkv"
    assert summary["first_source"] == "telegram"
    assert summary["seek_source"] == "cache"
    assert summary["accounts_serving"] == 2
    assert summary["player_telemetry_confirmed"] is True
    assert summary["play_to_first_request_ms"] is not None
    assert summary["first_request_to_first_byte_ms"] is not None
    assert summary["seek_to_first_byte_ms"] is not None
    assert summary["first_byte_to_resumed_ms"] is not None

    app = FastAPI()
    app.include_router(system_router)
    from app.auth import verify_auth
    app.dependency_overrides[verify_auth] = lambda: {"is_admin": True}
    monkeypatch.setattr("app.services.playback_diagnostics.playback_diagnostics", rec)
    client = TestClient(app)
    resp = client.get("/api/system/playback-diagnostics")
    assert resp.status_code == 200
    body = resp.json()
    assert body["last_playback"]["filename"] == "movie.mkv"


def test_read_install_manifest_and_detect_fallback(monkeypatch, tmp_path):
    manifest_file = tmp_path / "install.json"
    manifest_file.write_text(json.dumps({"method": "Windows_Portable"}), encoding="utf-8")
    monkeypatch.setenv("TPOTG_INSTALL_MANIFEST", str(manifest_file))

    parsed = updater.read_install_manifest()
    assert parsed is not None
    assert parsed["method"] == "windows_portable"
    assert updater.detect_install_method("windows", in_docker=False) == "windows_portable"
    assert updater.detect_install_method("linux", in_docker=True) == "docker"

    manifest_file.write_text("{not valid json", encoding="utf-8")
    monkeypatch.setattr(updater, "_is_debian_like_linux", lambda: False)
    monkeypatch.setattr(updater, "_is_source_git_checkout", lambda: False)
    monkeypatch.delenv("APPIMAGE", raising=False)
    monkeypatch.delenv("TPOTG_PORTABLE_DIR", raising=False)
    assert updater.read_install_manifest() is None
    assert updater.detect_install_method("linux", in_docker=False) == "portable"

    manifest_file.write_text(json.dumps({"method": "unknown_pkg"}), encoding="utf-8")
    assert updater.read_install_manifest() is None
    assert updater.detect_install_method("windows", in_docker=False) == "windows_installer"

    monkeypatch.setenv("TPOTG_INSTALL_MANIFEST", str(tmp_path / "does_not_exist.json"))
    assert updater.read_install_manifest() is None
    assert updater.detect_install_method("darwin", in_docker=False) == "macos_dmg"


def test_select_asset_respects_windows_portable_manifest():
    asset, sums_url = updater.select_asset(
        SAMPLE_ASSETS,
        "windows",
        "amd64",
        in_docker=False,
        install_method="windows_portable",
    )
    assert asset["name"] == "TPotG-1.2.0-win-amd64-portable.zip"
    assert sums_url == "https://example.com/SHA256SUMS.txt"


@pytest.mark.asyncio
async def test_check_for_update_uses_manifest_for_windows_portable(monkeypatch, tmp_path):
    manifest_file = tmp_path / "install.json"
    manifest_file.write_text(json.dumps({"method": "windows_portable"}), encoding="utf-8")
    monkeypatch.setenv("TPOTG_INSTALL_MANIFEST", str(manifest_file))
    monkeypatch.setattr(config, "APP_VERSION", "1.1.0")
    monkeypatch.setattr(updater, "is_docker", lambda: False)
    monkeypatch.setattr(updater, "detect_platform", lambda: "windows")
    monkeypatch.setattr(updater, "detect_arch", lambda: "amd64")

    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "tag_name": "v2.0.0",
        "name": "v2.0.0",
        "body": "Major release",
        "html_url": "https://github.com/Myselfnandha/TPot.G/releases/tag/v2.0.0",
        "published_at": "2026-12-01T00:00:00Z",
        "assets": SAMPLE_ASSETS,
    }
    mock_resp.raise_for_status = MagicMock()

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)

    with patch("app.services.updater.httpx.AsyncClient", return_value=mock_client):
        res = await updater.check_for_update(force=True)

    assert res["install_method"] == "windows_portable"
    assert res["install_method_source"] == "manifest"
    assert res["can_auto_install"] is True
    assert res["asset"]["name"].endswith("-portable.zip")


def _build_zip_bytes(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()


def _build_tar_gz_bytes(entries):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, data in entries:
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


@pytest.mark.asyncio
async def test_install_update_windows_portable_zip_stages_helper(monkeypatch, tmp_path):
    dl_dir = tmp_path / "dl"
    target_dir = tmp_path / "app_portable"
    dl_dir.mkdir()
    target_dir.mkdir()
    monkeypatch.setattr(updater, "is_docker", lambda: False)
    monkeypatch.setattr(tempfile, "mkdtemp", lambda prefix="": str(dl_dir))
    monkeypatch.setenv("TPOTG_PORTABLE_DIR", str(target_dir))

    payload = _build_zip_bytes([("bin/tpotg.exe", b"new-binary"), ("README.txt", b"hello")])
    digest = hashlib.sha256(payload).hexdigest()
    asset_name = "TPotG-1.2.0-win-amd64-portable.zip"
    check_payload = {
        "current_version": "1.1.0",
        "latest_version": "1.2.0",
        "update_available": True,
        "platform": "windows",
        "arch": "amd64",
        "is_docker": False,
        "asset": {"name": asset_name, "url": f"https://example.com/{asset_name}", "size": len(payload)},
        "sha256sums_url": "https://example.com/SHA256SUMS.txt",
    }
    monkeypatch.setattr(updater, "check_for_update", AsyncMock(return_value=check_payload))

    client = _make_download_client(payload, f"{digest}  {asset_name}\n")
    with patch("app.services.updater.httpx.AsyncClient", return_value=client):
        res = await updater.install_update()

    assert res["status"] == "installed"
    assert res["restart_required"] is True
    assert res["can_restart_now"] is True
    assert res["helper_status"] == "staged"
    helper_path = Path(res["helper_script"])
    assert helper_path.exists()
    assert helper_path.name == "apply_update.cmd"
    assert (Path(res["extract_dir"]) / "bin" / "tpotg.exe").read_bytes() == b"new-binary"
    assert updater.get_pending_restart()["helper_script"] == str(helper_path)


def test_safe_extract_zip_and_tar_reject_path_traversal(tmp_path):
    bad_zip = tmp_path / "bad.zip"
    bad_zip.write_bytes(_build_zip_bytes([("../evil.txt", b"boom")]))
    with pytest.raises(ValueError, match="Unsafe archive entry path"):
        updater._safe_extract_zip(bad_zip, tmp_path / "out_zip")

    bad_tar = tmp_path / "bad.tar.gz"
    bad_tar.write_bytes(_build_tar_gz_bytes([("../evil.txt", b"boom")]))
    with pytest.raises(ValueError, match="Unsafe archive entry path"):
        updater._safe_extract_tar_gz(bad_tar, tmp_path / "out_tar")


@pytest.mark.asyncio
async def test_install_update_macos_dmg_is_manual_no_restart(monkeypatch, tmp_path):
    monkeypatch.setattr(updater, "is_docker", lambda: False)
    monkeypatch.setattr(tempfile, "mkdtemp", lambda prefix="": str(tmp_path))

    payload = b"dmg-bytes"
    digest = hashlib.sha256(payload).hexdigest()
    asset_name = "TPotG-1.2.0-macos-arm64.dmg"
    check_payload = {
        "current_version": "1.1.0",
        "latest_version": "1.2.0",
        "update_available": True,
        "platform": "darwin",
        "arch": "arm64",
        "is_docker": False,
        "asset": {"name": asset_name, "url": f"https://example.com/{asset_name}", "size": len(payload)},
        "sha256sums_url": "https://example.com/SHA256SUMS.txt",
    }
    monkeypatch.setattr(updater, "check_for_update", AsyncMock(return_value=check_payload))

    client = _make_download_client(payload, f"{digest}  {asset_name}\n")
    with patch("app.services.updater.httpx.AsyncClient", return_value=client), \
         patch("app.services.updater.subprocess.Popen") as mock_popen:
        res = await updater.install_update()

    assert res["status"] == "installing"
    assert res["restart_required"] is False
    assert res["can_restart_now"] is False
    assert res["helper_status"] == "manual"
    assert mock_popen.call_args[0][0][0] == "open"


@pytest.mark.asyncio
async def test_install_update_linux_portable_tar_gz_stages_helper(monkeypatch, tmp_path):
    dl_dir = tmp_path / "dl"
    target_dir = tmp_path / "app_portable"
    dl_dir.mkdir()
    target_dir.mkdir()
    monkeypatch.setattr(updater, "is_docker", lambda: False)
    monkeypatch.setattr(tempfile, "mkdtemp", lambda prefix="": str(dl_dir))
    monkeypatch.setenv("TPOTG_PORTABLE_DIR", str(target_dir))

    payload = _build_tar_gz_bytes([("tpotg", b"new-linux-bin")])
    digest = hashlib.sha256(payload).hexdigest()
    asset_name = "TPotG-1.2.0-linux-amd64-portable.tar.gz"
    check_payload = {
        "current_version": "1.1.0",
        "latest_version": "1.2.0",
        "update_available": True,
        "platform": "linux",
        "arch": "amd64",
        "is_docker": False,
        "asset": {"name": asset_name, "url": f"https://example.com/{asset_name}", "size": len(payload)},
        "sha256sums_url": "https://example.com/SHA256SUMS.txt",
    }
    monkeypatch.setattr(updater, "check_for_update", AsyncMock(return_value=check_payload))

    client = _make_download_client(payload, f"{digest}  {asset_name}\n")
    with patch("app.services.updater.httpx.AsyncClient", return_value=client):
        res = await updater.install_update()

    assert res["status"] == "installed"
    assert res["restart_required"] is True
    assert res["can_restart_now"] is True
    assert res["helper_status"] == "staged"
    helper_path = Path(res["helper_script"])
    assert helper_path.exists()
    assert os.access(helper_path, os.X_OK)


def test_trigger_restart_with_staged_helper_and_docker(monkeypatch, tmp_path):
    monkeypatch.setattr(updater, "is_docker", lambda: True)
    res_docker = updater.trigger_restart()
    assert res_docker["status"] == "docker_manual"
    assert res_docker["restarting"] is False

    monkeypatch.setattr(updater, "is_docker", lambda: False)
    monkeypatch.setattr(updater, "detect_platform", lambda: "linux")
    helper = tmp_path / "apply_update.sh"
    helper.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    updater.set_pending_restart({"helper_script": str(helper), "relaunch_cmd": ["/app/tpotg"]})

    exited = {"called": False}
    with patch("app.services.updater._spawn_detached") as mock_spawn:
        res = updater.trigger_restart(exit_fn=lambda: exited.__setitem__("called", True))

    assert res["status"] == "restarting"
    assert res["restarting"] is True
    assert res["helper_status"] == "launched"
    assert exited["called"] is True
    spawned_cmd = mock_spawn.call_args[0][0]
    assert spawned_cmd[0] == "sh"
    assert spawned_cmd[1] == str(helper)
    assert updater.get_pending_restart() == {}


def test_system_update_restart_route(monkeypatch):
    app = FastAPI()
    app.include_router(system_router)
    from app.auth import verify_admin_auth
    app.dependency_overrides[verify_admin_auth] = lambda: {"is_admin": True}

    monkeypatch.setattr(
        updater,
        "trigger_restart",
        MagicMock(return_value={"status": "restarting", "restarting": True, "helper_status": "launched"}),
    )

    client = TestClient(app)
    resp = client.post("/api/system/update/restart")
    assert resp.status_code == 200
    assert resp.json()["restarting"] is True
    assert resp.json()["status"] == "restarting"


def test_detect_install_method_source_git_priority(monkeypatch):
    monkeypatch.setattr(updater, "_is_source_git_checkout", lambda: True)
    monkeypatch.delenv("APPIMAGE", raising=False)
    monkeypatch.delenv("TPOTG_INSTALL_MANIFEST", raising=False)
    assert updater.detect_install_method("linux", in_docker=False) == "source_git"
    assert updater.detect_install_method("windows", in_docker=False) == "source_git"
    assert updater.detect_install_method("darwin", in_docker=False) == "source_git"
    assert updater.detect_install_method("linux", in_docker=True) == "docker"
    assert updater.detect_install_method("linux", is_appimage=True, in_docker=False) == "appimage"


@pytest.mark.asyncio
async def test_check_for_update_source_git_enables_auto_install(monkeypatch):
    monkeypatch.setattr(config, "APP_VERSION", "1.0.0")
    monkeypatch.setattr(updater, "is_docker", lambda: False)
    monkeypatch.setattr(updater, "detect_platform", lambda: "linux")
    monkeypatch.setattr(updater, "detect_arch", lambda: "amd64")
    monkeypatch.setattr(updater, "_is_source_git_checkout", lambda: True)
    monkeypatch.delenv("APPIMAGE", raising=False)
    monkeypatch.delenv("TPOTG_INSTALL_MANIFEST", raising=False)

    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "tag_name": "v2.0.0",
        "name": "v2.0.0",
        "body": "Major update",
        "html_url": "https://github.com/Myselfnandha/TPot.G/releases/tag/v2.0.0",
        "published_at": "2026-12-20T00:00:00Z",
        "assets": [],
    }
    mock_resp.raise_for_status = MagicMock()

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)

    with patch("app.services.updater.httpx.AsyncClient", return_value=mock_client):
        res = await updater.check_for_update(force=True)

    assert res["install_method"] == "source_git"
    assert res["can_auto_install"] is True
    assert res["asset"] is None
    assert res["update_available"] is True


def test_install_source_git_dirty_working_tree(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ROOT_DIR", tmp_path)
    dirty_proc = MagicMock(returncode=0, stdout=" M backend/app/main.py\n", stderr="")
    with patch("app.services.updater.subprocess.run", return_value=dirty_proc) as mock_run:
        res = updater._install_source_git()

    assert res["status"] == "dirty_working_tree"
    assert res["restart_required"] is False
    assert res["can_restart_now"] is False
    assert mock_run.call_count == 1


def test_install_source_git_pull_and_lockfile_dep_install(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ROOT_DIR", tmp_path)
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "requirements.txt").write_text("httpx\n", encoding="utf-8")
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "package-lock.json").write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(updater.shutil, "which", lambda cmd: "/usr/bin/npm" if cmd == "npm" else "/usr/bin/git")

    responses = [
        MagicMock(returncode=0, stdout="", stderr=""),
        MagicMock(returncode=0, stdout="aaa111\n", stderr=""),
        MagicMock(returncode=0, stdout="Fast-forward\n", stderr=""),
        MagicMock(returncode=0, stdout="bbb222\n", stderr=""),
        MagicMock(returncode=0, stdout="backend/requirements.txt\nfrontend/package-lock.json\n", stderr=""),
        MagicMock(returncode=0, stdout="ok", stderr=""),
        MagicMock(returncode=0, stdout="ok", stderr=""),
    ]
    with patch("app.services.updater.subprocess.run", side_effect=responses) as mock_run:
        res = updater._install_source_git()

    assert res["status"] == "installed"
    assert res["install_method"] == "source_git"
    assert res["restart_required"] is True
    assert res["can_restart_now"] is True
    assert res["helper_status"] == "source_git"
    assert res["updated_commits"] is True
    assert "Python dependencies updated." in res["message"]
    assert "Frontend dependencies updated." in res["message"]
    assert updater.get_pending_restart()["method"] == "source_git"

    cmds = [call.args[0] for call in mock_run.call_args_list]
    assert cmds[2] == ["git", "pull", "--ff-only"]
    assert "-m" in cmds[5] and "pip" in cmds[5]
    assert cmds[6] == ["npm", "ci"]


def test_config_read_app_version_prefers_git_tag_with_fallback(monkeypatch, tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / "VERSION").write_text("1.2.3\n", encoding="utf-8")
    monkeypatch.setattr(config, "ROOT_DIR", tmp_path)

    with patch("subprocess.run", return_value=MagicMock(returncode=0, stdout="v6.0.0\n", stderr="")):
        assert config._read_app_version() == "6.0.0"

    with patch("subprocess.run", return_value=MagicMock(returncode=1, stdout="", stderr="no tags")):
        assert config._read_app_version() == "1.2.3"


@pytest.mark.asyncio
async def test_install_update_forwards_include_minor_and_beta(monkeypatch):
    monkeypatch.setattr(updater, "is_docker", lambda: False)
    mock_check = AsyncMock(return_value={
        "current_version": "12.2.1",
        "latest_version": "12.2.2",
        "update_available": True,
        "install_method": "source_git",
    })
    mock_git = MagicMock(return_value={"status": "installed", "install_method": "source_git"})
    monkeypatch.setattr(updater, "check_for_update", mock_check)
    monkeypatch.setattr(updater, "_install_source_git", mock_git)

    res = await updater.install_update(include_minor=True, include_beta=True)
    assert res["status"] == "installed"
    mock_check.assert_awaited_once_with(force=True, include_minor=True, include_beta=False)
    mock_git.assert_called_once_with(latest_version="12.2.2")


# stable users shouldnt get pushed onto beta/prerelease builds during minor updates
@pytest.mark.asyncio
async def test_install_update_minor_release_respects_channel_flag(monkeypatch):
    monkeypatch.setattr(config, "APP_VERSION", "12.2.1")
    monkeypatch.setattr(updater, "is_docker", lambda: False)
    monkeypatch.setattr(updater, "detect_platform", lambda: "linux")
    monkeypatch.setattr(updater, "detect_arch", lambda: "amd64")
    monkeypatch.setattr(updater, "_is_source_git_checkout", lambda: True)
    monkeypatch.delenv("APPIMAGE", raising=False)
    monkeypatch.delenv("TPOTG_INSTALL_MANIFEST", raising=False)
    monkeypatch.setattr(updater, "get_update_preferences", lambda: {"include_minor": False, "include_beta": False})
    monkeypatch.setattr(updater, "_install_source_git", lambda latest_version=None: {
        "status": "installed",
        "install_method": "source_git",
        "latest_version": latest_version,
    })

    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "tag_name": "v12.2.2",
        "name": "v12.2.2",
        "body": "Patch release",
        "html_url": "https://github.com/Myselfnandha/TPot.G/releases/tag/v12.2.2",
        "published_at": "2026-12-24T00:00:00Z",
        "prerelease": False,
        "assets": [],
    }
    mock_resp.raise_for_status = MagicMock()

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)

    with patch("app.services.updater.httpx.AsyncClient", return_value=mock_client):
        res_without = await updater.install_update()
        assert res_without["status"] == "up_to_date"

        res_with = await updater.install_update(include_minor=True, include_beta=False)
        assert res_with["status"] == "installed"
        assert res_with["latest_version"] == "12.2.2"


def test_system_update_install_route_forwards_body_and_query(monkeypatch):
    app = FastAPI()
    app.include_router(system_router)
    from app.auth import verify_admin_auth
    app.dependency_overrides[verify_admin_auth] = lambda: {"is_admin": True}

    mock_install = AsyncMock(return_value={"status": "installed"})
    monkeypatch.setattr(updater, "install_update", mock_install)

    client = TestClient(app)
    r_body = client.post("/api/system/update/install", json={"include_minor": True, "include_beta": False})
    assert r_body.status_code == 200
    mock_install.assert_awaited_with(include_minor=True, include_beta=False)

    r_query = client.post("/api/system/update/install?include_minor=false&include_beta=true")
    assert r_query.status_code == 200
    mock_install.assert_awaited_with(include_minor=False, include_beta=False)

    r_empty = client.post("/api/system/update/install")
    assert r_empty.status_code == 200
    mock_install.assert_awaited_with(include_minor=None, include_beta=False)


def test_install_source_git_already_at_latest_commit_newer_release(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(config, "APP_VERSION", "12.2.1")

    responses = [
        MagicMock(returncode=0, stdout="", stderr=""),
        MagicMock(returncode=0, stdout="abc123\n", stderr=""),
        MagicMock(returncode=0, stdout="Already up to date.\n", stderr=""),
        MagicMock(returncode=0, stdout="abc123\n", stderr=""),
    ]
    with patch("app.services.updater.subprocess.run", side_effect=responses):
        res = updater._install_source_git(latest_version="12.2.2")

    assert res["status"] == "installed"
    assert res["updated_commits"] is False
    assert res["restart_required"] is True
    assert "already at the latest commit" in res["message"].lower()
    assert "v12.2.2" in res["message"]
    assert "v12.2.1" in res["message"]
