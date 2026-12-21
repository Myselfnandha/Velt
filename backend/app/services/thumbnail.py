import asyncio
import json
import logging
import shutil
import struct
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from PIL import Image

logger = logging.getLogger("thumbnail")

FFMPEG_AVAILABLE = shutil.which("ffmpeg") is not None
FFPROBE_AVAILABLE = shutil.which("ffprobe") is not None

async def generate_video_thumbnail(video_path: Path) -> Optional[Path]:
    """
    Extracts a representative frame from a video file using FFmpeg,
    resizes it to max 320x320, compresses to JPEG <= 200KB for Telegram compatibility.
    Runs asynchronously in thread pool to prevent blocking the event loop.
    """
    if not FFMPEG_AVAILABLE:
        logger.debug("FFmpeg not found on system. Skipping video thumbnail generation.")
        return None

    if not video_path.exists() or video_path.stat().st_size == 0:
        return None

    thumb_path = video_path.parent / f"{video_path.stem}_thumb.jpg"

    def _extract_and_scale():
        try:
            # 1. Run FFmpeg to capture 1 frame at 1-second mark
            cmd = [
                "ffmpeg",
                "-y",  # overwrite
                "-ss", "00:00:01",
                "-i", str(video_path),
                "-vframes", "1",
                "-vf", "scale='min(320,iw)':-2",  # scale down to max width 320 maintaining aspect ratio
                "-q:v", "4",
                str(thumb_path)
            ]
            
            subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=25,
                check=True
            )

            if not thumb_path.exists() or thumb_path.stat().st_size == 0:
                return None

            # 2. Resize and verify dimensions & size with PIL
            with Image.open(thumb_path) as img:
                img = img.convert("RGB")
                img.thumbnail((320, 320), Image.Resampling.LANCZOS)
                
                # Save with controlled JPEG quality
                quality = 85
                img.save(thumb_path, "JPEG", quality=quality, optimize=True)

                # Ensure < 200 KB
                while thumb_path.stat().st_size > 200 * 1024 and quality > 30:
                    quality -= 15
                    img.save(thumb_path, "JPEG", quality=quality, optimize=True)

            return thumb_path

        except subprocess.TimeoutExpired:
            logger.warning(f"FFmpeg timed out extracting thumbnail for {video_path.name}")
            if thumb_path.exists():
                thumb_path.unlink(missing_ok=True)
            return None
        except Exception as e:
            logger.warning(f"Could not generate thumbnail for {video_path.name}: {e}")
            if thumb_path.exists():
                thumb_path.unlink(missing_ok=True)
            return None

    return await asyncio.to_thread(_extract_and_scale)


def _parse_hhmmss_duration(raw: Any) -> int:
    """Parse FFprobe duration values like '123.45' or '01:42:10.500000' into whole seconds."""
    if raw is None:
        return 0
    if isinstance(raw, (int, float)):
        return max(0, int(round(float(raw)))) if raw > 0 else 0
    text = str(raw).strip()
    if not text:
        return 0
    try:
        val = float(text)
        return max(0, int(round(val))) if val > 0 else 0
    except ValueError:
        pass
    if ":" in text:
        parts = text.split(":")
        try:
            nums = [float(p) for p in parts]
            if len(nums) == 3:
                secs = nums[0] * 3600.0 + nums[1] * 60.0 + nums[2]
                return max(0, int(round(secs)))
            if len(nums) == 2:
                secs = nums[0] * 60.0 + nums[1]
                return max(0, int(round(secs)))
        except ValueError:
            pass
    return 0


def parse_ffprobe_metadata_json(probe_json: Dict[str, Any]) -> Tuple[int, int, int]:
    """Extract (duration_secs, width, height) from parsed ffprobe JSON output."""
    if not isinstance(probe_json, dict):
        return (0, 0, 0)

    fmt = probe_json.get("format") or {}
    duration = _parse_hhmmss_duration(fmt.get("duration"))
    width = 0
    height = 0

    for st in probe_json.get("streams") or []:
        if not isinstance(st, dict):
            continue
        if st.get("codec_type") == "video":
            if width <= 0:
                width = int(st.get("width") or 0)
            if height <= 0:
                height = int(st.get("height") or 0)
        if duration <= 0:
            duration = _parse_hhmmss_duration(st.get("duration"))
        if duration <= 0:
            tags = st.get("tags") or {}
            for tag_k in ("DURATION", "duration", "DURATION-eng", "DURATION-und"):
                if tag_k in tags:
                    duration = _parse_hhmmss_duration(tags.get(tag_k))
                    if duration > 0:
                        break

    return (duration, width, height)


def parse_mp4_mvhd_duration(data: bytes) -> int:
    """Fallback parser for non-faststart MP4/MOV moov/mvhd header chunks."""
    if not data:
        return 0
    idx = 0
    while True:
        pos = data.find(b"mvhd", idx)
        if pos < 4:
            break
        box_size = struct.unpack_from(">I", data, pos - 4)[0]
        if box_size >= 24 and pos + 20 <= len(data):
            version = data[pos + 4]
            if version == 0 and pos + 24 <= len(data):
                timescale, dur = struct.unpack_from(">II", data, pos + 16)
                if timescale > 0 and dur > 0:
                    return max(0, int(round(dur / timescale)))
            elif version == 1 and pos + 36 <= len(data):
                timescale, dur = struct.unpack_from(">IQ", data, pos + 24)
                if timescale > 0 and dur > 0:
                    return max(0, int(round(dur / timescale)))
        idx = pos + 4
    return 0


async def probe_video_metadata_async(
    file_path: Optional[Path] = None,
    header_bytes: Optional[bytes] = None,
    timeout_secs: float = 4.0,
) -> Tuple[int, int, int]:
    """
    Non-blockingly extract (duration_secs, width, height) from a local video file
    or initial byte buffer via ffprobe (with MP4 mvhd fallback).
    """
    if file_path is None and not header_bytes:
        return (0, 0, 0)

    if FFPROBE_AVAILABLE:
        target = str(file_path) if file_path is not None else "pipe:0"
        cmd = [
            "ffprobe",
            "-v", "quiet",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            target,
        ]
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE if file_path is None else None,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout_data, _ = await asyncio.wait_for(
                    proc.communicate(input=header_bytes if file_path is None else None),
                    timeout=timeout_secs,
                )
            except asyncio.TimeoutError:
                try:
                    proc.kill()
                    await proc.wait()
                except Exception:
                    pass
                return (0, 0, 0)

            if stdout_data:
                probe_json = json.loads(stdout_data.decode("utf-8", errors="ignore"))
                dur, w, h = parse_ffprobe_metadata_json(probe_json)
                if dur > 0 or w > 0 or h > 0:
                    return (dur, w, h)
        except Exception as e:
            logger.debug(f"ffprobe metadata extraction error: {e}")

    if header_bytes:
        fallback_dur = parse_mp4_mvhd_duration(header_bytes)
        if fallback_dur > 0:
            return (fallback_dur, 0, 0)

    return (0, 0, 0)
