import asyncio
import logging
import time
import uuid
from urllib.parse import urljoin
import aiofiles
import httpx
from pathlib import Path
from typing import Dict, List, Optional, Callable
from app.config import DOWNLOADS_DIR
from app.security_utils import (
    sanitize_safe_filename,
    safe_resolve_under,
    validate_public_http_url,
)

logger = logging.getLogger("download_manager")


class DownloadCancelledError(Exception):
    pass


class DownloadStatus:
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class DownloadTask:
    def __init__(
        self,
        task_id: str,
        source_url: str,
        filename: str,
        file_path: Path,
        file_size: int = 0,
        user_id: Optional[str] = None
    ):
        self.id = task_id
        self.url = source_url
        self.filename = filename
        self.file_path = file_path
        self.file_size = file_size
        self.user_id: Optional[str] = str(user_id) if user_id else None
        self.downloaded_bytes = 0
        self.progress = 0.0
        self.speed = 0.0
        self.eta = 0.0
        self.status = DownloadStatus.QUEUED
        self.error: Optional[str] = None
        self.created_at = time.time()
        self.completed_at: Optional[float] = None
        self.pause_event = asyncio.Event()
        self.pause_event.set()
        self.cancel_event = asyncio.Event()

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "url": self.url,
            "filename": self.filename,
            "file_size": self.file_size,
            "downloaded_bytes": self.downloaded_bytes,
            "progress": self.progress,
            "speed": self.speed,
            "eta": self.eta,
            "status": self.status,
            "error": self.error,
            "created_at": self.created_at,
            "completed_at": self.completed_at,
            "file_path": str(self.file_path.resolve()) if self.file_path else None
        }


class DownloadManager:
    def __init__(self):
        self._is_running: bool = False
        self.tasks: Dict[str, DownloadTask] = {}
        self.progress_emitter: Optional[Callable[[dict], None]] = None
        self._worker_task: Optional[asyncio.Task] = None
        self._queue: asyncio.Queue = asyncio.Queue()

    def set_emitter(self, emitter: Callable[[dict], None]):
        self.progress_emitter = emitter

    def _notify(self, task: DownloadTask):
        if self.progress_emitter:
            try:
                self.progress_emitter(task.to_dict())
            except Exception as e:
                logger.debug(f"Progress emitter error: {e}")

    def start(self):
        self._is_running = True
        try:
            current_loop = asyncio.get_running_loop()
            if hasattr(self._queue, "_loop") and getattr(self._queue, "_loop") not in (None, current_loop):
                self._queue = asyncio.Queue()
        except RuntimeError:
            pass
        if not self._worker_task or self._worker_task.done():
            self._worker_task = asyncio.create_task(self._worker_loop())
            logger.info("Background Download Manager worker started.")

    async def stop(self):
        self._is_running = False
        if self._worker_task and not self._worker_task.done():
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass
            self._worker_task = None

        while not self._queue.empty():
            try:
                task = self._queue.get_nowait()
                if task.status == DownloadStatus.QUEUED:
                    task.status = DownloadStatus.CANCELLED
                    self._notify(task)
                self._queue.task_done()
            except (asyncio.QueueEmpty, ValueError):
                break
        self._queue = asyncio.Queue()

    async def add_url_download(
        self,
        url: str,
        custom_filename: Optional[str] = None,
        user_id: Optional[str] = None,
    ) -> DownloadTask:
        validated_url = await validate_public_http_url(url)
        task_id = f"dl_{uuid.uuid4().hex[:10]}"

        # Derive sanitized single-segment filename and guarantee path stays within DOWNLOADS_DIR
        inferred_name = validated_url.split("?")[0].split("/")[-1].strip() or f"download_{task_id}.bin"
        raw_filename = custom_filename.strip() if custom_filename and custom_filename.strip() else inferred_name
        filename = sanitize_safe_filename(raw_filename, fallback=f"download_{task_id}.bin")
        file_path = safe_resolve_under(DOWNLOADS_DIR, f"{task_id}_{filename}")

        task = DownloadTask(
            task_id=task_id,
            source_url=validated_url,
            filename=filename,
            file_path=file_path,
            user_id=user_id,
        )
        self.tasks[task_id] = task
        self._prune_terminal_tasks()
        self._notify(task)
        await self._queue.put(task)
        return task

    def _prune_terminal_tasks(self, max_retained: int = 200) -> None:
        if len(self.tasks) <= max_retained:
            return
        terminal = {
            DownloadStatus.COMPLETED,
            DownloadStatus.FAILED,
            DownloadStatus.CANCELLED,
        }
        to_drop = [
            tid
            for tid, t in self.tasks.items()
            if t.status in terminal
        ]
        excess = len(self.tasks) - max_retained
        for tid in to_drop[:excess]:
            self.tasks.pop(tid, None)

    def pause_task(self, task_id: str):
        task = self.tasks.get(task_id)
        if task and task.status == DownloadStatus.DOWNLOADING:
            task.pause_event.clear()
            task.status = DownloadStatus.PAUSED
            self._notify(task)

    def resume_task(self, task_id: str):
        task = self.tasks.get(task_id)
        if task and task.status == DownloadStatus.PAUSED:
            task.pause_event.set()
            task.status = DownloadStatus.DOWNLOADING
            self._notify(task)

    def cancel_task(self, task_id: str):
        task = self.tasks.get(task_id)
        if task:
            task.cancel_event.set()
            task.pause_event.set()
            task.status = DownloadStatus.CANCELLED
            if task.file_path.exists():
                try:
                    task.file_path.unlink(missing_ok=True)
                except Exception:
                    pass
            self._notify(task)

    def get_all_tasks(self, user_id: Optional[str] = None) -> List[dict]:
        if user_id is None:
            return [t.to_dict() for t in self.tasks.values()]
        uid = str(user_id)
        return [t.to_dict() for t in self.tasks.values() if str(getattr(t, "user_id", "") or "") == uid]

    async def _worker_loop(self):
        while self._is_running:
            try:
                task: DownloadTask = await self._queue.get()
            except asyncio.CancelledError:
                break

            try:
                if not self._is_running:
                    break

                if task.status == DownloadStatus.CANCELLED:
                    continue

                await self._process_download(task)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Download worker loop error: {e}", exc_info=True)
            finally:
                self._queue.task_done()

    async def _process_download(self, task: DownloadTask):
        if task.cancel_event.is_set():
            task.status = DownloadStatus.CANCELLED
            self._notify(task)
            return

        task.status = DownloadStatus.DOWNLOADING
        self._notify(task)

        resume_offset = 0
        if task.file_path.exists():
            resume_offset = task.file_path.stat().st_size

        headers = {}
        if resume_offset > 0:
            headers["Range"] = f"bytes={resume_offset}-"

        last_time = time.time()
        last_bytes = resume_offset
        last_emit = 0

        try:
            timeout = httpx.Timeout(connect=30.0, read=120.0, write=30.0, pool=None)
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
                max_redirects = 5
                # Re-validate redirects cleanly without keeping intermediate response streams open,
                # and re-open range requests after pause so network sockets don't stall across pause waits.
                while True:
                    if not task.pause_event.is_set():
                        task.status = DownloadStatus.PAUSED
                        self._notify(task)
                        await task.pause_event.wait()
                        if task.cancel_event.is_set():
                            raise DownloadCancelledError("Download cancelled by user.")
                        task.status = DownloadStatus.DOWNLOADING
                        self._notify(task)

                    resume_offset = task.file_path.stat().st_size if task.file_path.exists() else 0
                    req_headers = {"Range": f"bytes={resume_offset}-"} if resume_offset > 0 else {}
                    current_url = await validate_public_http_url(task.url)

                    # Resolve redirect chain cleanly before opening final body stream, validating every hop
                    final_url = current_url
                    for _ in range(max_redirects + 1):
                        await validate_public_http_url(final_url)
                        async with client.stream("GET", final_url, headers=req_headers) as probe_resp:
                            # Reject DNS rebinding / non-public peer if exposed by underlying stream
                            try:
                                stream = probe_resp.extensions.get("network_stream")
                                if stream is not None and hasattr(stream, "get_extra_info"):
                                    peer_info = stream.get_extra_info("peername")
                                    if peer_info and isinstance(peer_info, tuple):
                                        from app.security_utils import _is_public_ip_address
                                        if not _is_public_ip_address(str(peer_info[0])):
                                            raise ValueError(f"Blocked non-public resolved peer IP: {peer_info[0]}")
                            except ValueError:
                                raise
                            except Exception:
                                pass

                            if probe_resp.status_code in (301, 302, 303, 307, 308):
                                location = probe_resp.headers.get("location")
                                if not location:
                                    raise Exception("Redirect response missing Location header")
                                final_url = await validate_public_http_url(urljoin(final_url, location))
                                continue

                            if probe_resp.status_code not in (200, 206):
                                raise Exception(f"HTTP Server returned error status {probe_resp.status_code}")

                            mode = "ab" if (probe_resp.status_code == 206 and resume_offset > 0) else "wb"
                            if mode == "wb":
                                resume_offset = 0

                            content_length = probe_resp.headers.get("Content-Length")
                            if content_length and content_length.isdigit():
                                task.file_size = resume_offset + int(content_length)

                            task.downloaded_bytes = resume_offset
                            last_bytes = resume_offset

                            paused_mid_stream = False
                            async with aiofiles.open(task.file_path, mode) as f:
                                async for chunk in probe_resp.aiter_bytes(chunk_size=256 * 1024):
                                    if task.cancel_event.is_set():
                                        raise DownloadCancelledError("Download cancelled by user.")

                                    if not task.pause_event.is_set():
                                        await f.flush()
                                        paused_mid_stream = True
                                        break

                                    await f.write(chunk)
                                    task.downloaded_bytes += len(chunk)

                                    now = time.time()
                                    if (now - last_emit) >= 0.3:
                                        if task.file_size > 0:
                                            task.progress = min(99.9, round((task.downloaded_bytes / task.file_size) * 100, 1))

                                        elapsed = now - last_time
                                        if elapsed >= 0.5:
                                            delta = task.downloaded_bytes - last_bytes
                                            task.speed = max(0.0, delta / elapsed)
                                            if task.file_size > task.downloaded_bytes and task.speed > 0:
                                                task.eta = (task.file_size - task.downloaded_bytes) / task.speed
                                            else:
                                                task.eta = 0
                                            last_time = now
                                            last_bytes = task.downloaded_bytes

                                        last_emit = now
                                        self._notify(task)

                            if paused_mid_stream:
                                # Break out of redirect loop to close socket & wait on pause_event
                                break
                            # Completed full body transfer cleanly
                            paused_mid_stream = False
                            break
                    else:
                        raise Exception("Exceeded maximum safe redirect hops")

                    if paused_mid_stream:
                        continue
                    break

            task.status = DownloadStatus.COMPLETED
            task.progress = 100.0
            task.completed_at = time.time()
            if task.file_path.exists():
                task.file_size = task.file_path.stat().st_size
                task.downloaded_bytes = task.file_size
            self._notify(task)
            logger.info(f"Successfully downloaded {task.filename} ({task.file_size} bytes)")

        except DownloadCancelledError:
            task.status = DownloadStatus.CANCELLED
            self._notify(task)
        except asyncio.CancelledError:
            task.status = DownloadStatus.CANCELLED
            self._notify(task)
            raise
        except Exception as e:
            logger.error(f"Download failed for {task.filename}: {e}")
            task.status = DownloadStatus.FAILED
            task.error = str(e)
            self._notify(task)


download_manager = DownloadManager()
