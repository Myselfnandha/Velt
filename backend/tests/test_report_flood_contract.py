import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import httpx

from app.services.rust_bridge import RustBridge


def _make_bridge_with_capture():
    captured = {}

    class _FakeResponse:
        def __init__(self, status_code: int = 200, text: str = ""):
            self.status_code = status_code
            self.text = text

    async def _fake_post(url, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        captured["timeout"] = timeout
        return _FakeResponse(status_code=200)

    bridge = RustBridge(base_url="http://127.0.0.1:8099")
    fake_client = MagicMock()
    fake_client.post = AsyncMock(side_effect=_fake_post)
    bridge._get_client = MagicMock(return_value=fake_client)
    return bridge, captured


def test_report_flood_coerces_float_to_int_for_rust_u64():
    bridge, captured = _make_bridge_with_capture()

    ok = asyncio.run(bridge.report_flood(0, 708.0, tenant_id="tenant-1"))

    assert ok is True
    assert captured["url"] == "/api/safety/report_flood"
    payload = captured["json"]
    assert payload == {"account_idx": 0, "seconds": 708, "tenant_id": "tenant-1"}
    assert type(payload["account_idx"]) is int
    assert type(payload["seconds"]) is int
    assert '"seconds":708' in json.dumps(payload, separators=(",", ":"))


def test_report_flood_ceils_fractional_and_clamps_negative():
    bridge, captured = _make_bridge_with_capture()

    assert asyncio.run(bridge.report_flood(1, 12.2)) is True
    assert captured["json"] == {"account_idx": 1, "seconds": 13}
    assert type(captured["json"]["seconds"]) is int

    assert asyncio.run(bridge.report_flood(1, -5.0, tenant_id="default")) is True
    assert captured["json"] == {"account_idx": 1, "seconds": 0}
    assert type(captured["json"]["seconds"]) is int


def test_report_flood_rejects_non_finite_seconds():
    bridge, captured = _make_bridge_with_capture()

    assert asyncio.run(bridge.report_flood(0, float("nan"))) is False
    assert asyncio.run(bridge.report_flood(0, float("inf"))) is False
    assert captured == {}


def test_report_flood_returns_false_on_422():
    bridge = RustBridge(base_url="http://127.0.0.1:8099")
    fake_client = MagicMock()
    fake_client.post = AsyncMock(
        return_value=httpx.Response(422, text="Failed to deserialize the JSON body")
    )
    bridge._get_client = MagicMock(return_value=fake_client)

    assert asyncio.run(bridge.report_flood(0, 708)) is False


def test_rate_governor_passes_int_seconds_to_report_flood():
    from unittest.mock import patch
    from app.services.rate_governor import RateGovernor

    gov = RateGovernor()
    fake_client = MagicMock()
    fake_client._turbo_slot = 1
    fake_client._tenant_user_id = "tenant-1"

    captured = {}

    async def _fake_report(account_idx, seconds, tenant_id=None):
        captured["account_idx"] = account_idx
        captured["seconds"] = seconds
        captured["tenant_id"] = tenant_id
        return True

    def _capture_spawn(coro, **_kwargs):
        asyncio.run(coro)
        return None

    with patch("app.services.rust_bridge.rust_bridge.report_flood", side_effect=_fake_report), \
         patch("app.task_utils.spawn_background_task", side_effect=_capture_spawn):
        gov.report_flood_wait(708.0, reason="ExportAuthorization DC 1", client=fake_client)

    assert captured["account_idx"] == 0
    assert captured["seconds"] == 708
    assert type(captured["seconds"]) is int
    assert captured["tenant_id"] == "tenant-1"
