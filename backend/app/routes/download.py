import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Form, Request
from pydantic import BaseModel
from app.auth import verify_auth, _get_verified_principal
from app.services.download_manager import download_manager, DownloadStatus
from app.services.queue_manager import queue_manager, UploadItem

logger = logging.getLogger("download_route")

router = APIRouter(prefix="/api/download", tags=["downloads"], dependencies=[Depends(verify_auth)])
downloads_router = router


def _scope_uid(request: Request) -> Optional[str]:
    principal = _get_verified_principal(request)
    if principal is not None and not principal.is_admin:
        return str(principal.user_id)
    return None


def _ensure_download_owner(task, request: Request) -> None:
    principal = _get_verified_principal(request)
    if principal is not None and not principal.is_admin:
        if str(getattr(task, "user_id", "") or "") != str(principal.user_id):
            raise HTTPException(status_code=404, detail="Download task not found")


class DownloadUrlRequest(BaseModel):
    url: str
    custom_filename: Optional[str] = None


@router.get("")
@router.get("/active")
@router.get("/list")
async def list_downloads(request: Request):
    """Lists all background downloads and their real-time progress scoped to caller."""
    return download_manager.get_all_tasks(user_id=_scope_uid(request))


@router.post("/url")
async def start_url_download(req: DownloadUrlRequest, request: Request):
    """Enqueues a remote URL to be downloaded in the background."""
    if not req.url or not req.url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Invalid URL. Must begin with http:// or https://")

    principal = _get_verified_principal(request)
    uid = str(principal.user_id) if principal is not None else None
    try:
        task = await download_manager.add_url_download(
            url=req.url,
            custom_filename=req.custom_filename,
            user_id=uid,
        )
        return {
            "status": "queued",
            "task_id": task.id,
            "filename": task.filename
        }
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        logger.error(f"Error enqueuing download: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to enqueue remote download.")


@router.post("/{task_id}/pause")
async def pause_download(task_id: str, request: Request):
    task = download_manager.tasks.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Download task not found")
    _ensure_download_owner(task, request)
    download_manager.pause_task(task_id)
    return {"status": "paused", "task_id": task_id}


@router.post("/{task_id}/resume")
async def resume_download(task_id: str, request: Request):
    task = download_manager.tasks.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Download task not found")
    _ensure_download_owner(task, request)
    download_manager.resume_task(task_id)
    return {"status": "resumed", "task_id": task_id}


@router.post("/{task_id}/cancel")
async def cancel_download(task_id: str, request: Request):
    task = download_manager.tasks.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Download task not found")
    _ensure_download_owner(task, request)
    download_manager.cancel_task(task_id)
    return {"status": "cancelled", "task_id": task_id}


@router.post("/{task_id}/upload-to-telegram")
async def send_download_to_telegram(
    task_id: str,
    request: Request,
    chat_id: str = Form("me"),
    chat_name: str = Form("Saved Messages (Personal Cloud)"),
    caption: Optional[str] = Form(""),
    send_as: Optional[str] = Form("auto")
):
    """1-Click helper to immediately transfer a completed download into the Telegram upload queue."""
    task = download_manager.tasks.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Download task not found")
    _ensure_download_owner(task, request)
    if task.status != DownloadStatus.COMPLETED or not task.file_path.exists():
        raise HTTPException(status_code=400, detail="File is not yet downloaded completely.")

    clean_chat_id = chat_id.strip() if chat_id else "me"
    if clean_chat_id.isdigit() or (clean_chat_id.startswith("-") and clean_chat_id[1:].isdigit()):
        try:
            chat_id_int = int(clean_chat_id)
            # Validate against zero and extreme values (Telegram uses int64)
            if chat_id_int == 0 or abs(chat_id_int) > 9223372036854775807:
                raise ValueError("Invalid chat ID")
            clean_chat_id = chat_id_int
        except ValueError:
            pass

    principal = _get_verified_principal(request)
    uid = str(principal.user_id) if principal is not None else getattr(task, "user_id", None)
    upload_item = UploadItem(
        task_id=f"up_{task.id}",
        file_path=task.file_path,
        original_filename=task.filename,
        custom_filename=task.filename,
        chat_id=clean_chat_id,
        chat_name=chat_name,
        caption=caption or f"Downloaded from: {task.url}",
        send_as=send_as or "auto",
        is_temp_file=False,
        user_id=uid,
    )
    await queue_manager.add_task(upload_item)
    return {
        "status": "queued_for_telegram",
        "task_id": upload_item.id,
        "filename": upload_item.display_filename,
        "chat_id": str(clean_chat_id)
    }
