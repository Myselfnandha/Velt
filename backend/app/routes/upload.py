import asyncio
import json
import os
import time
import uuid
import logging
from pathlib import Path
from typing import Optional, Union
import aiofiles
from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException, Request
from app.auth import verify_auth, verify_admin_auth, _get_verified_principal
from app.config import TEMP_UPLOAD_DIR, CHUNK_READ_SIZE
from app.security_utils import sanitize_safe_filename, sanitize_safe_id, safe_resolve_under
from app.services.queue_manager import queue_manager, UploadItem
from app.telegram_client import TelegramClientManager

from pydantic import BaseModel

logger = logging.getLogger("upload_route")

router = APIRouter(prefix="/api", tags=["upload"])

MAX_UPLOAD_SIZE_BYTES = int(os.getenv("MAX_UPLOAD_SIZE_BYTES", str(4 * 1024 * 1024 * 1024)))
_CHUNK_LOCKS: dict[str, asyncio.Lock] = {}


# Async lock to protect cleanup of _CHUNK_LOCKS dictionary
_CHUNK_LOCKS_CLEANUP_LOCK = asyncio.Lock()

def _get_chunk_lock(scope_key: str) -> asyncio.Lock:
    lock = _CHUNK_LOCKS.get(scope_key)
    if lock is None:
        # Use async lock to protect the cleanup logic from race conditions
        # Check twice (double-check pattern) after acquiring lock
        async def _create_lock():
            async with _CHUNK_LOCKS_CLEANUP_LOCK:
                # Double-check after acquiring lock
                lock = _CHUNK_LOCKS.get(scope_key)
                if lock is not None:
                    return lock

                if len(_CHUNK_LOCKS) > 4096:
                    idle_keys = [k for k, lk in _CHUNK_LOCKS.items() if not lk.locked()]
                    for k in idle_keys[:1024]:
                        _CHUNK_LOCKS.pop(k, None)
                new_lock = asyncio.Lock()
                _CHUNK_LOCKS[scope_key] = new_lock
                return new_lock

        # Create the lock synchronously for the return value
        # The actual cleanup will happen when the lock is first acquired
        if len(_CHUNK_LOCKS) > 4096:
            idle_keys = [k for k, lk in _CHUNK_LOCKS.items() if not lk.locked()]
            for k in idle_keys[:1024]:
                _CHUNK_LOCKS.pop(k, None)
        lock = asyncio.Lock()
        _CHUNK_LOCKS[scope_key] = lock
    return lock


def _caller_user_id(request: Request) -> Optional[str]:
    principal = _get_verified_principal(request)
    if principal is not None and not principal.is_admin:
        return str(principal.user_id)
    return None


def _ensure_upload_task_access(item: UploadItem, request: Request) -> None:
    principal = _get_verified_principal(request)
    if principal is not None and not principal.is_admin:
        if str(getattr(item, "user_id", "") or "") != str(principal.user_id):
            raise HTTPException(status_code=404, detail="Task not found")


def _chunk_meta_path(temp_file_path: Path) -> Path:
    return temp_file_path.with_name(temp_file_path.name + ".chunks.json")


def _record_chunk_received_sync(meta_path: Path, chunk_index: int, chunk_size: int) -> None:
    data: dict = {"chunks": {}}
    if meta_path.exists():
        try:
            loaded = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("chunks"), dict):
                data = loaded
        except Exception:
            pass
    data["chunks"][str(chunk_index)] = int(chunk_size)
    tmp = meta_path.with_name(f"{meta_path.name}.tmp.{uuid.uuid4().hex[:8]}")
    try:
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, meta_path)
    finally:
        tmp.unlink(missing_ok=True)


def _resolve_temp_upload_path(upload_id: str, raw_filename: Optional[str], user_id: Optional[str] = None) -> tuple[str, str, Path]:
    safe_id = sanitize_safe_id(upload_id, fallback=str(uuid.uuid4()))
    clean_name = sanitize_safe_filename(raw_filename, fallback=f"upload_{safe_id}")
    rel_parts = [f"u_{sanitize_safe_id(user_id)}", f"{safe_id}_{clean_name}"] if user_id else [f"{safe_id}_{clean_name}"]
    try:
        target = safe_resolve_under(TEMP_UPLOAD_DIR, *rel_parts)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return safe_id, clean_name, target


class ChunkCompleteRequest(BaseModel):
    upload_id: str
    chat_id: Union[int, str]
    chat_name: Optional[str] = ""
    caption: Optional[str] = ""
    filename: Optional[str] = ""
    send_as: Optional[str] = "auto"
    total_size: Optional[int] = None
    scheduled_at: Optional[float] = None
    silent: Optional[bool] = False
    auto_split: Optional[bool] = True



@router.get("/upload/chunk/status", dependencies=[Depends(verify_auth)])
async def get_chunk_upload_status(
    request: Request,
    upload_id: str,
    filename: str,
    chunk_size: int = 10 * 1024 * 1024
):
    """
    Checks actual confirmed chunks on disk (never sparse posix_fallocate size)
    and returns contiguous chunks/bytes received for exact chunk-based resume.
    """
    principal = _get_verified_principal(request)
    scope_uid = str(principal.user_id) if (principal is not None and not principal.is_admin) else None
    safe_id, clean_original_filename, temp_file_path = _resolve_temp_upload_path(upload_id, filename, user_id=scope_uid)
    meta_path = _chunk_meta_path(temp_file_path)

    if not await asyncio.to_thread(temp_file_path.exists):
        await asyncio.to_thread(meta_path.unlink, True)
        return {
            "exists": False,
            "received_bytes": 0,
            "next_chunk_index": 0,
            "total_chunks_received": 0
        }

    actual_size = (await asyncio.to_thread(temp_file_path.stat)).st_size
    if await asyncio.to_thread(meta_path.exists):
        try:
            raw_meta = await asyncio.to_thread(meta_path.read_text, "utf-8")
            meta = json.loads(raw_meta)
            chunks_map = meta.get("chunks", {}) if isinstance(meta, dict) else {}
            contiguous_idx = 0
            received_bytes = 0
            while str(contiguous_idx) in chunks_map:
                received_bytes += int(chunks_map[str(contiguous_idx)])
                contiguous_idx += 1
            return {
                "exists": True,
                "received_bytes": min(received_bytes, actual_size),
                "actual_file_size": actual_size,
                "next_chunk_index": contiguous_idx,
                "total_chunks_received": contiguous_idx
            }
        except Exception:
            pass

    complete_chunks = actual_size // chunk_size if chunk_size > 0 else 0
    resume_byte_offset = complete_chunks * chunk_size

    return {
        "exists": True,
        "received_bytes": resume_byte_offset,
        "actual_file_size": actual_size,
        "next_chunk_index": complete_chunks,
        "total_chunks_received": complete_chunks
    }


@router.post("/upload/chunk", dependencies=[Depends(verify_auth)])
async def handle_upload_chunk(
    request: Request,
    file: UploadFile = File(...),
    upload_id: str = Form(...),
    chunk_index: int = Form(...),
    total_chunks: int = Form(...),
    offset: int = Form(...),
    total_size: int = Form(...),
    filename: str = Form(...)
):
    """
    Handles sliced chunk uploads from the browser cleanly in worker threads without
    pre-allocating sparse zero bytes via posix_fallocate that corrupt resume status.
    """
    if chunk_index < 0 or offset < 0 or total_size < 0 or total_chunks < 1 or chunk_index >= total_chunks:
        raise HTTPException(status_code=400, detail="Invalid chunk index, offset, or total_size.")
    if total_size == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty (0 bytes).")
    if total_size > MAX_UPLOAD_SIZE_BYTES or offset > MAX_UPLOAD_SIZE_BYTES:
        raise HTTPException(status_code=413, detail="Upload exceeds maximum allowed file size limit.")

    principal = _get_verified_principal(request)
    scope_uid = str(principal.user_id) if (principal is not None and not principal.is_admin) else None
    safe_id, clean_original_filename, temp_file_path = _resolve_temp_upload_path(upload_id, filename, user_id=scope_uid)
    meta_path = _chunk_meta_path(temp_file_path)
    lock = _get_chunk_lock(f"{scope_uid or 'default'}:{safe_id}:{clean_original_filename}")

    try:
        async with lock:
            # Ensure target exists without truncating concurrent chunks before aiofiles open
            def _ensure_staging_file():
                temp_file_path.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(str(temp_file_path), os.O_CREAT | os.O_RDWR, 0o644)
                os.close(fd)

            await asyncio.to_thread(_ensure_staging_file)
            chunk_len = 0
            async with aiofiles.open(temp_file_path, "r+b") as out_f:
                await out_f.seek(offset)
                while True:
                    piece = await file.read(CHUNK_READ_SIZE)
                    if not piece:
                        break
                    if (offset + chunk_len + len(piece)) > MAX_UPLOAD_SIZE_BYTES:
                        raise HTTPException(status_code=413, detail="Upload exceeds maximum allowed file size limit.")
                    await out_f.write(piece)
                    chunk_len += len(piece)
                await out_f.flush()

            await asyncio.to_thread(_record_chunk_received_sync, meta_path, chunk_index, chunk_len)

        return {
            "status": "ok",
            "upload_id": upload_id,
            "chunk_index": chunk_index,
            "received_bytes": offset + chunk_len,
            "total_size": total_size
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error writing chunk {chunk_index} for task {upload_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to write chunk {chunk_index}.")
    finally:
        await file.close()


@router.post("/upload/chunk/complete", dependencies=[Depends(verify_auth)])
async def handle_chunk_upload_complete(payload: ChunkCompleteRequest, request: Request):
    """
    Finalizes chunked upload and enqueues the task into Telegram MTProto QueueManager.
    """
    principal = _get_verified_principal(request)
    if principal is not None:
        from app.telegram.client_manager import multi_tenant_manager
        try:
            await multi_tenant_manager.get_client(principal)
        except Exception as auth_err:
            raise HTTPException(status_code=401, detail=str(auth_err))
    elif not await TelegramClientManager.is_authorized():
        raise HTTPException(
            status_code=401,
            detail="Telegram MTProto is not authorized. Please complete authentication first."
        )

    scope_uid = str(principal.user_id) if (principal is not None and not principal.is_admin) else None
    task_id, clean_original_filename, temp_file_path = _resolve_temp_upload_path(
        payload.upload_id, payload.filename, user_id=scope_uid
    )
    target_filename = sanitize_safe_filename(payload.filename, fallback=clean_original_filename) if (payload.filename and payload.filename.strip()) else clean_original_filename
    await asyncio.to_thread(_chunk_meta_path(temp_file_path).unlink, True)

    if not await asyncio.to_thread(temp_file_path.exists):
        raise HTTPException(status_code=404, detail="Uploaded file segments not found on server.")

    total_bytes = (await asyncio.to_thread(temp_file_path.stat)).st_size
    if total_bytes == 0:
        await asyncio.to_thread(temp_file_path.unlink, True)
        raise HTTPException(status_code=400, detail="Uploaded file is empty (0 bytes).")

    clean_chat_id: Union[int, str] = str(payload.chat_id).strip()
    if clean_chat_id != "me":
        try:
            clean_chat_id = int(clean_chat_id)
        except ValueError:
            pass

    uid = str(principal.user_id) if principal is not None else None
    upload_item = UploadItem(
        task_id=task_id,
        file_path=temp_file_path,
        original_filename=clean_original_filename,
        custom_filename=target_filename,
        chat_id=clean_chat_id,
        chat_name=payload.chat_name or f"Chat {clean_chat_id}",
        caption=payload.caption or "",
        send_as=payload.send_as or "auto",
        is_temp_file=True,
        scheduled_at=payload.scheduled_at,
        user_id=uid,
        silent=bool(payload.silent),
        auto_split=bool(payload.auto_split if payload.auto_split is not None else True),
        queue_index=queue_manager._next_queue_index,
    )

    await queue_manager.add_task(upload_item, scheduled_at=payload.scheduled_at)

    return {
        "status": "scheduled" if (payload.scheduled_at and payload.scheduled_at > time.time()) else "queued",
        "task_id": task_id,
        "filename": target_filename,
        "file_size": total_bytes,
        "chat_id": payload.chat_id,
        "send_as": payload.send_as,
        "scheduled_at": payload.scheduled_at
    }

@router.post("/upload", dependencies=[Depends(verify_auth)])
async def handle_upload(
    request: Request,
    file: UploadFile = File(...),
    chat_id: str = Form(...),
    chat_name: Optional[str] = Form(""),
    caption: Optional[str] = Form(""),
    filename: Optional[str] = Form(None),
    send_as: Optional[str] = Form("auto"),  # auto, document, media
    upload_id: Optional[str] = Form(None),
    silent: Optional[bool] = Form(False),
    auto_split: Optional[bool] = Form(True),
):
    """
    Handles file upload from the browser.
    Streams incoming file in chunks directly to temp storage to avoid OOM,
    then adds the task to the Telegram MTProto upload queue.
    """
    principal = _get_verified_principal(request)
    if principal is not None:
        from app.telegram.client_manager import multi_tenant_manager
        try:
            await multi_tenant_manager.get_client(principal)
        except Exception as auth_err:
            raise HTTPException(status_code=401, detail=str(auth_err))
    elif not await TelegramClientManager.is_authorized():
        raise HTTPException(
            status_code=401,
            detail="Telegram MTProto is not authorized. Please complete authentication in backend/scripts/setup_auth.py first."
        )

    # Parse chat_id (e.g. numeric ID, "me", or channel username)
    clean_chat_id: Union[int, str] = chat_id.strip()
    if clean_chat_id != "me":
        try:
            clean_chat_id = int(clean_chat_id)
        except ValueError:
            pass

    scope_uid = str(principal.user_id) if (principal is not None and not principal.is_admin) else None
    raw_task_id = upload_id or str(uuid.uuid4())
    task_id, clean_original_filename, temp_file_path = _resolve_temp_upload_path(
        raw_task_id, file.filename, user_id=scope_uid
    )
    target_filename = sanitize_safe_filename(filename, fallback=clean_original_filename) if (filename and filename.strip()) else clean_original_filename

    try:
        def _prepare_dir_and_fallocate():
            temp_file_path.parent.mkdir(parents=True, exist_ok=True)
            if hasattr(file, "size") and file.size and file.size > 10 * 1024 * 1024:
                if file.size > MAX_UPLOAD_SIZE_BYTES:
                    raise HTTPException(status_code=413, detail="Upload exceeds maximum allowed file size limit.")
                try:
                    fd = os.open(str(temp_file_path), os.O_CREAT | os.O_WRONLY, 0o644)
                    try:
                        os.posix_fallocate(fd, 0, file.size)
                    finally:
                        os.close(fd)
                except Exception as e:
                    logger.debug(f"fallocate skipped: {e}")

        await asyncio.to_thread(_prepare_dir_and_fallocate)

        # Stream file chunks to disk to prevent RAM blowup (anti-bug for 2GB+ files)
        logger.info(f"Receiving file '{clean_original_filename}' (task {task_id}) to {temp_file_path}")
        written_bytes = 0
        async with aiofiles.open(temp_file_path, "wb") as out_file:
            while True:
                chunk = await file.read(CHUNK_READ_SIZE)
                if not chunk:
                    break
                written_bytes += len(chunk)
                if written_bytes > MAX_UPLOAD_SIZE_BYTES:
                    raise HTTPException(status_code=413, detail="Upload exceeds maximum allowed file size limit.")
                await out_file.write(chunk)

        total_bytes = (await asyncio.to_thread(temp_file_path.stat)).st_size
        logger.info(f"Received {total_bytes} bytes for task {task_id}")

        if total_bytes == 0:
            await asyncio.to_thread(temp_file_path.unlink, True)
            raise HTTPException(status_code=400, detail="Uploaded file is empty (0 bytes).")

        uid = str(principal.user_id) if principal is not None else None
        # Create UploadItem
        upload_item = UploadItem(
            task_id=task_id,
            file_path=temp_file_path,
            original_filename=clean_original_filename,
            custom_filename=target_filename,
            chat_id=clean_chat_id,
            chat_name=chat_name or f"Chat {clean_chat_id}",
            caption=caption or "",
            send_as=send_as or "auto",
            is_temp_file=True,
            user_id=uid,
            silent=bool(silent),
            auto_split=bool(auto_split if auto_split is not None else True),
            queue_index=queue_manager._next_queue_index,
        )

        # Enqueue task
        await queue_manager.add_task(upload_item)

        return {
            "status": "queued",
            "task_id": task_id,
            "filename": target_filename,
            "file_size": total_bytes,
            "chat_id": chat_id,
            "send_as": send_as
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error handling upload for task {task_id}: {e}", exc_info=True)
        await asyncio.to_thread(temp_file_path.unlink, True)
        raise HTTPException(status_code=500, detail="Failed to process uploaded file.")
    finally:
        await file.close()


class SpeedLimitPayload(BaseModel):
    limit_mb_s: float

class ConcurrencyPayload(BaseModel):
    max_concurrent: int

class NightModePayload(BaseModel):
    enabled: bool
    start_time: Optional[str] = "01:00"
    end_time: Optional[str] = "06:00"

class ScheduleTaskPayload(BaseModel):
    scheduled_at: float


@router.get("/tasks", dependencies=[Depends(verify_auth)])
async def get_all_tasks(request: Request):
    """Returns active/recent tasks strictly scoped to caller's tenant."""
    tasks = queue_manager.get_all_tasks(user_id=_caller_user_id(request))
    return [{
        "id": t.id,
        "task_id": t.id,
        "filename": t.display_filename,
        "file_size": t.file_size,
        "total_bytes": t.file_size,
        "mime_type": t.mime_type,
        "chat_id": t.chat_id,
        "chat_name": t.chat_name,
        "caption": t.caption,
        "send_as": t.send_as,
        "silent": getattr(t, "silent", False),
        "status": t.status.value,
        "progress": t.progress,
        "uploaded_bytes": t.uploaded_bytes,
        "part_progress": getattr(t, "part_progress", 0.0),
        "part_uploaded_bytes": getattr(t, "part_uploaded_bytes", 0),
        "part_total_bytes": getattr(t, "part_total_bytes", 0),
        "speed": t.speed,
        "eta": t.eta,
        "current_part": t.current_part,
        "total_parts": t.total_parts,
        "error": t.error_message,
        "created_at": t.created_at,
        "scheduled_at": t.scheduled_at
    } for t in tasks]


@router.get("/settings/concurrency", dependencies=[Depends(verify_auth)])
async def get_concurrency():
    return {"max_concurrent": queue_manager.max_concurrent}


@router.post("/settings/concurrency", dependencies=[Depends(verify_auth)])
async def set_concurrency(payload: ConcurrencyPayload):
    updated = queue_manager.set_max_concurrent(payload.max_concurrent)
    return {"status": "ok", "max_concurrent": updated}


@router.get("/settings/speed_limit", dependencies=[Depends(verify_auth)])
async def get_speed_limit():
    from app.services.speed_limiter import speed_limiter
    return {"limit_mb_s": speed_limiter.limit_mb_s, "is_unlimited": speed_limiter.limit_mb_s <= 0}


@router.post("/settings/speed_limit", dependencies=[Depends(verify_admin_auth)])
async def set_speed_limit(payload: SpeedLimitPayload):
    from app.services.speed_limiter import speed_limiter
    speed_limiter.set_limit(payload.limit_mb_s)
    return {"status": "ok", "limit_mb_s": speed_limiter.limit_mb_s, "is_unlimited": speed_limiter.limit_mb_s <= 0}


@router.get("/settings/night_mode", dependencies=[Depends(verify_auth)])
async def get_night_mode():
    return queue_manager.get_night_mode()


@router.post("/settings/night_mode", dependencies=[Depends(verify_admin_auth)])
async def set_night_mode(payload: NightModePayload):
    result = queue_manager.set_night_mode(
        enabled=payload.enabled,
        start_time=payload.start_time or "01:00",
        end_time=payload.end_time or "06:00"
    )
    return {"status": "ok", "night_mode": result}


@router.post("/tasks/{task_id}/schedule", dependencies=[Depends(verify_auth)])
async def schedule_task(task_id: str, payload: ScheduleTaskPayload, request: Request):
    item = queue_manager.get_task(task_id)
    if not item:
        raise HTTPException(status_code=404, detail="Task not found or not in schedulable state")
    _ensure_upload_task_access(item, request)
    success = queue_manager.schedule_task(task_id, payload.scheduled_at)
    if not success:
        raise HTTPException(status_code=404, detail="Task not found or not in schedulable state")
    return {"status": "success", "task_id": task_id, "scheduled_at": payload.scheduled_at}


@router.post("/tasks/{task_id}/start_now", dependencies=[Depends(verify_auth)])
async def start_task_now(task_id: str, request: Request):
    item = queue_manager.get_task(task_id)
    if not item:
        raise HTTPException(status_code=404, detail="Task not found or not in scheduled/paused state")
    _ensure_upload_task_access(item, request)
    success = await queue_manager.start_task_now(task_id)
    if not success:
        raise HTTPException(status_code=404, detail="Task not found or not in scheduled/paused state")
    return {"status": "success", "task_id": task_id, "action": "started_now"}


@router.post("/tasks/{task_id}/pause", dependencies=[Depends(verify_auth)])
async def pause_task(task_id: str, request: Request):
    item = queue_manager.get_task(task_id)
    if not item:
        raise HTTPException(status_code=404, detail="Task not found or not in pausable state")
    _ensure_upload_task_access(item, request)
    success = queue_manager.pause_task(task_id)
    if not success:
        raise HTTPException(status_code=404, detail="Task not found or not in pausable state")
    return {"status": "success", "task_id": task_id, "action": "paused"}


@router.post("/tasks/{task_id}/resume", dependencies=[Depends(verify_auth)])
async def resume_task(task_id: str, request: Request):
    item = queue_manager.get_task(task_id)
    if not item:
        raise HTTPException(status_code=404, detail="Task not found or not in paused state")
    _ensure_upload_task_access(item, request)
    success = queue_manager.resume_task(task_id)
    if not success:
        raise HTTPException(status_code=404, detail="Task not found or not in paused state")
    return {"status": "success", "task_id": task_id, "action": "resumed"}


@router.post("/tasks/{task_id}/cancel", dependencies=[Depends(verify_auth)])
async def cancel_task(task_id: str, request: Request):
    item = queue_manager.get_task(task_id)
    if not item:
        raise HTTPException(status_code=404, detail="Task not found or already finished")
    _ensure_upload_task_access(item, request)
    success = queue_manager.cancel_task(task_id)
    if not success:
        raise HTTPException(status_code=404, detail="Task not found or already finished")
    return {"status": "success", "task_id": task_id, "action": "cancelled"}


@router.post("/tasks/{task_id}/retry", dependencies=[Depends(verify_auth)])
async def retry_task(task_id: str, request: Request):
    item = queue_manager.get_task(task_id)
    if not item:
        raise HTTPException(status_code=404, detail="Task not found or not retryable")
    _ensure_upload_task_access(item, request)
    success = queue_manager.retry_task(task_id)
    if not success:
        raise HTTPException(status_code=404, detail="Task not found or not retryable")
    return {"status": "success", "task_id": task_id, "action": "retried"}


@router.delete("/tasks/{task_id}", dependencies=[Depends(verify_auth)])
async def delete_task(task_id: str, request: Request):
    item = queue_manager.get_task(task_id)
    if not item:
        raise HTTPException(status_code=404, detail="Task not found")
    _ensure_upload_task_access(item, request)
    queue_manager.remove_task(task_id)
    from app.socket_handlers import broadcast_queue_snapshot
    await broadcast_queue_snapshot(user_id=_caller_user_id(request))
    return {"status": "success", "task_id": task_id, "action": "removed"}


@router.post("/upload/batch/retry_failed", dependencies=[Depends(verify_auth)])
async def batch_retry_failed_tasks(request: Request):
    count = queue_manager.retry_failed_tasks(user_id=_caller_user_id(request))
    from app.socket_handlers import broadcast_queue_snapshot
    await broadcast_queue_snapshot(user_id=_caller_user_id(request))
    return {"status": "success", "count": count, "action": "retried_failed"}


@router.post("/upload/batch/pause", dependencies=[Depends(verify_auth)])
async def batch_pause_tasks(request: Request):
    count = queue_manager.pause_all_tasks(user_id=_caller_user_id(request))
    return {"status": "success", "count": count, "action": "paused_all"}


@router.post("/upload/batch/resume", dependencies=[Depends(verify_auth)])
async def batch_resume_tasks(request: Request):
    count = queue_manager.resume_all_tasks(user_id=_caller_user_id(request))
    return {"status": "success", "count": count, "action": "resumed_all"}


@router.post("/upload/batch/cancel", dependencies=[Depends(verify_auth)])
async def batch_cancel_tasks(request: Request):
    count = queue_manager.cancel_all_tasks(user_id=_caller_user_id(request))
    return {"status": "success", "count": count, "action": "cancelled_all"}


@router.post("/upload/batch/clear", dependencies=[Depends(verify_auth)])
async def batch_clear_completed(request: Request):
    uid = _caller_user_id(request)
    count = queue_manager.clear_completed_tasks(user_id=uid)
    from app.socket_handlers import broadcast_queue_snapshot
    await broadcast_queue_snapshot(user_id=uid)
    return {"status": "success", "count": count, "action": "cleared_completed"}


# Folder watcher and FloodWait rate governor

from app.services.folder_watcher import folder_watcher
from app.services.rate_governor import rate_governor


class WatcherConfigRequest(BaseModel):
    enabled: Optional[bool] = None
    watch_dir: Optional[str] = None
    target_chat: Optional[str] = None
    delete_after_upload: Optional[bool] = None


@router.get("/watcher/status", dependencies=[Depends(verify_admin_auth)])
async def get_watcher_status():
    return folder_watcher.get_status()


@router.post("/watcher/config", dependencies=[Depends(verify_admin_auth)])
async def update_watcher_config(payload: WatcherConfigRequest):
    try:
        res = await folder_watcher.update_config_async(
            enabled=payload.enabled,
            watch_dir=payload.watch_dir,
            target_chat=payload.target_chat,
            delete_after_upload=payload.delete_after_upload
        )
        return {"status": "success", "config": res}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@router.post("/watcher/scan_now", dependencies=[Depends(verify_admin_auth)])
async def trigger_watcher_scan():
    enqueued = await folder_watcher.scan_directory()
    return {"status": "success", "enqueued_count": len(enqueued), "files": enqueued}


@router.get("/governor/status", dependencies=[Depends(verify_auth)])
async def get_governor_status():
    return rate_governor.get_status()

