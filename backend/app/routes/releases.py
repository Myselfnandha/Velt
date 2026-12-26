"""
Release Tracker API Routes.

Endpoints:
- GET    /api/releases
- GET    /api/releases/image
- GET    /api/releases/watchlist
- POST   /api/releases/watchlist
- DELETE /api/releases/watchlist/{item_id}
- POST   /api/releases/watchlist/refresh
- GET    /api/releases/{media_type}/{tmdb_id}
"""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from app.auth import verify_auth
from app.services.release_catalog import (
    ImageProxyError,
    ReleaseItem,
    ReleaseListResponse,
    WatchlistCreateRequest,
    WatchlistItem,
    release_catalog_service,
)

router = APIRouter(prefix="/api/releases", tags=["releases"], dependencies=[Depends(verify_auth)])


@router.get("", response_model=ReleaseListResponse)
async def get_releases(
    window: str = Query("this_week"),
    type: str = Query("all"),
    lang: str = Query("all"),
    region: Optional[str] = Query(None),
    not_on_ott: bool = Query(False),
    page: int = Query(1, ge=1),
) -> ReleaseListResponse:
    try:
        return await release_catalog_service.list_releases(
            window=window,
            media_type=type,
            lang=lang,
            region=region,
            not_on_ott=not_on_ott,
            page=page,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/watchlist")
async def get_watchlist() -> dict:
    items = await release_catalog_service.list_watchlist()
    return {"items": [item.model_dump() for item in items]}


@router.post("/watchlist")
async def add_watchlist_item(payload: WatchlistCreateRequest) -> dict:
    item: WatchlistItem = await release_catalog_service.add_to_watchlist(payload)
    return {"item": item.model_dump()}


@router.delete("/watchlist/{item_id}")
async def delete_watchlist_item(item_id: int) -> dict:
    deleted = await release_catalog_service.remove_from_watchlist(item_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Watchlist item not found")
    return {"ok": True}


@router.post("/watchlist/refresh")
async def refresh_watchlist() -> dict:
    checked, newly_available = await release_catalog_service.refresh_watchlist()
    return {
        "checked": checked,
        "newly_available": [item.model_dump() for item in newly_available],
    }


@router.get("/image")
async def get_release_image(
    url: str = Query(..., description="HTTPS image URL on an allowlisted CDN host"),
) -> Response:
    try:
        data, content_type, cache_status = await release_catalog_service.fetch_cached_image(url)
    except ImageProxyError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    return Response(
        content=data,
        media_type=content_type,
        headers={
            "Cache-Control": "public, max-age=604800",
            "X-Image-Cache": cache_status,
        },
    )


@router.get("/{media_type}/{tmdb_id}", response_model=ReleaseItem)
async def get_release_detail(
    media_type: Literal["movie", "series"],
    tmdb_id: int,
    region: Optional[str] = Query(None),
) -> ReleaseItem:
    item, status_code = await release_catalog_service.get_detail_with_status(
        media_type=media_type,
        tmdb_id=tmdb_id,
        region=region,
    )
    # distinguish missing tmdb key (503) from genuine unknown release (404)
    if item is None:
        if status_code == 503:
            raise HTTPException(
                status_code=503,
                detail="TMDB_API_KEY is not configured and no fallback source can serve this lookup.",
            )
        raise HTTPException(status_code=404, detail="Release not found")
    return item
