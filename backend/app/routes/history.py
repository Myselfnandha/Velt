import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import delete, event, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.auth import _get_verified_principal, verify_auth
import app.config as app_config
from app.db.base import Base
from app.db.models.history import CinemaVideosCache, UploadHistory
from app.db.session import get_engine, get_sessionmaker
from app.models import UploadHistoryItem
from app.services.queue_manager import UploadItem

logger = logging.getLogger("history")

router = APIRouter(prefix="/api/history", tags=["history"], dependencies=[Depends(verify_auth)])

_DEFAULT_DB_PATH = str(Path(app_config.DB_PATH).resolve())
_override_pools: Dict[str, Tuple[AsyncEngine, async_sessionmaker[AsyncSession]]] = {}


def _get_history_pool() -> Tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """
    Returns the shared SQLAlchemy async engine & sessionmaker.
    If a test overrides app_config.DB_PATH away from the startup default,
    returns a cached SQLAlchemy pool for that test DB path.
    """
    # tests can swap app_config.DB_PATH at runtime; give each override its own cached pool
    current_path = str(Path(app_config.DB_PATH).resolve())
    if current_path == _DEFAULT_DB_PATH:
        return get_engine(), get_sessionmaker()

    cached = _override_pools.get(current_path)
    if cached is not None:
        return cached

    engine = create_async_engine(
        f"sqlite+aiosqlite:///{current_path}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA busy_timeout=10000;")
        cursor.close()

    session_maker = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    _override_pools[current_path] = (engine, session_maker)
    return engine, session_maker


async def init_db():
    """Initializes history and cinema cache tables via SQLAlchemy metadata on the shared pool."""
    engine, _ = _get_history_pool()
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn,
                tables=[UploadHistory.__table__, CinemaVideosCache.__table__],
            )
        )
    logger.info("Initialized upload history & cinema cache tables via SQLAlchemy pool")


async def record_task_history(item: UploadItem):
    """Records or updates an upload task status using the shared SQLAlchemy async session."""
    try:
        created_str = datetime.fromtimestamp(item.created_at).strftime("%Y-%m-%d %H:%M:%S")
        completed_str = (
            datetime.fromtimestamp(item.completed_at).strftime("%Y-%m-%d %H:%M:%S")
            if item.completed_at
            else None
        )
        first_msg_id = item.message_ids[0] if item.message_ids else None
        uid = str(getattr(item, "user_id", None) or "default")

        _, session_maker = _get_history_pool()
        async with session_maker() as session:
            existing = await session.get(UploadHistory, item.id)
            if existing is not None:
                existing.status = item.status.value
                existing.message_id = first_msg_id
                existing.error_message = item.error_message
                existing.completed_at = completed_str
                existing.parts_count = item.total_parts
            else:
                session.add(
                    UploadHistory(
                        id=item.id,
                        user_id=uid,
                        filename=item.display_filename,
                        file_size=item.file_size,
                        mime_type=item.mime_type,
                        chat_id=str(item.chat_id),
                        chat_name=item.chat_name,
                        message_id=first_msg_id,
                        caption=item.caption,
                        send_as=item.send_as,
                        status=item.status.value,
                        error_message=item.error_message,
                        created_at=created_str,
                        completed_at=completed_str,
                        parts_count=item.total_parts,
                    )
                )
            await session.commit()
    except Exception as e:
        logger.error(f"Failed to record history for task {item.id}: {e}")


@router.get("", response_model=List[UploadHistoryItem])
async def get_history(
    request: Request,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """Fetch upload history ordered by newest first, scoped strictly by tenant."""
    limit = limit if isinstance(limit, int) else 50
    offset = offset if isinstance(offset, int) else 0
    principal = _get_verified_principal(request)
    try:
        _, session_maker = _get_history_pool()
        async with session_maker() as session:
            stmt = select(UploadHistory)
            if principal is not None and not principal.is_admin:
                stmt = stmt.where(UploadHistory.user_id == str(principal.user_id))
            stmt = stmt.order_by(UploadHistory.created_at.desc()).limit(limit).offset(offset)
            rows = (await session.execute(stmt)).scalars().all()
            return [
                UploadHistoryItem(
                    id=row.id,
                    user_id=row.user_id,
                    filename=row.filename,
                    file_size=row.file_size,
                    mime_type=row.mime_type,
                    chat_id=row.chat_id,
                    chat_name=row.chat_name,
                    message_id=row.message_id,
                    telegram_file_id=row.telegram_file_id,
                    caption=row.caption,
                    send_as=row.send_as,
                    status=row.status,
                    error_message=row.error_message,
                    created_at=row.created_at,
                    completed_at=row.completed_at,
                    parts_count=row.parts_count,
                )
                for row in rows
            ]
    except Exception as e:
        logger.error(f"Error fetching upload history: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to load upload history ({type(e).__name__}).")


@router.delete("/clear")
async def clear_history(request: Request):
    """Clears upload history records scoped strictly to the authenticated caller."""
    principal = _get_verified_principal(request)
    try:
        _, session_maker = _get_history_pool()
        async with session_maker() as session:
            stmt = delete(UploadHistory)
            if principal is not None and not principal.is_admin:
                stmt = stmt.where(UploadHistory.user_id == str(principal.user_id))
            result = await session.execute(stmt)
            await session.commit()
            deleted_count = result.rowcount if result.rowcount is not None and result.rowcount >= 0 else 0
        return {"status": "success", "deleted": deleted_count, "message": "Upload history cleared"}
    except Exception as e:
        logger.error(f"Error clearing upload history: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to clear upload history.")


async def get_cinema_cached_videos_db(
    chat_id: str,
    user_id: Optional[str] = None,
    account_id: Optional[str] = None,
) -> Optional[dict]:
    """Retrieves cached video metadata list for a `(tenant, account, chat)` scope."""
    uid = str(user_id) if user_id else "default"
    aid = str(account_id) if account_id else "default"
    try:
        _, session_maker = _get_history_pool()
        async with session_maker() as session:
            row = await session.get(CinemaVideosCache, (uid, aid, str(chat_id)))
            # fall back to default account scope when a specific account hasn't cached yet
            if row is None and aid != "default":
                row = await session.get(CinemaVideosCache, (uid, "default", str(chat_id)))
            if row is not None:
                parsed = await asyncio.to_thread(json.loads, row.videos_json)
                return {
                    "chat_id": str(chat_id),
                    "account_id": aid,
                    "count": row.video_count,
                    "videos": parsed,
                    "updated_at": row.updated_at,
                }
    except Exception as e:
        logger.debug(f"SQLAlchemy cinema cache read notice: {e}")
    return None


async def save_cinema_cached_videos_db(
    chat_id: str,
    videos: list,
    user_id: Optional[str] = None,
    account_id: Optional[str] = None,
):
    """Persists fetched video metadata list for a `(tenant, account, chat)` scope."""
    uid = str(user_id) if user_id else "default"
    aid = str(account_id) if account_id else "default"
    try:
        videos_json = json.dumps(videos)
        count = len(videos)
        now = datetime.now(timezone.utc).timestamp()
        _, session_maker = _get_history_pool()
        async with session_maker() as session:
            existing = await session.get(CinemaVideosCache, (uid, aid, str(chat_id)))
            if existing is not None:
                existing.videos_json = videos_json
                existing.video_count = count
                existing.updated_at = now
            else:
                session.add(
                    CinemaVideosCache(
                        user_id=uid,
                        account_id=aid,
                        chat_id=str(chat_id),
                        videos_json=videos_json,
                        video_count=count,
                        updated_at=now,
                    )
                )
            await session.commit()
    except Exception as e:
        logger.debug(f"SQLAlchemy cinema cache write notice: {e}")
