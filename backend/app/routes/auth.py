import asyncio
import hmac
import logging
import secrets
import time
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from app.auth import verify_admin_auth
from app.config import HOST
from app.security_utils import extract_client_ip
from app.models import AuthStatus
from app.telegram_client import (
    TelegramClientManager,
    DuplicateAccountError,
    SessionExpiredAuthError,
    MAX_TURBO_ACCOUNTS,
)

logger = logging.getLogger("auth_route")

router = APIRouter(prefix="/api/auth", tags=["auth"])

_failed_attempts: dict[str, list[float]] = {}
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_WINDOW_SECS = 60.0

_lan_pair_codes: dict[str, float] = {}
LAN_PAIR_TTL_SECS = 300.0


_get_client_ip = extract_client_ip


class DeviceLoginRequest(BaseModel):
    token: str


class LanPairRequest(BaseModel):
    code: str


def _set_app_auth_cookie(
    response: Response,
    request: Request,
    token_value: str,
    cookie_name: str = "tg_api_token",
    max_age: int = 31536000,
) -> None:
    # only trust x-forwarded-proto indirectly for cookie secure flag; pairing still enforces loopback
    is_https = (
        request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "").lower() == "https"
    )
    response.set_cookie(
        key=cookie_name,
        value=token_value,
        max_age=max_age,
        path="/",
        httponly=True,
        samesite="lax",
        secure=is_https,
    )


@router.get("/device/status")
async def get_device_auth_status(request: Request, response: Response):
    """
    Checks whether local/LAN authorization is required.
    Direct loopback requests are always allowed without token gating.
    """
    from app.auth import is_authenticated, is_direct_loopback_client
    from app.config import MULTI_TENANT_STREAMING_ENABLED
    is_loopback = is_direct_loopback_client(request) and not MULTI_TENANT_STREAMING_ENABLED
    must_auth = not is_loopback
    is_authed = is_authenticated(request)
    return {
        "auth_required": must_auth,
        "authenticated": is_authed if must_auth else True,
        "is_loopback": is_loopback,
        "has_token_configured": False,
        "auto_authenticated": is_loopback,
        "lan_access_enabled": HOST == "0.0.0.0",
        "has_v3_session": False,
    }


@router.post("/lan/pair-code")
async def create_lan_pair_code(request: Request, _auth: bool = Depends(verify_admin_auth)):
    """Generates a short-lived 6-digit one-time pairing code for LAN devices."""
    from app.auth import is_direct_loopback_client
    if not is_direct_loopback_client(request):
        raise HTTPException(status_code=403, detail="LAN pairing codes can only be generated from the local host.")
    now = time.time()
    expired = [c for c, exp in _lan_pair_codes.items() if exp <= now]
    for c in expired:
        _lan_pair_codes.pop(c, None)
    code = f"{secrets.randbelow(1_000_000):06d}"
    _lan_pair_codes[code] = now + LAN_PAIR_TTL_SECS
    return {"code": code, "expires_in": int(LAN_PAIR_TTL_SECS)}


@router.post("/lan/pair")
async def pair_lan_device(body: LanPairRequest, request: Request, response: Response):
    """Exchanges a one-time 6-digit LAN pairing code for an individually scoped, revocable HttpOnly device cookie."""
    from app.services.lan_devices import issue_device_token, DEFAULT_DEVICE_TTL_SECS
    client_ip = _get_client_ip(request)
    now = time.time()

    attempts = [t for t in _failed_attempts.get(client_ip, []) if now - t < LOCKOUT_WINDOW_SECS]
    _failed_attempts[client_ip] = attempts
    if len(attempts) >= MAX_FAILED_ATTEMPTS:
        retry_after = int(LOCKOUT_WINDOW_SECS - (now - attempts[0])) + 1
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed pairing attempts. Access locked for {max(1, retry_after)} seconds."
        )

    expired = [c for c, exp in _lan_pair_codes.items() if exp <= now]
    for c in expired:
        _lan_pair_codes.pop(c, None)

    submitted = (body.code or "").strip()
    matched_code = None
    # constant-time compare + small delay to blunt 6-digit brute forcing
    for candidate in list(_lan_pair_codes.keys()):
        if hmac.compare_digest(submitted, candidate):
            matched_code = candidate
            break

    if not matched_code:
        _failed_attempts[client_ip].append(now)
        await asyncio.sleep(0.25)
        raise HTTPException(status_code=401, detail="Invalid or expired LAN pairing code.")

    _lan_pair_codes.pop(matched_code, None)
    _failed_attempts.pop(client_ip, None)
    await asyncio.sleep(0.25)

    ua = (request.headers.get("user-agent") or "LAN Browser").split("(")[0].strip()
    label = f"{ua} ({client_ip})"
    device_token, device_meta = issue_device_token(label=label, ip=client_ip)
    _set_app_auth_cookie(
        response,
        request,
        device_token,
        cookie_name="tg_lan_device",
        max_age=DEFAULT_DEVICE_TTL_SECS,
    )
    return {"success": True, "message": "LAN device paired successfully.", "device": device_meta}


@router.get("/lan/devices")
async def get_lan_devices(_auth: bool = Depends(verify_admin_auth)):
    """Lists paired LAN devices and their revocation status."""
    from app.services.lan_devices import list_devices
    return {"devices": list_devices()}


@router.post("/lan/devices/{device_id}/revoke")
async def revoke_lan_device(device_id: str, _auth: bool = Depends(verify_admin_auth)):
    """Immediately revokes a specific paired LAN device credential."""
    from app.services.lan_devices import revoke_device
    if not revoke_device(device_id):
        raise HTTPException(status_code=404, detail="LAN device not found.")
    return {"success": True, "device_id": device_id}


@router.post("/device/login")
async def device_login(body: DeviceLoginRequest, request: Request, response: Response):
    """
    Localhost-only mode: loopback requests require no API token; remote requests are rejected
    unless authenticated via v3 auth or LAN pairing.
    """
    from app.auth import is_loopback_request
    if not is_loopback_request(request):
        raise HTTPException(
            status_code=403,
            detail="Forbidden: API token login is disabled in localhost-only mode."
        )
    return {"success": True, "message": "No server authentication required.", "token": (body.token or "").strip()}


@router.post("/device/logout")
async def device_logout(response: Response):
    """Clears the client device authentication session cookie."""
    response.delete_cookie(key="tg_api_token", path="/")
    return {"success": True, "message": "Device session cleared."}


class SendCodeRequest(BaseModel):
    phone: str


class SignInRequest(BaseModel):
    phone: str
    code: str
    phone_code_hash: str


class Password2FARequest(BaseModel):
    password: str


class SessionStringRequest(BaseModel):
    session_string: str


class ToggleTurboRequest(BaseModel):
    enabled: bool


_AUTH_BG_TASKS: set[asyncio.Task] = set()


def _track_bg_task(coro, label: str) -> None:
    task = asyncio.create_task(coro)
    _AUTH_BG_TASKS.add(task)

    def _on_done(t: asyncio.Task) -> None:
        _AUTH_BG_TASKS.discard(t)
        if not t.cancelled():
            exc = t.exception()
            if exc is not None:
                logger.debug(f"Auth background task '{label}' notice: {exc}")

    task.add_done_callback(_on_done)


def _trigger_preload_chats():
    try:
        from app.routes.chats import preload_chats
        _track_bg_task(preload_chats(), "preload_chats")
    except Exception:
        pass


def _attach_sniffer():
    try:
        from app.services.sniffer_service import sniffer_service
        from app.services.series_tracker import series_tracker
        from app.services.telegram_sync import telegram_sync_service

        async def _attach():
            client = await TelegramClientManager.get_client()
            sniffer_service.attach_to_client(client)
            telegram_sync_service.attach_to_client(client)
            series_tracker.attach_to_client(client)

        _track_bg_task(_attach(), "attach_sniffer")
    except Exception:
        pass


@router.get("/status", response_model=AuthStatus)
async def check_auth(request: Request):
    """Returns the current Telegram MTProto authentication status."""
    try:
        from app.auth import is_authenticated, is_loopback_request
        from app.config import MULTI_TENANT_ENABLED

        raw_v3_token = None
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            raw_v3_token = auth_header[7:].strip()
        elif "tg_session" in request.cookies:
            raw_v3_token = request.cookies["tg_session"]
        elif "session_token" in request.query_params:
            raw_v3_token = request.query_params["session_token"]

        principal = None
        if raw_v3_token:
            try:
                from app.auth_v3.session_service import SessionService
                from app.db.session import get_sessionmaker
                session_maker = get_sessionmaker()
                async with session_maker() as db_session:
                    principal = await SessionService.validate_session(db_session, raw_v3_token)
            except Exception:
                pass

        if principal:
            from app.db.session import get_sessionmaker
            from app.db.repositories.telegram_repo import TelegramAccountRepository
            session_maker = get_sessionmaker()
            async with session_maker() as db_session:
                repo = TelegramAccountRepository(db_session)
                primary = await repo.get_primary_account(principal.user_id)
                if primary and primary.status in ("linked", "active"):
                    return AuthStatus(
                        authenticated=True,
                        phone=primary.phone_number,
                        username=primary.username,
                        user_id=primary.telegram_user_id,
                        first_name=primary.first_name,
                        last_name=None,
                        session_string=None
                    )
                else:
                    return AuthStatus(authenticated=False)

        is_loopback = is_loopback_request(request)
        must_auth = not is_loopback or MULTI_TENANT_ENABLED
        if must_auth and not is_authenticated(request):
            return AuthStatus(authenticated=False)

        from app.config import PHONE_NUMBER
        is_auth = await TelegramClientManager.is_authorized()
        if not is_auth:
            rust_has_accounts = False
            try:
                from app.services.rust_bridge import rust_bridge
                health = await rust_bridge.get_status()
                if isinstance(health, dict):
                    rust_has_accounts = int(health.get("active_accounts", 0)) > 0
            except Exception:
                pass
            return AuthStatus(
                authenticated=False,
                phone=PHONE_NUMBER if PHONE_NUMBER else None,
                relogin_required=rust_has_accounts,
                error=None if rust_has_accounts else "No active Telegram session found",
            )

        info = await TelegramClientManager.get_me_info()
        if info:
            return AuthStatus(
                authenticated=True,
                phone=info.get("phone") or (PHONE_NUMBER if PHONE_NUMBER else None),
                username=info.get("username"),
                user_id=info.get("id"),
                first_name=info.get("first_name"),
                last_name=info.get("last_name"),
                session_string=None
            )
        return AuthStatus(authenticated=False, phone=PHONE_NUMBER if PHONE_NUMBER else None)
    except Exception as e:
        logger.error(f"Auth check failed: {e}")
        return AuthStatus(authenticated=False, error=str(e))


@router.post("/qr/start", dependencies=[Depends(verify_admin_auth)])
async def start_primary_qr_login():
    """Initiates Telegram QR code login for the primary account."""
    try:
        res = await TelegramClientManager.start_qr_login()
        return res
    except Exception as e:
        logger.error(f"Failed to start QR login: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/qr/status", dependencies=[Depends(verify_admin_auth)])
async def get_primary_qr_status():
    """Returns current polling status for primary QR login."""
    status = TelegramClientManager.get_qr_status()
    if status.get("status") == "authorized":
        _trigger_preload_chats()
        _attach_sniffer()
    return status


@router.post("/qr/cancel", dependencies=[Depends(verify_admin_auth)])
async def cancel_primary_qr_login():
    """Cancels any active unauthenticated primary QR/OTP login session."""
    return await TelegramClientManager.cancel_qr_login()


@router.post("/send", dependencies=[Depends(verify_admin_auth)])
@router.post("/send-code", dependencies=[Depends(verify_admin_auth)])
async def send_auth_code(payload: SendCodeRequest):
    """Sends Telegram MTProto login code to the specified phone number."""
    phone = payload.phone.strip()
    if not phone.startswith("+"):
        phone = f"+{phone}"
    try:
        res = await TelegramClientManager.send_login_code(phone)
        return {"success": True, **res}
    except Exception as e:
        logger.error(f"Failed to send login code to {phone}: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/sign", dependencies=[Depends(verify_admin_auth)])
@router.post("/sign-in", dependencies=[Depends(verify_admin_auth)])
async def sign_in_code(payload: SignInRequest):
    """Verifies Telegram login code and signs into session."""
    try:
        res = await TelegramClientManager.sign_in_with_code(
            phone=payload.phone.strip(),
            code=payload.code.strip(),
            phone_code_hash=payload.phone_code_hash.strip()
        )
        if res.get("status") == "authorized":
            res["authenticated"] = True
            _trigger_preload_chats()
            _attach_sniffer()
        return res
    except DuplicateAccountError as dup_err:
        raise HTTPException(status_code=409, detail=str(dup_err))
    except SessionExpiredAuthError as exp_err:
        raise HTTPException(status_code=410, detail=str(exp_err))
    except Exception as e:
        logger.error(f"Sign-in with code failed: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/2fa", dependencies=[Depends(verify_admin_auth)])
async def sign_in_2fa(payload: Password2FARequest):
    """Verifies 2FA password and finalizes login."""
    try:
        res = await TelegramClientManager.sign_in_with_2fa(password=payload.password.strip())
        if res.get("status") == "authorized" or res.get("authenticated"):
            res["authenticated"] = True
            _trigger_preload_chats()
            _attach_sniffer()
        return res
    except DuplicateAccountError as dup_err:
        raise HTTPException(status_code=409, detail=str(dup_err))
    except SessionExpiredAuthError as exp_err:
        raise HTTPException(status_code=410, detail=str(exp_err))
    except Exception as e:
        logger.error(f"2FA sign-in failed: {e}")
        try:
            if await TelegramClientManager.is_authorized():
                me = await TelegramClientManager.get_me_info()
                return {"status": "authorized", "authenticated": True, "user": me}
        except Exception:
            pass
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/logout", dependencies=[Depends(verify_admin_auth)])
async def logout_telegram():
    """Logs out of Telegram MTProto."""
    try:
        from app.routes.chats import clear_chats_cache
        clear_chats_cache()
    except Exception:
        pass
    return await TelegramClientManager.logout()


@router.get("/secondary/status", dependencies=[Depends(verify_admin_auth)])
async def check_secondary_auth():
    """Returns secondary & additional Turbo Telegram account status and pooling mode."""
    import app.config as app_config
    try:
        turbo_accounts = await TelegramClientManager.get_turbo_accounts_list()
        primary_ok = await TelegramClientManager.is_authorized()
        return {
            "enabled": bool(app_config.ENABLE_MULTI_ACCOUNT_TURBO),
            "authenticated": len(turbo_accounts) > 0,
            "primary_authenticated": primary_ok,
            "user": turbo_accounts[0] if turbo_accounts else None,
            "accounts": turbo_accounts,
            "max_extra_accounts": MAX_TURBO_ACCOUNTS - 1,
            "total_logged_in": (1 if primary_ok else 0) + len(turbo_accounts),
        }
    except Exception as e:
        logger.error(f"Secondary auth check failed: {e}")
        return {
            "enabled": bool(app_config.ENABLE_MULTI_ACCOUNT_TURBO),
            "authenticated": False,
            "accounts": [],
            "max_extra_accounts": MAX_TURBO_ACCOUNTS - 1,
            "total_logged_in": 0,
            "error": str(e)
        }


@router.post("/secondary/qr/start", dependencies=[Depends(verify_admin_auth)])
async def start_secondary_qr():
    """Initiates Telegram QR code login for secondary account."""
    try:
        res = await TelegramClientManager.start_secondary_qr_login()
        return res
    except Exception as e:
        logger.error(f"Failed to start secondary QR login: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/secondary/qr/status", dependencies=[Depends(verify_admin_auth)])
async def get_secondary_qr():
    """Returns current polling status for secondary QR login."""
    return TelegramClientManager.get_secondary_qr_status()


@router.post("/secondary/send", dependencies=[Depends(verify_admin_auth)])
@router.post("/secondary/send-code", dependencies=[Depends(verify_admin_auth)])
async def send_secondary_auth_code(payload: SendCodeRequest):
    """Sends login code to secondary phone number."""
    phone = payload.phone.strip()
    if not phone.startswith("+"):
        phone = f"+{phone}"
    try:
        res = await TelegramClientManager.send_secondary_login_code(phone)
        return {"success": True, **res}
    except Exception as e:
        logger.error(f"Failed to send secondary login code to {phone}: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/secondary/sign", dependencies=[Depends(verify_admin_auth)])
@router.post("/secondary/sign-in", dependencies=[Depends(verify_admin_auth)])
async def sign_in_secondary_code(payload: SignInRequest):
    """Verifies secondary account login code."""
    try:
        res = await TelegramClientManager.sign_in_secondary_with_code(
            phone=payload.phone.strip(),
            code=payload.code.strip(),
            phone_code_hash=payload.phone_code_hash.strip()
        )
        return res
    except DuplicateAccountError as dup_err:
        raise HTTPException(status_code=409, detail=str(dup_err))
    except SessionExpiredAuthError as exp_err:
        raise HTTPException(status_code=410, detail=str(exp_err))
    except Exception as e:
        logger.error(f"Secondary sign-in with code failed: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/secondary/2fa", dependencies=[Depends(verify_admin_auth)])
async def sign_in_secondary_2fa(payload: Password2FARequest):
    """Verifies secondary account 2FA password."""
    try:
        res = await TelegramClientManager.sign_in_secondary_with_2fa(password=payload.password.strip())
        return res
    except DuplicateAccountError as dup_err:
        raise HTTPException(status_code=409, detail=str(dup_err))
    except SessionExpiredAuthError as exp_err:
        raise HTTPException(status_code=410, detail=str(exp_err))
    except Exception as e:
        logger.error(f"Secondary 2FA sign-in failed: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/secondary/session", dependencies=[Depends(verify_admin_auth)])
@router.post("/secondary/session-string", dependencies=[Depends(verify_admin_auth)])
async def import_secondary_session(payload: SessionStringRequest):
    """Activates secondary account directly via StringSession."""
    try:
        res = await TelegramClientManager.import_secondary_session_string(session_string=payload.session_string.strip())
        return res
    except DuplicateAccountError as dup_err:
        raise HTTPException(status_code=409, detail=str(dup_err))
    except Exception as e:
        logger.error(f"Secondary session string import failed: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/secondary/logout", dependencies=[Depends(verify_admin_auth)])
async def logout_secondary():
    """Unlinks and logs out secondary Telegram account."""
    return await TelegramClientManager.logout_secondary()


@router.get("/turbo/accounts", dependencies=[Depends(verify_admin_auth)])
async def list_turbo_accounts():
    accounts = await TelegramClientManager.get_all_logged_in_accounts()
    turbo_accounts = [a for a in accounts if int(a.get("slot", 1)) >= 2]
    primary_ok = any(int(a.get("slot", 0)) == 1 for a in accounts)
    return {
        "accounts": accounts,
        "turbo_accounts": turbo_accounts,
        "primary_authenticated": primary_ok,
        "max_accounts": MAX_TURBO_ACCOUNTS,
    }


@router.post("/turbo/accounts/add/qr/start", dependencies=[Depends(verify_admin_auth)])
async def start_add_turbo_qr():
    """Initiates QR login for the next available account slot (Slot 1 if unassigned, then 2..3)."""
    try:
        return await TelegramClientManager.start_add_turbo_qr_login()
    except Exception as e:
        logger.error(f"Failed to start Add-Account QR login: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/turbo/accounts/add/qr/status", dependencies=[Depends(verify_admin_auth)])
async def get_add_turbo_qr():
    """Returns QR polling status (including duplicate account rejection) for Add-Account flow."""
    status = TelegramClientManager.get_add_turbo_qr_status()
    if status.get("status") == "authorized" and int(status.get("slot") or 0) == 1:
        _trigger_preload_chats()
        _attach_sniffer()
    return status


@router.post("/turbo/accounts/add/cancel", dependencies=[Depends(verify_admin_auth)])
async def cancel_add_turbo_auth():
    """Cancels any pending Add-Account QR/OTP login session."""
    return await TelegramClientManager.cancel_add_turbo_auth()


@router.post("/turbo/accounts/add/send-code", dependencies=[Depends(verify_admin_auth)])
async def send_add_turbo_code(payload: SendCodeRequest):
    """Sends verification code for adding the next Telegram account."""
    phone = payload.phone.strip()
    if not phone.startswith("+"):
        phone = f"+{phone}"
    try:
        res = await TelegramClientManager.send_add_turbo_login_code(phone)
        return {"success": True, **res}
    except Exception as e:
        logger.error(f"Failed to send Add-Account login code to {phone}: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/turbo/accounts/add/sign-in", dependencies=[Depends(verify_admin_auth)])
async def sign_in_add_turbo_code(payload: SignInRequest):
    """Completes OTP login for adding another Telegram account, rejecting duplicates."""
    try:
        res = await TelegramClientManager.sign_in_add_turbo_with_code(
            phone=payload.phone.strip(),
            code=payload.code.strip(),
            phone_code_hash=payload.phone_code_hash.strip(),
        )
        if res.get("status") == "authorized" and int(res.get("slot") or 0) == 1:
            _trigger_preload_chats()
            _attach_sniffer()
        return res
    except DuplicateAccountError as dup_err:
        raise HTTPException(status_code=409, detail=str(dup_err))
    except SessionExpiredAuthError as exp_err:
        raise HTTPException(status_code=410, detail=str(exp_err))
    except Exception as e:
        logger.error(f"Add-Account code sign-in failed: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/turbo/accounts/add/2fa", dependencies=[Depends(verify_admin_auth)])
async def sign_in_add_turbo_2fa(payload: Password2FARequest):
    """Completes 2FA login for adding another Telegram account, rejecting duplicates."""
    try:
        res = await TelegramClientManager.sign_in_add_turbo_with_2fa(password=payload.password.strip())
        if res.get("status") == "authorized" and int(res.get("slot") or 0) == 1:
            _trigger_preload_chats()
            _attach_sniffer()
        return res
    except DuplicateAccountError as dup_err:
        raise HTTPException(status_code=409, detail=str(dup_err))
    except SessionExpiredAuthError as exp_err:
        raise HTTPException(status_code=410, detail=str(exp_err))
    except Exception as e:
        logger.error(f"Add-Account 2FA sign-in failed: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/turbo/accounts/add/session-string", dependencies=[Depends(verify_admin_auth)])
async def import_add_turbo_session(payload: SessionStringRequest):
    """Imports StringSession for adding another Telegram account, rejecting duplicates."""
    try:
        res = await TelegramClientManager.import_add_turbo_session_string(session_string=payload.session_string.strip())
        if res.get("status") == "authorized" and int(res.get("slot") or 0) == 1:
            _trigger_preload_chats()
            _attach_sniffer()
        return res
    except DuplicateAccountError as dup_err:
        raise HTTPException(status_code=409, detail=str(dup_err))
    except Exception as e:
        logger.error(f"Add-Account session string import failed: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/turbo/accounts/{slot}/logout", dependencies=[Depends(verify_admin_auth)])
async def logout_turbo_account_slot(slot: int):
    """Logs out and removes a specific connected Turbo account slot (2..3)."""
    try:
        return await TelegramClientManager.logout_turbo_slot(slot)
    except Exception as e:
        logger.error(f"Failed to logout Turbo slot #{slot}: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/secondary/toggle", dependencies=[Depends(verify_admin_auth)])
async def toggle_secondary_turbo(payload: ToggleTurboRequest):
    """Toggles Multi-Account Turbo 2x speed pooling."""
    from app.config import set_multi_account_turbo
    set_multi_account_turbo(payload.enabled)
    from app.services.rate_governor import rate_governor
    primary_info = TelegramClientManager.get_cached_me()
    primary_prem = bool(primary_info and primary_info.get("is_premium"))
    if payload.enabled and await TelegramClientManager.is_secondary_authorized():
        sec_info = await TelegramClientManager.get_secondary_me_info()
        sec_prem = bool(sec_info and sec_info.get("is_premium"))
        rate_governor.configure_for_tier(is_premium=primary_prem, secondary_premium=sec_prem)
    else:
        rate_governor.configure_for_tier(is_premium=primary_prem, secondary_premium=None)
    return {"enabled": payload.enabled}
