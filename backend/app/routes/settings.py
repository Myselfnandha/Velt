import asyncio
import logging
from typing import Dict, Any
from fastapi import APIRouter, HTTPException, Depends
from app.auth import verify_admin_auth
from pydantic import BaseModel
from app.config import get_env_dict, save_env_dict
from app.services.manager_detector import detect_managers, MANAGER_LABELS

logger = logging.getLogger("settings_route")

router = APIRouter(prefix="/api/settings", tags=["settings"])

_SECRET_KEYS = {"TG_API_HASH", "API_HASH", "TG_BOT_TOKEN", "BOT_TOKEN"}
_ALLOWED_SETTINGS_KEYS = {
    "TG_API_ID",
    "API_ID",
    "TG_API_HASH",
    "API_HASH",
    "TG_PHONE",
    "PHONE_NUMBER",
    "TG_BOT_TOKEN",
    "BOT_TOKEN",
    "PREFERRED_MANAGER",
    "MIN_FILE_SIZE_MB",
    "QUALITY_WAIT_SECS",
    "ALLOWED_EXT",
    "KEYWORD_BLOCK",
    "KEYWORD_ALLOW",
    "ENABLE_NOTIFICATIONS",
    "NOTIFICATION_MODE",
    "TARGET_CHANNELS",
    "ENABLE_MULTI_ACCOUNT_TURBO",
    "STREAMING_RELAY_CHANNEL_ID",
    "PORT",
    "HOST",
}


def _mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 6:
        return "••••"
    return f"{value[:2]}••••••{value[-2:]}"


def _is_masked_placeholder(value: Any) -> bool:
    s = str(value).strip()
    return "••••" in s or s in ("***", "[REDACTED]")

class SettingsUpdateRequest(BaseModel):
    settings: Dict[str, Any]

@router.get("", dependencies=[Depends(verify_admin_auth)])
async def get_settings():
    """Retrieve current settings merged from .env and SQLite DB."""
    env_dict = await asyncio.to_thread(get_env_dict)
    try:
        from app.services.app_settings_store import get_all_settings
        db_settings = await asyncio.to_thread(get_all_settings)
    except Exception:
        db_settings = {}
    def _val(key: str, *alts: str, default: str = "") -> str:
        if key in db_settings and db_settings[key] not in (None, ""):
            raw = db_settings[key]
            if isinstance(raw, bool):
                return "true" if raw else "false"
            return str(raw)
        if key in env_dict:
            return env_dict[key]
        for alt in alts:
            if alt in env_dict:
                return env_dict[alt]
        return default

    return {
        "TG_API_ID": _val("TG_API_ID", "API_ID"),
        "TG_API_HASH": _mask_secret(_val("TG_API_HASH", "API_HASH")),
        "TG_PHONE": _val("TG_PHONE", "PHONE_NUMBER"),
        "TG_BOT_TOKEN": _mask_secret(_val("TG_BOT_TOKEN", "BOT_TOKEN")),
        "PREFERRED_MANAGER": _val("PREFERRED_MANAGER", default="auto"),
        "MIN_FILE_SIZE_MB": _val("MIN_FILE_SIZE_MB", default="50"),
        "ALLOWED_EXT": _val("ALLOWED_EXT", default=".mkv,.mp4,.avi,.mov,.flv,.wmv,.zip,.rar,.tar,.gz,.7z,.iso"),
        "KEYWORD_BLOCK": _val("KEYWORD_BLOCK", default="sample,trailer,cam,ts,telesync,PRE-DVD"),
        "KEYWORD_ALLOW": _val("KEYWORD_ALLOW", default=""),
        "ENABLE_NOTIFICATIONS": _val("ENABLE_NOTIFICATIONS", default="true"),
        "NOTIFICATION_MODE": _val("NOTIFICATION_MODE", default="downloads_only"),
        "TARGET_CHANNELS": _val("TARGET_CHANNELS", default=""),
        "ENABLE_MULTI_ACCOUNT_TURBO": _val("ENABLE_MULTI_ACCOUNT_TURBO", default="true"),
        "PORT": _val("PORT", default="8088")
    }

@router.post("", dependencies=[Depends(verify_admin_auth)])
async def update_settings(req: SettingsUpdateRequest):
    """Update settings in .env file and SQLite DB."""
    try:
        sanitized_settings = {}
        for k, v in req.settings.items():
            k_upper = str(k).strip().upper()
            if "SESSION_STRING" in k_upper:
                continue
            if k_upper not in _ALLOWED_SETTINGS_KEYS:
                raise HTTPException(
                    status_code=400,
                    detail=f"Setting key '{k}' is not in the permitted settings allowlist.",
                )
            # skip masked placeholders so saving unrelated settings doesn't overwrite real secrets
            if k_upper in _SECRET_KEYS and _is_masked_placeholder(v):
                continue
            v_str = str(v if v is not None else "")
            if "\n" in v_str or "\r" in v_str or "\x00" in v_str:
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid newline or null character in value for '{k}'.",
                )
            sanitized_settings[k_upper] = v_str
        await asyncio.to_thread(save_env_dict, sanitized_settings)
        # hot-reload Telegram API credentials into live config and loaded client modules
        if any(k in sanitized_settings for k in ("TG_API_ID", "API_ID", "TG_API_HASH", "API_HASH")):
            from app.config import reload_telegram_api_credentials
            new_api_id = sanitized_settings.get("TG_API_ID", sanitized_settings.get("API_ID"))
            new_api_hash = sanitized_settings.get("TG_API_HASH", sanitized_settings.get("API_HASH"))
            if "API_ID" in sanitized_settings and "TG_API_ID" not in sanitized_settings:
                sanitized_settings["TG_API_ID"] = sanitized_settings["API_ID"]
            if "API_HASH" in sanitized_settings and "TG_API_HASH" not in sanitized_settings:
                sanitized_settings["TG_API_HASH"] = sanitized_settings["API_HASH"]
            reload_telegram_api_credentials(api_id=new_api_id, api_hash=new_api_hash)
        try:
            from app.services.app_settings_store import set_many_settings
            from app.config import set_multi_account_turbo, update_relay_channel_id_in_env
            db_updates = dict(sanitized_settings)
            if db_updates:
                await asyncio.to_thread(set_many_settings, db_updates)
            if "ENABLE_MULTI_ACCOUNT_TURBO" in sanitized_settings:
                raw_turbo = str(sanitized_settings["ENABLE_MULTI_ACCOUNT_TURBO"]).strip().lower()
                await asyncio.to_thread(set_multi_account_turbo, raw_turbo in ("1", "true", "yes", "on"))
            if "STREAMING_RELAY_CHANNEL_ID" in sanitized_settings:
                try:
                    await asyncio.to_thread(
                        update_relay_channel_id_in_env,
                        int(str(sanitized_settings["STREAMING_RELAY_CHANNEL_ID"]).strip() or 0),
                    )
                except ValueError:
                    pass
        except Exception as dbe:
            logger.warning(f"Failed to mirror updated settings to DB: {dbe}")
        try:
            from app.services.sniffer_service import sniffer_service
            sniffer_service.reload_config()
        except Exception as se:
            logger.warning(f"Could not reload sniffer config: {se}")
        return {
            "success": True,
            "message": "Settings successfully saved to DB & .env",
            "updated": list(req.settings.keys())
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to save settings: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to save settings.")

@router.get("/managers", dependencies=[Depends(verify_admin_auth)])
async def get_installed_managers():
    """Returns detected download managers on this system."""
    detected = await asyncio.to_thread(detect_managers)
    result = []
    for mgr_id, path in detected.items():
        result.append({
            "id": mgr_id,
            "label": MANAGER_LABELS.get(mgr_id, mgr_id),
            "path": path
        })
    return {
        "detected": result,
        "count": len(result)
    }


class OfflineSaverPayload(BaseModel):
    enabled: bool


@router.get("/offline_saver", dependencies=[Depends(verify_admin_auth)])
async def get_offline_saver_settings():
    from app.services.stream_saver import stream_saver_service
    return {
        "enabled": stream_saver_service.is_enabled,
        "library_dir": str(stream_saver_service._library_dir)
    }


@router.post("/offline_saver", dependencies=[Depends(verify_admin_auth)])
async def set_offline_saver_settings(payload: OfflineSaverPayload):
    from app.services.stream_saver import stream_saver_service
    stream_saver_service.set_enabled(payload.enabled)
    return {
        "status": "ok",
        "enabled": stream_saver_service.is_enabled,
        "library_dir": str(stream_saver_service._library_dir)
    }

