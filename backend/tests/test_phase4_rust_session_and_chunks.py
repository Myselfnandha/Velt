import asyncio
import base64
import os
import socket
import struct
import subprocess
import time
from pathlib import Path

import httpx
import pytest


def _find_rust_core_binary() -> Path | None:
    root = Path(__file__).resolve().parents[2]
    candidates = [
        root / "rust_core" / "target" / "release" / "tg-rust-core",
        root / "rust_core" / "target" / "debug" / "tg-rust-core",
    ]
    for cand in candidates:
        if cand.is_file() and os.access(cand, os.X_OK):
            return cand
    return None


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def isolated_rust_core(tmp_path: Path):
    bin_path = _find_rust_core_binary()
    if bin_path is None:
        pytest.skip("tg-rust-core binary not built in this workspace")

    port = _pick_free_port()
    token = "test_isolated_rust_token_12345"
    token_file = tmp_path / ".rust_core_token"
    token_file.write_text(token, encoding="utf-8")

    env = os.environ.copy()
    env["TG_RUST_CORE_PORT"] = str(port)
    env["TG_RUST_CORE_AUTH_TOKEN"] = token
    env["RUST_CORE_HOST"] = "127.0.0.1"
    env["RUST_CORE_PORT"] = str(port)
    env["RUST_CORE_TOKEN"] = token
    env["RUST_CORE_TOKEN_FILE"] = str(token_file)
    env["TG_DATA_DIR"] = str(tmp_path)

    proc = subprocess.Popen(
        [str(bin_path)],
        cwd=str(tmp_path),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 10.0
        ready = False
        while time.time() < deadline:
            try:
                r = httpx.get(f"{base_url}/health", timeout=0.5)
                if r.status_code == 200:
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(0.15)
        if not ready:
            pytest.skip("Isolated tg-rust-core failed to bind in time")
        yield base_url, token
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except Exception:
            proc.kill()


@pytest.mark.asyncio
async def test_rust_core_unauthorized_rejection(isolated_rust_core):
    base_url, _token = isolated_rust_core
    # Calling /api/* without Authorization header must return 401 Unauthorized
    async with httpx.AsyncClient(base_url=base_url) as client:
        resp = await client.post("/api/safety/report_flood", json={"account_idx": 0, "seconds": 0})
        assert resp.status_code == 401, f"Expected 401 without auth, got {resp.status_code}"


@pytest.mark.asyncio
async def test_rust_core_health_and_auth(isolated_rust_core):
    base_url, token = isolated_rust_core
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(base_url=base_url, headers=headers) as client:
        health_resp = await client.get("/health")
        assert health_resp.status_code == 200
        status = health_resp.json()
        assert status.get("status") == "ok"

        if status.get("active_accounts", 0) < 1:
            raw_bytes = struct.pack(">B4sH", 5, socket.inet_aton("149.154.167.51"), 443) + b"\x07" * 256
            s = "1" + base64.urlsafe_b64encode(raw_bytes).decode().rstrip("=")
            reg = await client.post(
                "/api/session/register",
                json={"session_string": s, "api_id": 30662321, "account_idx": 0, "tenant_id": "default"},
            )
            assert reg.status_code == 200
            status = (await client.get("/health")).json()

        assert status.get("active_accounts", 0) >= 1
        resp = await client.post("/api/safety/report_flood", json={"account_idx": 0, "seconds": 0})
        assert resp.status_code == 200, f"Expected 200 with auth, got {resp.status_code}"
