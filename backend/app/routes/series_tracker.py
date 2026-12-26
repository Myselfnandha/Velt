"""
REST API routes for Upcoming Web Series & Episode Watcher (`series_tracker`).
All endpoints are authenticated via `verify_auth` and tenant-scoped when v3 auth is active.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth import _get_verified_principal, verify_auth
from app.services.series_tracker import series_tracker
from app.services.show_bot_discovery import (
    DEFAULT_STALE_DAYS,
    MAX_STALE_DAYS,
    MIN_STALE_DAYS,
    show_bot_discovery,
)

logger = logging.getLogger("series_tracker_route")

router = APIRouter(
    prefix="/api/series-tracker",
    tags=["series_tracker"],
    dependencies=[Depends(verify_auth)],
)


class SeriesRuleUpsertRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    aliases: List[str] = Field(default_factory=list)
    last_season: int = Field(default=0, ge=0, le=99)
    last_episode: int = Field(default=0, ge=0, le=9999)
    min_quality: int = Field(default=0, ge=0, le=4320)
    preferred_quality: int = Field(default=0, ge=0, le=4320)
    quality_wait_secs: int = Field(default=25, ge=0, le=300)
    source_channels: List[str] = Field(default_factory=list)
    auto_notify: bool = True
    auto_download: bool = False
    auto_save_me: bool = True
    enabled: bool = True
    scan_now: bool = True


class SeriesRulePatchRequest(BaseModel):
    title: Optional[str] = None
    aliases: Optional[List[str]] = None
    last_season: Optional[int] = Field(default=None, ge=0, le=99)
    last_episode: Optional[int] = Field(default=None, ge=0, le=9999)
    min_quality: Optional[int] = Field(default=None, ge=0, le=4320)
    preferred_quality: Optional[int] = Field(default=None, ge=0, le=4320)
    quality_wait_secs: Optional[int] = Field(default=None, ge=0, le=300)
    source_channels: Optional[List[str]] = None
    auto_notify: Optional[bool] = None
    auto_download: Optional[bool] = None
    auto_save_me: Optional[bool] = None
    enabled: Optional[bool] = None
    scan_now: Optional[bool] = None


class ScanRequest(BaseModel):
    rule_id: Optional[str] = None
    limit_per_chat: int = Field(default=50, ge=5, le=200)


class DiscoveryConfigRequest(BaseModel):
    bot_ids: Optional[List[str]] = None
    stale_days: Optional[int] = Field(default=None, ge=MIN_STALE_DAYS, le=MAX_STALE_DAYS)
    public_only: Optional[bool] = None
    clear_pause: bool = False


class DiscoveryRunRequest(BaseModel):
    rule_id: Optional[str] = None
    undiscovered_only: bool = False


async def _resolve_caller_scope(request: Request):
    """Resolve `(user_id, active_client_or_none)` honoring v3 tenant boundaries."""
    principal = _get_verified_principal(request)
    if principal is not None:
        uid = str(principal.user_id)
        try:
            from app.telegram.client_manager import multi_tenant_manager

            client = await multi_tenant_manager.get_client(principal)
            series_tracker.attach_to_client(client, user_id=uid)
            return uid, client
        except Exception:
            return uid, series_tracker._clients.get(uid)

    try:
        from app.telegram_client import TelegramClientManager

        if await TelegramClientManager.is_authorized():
            client = await TelegramClientManager.get_client()
            series_tracker.attach_to_client(client, user_id="default")
            return "default", client
    except Exception:
        pass
    return "default", series_tracker._clients.get("default")


@router.get("/state")
async def get_series_tracker_state(request: Request, limit: int = 80) -> Dict[str, Any]:
    """Return tracked series rules, recent detected/upgraded episodes, and worker status."""
    user_id, _ = await _resolve_caller_scope(request)
    # pull latest playback progress before returning rules so watched badges stay fresh
    await series_tracker.sync_watched_from_playback_history(user_id=user_id)
    rules = await series_tracker.list_rules(user_id=user_id)
    detections = await series_tracker.list_detections(
        user_id=user_id,
        limit=max(1, min(limit, 200)),
    )
    return {
        "rules": rules,
        "detections": detections,
        "status": series_tracker.get_status(),
    }


@router.get("/rules")
async def list_series_rules(request: Request) -> List[Dict[str, Any]]:
    user_id, _ = await _resolve_caller_scope(request)
    return await series_tracker.list_rules(user_id=user_id)


@router.post("/rules")
async def create_or_update_series_rule(
    payload: SeriesRuleUpsertRequest,
    request: Request,
) -> Dict[str, Any]:
    """Add or update a tracked web series rule and optionally scan immediately."""
    user_id, client = await _resolve_caller_scope(request)
    try:
        rule = await series_tracker.upsert_rule(
            title=payload.title,
            user_id=user_id,
            aliases=payload.aliases,
            last_season=payload.last_season,
            last_episode=payload.last_episode,
            min_quality=payload.min_quality,
            preferred_quality=payload.preferred_quality,
            quality_wait_secs=payload.quality_wait_secs,
            source_channels=payload.source_channels,
            auto_notify=payload.auto_notify,
            auto_download=payload.auto_download,
            auto_save_me=payload.auto_save_me,
            enabled=payload.enabled,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    scan_result = None
    if payload.scan_now and payload.enabled and client is not None:
        scan_result = await series_tracker.scan_now(
            user_id=user_id,
            rule_id=rule["id"],
            client=client,
        )

    discovery_scheduled = False
    if payload.enabled and client is not None:
        task = show_bot_discovery.schedule_discovery(
            rule=rule,
            client=client,
            user_id=user_id,
            reason="auto_new_show",
        )
        discovery_scheduled = task is not None

    return {
        "success": True,
        "rule": rule,
        "scan": scan_result,
        "discovery_scheduled": discovery_scheduled,
    }


@router.patch("/rules/{rule_id}")
async def patch_series_rule(
    rule_id: str,
    payload: SeriesRulePatchRequest,
    request: Request,
) -> Dict[str, Any]:
    """Update toggles, baseline episode cutoff, or quality preferences on a tracked rule."""
    user_id, client = await _resolve_caller_scope(request)
    patch_data = payload.model_dump(exclude_unset=True)
    should_scan = bool(patch_data.pop("scan_now", False))
    try:
        rule = await series_tracker.update_rule(rule_id=rule_id, user_id=user_id, patch=patch_data)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    if rule is None:
        raise HTTPException(status_code=404, detail="Tracked series rule not found.")

    scan_result = None
    if should_scan and rule.get("enabled") and client is not None:
        scan_result = await series_tracker.scan_now(
            user_id=user_id,
            rule_id=rule["id"],
            client=client,
        )

    return {"success": True, "rule": rule, "scan": scan_result}


@router.post("/rules/{rule_id}/mark-watched")
async def mark_series_rule_watched(rule_id: str, request: Request) -> Dict[str, Any]:
    """Mark all active detections for a rule watched and advance its cutoff."""
    user_id, _ = await _resolve_caller_scope(request)
    rule = await series_tracker.get_rule(rule_id=rule_id, user_id=user_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Tracked series rule not found.")
    count = await series_tracker.mark_rule_watched(rule_id=rule_id, user_id=user_id)
    updated_rule = await series_tracker.get_rule(rule_id=rule_id, user_id=user_id)
    return {"success": True, "marked_count": count, "rule": updated_rule}


@router.delete("/rules/{rule_id}")
async def delete_series_rule(rule_id: str, request: Request) -> Dict[str, Any]:
    """Delete a tracked series rule and its release detections."""
    user_id, _ = await _resolve_caller_scope(request)
    deleted = await series_tracker.delete_rule(rule_id=rule_id, user_id=user_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Tracked series rule not found.")
    return {"success": True, "rule_id": rule_id}


@router.post("/scan")
async def trigger_series_scan(
    request: Request,
    payload: Optional[ScanRequest] = None,
) -> Dict[str, Any]:
    """Immediately scan Telegram chats/channels for upcoming releases or higher quality."""
    user_id, client = await _resolve_caller_scope(request)
    if client is None:
        raise HTTPException(status_code=503, detail="Telegram client is not connected yet.")

    req = payload or ScanRequest()
    result = await series_tracker.scan_now(
        user_id=user_id,
        rule_id=req.rule_id,
        client=client,
        limit_per_chat=req.limit_per_chat,
    )
    return {"success": True, **result}


@router.post("/detections/{detection_id}/actions/{action}")
async def execute_detection_action(
    detection_id: str,
    action: str,
    request: Request,
) -> Dict[str, Any]:
    """Run an action (`save_me`, `download`, `watched`, `unwatch`) for a detected episode release."""
    user_id, client = await _resolve_caller_scope(request)
    try:
        updated = await series_tracker.trigger_detection_action(
            detection_id=detection_id,
            action=action,
            user_id=user_id,
            client=client,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except RuntimeError as re_err:
        raise HTTPException(status_code=400, detail=str(re_err))

    if updated is None:
        raise HTTPException(status_code=404, detail="Detected episode release not found.")
    resp: Dict[str, Any] = {"success": True, "detection": updated}
    if action in ("watched", "unwatch") and updated.get("rule_id"):
        resp["rule"] = await series_tracker.get_rule(rule_id=updated["rule_id"], user_id=user_id)
    return resp


@router.delete("/detections/{detection_id}")
async def delete_series_detection(detection_id: str, request: Request) -> Dict[str, Any]:
    """Dismiss/remove a detected episode release from the watchlist feed."""
    user_id, _ = await _resolve_caller_scope(request)
    deleted = await series_tracker.delete_detection(detection_id=detection_id, user_id=user_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Detected episode release not found.")
    return {"success": True, "detection_id": detection_id}


@router.post("/detections/clear-watched")
async def clear_watched_series_detections(
    request: Request,
    rule_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Clear watched detections from the watchlist feed."""
    user_id, _ = await _resolve_caller_scope(request)
    count = await series_tracker.clear_watched_detections(user_id=user_id, rule_id=rule_id)
    return {"success": True, "cleared": count}


@router.get("/discovery/bots")
async def list_discovery_bot_dialogs(request: Request, limit: int = 200) -> Dict[str, Any]:
    """Auto-detect bot dialogs from the user's Telegram client."""
    user_id, client = await _resolve_caller_scope(request)
    if client is None:
        raise HTTPException(status_code=503, detail="Telegram client is not connected yet.")
    bots = await show_bot_discovery.list_bot_dialogs(client=client, limit=max(1, min(limit, 500)))
    config = await show_bot_discovery.get_config(user_id=user_id)
    return {
        "success": True,
        "bots": bots,
        "configured_bot_ids": config["bot_ids"],
    }


@router.get("/discovery/config")
async def get_discovery_config(request: Request) -> Dict[str, Any]:
    """Get configured search bot IDs and periodic stale re-discovery threshold."""
    user_id, _ = await _resolve_caller_scope(request)
    config = await show_bot_discovery.get_config(user_id=user_id)
    return {"success": True, **config}


@router.put("/discovery/config")
async def update_discovery_config(
    payload: DiscoveryConfigRequest,
    request: Request,
) -> Dict[str, Any]:
    """Update configured search bot IDs and/or stale_days threshold (5-7 days)."""
    user_id, _ = await _resolve_caller_scope(request)
    config = await show_bot_discovery.update_config(
        user_id=user_id,
        bot_ids=payload.bot_ids,
        stale_days=payload.stale_days,
        public_only=payload.public_only,
        clear_pause=payload.clear_pause,
    )
    return {"success": True, **config}


@router.post("/discovery/run")
async def run_show_discovery(
    request: Request,
    payload: Optional[DiscoveryRunRequest] = None,
) -> Dict[str, Any]:
    """Trigger manual discovery for one show rule, or one-time discovery for undiscovered shows."""
    user_id, client = await _resolve_caller_scope(request)
    if client is None:
        raise HTTPException(status_code=503, detail="Telegram client is not connected yet.")

    req = payload or DiscoveryRunRequest()
    if req.rule_id:
        rule = await series_tracker.get_rule(rule_id=req.rule_id, user_id=user_id)
        if rule is None:
            raise HTTPException(status_code=404, detail="Tracked series rule not found.")
        result = await show_bot_discovery.discover_for_rule(
            rule=rule,
            client=client,
            user_id=user_id,
            reason="manual",
        )
        return {"success": True, "results": [result]}

    rules = await series_tracker.list_rules(user_id=user_id)
    if req.undiscovered_only:
        results = await show_bot_discovery.run_one_time_discovery(
            rules=rules,
            client=client,
            user_id=user_id,
        )
    else:
        results = []
        for rule in rules:
            if not rule.get("enabled", True):
                continue
            res = await show_bot_discovery.discover_for_rule(
                rule=rule,
                client=client,
                user_id=user_id,
                reason="manual_all",
            )
            results.append(res)
    return {"success": True, "results": results}


@router.get("/discovery/{rule_id}")
async def get_show_discovery_status(
    rule_id: str,
    request: Request,
    limit: int = 50,
) -> Dict[str, Any]:
    """Read discovery status and log entries for a tracked show."""
    user_id, _ = await _resolve_caller_scope(request)
    rule = await series_tracker.get_rule(rule_id=rule_id, user_id=user_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Tracked series rule not found.")
    status = await show_bot_discovery.get_rule_status(
        rule_id=rule_id,
        user_id=user_id,
        include_logs=True,
        log_limit=limit,
    )
    return {"success": True, **status}
