import asyncio
import logging
from pathlib import Path
from typing import Optional, Callable, Any
from telethon import TelegramClient
from telethon.errors import (
    FloodWaitError,
    FilePartsInvalidError,
    RPCError,
    ChatAdminRequiredError,
    UserIsBlockedError
)
from app.services.file_detector import detect_mime, categorize_file
from app.services.thumbnail import generate_video_thumbnail, probe_video_metadata_async
from app.services.fast_uploader import upload_file_turbo

logger = logging.getLogger("uploader")

class UploadCancelledError(Exception):
    pass

class UploadPausedError(Exception):
    pass

class UploadFailedError(Exception):
    pass


class UploadDestinationUnavailableError(Exception):
    """Raised when the target chat/destination is unavailable or inaccessible."""
    pass


class UploadCooldownError(Exception):
    """Raised when Telegram returns a FloodWait/cooldown so the scheduler can pause and reschedule."""
    def __init__(self, wait_seconds: float, client: Any = None, reason: str = ""):
        self.wait_seconds = max(1.0, float(wait_seconds))
        self.client = client
        self.reason = reason or f"Telegram FloodWait ({int(self.wait_seconds)}s)"
        super().__init__(self.reason)


async def send_file_to_telegram(
    client: TelegramClient,
    file_path: Path,
    chat_id: Any,
    caption: str = "",
    custom_filename: Optional[str] = None,
    send_as: str = "auto",  # auto, document, media
    silent: bool = False,
    progress_callback: Optional[Callable[[int, int], None]] = None,
    status_callback: Optional[Callable[[str, Optional[str]], None]] = None,
    pause_event: Optional[asyncio.Event] = None,
    cancel_event: Optional[asyncio.Event] = None,
    byte_offset: int = 0,
    byte_length: Optional[int] = None,
    max_retries: int = 3
) -> Any:
    """
    Sends a file (or zero-copy slice) to Telegram MTProto via Telethon.
    Handles auto-detection, thumbnail generation, streaming flags,
    FloodWaitError rate limits, and pause/cancellation hooks.
    """
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    filename_to_use = custom_filename or file_path.name
    mime = detect_mime(file_path, filename=filename_to_use)
    category = categorize_file(mime, filename=filename_to_use)

    # Determine force_document & streaming flags
    if send_as == "document":
        force_document = True
        supports_streaming = False
    elif send_as == "media":
        force_document = False
        supports_streaming = (category == "video")
    else:  # auto
        # Photos < 10MB can be sent as photo/media; large videos can stream; rest as document
        if category in ("video", "audio"):
            force_document = False
            supports_streaming = (category == "video")
        elif category == "photo" and file_path.stat().st_size <= 10 * 1024 * 1024:
            force_document = False
            supports_streaming = False
        else:
            force_document = True
            supports_streaming = False

    # Thumbnail & video metadata extraction so Telegram stores real duration/resolution
    thumb_path: Optional[Path] = None
    video_attributes = None
    if category == "video":
        try:
            dur, w, h = await probe_video_metadata_async(file_path=file_path)
            if dur > 0 or w > 0 or h > 0:
                from telethon.tl.types import DocumentAttributeFilename, DocumentAttributeVideo
                video_attributes = [
                    DocumentAttributeVideo(
                        duration=dur,
                        w=w,
                        h=h,
                        supports_streaming=bool(supports_streaming),
                    ),
                    DocumentAttributeFilename(file_name=filename_to_use),
                ]
        except Exception as e:
            logger.debug(f"Could not probe video metadata before upload: {e}")

        if not force_document:
            try:
                thumb_path = await generate_video_thumbnail(file_path)
            except Exception as e:
                logger.warning(f"Failed to generate thumbnail: {e}")

    # Wrapped progress callback that checks cancellation
    def _safe_progress(current: int, total: int):
        if cancel_event and cancel_event.is_set():
            raise UploadCancelledError("Upload was cancelled by user.")

        if progress_callback:
            try:
                progress_callback(current, total)
            except UploadCancelledError:
                raise
            except Exception as e:
                logger.debug(f"Progress callback error: {e}")

    # Resolve target chat peer
    target_chat = chat_id
    if isinstance(chat_id, str):
        if chat_id.strip() == "me":
            target_chat = "me"
        elif chat_id.strip().lstrip("-").isdigit():
            target_chat = int(chat_id.strip())

    try:
        if target_chat == "me":
            entity = "me"
        else:
            try:
                entity = await client.get_input_entity(target_chat)
            except Exception:
                entity = await client.get_entity(target_chat)
    except Exception as e:
        logger.error(f"Could not resolve Telegram entity for '{target_chat}': {e}")
        raise UploadDestinationUnavailableError(f"Destination chat '{target_chat}' is unavailable: {e}")

    # Retry loop for resilience (clean temporary thumbnail only once after all retries conclude)
    attempt = 1
    uploaded_input_file = None
    try:
        while attempt <= max_retries:
            if cancel_event and cancel_event.is_set():
                raise UploadCancelledError("Upload cancelled before attempt.")

            # Check pause event
            if pause_event:
                await pause_event.wait()

            try:
                logger.info(
                    f"Sending '{filename_to_use}' (slice offset={byte_offset}, len={byte_length}) to chat {target_chat} "
                    f"[Attempt {attempt}/{max_retries}] [force_doc={force_document}, mime={mime}]"
                )

                # 1. Turbo multi-connection parallel upload chunks to Telegram servers (with zero-copy slice support)
                if uploaded_input_file is None:
                    uploaded_input_file = await upload_file_turbo(
                        client=client,
                        file_path=file_path,
                        filename=filename_to_use,
                        progress_callback=_safe_progress,
                        pause_event=pause_event,
                        cancel_event=cancel_event,
                        byte_offset=byte_offset,
                        byte_length=byte_length
                    )

                # 2. Dispatch the Telegram message instantly with the uploaded file handle
                send_kwargs = {
                    "entity": entity,
                    "file": uploaded_input_file,
                    "caption": caption,
                    "force_document": force_document,
                    "supports_streaming": supports_streaming,
                    "silent": bool(silent),
                    "thumb": thumb_path if thumb_path and thumb_path.exists() else None,
                    "file_name": filename_to_use,
                }
                if video_attributes:
                    send_kwargs["attributes"] = video_attributes
                message = await client.send_file(**send_kwargs)

                logger.info(f"Successfully uploaded {filename_to_use} (Message ID: {message.id})")
                return message

            except UploadPausedError:
                logger.info(f"Upload paused for {filename_to_use}. Awaiting resume signal...")
                if pause_event:
                    await pause_event.wait()
                logger.info(f"Upload resumed for {filename_to_use}. Resuming upload stream...")
                # Do not increment attempt count when paused
                continue

            except UploadCooldownError:
                raise

            except FloodWaitError as e:
                from app.services.rate_governor import rate_governor
                wait_time = max(1.0, float(getattr(e, "seconds", 0) or 0) + 1.0)
                rate_governor.report_flood_wait(e.seconds, reason=f"send_file FloodWait ({filename_to_use})", client=client)
                logger.warning(f"Telegram FloodWaitError ({e.seconds}s): pausing upload {filename_to_use} until cooldown expires.")
                raise UploadCooldownError(
                    wait_time,
                    client=client,
                    reason=f"Telegram FloodWait ({e.seconds}s)",
                ) from e

            except FilePartsInvalidError as e:
                uploaded_input_file = None
                logger.warning(f"FilePartsInvalidError on attempt {attempt}: {e}. Retrying in {attempt * 3}s...")
                if attempt >= max_retries:
                    raise UploadFailedError(f"Upload failed after {max_retries} attempts: {e}") from e
                if status_callback:
                    status_callback("retrying", f"Retrying ({attempt}/{max_retries}): {e}")
                await asyncio.sleep(attempt * 3)
                if status_callback:
                    status_callback("uploading", None)
                attempt += 1

            except UploadCancelledError:
                logger.info(f"Upload cancelled by user: {filename_to_use}")
                raise

            except asyncio.CancelledError as ce:
                if cancel_event and cancel_event.is_set():
                    logger.info(f"Upload cancelled by user: {filename_to_use}")
                    raise UploadCancelledError("Upload cancelled by user.") from ce
                raise

            except (ChatAdminRequiredError, UserIsBlockedError) as e:
                logger.error(f"Permission error sending to chat {target_chat}: {e}")
                raise UploadDestinationUnavailableError(f"Destination unavailable (permission denied): {e}") from e

            except RPCError as e:
                logger.error(f"Telegram RPC error on attempt {attempt}: {e}")
                if attempt >= max_retries:
                    raise UploadFailedError(f"Telegram RPC Error: {e.message if hasattr(e, 'message') else str(e)}") from e
                if status_callback:
                    status_callback("retrying", f"Retrying ({attempt}/{max_retries}): {e.message if hasattr(e, 'message') else str(e)}")
                await asyncio.sleep(attempt * 2)
                if status_callback:
                    status_callback("uploading", None)
                attempt += 1

            except Exception as e:
                logger.error(f"Unexpected upload exception on attempt {attempt}: {e}", exc_info=True)
                if attempt >= max_retries:
                    raise UploadFailedError(f"Upload failed: {str(e)}") from e
                if status_callback:
                    status_callback("retrying", f"Retrying ({attempt}/{max_retries}): {e}")
                await asyncio.sleep(attempt * 2)
                if status_callback:
                    status_callback("uploading", None)
                attempt += 1
    finally:
        if thumb_path and thumb_path.exists():
            thumb_path.unlink(missing_ok=True)
