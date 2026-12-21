import os
from fastapi import Request, HTTPException
from typing import Optional

from app.config import (
    MULTI_TENANT_STREAMING_ENABLED,
)


def is_direct_loopback_client(request: Request) -> bool:
    """
    Returns True only if the TCP peer is local loopback (127.0.0.1 / ::1 / localhost)
    and no proxy/tunnel forwarding headers are present.
    """
    for header in (
        "cf-connecting-ip",
        "x-forwarded-for",
        "x-real-ip",
        "forwarded",
        "via",
        "true-client-ip",
        "x-client-ip",
        "x-forwarded-host",
    ):
        if header in request.headers:
            return False

    client_host = getattr(request.client, "host", None) if request.client else None
    is_test_env = bool(os.getenv("PYTEST_CURRENT_TEST")) or os.getenv("TG_TEST_MODE", "").lower() in ("1", "true", "yes")
    allowed_hosts = ("127.0.0.1", "::1", "localhost", "testserver", "testclient") if is_test_env else ("127.0.0.1", "::1", "localhost")
    if client_host not in allowed_hosts:
        return False

    # Even if a local reverse proxy (nginx/Caddy/Tailscale Serve) connects from 127.0.0.1
    # without forwarding headers, a non-loopback Host header must still require authentication.
    raw_host = (request.headers.get("host") or "").strip().lower()
    if raw_host:
        host_only = raw_host[1:].split("]", 1)[0] if raw_host.startswith("[") else raw_host.split(":", 1)[0]
        from app.config import ALLOWED_HOSTS
        allowed_host_headers = {"127.0.0.1", "localhost", "::1"}
        for ah in ALLOWED_HOSTS:
            if ah:
                allowed_host_headers.add(ah.strip().lower())
        if is_test_env:
            allowed_host_headers.update({"testserver", "testclient", "test"})
        if host_only not in allowed_host_headers:
            return False

    return True


def is_loopback_request(request: Request) -> bool:
    """
    Checks if the request is strictly from local loopback (127.0.0.1 / ::1 / localhost)
    and did NOT arrive through an external proxy, tunnel, or forwarded header.
    Test client hosts are accepted only during test execution.
    When MULTI_TENANT_STREAMING_ENABLED or BEHIND_REVERSE_PROXY is True, loopback bypass is disabled
    to enforce strict authentication.
    """
    from app.config import BEHIND_REVERSE_PROXY
    if MULTI_TENANT_STREAMING_ENABLED or BEHIND_REVERSE_PROXY:
        return False
    return is_direct_loopback_client(request)


def _extract_lan_device_token(request: Request) -> Optional[str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        client_token = auth_header[7:].strip()
        if client_token.startswith("tvlan_"):
            return client_token
    api_key_header = request.headers.get("X-API-Key", "").strip()
    if api_key_header and api_key_header.startswith("tvlan_"):
        return api_key_header
    cookie_lan = request.cookies.get("tg_lan_device", "").strip()
    if cookie_lan and cookie_lan.startswith("tvlan_"):
        return cookie_lan
    return None


def is_device_token_allowed_for_request(request: Request) -> bool:
    """
    Scoped permissions for paired LAN device tokens (`tvlan_*`):
    Only permits library read/thumb, media stream/download, playback progress, and health.
    Blocks account, session, auth, settings, upload, delete, and admin routes.
    """
    path = request.scope.get("path", "") if hasattr(request, "scope") else getattr(request, "path", "")
    method = (request.scope.get("method", "GET") if hasattr(request, "scope") else getattr(request, "method", "GET")).upper()

    if method in ("GET", "HEAD"):
        if path in ("/api/system/health", "/api/library", "/api/library/shows", "/api/library/status"):
            return True
        if path.startswith(("/api/library/shows/", "/api/library/thumb/", "/api/media/", "/stream/", "/dl/")):
            return True
    if path.startswith("/api/playback/") and method in ("GET", "POST"):
        return True
    return False


def is_authenticated(request: Request) -> bool:
    """
    Validates whether the incoming request is authorized:
    1. Valid media-scoped playback grant (?grant= or ?playback_token=) for GET/HEAD media paths.
    2. Authenticated v3 Principal on request.state.
    3. Local loopback request (always allowed in localhost-only mode).
    4. Paired LAN device token (tvlan_ via Bearer, X-API-Key, or tg_lan_device cookie).
    """
    is_loopback = is_loopback_request(request)

    # VLC and native mobile players cannot reliably attach custom auth headers. Accept a
    # short-lived capability only for GET/HEAD requests to one exact /dl/{chat}/{message}
    # resource. It cannot authorize API routes, transmux endpoints, or another media item.
    req_method = request.scope.get("method", "GET") if hasattr(request, "scope") else getattr(request, "method", "GET")
    grant_token = request.query_params.get("grant") or request.query_params.get("playback_token", "")

    if req_method in ("GET", "HEAD"):
        path = request.scope.get("path", "") if hasattr(request, "scope") else getattr(request, "path", "")
        parts = path.split("/")
        media_identity = None
        is_download_path = False
        if (path.startswith("/dl/") or path.startswith("/stream/")) and len(parts) >= 4 and parts[2] and parts[3].isdigit():
            media_identity = (parts[2], int(parts[3]))
            is_download_path = path.startswith("/dl/")
        elif path.startswith("/api/media/subtitles/download/") and len(parts) >= 7 and parts[5] and parts[6].isdigit():
            media_identity = (parts[5], int(parts[6]))
            is_download_path = True
        elif (
            path.startswith("/api/media/subtitles/")
            and len(parts) >= 7
            and parts[4] not in ("status", "prefetch", "download")
            and parts[5].isdigit()
            and (parts[6].endswith(".vtt") or parts[6].endswith(".srt"))
        ):
            media_identity = (parts[4], int(parts[5]))

        if grant_token:
            # When an explicit grant token is supplied, it MUST be valid for this media identity.
            # Never bypass validation on loopback if an invalid/revoked grant token was provided.
            if media_identity:
                from app.auth_v3.models import Principal
                from app.services.playback_grants import TenantPlaybackGrant, playback_grant_service

                tenant_id = None
                raw_principal = getattr(getattr(request, "state", None), "principal", None)
                if isinstance(raw_principal, Principal):
                    tenant_id = raw_principal.user_id

                try:
                    grant = playback_grant_service.verify_playback_token(
                        grant_token,
                        media_identity[0],
                        media_identity[1],
                        operation="download" if is_download_path else "stream",
                        tenant_id=tenant_id,
                        allow_stream_fallback=bool(is_download_path and not request.query_params.get("download")),
                    )
                    if grant is not None:
                        if isinstance(grant, TenantPlaybackGrant):
                            request.state.grant = grant
                        return True
                except Exception:
                    pass
            return False

        if is_loopback and path.startswith(("/dl/", "/stream/")):
            return True

    if grant_token:
        # A grant token was supplied but did not validate as a media capability
        return False

    if _get_verified_principal(request) is not None:
        return True

    # Paired LAN device tokens (tvlan_*)
    lan_token = _extract_lan_device_token(request)
    if lan_token:
        from app.services.lan_devices import verify_device_token
        dev = verify_device_token(lan_token)
        if dev is not None:
            request.state.lan_device = dev
            return is_device_token_allowed_for_request(request)
        return False

    if is_loopback:
        return True

    return False


def _get_verified_principal(request: Request):
    """Returns validated v3 Principal attached to request.state, ignoring MagicMock/untyped stand-ins."""
    from app.auth_v3.models import Principal
    candidate = getattr(getattr(request, "state", None), "principal", None)
    return candidate if isinstance(candidate, Principal) else None


async def resolve_v3_principal(request: Request):
    """
    Resolves and attaches request.state.principal from a cryptographically hashed v3 session token.
    Returns None if absent or invalid.
    """
    existing = _get_verified_principal(request)
    if existing is not None:
        return existing

    raw_v3_token = None
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        raw_v3_token = auth_header[7:].strip()
    elif "tg_session" in request.cookies:
        raw_v3_token = request.cookies["tg_session"].strip()

    if not raw_v3_token:
        return None

    try:
        from app.auth_v3.session_service import SessionService
        from app.db.session import get_sessionmaker
        import app.config as cfg
        session_maker = get_sessionmaker()
        async with session_maker() as db_session:
            principal = await SessionService.validate_session(db_session, raw_v3_token)
            await db_session.commit()
            if principal:
                if cfg.DEVICE_VERIFICATION_REQUIRED and not principal.is_device_verified:
                    return None
                request.state.principal = principal
                return principal
    except Exception:
        pass
    return None


async def verify_auth(request: Request):
    """
    FastAPI dependency for private APIs, playback controls, cache mutations, and system actions.
    Localhost/loopback requests are allowed without API token gating.
    Non-loopback requests or requests with an explicit playback grant require a valid
    v3 principal, paired LAN device token, or valid media playback grant.
    """
    # 1. Attempt to resolve v3 multi-tenant session token
    if await resolve_v3_principal(request):
        return

    lan_token = _extract_lan_device_token(request)
    if lan_token:
        from app.services.lan_devices import verify_device_token
        dev = verify_device_token(lan_token)
        if dev is None:
            raise HTTPException(
                status_code=401,
                detail="Unauthorized: Device token is invalid, expired, or revoked.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        request.state.lan_device = dev
        if not is_device_token_allowed_for_request(request):
            raise HTTPException(
                status_code=403,
                detail="Forbidden: Device token scope does not permit this route.",
            )
        return

    grant_token = request.query_params.get("grant") or request.query_params.get("playback_token", "")
    is_loopback = is_loopback_request(request)
    must_authenticate = not is_loopback or bool(grant_token)

    if must_authenticate:
        # A valid media-scoped playback capability is also an authentication credential
        # for its single media resource.
        if is_authenticated(request):
            return
        if grant_token:
            raise HTTPException(
                status_code=403,
                detail="Forbidden: Playback token is invalid, expired, or revoked."
            )
        raise HTTPException(
            status_code=401,
            detail="Unauthorized: Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def verify_admin_auth(request: Request):
    """
    FastAPI dependency for server-administration endpoints (settings, tunnel, reverse proxy).
    Multi-tenant v3 callers must possess the 'admin' role; paired LAN device tokens cannot
    access admin routes.
    """
    await verify_auth(request)
    if getattr(getattr(request, "state", None), "lan_device", None) is not None:
        raise HTTPException(
            status_code=403,
            detail="Forbidden: Device tokens cannot access administrator routes.",
        )
    principal = _get_verified_principal(request)
    if principal is not None and principal.role != "admin":
        raise HTTPException(
            status_code=403,
            detail="Forbidden: Administrator privileges required."
        )
