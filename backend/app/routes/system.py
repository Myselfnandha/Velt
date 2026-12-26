import asyncio
import time
import psutil
import logging
from typing import Dict, Any, Optional
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from app.auth import verify_auth, verify_admin_auth
from app.services.queue_manager import queue_manager
from app.services.stream_buffer import stream_buffer
from app.telegram_client import TelegramClientManager

logger = logging.getLogger("system_route")
router = APIRouter(prefix="/api/system", tags=["system"])

SERVER_START_TIME = time.time()

def get_system_telemetry() -> Dict[str, Any]:
    """Gathers real-time performance and application metrics."""
    try:
        proc = psutil.Process()
        app_ram_mb = round(proc.memory_info().rss / (1024 * 1024), 1)
        app_cpu_percent = round(proc.cpu_percent(interval=None), 1)
    except Exception:
        app_ram_mb = 0.0
        app_cpu_percent = 0.0

    mem = psutil.virtual_memory()
    ram_used_mb = round((mem.total - mem.available) / (1024 * 1024), 1)
    ram_total_mb = round(mem.total / (1024 * 1024), 1)
    ram_percent = mem.percent
    sys_cpu_percent = psutil.cpu_percent(interval=None)

    all_tasks = queue_manager.get_all_tasks()
    active_uploads = [t for t in all_tasks if getattr(t, "status", None) and t.status.value == "uploading"]
    total_up_speed = sum(getattr(t, "speed", 0.0) for t in active_uploads)

    buf_stats = stream_buffer.get_stats()
    active_streams_count = buf_stats.get("active_streams_count", 0)
    total_stream_bytes = buf_stats.get("total_buffered_bytes", 0)

    me_info = getattr(TelegramClientManager, "_cached_me", None)
    auth_status = bool(me_info is not None)

    uptime_sec = round(time.time() - SERVER_START_TIME, 1)

    return {
        "app_ram_mb": app_ram_mb,
        "app_cpu_percent": app_cpu_percent,
        "cpu_percent": app_cpu_percent,
        "sys_cpu_percent": sys_cpu_percent,
        "ram_used_mb": app_ram_mb,
        "sys_ram_used_mb": ram_used_mb,
        "ram_total_mb": ram_total_mb,
        "ram_percent": round((app_ram_mb / ram_total_mb) * 100, 2) if ram_total_mb else 0,
        "sys_ram_percent": ram_percent,
        "active_uploads_count": len(active_uploads),
        "total_tasks_count": len(all_tasks),
        "upload_speed_bps": round(total_up_speed, 1),
        "active_proxy_streams": active_streams_count,
        "total_streamed_bytes": total_stream_bytes,
        "is_authenticated": auth_status,
        "user_name": me_info.get("name", "") if me_info else "",
        "user_id": me_info.get("id", None) if me_info else None,
        "uptime_seconds": uptime_sec,
        "server_time": time.time()
    }

@router.get("/health")
async def health_check():
    """Minimal public health probe with zero user, network, or telemetry exposure."""
    return {"status": "ok"}


@router.get("/stats", dependencies=[Depends(verify_auth)])
async def get_stats(request: Request):
    """Returns system telemetry metrics scoped cleanly for non-admin v3 tenants."""
    from app.auth import _get_verified_principal
    stats = await asyncio.to_thread(get_system_telemetry)
    principal = _get_verified_principal(request)
    # hide server-wide stream metrics and account info from non-admin tenants
    if principal is not None and not principal.is_admin:
        uid = str(principal.user_id)
        all_tasks = queue_manager.get_all_tasks()
        my_tasks = [t for t in all_tasks if str(getattr(t, "user_id", "") or "") == uid]
        my_active = [t for t in my_tasks if getattr(t, "status", None) and t.status.value == "uploading"]
        stats["active_uploads_count"] = len(my_active)
        stats["total_tasks_count"] = len(my_tasks)
        stats["upload_speed_bps"] = round(sum(getattr(t, "speed", 0.0) for t in my_active), 1)
        stats["active_proxy_streams"] = 0
        stats["total_streamed_bytes"] = 0
        stats["is_authenticated"] = False
        stats["user_name"] = ""
        stats["user_id"] = None
    return stats


@router.get("/network", dependencies=[Depends(verify_auth)])
async def get_network_info():
    """Returns detected LAN IP, Wi-Fi addresses, and active remote tunnel status."""
    from app.services.network_service import network_service
    from app.config import PORT
    return network_service.get_network_info(port=int(PORT or 8088))


@router.get("/qrcode", dependencies=[Depends(verify_auth)])
async def get_qrcode(text: str = Query(..., min_length=1, max_length=2048)):
    """Generates a PNG QR code for mobile scanning."""
    from app.services.network_service import network_service
    from fastapi import Response
    png_bytes = await asyncio.to_thread(network_service.generate_qr, text)
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"}
    )


@router.post("/tunnel/start")
async def start_tunnel(request: Request, _auth = Depends(verify_admin_auth)):
    """Starts Cloudflare Quick Tunnel for 1-click remote cellular streaming."""
    from app.services.network_service import network_service
    from app.config import PORT

    return await network_service.start_cloudflare_tunnel(local_port=int(PORT or 8088))


@router.post("/tunnel/stop")
async def stop_tunnel(_auth = Depends(verify_admin_auth)):
    """Stops active Cloudflare Quick Tunnel."""
    from app.services.network_service import network_service
    return await network_service.stop_cloudflare_tunnel()


@router.get("/tunnel/status", dependencies=[Depends(verify_auth)])
async def get_tunnel_status():
    """Checks Cloudflare Quick Tunnel state."""
    from app.services.network_service import network_service
    return network_service.get_tunnel_status()


@router.get("/rust-telemetry", dependencies=[Depends(verify_admin_auth)])
async def get_rust_telemetry():
    """Admin-only endpoint combining RustBridge telemetry, circuit breakers, and rust_core /health metrics."""
    from app.services.rust_bridge import rust_bridge
    bridge_telemetry = rust_bridge.get_telemetry()
    now_mono = time.monotonic()
    global_until = float(getattr(rust_bridge, "_circuit_broken_until", 0.0) or 0.0)
    account_circuits = getattr(rust_bridge, "_account_circuits", {}) or {}
    open_account_circuits = [
        {
            "tenant_id": k[0],
            "account_idx": k[1],
            "remaining_seconds": round(v - now_mono, 1),
        }
        for k, v in account_circuits.items()
        if v > now_mono
    ]
    circuit_breakers = {
        "global_open": now_mono < global_until,
        "global_remaining_seconds": round(max(0.0, global_until - now_mono), 1),
        "consecutive_failures": int(getattr(rust_bridge, "_consecutive_failures", 0) or 0),
        "token_mismatch": bool(getattr(rust_bridge, "_token_mismatch", False)),
        "open_account_circuits": open_account_circuits,
    }
    rust_core_health = await rust_bridge.get_status()
    return {
        "bridge": bridge_telemetry,
        "circuit_breakers": circuit_breakers,
        "rust_core": rust_core_health,
    }


@router.get("/update/check", dependencies=[Depends(verify_auth)])
async def check_system_update(
    force: bool = Query(False),
    include_minor: Optional[bool] = Query(None),
    include_beta: Optional[bool] = Query(None),
):
    """Checks GitHub Releases for a newer application version."""
    import httpx
    from app.services.updater import check_for_update
    try:
        return await check_for_update(
            force=force,
            include_minor=include_minor,
            include_beta=False,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Failed to query GitHub releases: {exc}")


@router.get("/update/preferences", dependencies=[Depends(verify_auth)])
async def get_system_update_preferences():
    """Returns persisted update channel preferences."""
    from app.services.updater import get_update_preferences
    return get_update_preferences()


@router.post("/update/preferences")
async def update_system_update_preferences(
    payload: Dict[str, Any],
    _auth=Depends(verify_admin_auth),
):
    """Updates persisted update channel preferences (admin only)."""
    from app.services.updater import set_update_preferences
    return set_update_preferences(
        include_minor=payload.get("include_minor") if "include_minor" in payload else None,
        include_beta=False,
    )


@router.post("/update/install")
async def install_system_update(
    payload: Optional[Dict[str, Any]] = Body(default=None),
    include_minor: Optional[bool] = Query(None),
    include_beta: Optional[bool] = Query(None),
    _auth=Depends(verify_admin_auth),
):
    """Downloads, verifies SHA256, and installs the latest application update (admin only)."""
    import httpx
    from app.services.updater import install_update
    body = payload or {}
    eff_minor = (
        bool(body["include_minor"])
        if "include_minor" in body and body["include_minor"] is not None
        else include_minor
    )
    try:
        return await install_update(include_minor=eff_minor, include_beta=False)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Failed to download update: {exc}")


@router.post("/update/restart")
async def restart_system_update(_auth=Depends(verify_admin_auth)):
    """Cleanly stops and relaunches the application to complete an update (admin only)."""
    from app.services.updater import trigger_restart
    return trigger_restart()


@router.get("/playback-diagnostics", dependencies=[Depends(verify_auth)])
async def get_playback_diagnostics():
    """Returns structured timing diagnostics for the most recent playback session."""
    from app.services.playback_diagnostics import playback_diagnostics
    buf_stats = stream_buffer.get_stats()
    return {
        "last_playback": playback_diagnostics.get_last_playback_summary(),
        "active_streams": buf_stats.get("active_streams_count", 0),
        "incidents": playback_diagnostics.get_incidents(limit=5),
    }

