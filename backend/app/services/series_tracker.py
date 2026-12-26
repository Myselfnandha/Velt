"""
Upcoming Web Series & Episode Watcher with Smart Quality Selection & Auto-Upgrade.

Monitors Telegram channels and chats (via both live MTProto NewMessage events and
periodic background scans) for newly released episodes of tracked shows such as
"Heart Beat". Picks the highest-quality release (2160p/4K > 1440p > 1080p > 720p,
source/codec tier, size), supports delayed quality upgrades, and triggers
configured actions (UI watchlist + desktop notifications, auto-save to Saved
Messages, and FDM / download manager dispatch).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import re
import sqlite3
import time
import urllib.parse
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union

import aiosqlite
from telethon import events, errors, utils
from telethon.tl.types import DocumentAttributeFilename, DocumentAttributeVideo

from app.config import PROXY_HOST, PROXY_PORT
from app.services.manager_detector import auto_send
from app.services.sniffer_service import (
    SUITE_DB_PATH,
    auto_rename,
    send_desktop_notification,
)
from app.services.telegram_sync import VIDEO_EXTENSIONS, canonicalize_chat_id, resolve_telegram_entity

logger = logging.getLogger("series_tracker")

DEFAULT_SCAN_INTERVAL_SECS = int(os.getenv("SERIES_TRACKER_SCAN_INTERVAL", "300"))
MAX_SCAN_CHATS_PER_SWEEP = int(os.getenv("SERIES_TRACKER_MAX_CHATS", "80"))
MAX_SCAN_ARCHIVED_CHATS = int(os.getenv("SERIES_TRACKER_MAX_ARCHIVED_CHATS", "20"))
MAX_SCAN_MSGS_PER_CHAT = int(os.getenv("SERIES_TRACKER_MSGS_PER_CHAT", "50"))
GLOBAL_SEARCH_LIMIT_PER_QUERY = int(os.getenv("SERIES_TRACKER_GLOBAL_SEARCH_LIMIT", "30"))
INITIAL_SCAN_DELAY_SECS = int(os.getenv("SERIES_TRACKER_INITIAL_SCAN_DELAY", "10"))
PER_CHAT_SCAN_DELAY_SECS = float(os.getenv("SERIES_TRACKER_PER_CHAT_DELAY", "0.75"))
PER_SEARCH_DELAY_SECS = float(os.getenv("SERIES_TRACKER_PER_SEARCH_DELAY", "0.5"))
FLOOD_WAIT_BUFFER_SECS = float(os.getenv("SERIES_TRACKER_FLOOD_WAIT_BUFFER", "5.0"))
FLOOD_WAIT_JITTER_SECS = float(os.getenv("SERIES_TRACKER_FLOOD_WAIT_JITTER", "3.0"))
MAX_FLOOD_WAIT_BACKOFF_SECS = float(os.getenv("SERIES_TRACKER_MAX_FLOOD_WAIT_BACKOFF", "1800.0"))

_PROMO_RE = re.compile(
    r"\b(?:trailer|teaser|promo|sneak\s*peek|glimpse|first\s*look|official\s*announcement|sample)\b",
    re.IGNORECASE,
)

# strip telegram channel promo tags before episode regexes try to parse the show title
_CHANNEL_PREFIX_RE = re.compile(
    r"^(?:"
    r"@[a-z0-9_]+"
    r"|(?:sk[\s._-]*linkz*(?:[\s._-]+(?:files?|office))?"
    r"|vip[\s._-]*linkz+z?|only[\s._-]*hd[\s._-]*4[\s._-]*u?|sony[\s._-]*tamizh"
    r"|gang[\s._-]*tamil(?:[\s._-]*hd)?|smile[\s._-]*upload|friday[\s._-]*universe"
    r"|tamil[\s._-]*mob(?:[\s._-]*linkz+)?|pocket[\s._-]*tv|moviess?[\s._-]*bucket"
    r"|rg[\s._-]*movies(?:[\s._-]*links?)?|adl[\s._-]*drama|gd[\s._-]*cs?"
    r"|gmn(?:[\s._-]*links?)?|mc[\s._-]*series|(?:movie|film)[\s._-]*box(?:[\s._-]*studios?)?"
    r"|trendy[\s._-]*movies(?:[\s._-]*hub)?|trending[\s._-]*tamizhaa?s?"
    r"|movies?[\s._-]*tamizhaa?|(?:team[\s._-]+)?tamil[\s._-]*linkz+|team[\s._-]*hdt"
    r"|csz[\s._-]*movies|mspx[\s._-]*movies|aha[\s._-]*linkz?|linkz+z?"
    r"|cine[\s._-]*tamil(?:[\s._-]*official)?|series[\s._-]*bayx?|pic[\s._-]*tube[\s._-]*bot"
    r"|star[\s._-]*flix(?:[\s._-]*tamil)?|i?papkorn|skx[\s._-]*movies?(?:zs)?(?:[\s._-]*bot)?"
    r"|jio[\s._-]*hotstar(?:[\s._-]*specials)?|hotstar(?:[\s._-]*specials)?"
    r"|flimshdofficial|cinemas[\s._-]*trend|prakytv|moviee?[\s._-]*man(?:[\s._-]*hd)?"
    r"|hotp(?:[\s._-]*files?)?|tamizhan|1?tamilmv|tamilblasters|tamilhq|secl4u)"
    r")[\s._:|/-]*",
    re.IGNORECASE,
)

_EPISODE_PATTERNS: Tuple[Tuple[re.Pattern, str], ...] = (
    (
        re.compile(
            r"^(.*?)\bS(\d{1,2})\s*(?:[\.\-_]*\s*(?:COMBINED|COMPLETE|PACK))?\s*[\.\-_\s]*"
            r"E(?:P|PISODE)?\s*[\(\[]?\s*(\d{1,4})"
            r"(?:\s*(?P<sep>-|to|&|,|\s)\s*(?:E(?:P|PISODE)?\s*)?(\d{1,4}))?"
            r"\s*[\)\]]?(?=$|[^0-9])(.*)$",
            re.IGNORECASE,
        ),
        "season_ep",
    ),
    (
        re.compile(
            r"^(.*?)\bSeason\s*(\d{1,2})\s*[\.\-_\s]*(?:Episode|Ep)\s*[\(\[]?\s*(\d{1,4})"
            r"(?:\s*(?P<sep>-|to|&|,|\s)\s*(?:Ep\s*)?(\d{1,4}))?"
            r"\s*[\)\]]?(?=$|[^0-9])(.*)$",
            re.IGNORECASE,
        ),
        "season_ep",
    ),
    (
        re.compile(
            r"^(.*?)\b(\d{1,2})x(\d{1,4})(?:\s*(?P<sep>-)\s*(\d{1,4}))?(?=$|[^0-9])(.*)$",
            re.IGNORECASE,
        ),
        "season_ep",
    ),
    (
        re.compile(
            r"^(.*?)\b(?:Episode|EP)\s*[-._]?\s*[\(\[]?\s*(\d{1,4})"
            r"(?:\s*(?P<sep>-|to|&|,|\s)\s*(?:EP\s*)?(\d{1,4}))?"
            r"\s*[\)\]]?(?=$|[^0-9])(.*)$",
            re.IGNORECASE,
        ),
        "ep_only",
    ),
    (
        re.compile(
            r"^(.*?)[\s\.\-_]+E(\d{2,4})(?:\s*(?P<sep>-)\s*E?(\d{2,4}))?(?=$|[^0-9])(.*)$",
            re.IGNORECASE,
        ),
        "ep_only",
    ),
    (
        re.compile(
            r"^(.*?)\b(?:S(\d{1,2})|Season\s*(\d{1,2}))\s*[\.\-_\s]+"
            r"(?:Complete|Combined|Full\s*Season|Season\s*Pack)\b(.*)$",
            re.IGNORECASE,
        ),
        "season_pack",
    ),
)

_TRAILING_SHOW_NOISE_RE = re.compile(
    r"\b(19\d\d|20\d\d|2160p|4320p|1440p|1080p|720p|480p|360p|240p|4k|8k|2k|ds4k|uhd|fhd|hd|"
    r"s\d{1,2}\s*(?:e(?:p|pisode)?\s*\d+|combined|complete|pack)|s\d{1,2}$|season\s*\d+|(?:ep|episode)\s*\d+|\d{1,2}x\d+|"
    r"remux|bluray|blu-ray|bdrip|web-?dl|webrip|hdrip|hdtv|dvdrip|predvd|camrip|hdcam|"
    r"x264|x265|hevc|h\.?26[45]|av1|avc|10bit|8bit|hdr\d*|dv|hq|true|"
    r"aac|ac3|eac3|ddp?\d*|dts|atmos|combined|complete|pack|unrated|uncut|"
    r"multi|dual|audio|audios|tamil|telugu|hindi|malayalam|kannada|english|dubbed|esub|esubs|subs?)\b.*",
    re.IGNORECASE,
)


@dataclass
class ParsedRelease:
    raw_filename: str
    clean_filename: str
    show_title: str
    normalized_title: str
    title_tokens: List[str]
    season: int
    episode_start: int
    episode_end: int
    season_explicit: bool
    episode_label: str
    is_series: bool
    resolution: int
    quality_label: str
    quality_score: int
    file_size: int


def strip_channel_prefixes(text: str) -> str:
    """Repeatedly strip @handles, bracketed channel tags, and uploader prefixes."""
    out = re.sub(r"^\[[^\]]+\]\s*|^\{[^\}]+\}\s*", "", text.strip())
    prev = None
    while out != prev:
        prev = out
        out = _CHANNEL_PREFIX_RE.sub("", out).strip()
        out = re.sub(r"^(?:files?|org|official)\b[\s._:-]+", "", out, flags=re.IGNORECASE).strip()
        out = re.sub(r"^[\s._:|/\-]+", "", out)
    return out


def clean_show_title(raw_title: str) -> str:
    """Normalize a show title fragment by removing separators, release years, and noise."""
    working = re.sub(r"\.[a-zA-Z0-9]{2,5}(?:\.\d+)?$", "", raw_title or "")
    working = re.sub(r"[\[\(][^\]\)]*[\]\)]", " ", working)
    working = re.sub(r"[._\-]+", " ", working)
    working = strip_channel_prefixes(working)
    working = _TRAILING_SHOW_NOISE_RE.sub("", working)
    working = re.sub(r"\b(?:19|20)\d{2}\b", " ", working)
    working = re.sub(r"\s+", " ", working).strip(" -_:|")
    working = strip_channel_prefixes(working)
    return re.sub(r"\s+", " ", working).strip()


def normalize_show_tokens(title: str) -> List[str]:
    """Return lowercase alphanumeric content tokens for collision-safe matching."""
    cleaned = clean_show_title(title).lower().replace("&", " and ")
    return [tok for tok in re.findall(r"[a-z0-9]+", cleaned) if tok]


def normalize_show_key(title: str) -> str:
    """Collapse cleaned tokens into a compact key such as 'heartbeat'."""
    return "".join(normalize_show_tokens(title))


def compute_quality_rank(
    filename: str,
    file_size: int = 0,
    video_width: int = 0,
    video_height: int = 0,
    caption: str = "",
    duration: int = 0,
) -> Tuple[int, str, int]:
    """
    Compute deterministic quality rank `(resolution, quality_label, composite_score)`.

    Composite score keeps resolution highest, followed by source tier
    (Remux > BluRay > WEB-DL > WEBRip > HDRip > DVD > CAM), codec tier
    (AV1 > HEVC/x265 > x264/AVC), and bounded file size in MB.
    """
    lower = (filename or "").lower()
    cap_lower = (caption or "").lower()
    combined = f"{lower} {cap_lower}".strip()

    res_patterns = (
        (4320, r"\b(4320p|8k)\b"),
        (2160, r"\b(2160p|4k|ds4k|uhd)\b"),
        (1440, r"\b(1440p|2k)\b"),
        (1080, r"\b(1080p|1080i|fhd)\b"),
        (720, r"\b(720p)\b"),
        (480, r"\b(480p)\b"),
        (360, r"\b(360p|240p)\b"),
    )

    resolution = 0
    for res_val, pat in res_patterns:
        if re.search(pat, lower):
            resolution = res_val
            break

    if resolution == 0 and lower:
        stem_lower = re.sub(r"\.[a-z0-9]{2,5}(?:\.\d+)?$", "", lower).strip()
        trunc_m = re.search(
            r"(?:web-?dl|webrip|hdrip|bluray|true|hevc|x26[45]|-)\s*(21|10|72|48|36)$",
            stem_lower,
        )
        if trunc_m:
            trunc_map = {"21": 2160, "10": 1080, "72": 720, "48": 480, "36": 360}
            resolution = trunc_map.get(trunc_m.group(1), 0)

    if resolution == 0 and (video_height > 0 or video_width > 0):
        max_dim = max(video_width, video_height)
        if video_height >= 2160 or max_dim >= 3800:
            resolution = 2160
        elif video_height >= 1440 or max_dim >= 2500:
            resolution = 1440
        elif video_height >= 1000 or max_dim >= 1900:
            resolution = 1080
        elif video_height >= 700 or max_dim >= 1200:
            resolution = 720
        elif video_height >= 450:
            resolution = 480
        elif video_height > 0:
            resolution = 360

    if resolution == 0 and cap_lower:
        cap_hits = [res_val for res_val, pat in res_patterns if re.search(pat, cap_lower)]
        if len(cap_hits) == 1:
            resolution = cap_hits[0]

    if resolution == 0 and duration > 0 and file_size > 0:
        bps = (int(file_size) * 8) / max(int(duration), 1)
        if bps >= 2_200_000:
            resolution = 1080
        elif bps >= 1_000_000:
            resolution = 720
        elif bps >= 400_000:
            resolution = 480
        else:
            resolution = 360

    source_tier = 20
    source_tag = ""
    for tier, tag, pat in (
        (80, "REMUX", r"\bremux\b"),
        (70, "BluRay", r"\b(bluray|blu-ray|bdrip|brrip)\b"),
        (60, "WEB-DL", r"\b(web-?dl)\b"),
        (50, "WEBRip", r"\b(webrip)\b"),
        (40, "HDRip", r"\b(hdrip|hdtv)\b"),
        (30, "DVDRip", r"\b(dvdrip)\b"),
        (0, "CAM", r"\b(predvd|hdcam|camrip|hdts|telesync)\b"),
    ):
        if re.search(pat, combined):
            source_tier = tier
            source_tag = tag
            break

    codec_tier = 1
    codec_tag = ""
    if re.search(r"\bav1\b", combined):
        codec_tier = 4
        codec_tag = "AV1"
    elif re.search(r"\b(hevc|x265|h\.?265|10bit)\b", combined):
        codec_tier = 3
        codec_tag = "HEVC"
    elif re.search(r"\b(x264|h\.?264|avc)\b", combined):
        codec_tier = 2
        codec_tag = "x264"

    size_mb = min(max(int(file_size // (1024 * 1024)), 0), 999_999)
    composite_score = (
        (resolution * 1_000_000_000)
        + (source_tier * 10_000_000)
        + (codec_tier * 1_000_000)
        + size_mb
    )

    parts: List[str] = []
    if resolution >= 4320:
        parts.append("8K")
    elif resolution >= 2160:
        parts.append("2160p 4K")
    elif resolution > 0:
        parts.append(f"{resolution}p")
    elif source_tag == "CAM" or size_mb < 150:
        parts.append("SD")
    else:
        parts.append("Auto")
    if source_tag:
        parts.append(source_tag)
    if codec_tag:
        parts.append(codec_tag)

    return resolution, " ".join(parts), composite_score


_TRUNCATED_RES_ENDINGS = {10, 21, 36, 48, 72, 108, 216, 360, 480, 720, 1080, 1440, 2160}


def _extract_episode_from_text(text: str) -> Tuple[bool, int, int, int, bool, str]:
    """Attempt to extract `(is_series, season, ep_start, ep_end, season_explicit, raw_show)` from one text line."""
    stem = re.sub(r"\.[a-zA-Z0-9]{2,5}(?:\.\d+)?$", "", text or "")
    spaced = re.sub(r"(?i)\b(v\d{1,2})(s\d{1,2})\b", r"\1 \2", stem)
    spaced = re.sub(r"(?i)\b(s\d{1,2})(e(?:p)?\d{1,4})\b", r"\1 \2", spaced)
    spaced = re.sub(r"([a-zA-Z])((?:19|20)\d{2})\b", r"\1 \2", spaced)
    spaced = re.sub(r"((?:19|20)\d{2})([a-zA-Z]{2,})", r"\1 \2", spaced)

    for pat, kind in _EPISODE_PATTERNS:
        m = pat.match(spaced)
        if not m:
            continue

        if kind == "season_pack":
            prefix = (m.group(1) or "").strip()
            season = int(m.group(2) or m.group(3) or 1)
            trailing = (m.group(4) or "").strip()
            raw_show = prefix if clean_show_title(prefix) else trailing or prefix
            return True, season, 0, 0, True, raw_show

        prefix = (m.group(1) or "").strip()
        if kind == "season_ep":
            season = int(m.group(2) or 1)
            ep_start = int(m.group(3) or 1)
            sep = (m.group("sep") or "").strip() if "sep" in m.groupdict() else ""
            raw_end = m.group(5)
            trailing = (m.group(6) or "").strip()
            season_explicit = True
        else:
            season = 1
            ep_start = int(m.group(2) or 1)
            sep = (m.group("sep") or "").strip() if "sep" in m.groupdict() else ""
            raw_end = m.group(4)
            trailing = (m.group(5) or "").strip()
            season_explicit = False

        trailing_head = trailing.lstrip().lower()
        if not raw_end and re.match(r"^(?:p|i|k|fps|hz|kbps|mb|gb|kb|bit)\b", trailing_head):
            continue

        ep_end = ep_start
        if raw_end:
            cand_end = int(raw_end)
            is_unit = bool(re.match(r"^(?:p|i|k|mb|gb|kb|kbps|fps|hz|bit|x26[45])\b", trailing_head))
            is_year = 1900 <= cand_end <= 2099
            is_space_only = sep == ""
            is_trunc_res_eof = is_space_only and not trailing_head and cand_end in _TRUNCATED_RES_ENDINGS
            max_span = 12 if is_space_only else 30
            if not is_unit and not is_year and not is_trunc_res_eof and ep_start < cand_end <= ep_start + max_span:
                ep_end = cand_end

        raw_show = prefix if clean_show_title(prefix) else trailing or prefix
        return True, season, ep_start, ep_end, season_explicit, raw_show

    return False, 0, 0, 0, False, spaced


def parse_episode_release(
    filename: str,
    file_size: int = 0,
    video_width: int = 0,
    video_height: int = 0,
    caption: str = "",
    duration: int = 0,
) -> ParsedRelease:
    """Parse show title, season/episode range, and quality rank from filename and optional caption."""
    clean_fname = auto_rename(filename or "")

    if _PROMO_RE.search(filename or "") or (
        not filename and caption and _PROMO_RE.search(caption)
    ):
        resolution, q_label, q_score = compute_quality_rank(
            filename or clean_fname,
            file_size=file_size,
            video_width=video_width,
            video_height=video_height,
            caption=caption,
            duration=duration,
        )
        return ParsedRelease(
            raw_filename=filename or "",
            clean_filename=clean_fname,
            show_title=clean_show_title(filename or ""),
            normalized_title="",
            title_tokens=[],
            season=0,
            episode_start=0,
            episode_end=0,
            season_explicit=False,
            episode_label="",
            is_series=False,
            resolution=resolution,
            quality_label=q_label,
            quality_score=q_score,
            file_size=int(file_size or 0),
        )

    is_series, season, ep_start, ep_end, season_explicit, raw_show = _extract_episode_from_text(filename or "")

    if (not is_series or not clean_show_title(raw_show)) and caption:
        for line in (caption or "").splitlines():
            line_clean = re.sub(r"^\s*\d+[.)]\s*", "", line.strip())
            if not line_clean or _PROMO_RE.search(line_clean):
                continue
            c_series, c_season, c_ep_start, c_ep_end, c_season_exp, c_raw_show = _extract_episode_from_text(line_clean)
            if c_series and clean_show_title(c_raw_show):
                is_series, season, ep_start, ep_end, season_explicit, raw_show = (
                    c_series,
                    c_season,
                    c_ep_start,
                    c_ep_end,
                    c_season_exp,
                    c_raw_show,
                )
                break

    show_title = clean_show_title(raw_show)
    tokens = normalize_show_tokens(raw_show)
    norm_key = "".join(tokens)

    if is_series and ep_start == 0 and ep_end == 0:
        ep_label = f"S{season:02d} Complete"
    elif ep_end > ep_start:
        ep_label = f"S{season:02d}E{ep_start:02d}-{ep_end:02d}"
    elif is_series:
        ep_label = f"S{season:02d}E{ep_start:02d}"
    else:
        ep_label = ""

    resolution, q_label, q_score = compute_quality_rank(
        filename or clean_fname,
        file_size=file_size,
        video_width=video_width,
        video_height=video_height,
        caption=caption,
        duration=duration,
    )

    return ParsedRelease(
        raw_filename=filename or "",
        clean_filename=clean_fname,
        show_title=show_title,
        normalized_title=norm_key,
        title_tokens=tokens,
        season=season,
        episode_start=ep_start,
        episode_end=ep_end,
        season_explicit=season_explicit,
        episode_label=ep_label,
        is_series=is_series,
        resolution=resolution,
        quality_label=q_label,
        quality_score=q_score,
        file_size=int(file_size or 0),
    )


def _match_show_tokens(candidate: ParsedRelease, rule_title: str, aliases: List[str]) -> bool:
    """Collision-safe matcher supporting channel/studio prefixes on multi-word shows."""
    if not candidate.normalized_title or not candidate.title_tokens:
        return False

    targets = [rule_title, *(aliases or [])]
    for target in targets:
        target_tokens = normalize_show_tokens(target)
        if not target_tokens:
            continue
        target_key = "".join(target_tokens)

        if candidate.normalized_title == target_key:
            return True

        if len(target_tokens) >= 2 and len(candidate.title_tokens) > len(target_tokens):
            extra_prefix = len(candidate.title_tokens) - len(target_tokens)
            if extra_prefix <= 4 and candidate.title_tokens[-len(target_tokens):] == target_tokens:
                return True
        if len(target_key) >= 6 and len(candidate.title_tokens) > 1:
            for idx in range(1, min(5, len(candidate.title_tokens))):
                if "".join(candidate.title_tokens[idx:]) == target_key:
                    return True

    return False


def _selection_sort_key(
    resolution: int,
    quality_score: int,
    preferred_quality: int,
) -> Tuple[int, int]:
    """Rank candidates respecting an optional resolution cap (preferred_quality > 0)."""
    if preferred_quality and preferred_quality > 0:
        if resolution <= 0:
            return (0, quality_score)
        within_cap = 1 if resolution <= preferred_quality else 0
        exact_target = 1 if resolution == preferred_quality else 0
        return (within_cap, exact_target * 10**18 + quality_score)
    return (1, quality_score)


def _extract_video_metadata(message: Any) -> Tuple[bool, str, int, int, int, int, str]:
    """Extract `(is_video, filename, file_size, width, height, duration, caption)` from a Telethon message."""
    if not message or not getattr(message, "media", None):
        return False, "", 0, 0, 0, 0, ""

    file_obj = getattr(message, "file", None)
    if not file_obj:
        return False, "", 0, 0, 0, 0, ""

    fname = getattr(file_obj, "name", None) or ""
    mime = (getattr(file_obj, "mime_type", None) or "").lower()
    size = int(getattr(file_obj, "size", None) or 0)
    width = 0
    height = 0
    duration = 0

    doc = getattr(message, "document", None) or getattr(getattr(message, "media", None), "document", None)
    for attr in getattr(doc, "attributes", None) or []:
        if isinstance(attr, DocumentAttributeVideo):
            width = int(getattr(attr, "w", 0) or 0)
            height = int(getattr(attr, "h", 0) or 0)
            duration = int(getattr(attr, "duration", 0) or 0)
        elif isinstance(attr, DocumentAttributeFilename) and not fname:
            fname = getattr(attr, "file_name", "") or ""

    if not fname:
        ext = ".mp4" if mime.startswith("video/") else ""
        fname = f"media_{getattr(message, 'id', 0)}{ext}"

    caption = (getattr(message, "raw_text", None) or getattr(message, "message", None) or "").strip()
    ext = os.path.splitext(fname.lower())[1]
    is_vid = ext in VIDEO_EXTENSIONS or mime.startswith("video/") or bool(height > 0 and ext in ("", ".bin"))
    return is_vid, fname, size, width, height, duration, caption


@dataclass
class PendingCandidate:
    rule_id: str
    user_id: str
    chat_id: Union[int, str]
    chat_title: str
    message_id: int
    parsed: ParsedRelease
    posted_at: float
    message: Any = None
    client: Any = None
    source_peer: Any = None


class SeriesTrackerService:
    """Tracks upcoming web series episodes across Telegram chats and picks top quality."""

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path: Path = Path(db_path) if db_path else SUITE_DB_PATH
        self._init_schema_sync()

        self._clients: Dict[str, Any] = {}
        self._handlers: Dict[str, Tuple[Any, Any]] = {}
        self._my_ids: Dict[str, Optional[int]] = {}
        self._our_forwarded_me_ids: Set[int] = set()
        self._our_forwarded_me_ids_by_user: Dict[str, Set[int]] = {}

        self._pending_groups: Dict[Tuple[str, str, int, int, int], List[PendingCandidate]] = {}
        self._pending_timers: Dict[Tuple[str, str, int, int, int], asyncio.TimerHandle] = {}
        self._scanner_task: Optional[asyncio.Task] = None
        self._scan_lock = asyncio.Lock()
        self._flood_wait_until_by_user: Dict[str, float] = {}
        self._flood_wait_streak_by_user: Dict[str, int] = {}
        self.scan_interval_secs: int = max(60, DEFAULT_SCAN_INTERVAL_SECS)
        self.last_sweep_at: float = 0.0
        self.is_scanning: bool = False
        self.last_scan_stats: Dict[str, Any] = {
            "scanned_chats": 0,
            "global_hits": 0,
            "matched": 0,
            "last_error": None,
        }

    def _init_schema_sync(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(str(self.db_path), timeout=10.0) as conn:
            conn.execute("PRAGMA busy_timeout=10000;")
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tracked_series (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    title TEXT NOT NULL,
                    normalized_title TEXT NOT NULL,
                    aliases_json TEXT NOT NULL DEFAULT '[]',
                    last_season INTEGER NOT NULL DEFAULT 0,
                    last_episode INTEGER NOT NULL DEFAULT 0,
                    fetched_season INTEGER NOT NULL DEFAULT 0,
                    fetched_episode INTEGER NOT NULL DEFAULT 0,
                    min_quality INTEGER NOT NULL DEFAULT 0,
                    preferred_quality INTEGER NOT NULL DEFAULT 0,
                    quality_wait_secs INTEGER NOT NULL DEFAULT 25,
                    source_channels_json TEXT NOT NULL DEFAULT '[]',
                    auto_notify INTEGER NOT NULL DEFAULT 1,
                    auto_download INTEGER NOT NULL DEFAULT 0,
                    auto_save_me INTEGER NOT NULL DEFAULT 1,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_scanned_at REAL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                """
            )
            for col_name, col_def in (
                ("fetched_season", "INTEGER NOT NULL DEFAULT 0"),
                ("fetched_episode", "INTEGER NOT NULL DEFAULT 0"),
            ):
                try:
                    conn.execute(f"ALTER TABLE tracked_series ADD COLUMN {col_name} {col_def};")
                except sqlite3.OperationalError:
                    pass
            conn.execute(
                """
                UPDATE tracked_series
                SET fetched_season = last_season, fetched_episode = last_episode
                WHERE (fetched_season = 0 AND fetched_episode = 0)
                  AND (last_season > 0 OR last_episode > 0);
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_tracked_series_user ON tracked_series(user_id, enabled);"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tracked_episode_releases (
                    id TEXT PRIMARY KEY,
                    rule_id TEXT NOT NULL,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    series_title TEXT NOT NULL,
                    season INTEGER NOT NULL,
                    episode_start INTEGER NOT NULL,
                    episode_end INTEGER NOT NULL,
                    episode_label TEXT NOT NULL,
                    chat_id TEXT NOT NULL,
                    chat_title TEXT DEFAULT '',
                    message_id INTEGER NOT NULL,
                    filename TEXT NOT NULL,
                    clean_name TEXT NOT NULL,
                    file_size INTEGER NOT NULL DEFAULT 0,
                    resolution INTEGER NOT NULL DEFAULT 0,
                    quality_label TEXT NOT NULL,
                    quality_score INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'detected',
                    upgrade_count INTEGER NOT NULL DEFAULT 0,
                    previous_quality_label TEXT DEFAULT NULL,
                    previous_filename TEXT DEFAULT NULL,
                    saved_to_me INTEGER NOT NULL DEFAULT 0,
                    saved_me_message_id INTEGER DEFAULT NULL,
                    auto_downloaded INTEGER NOT NULL DEFAULT 0,
                    manager_used TEXT DEFAULT NULL,
                    posted_at REAL NOT NULL DEFAULT 0,
                    detected_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    UNIQUE(rule_id, season, episode_start, episode_end)
                );
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_tracked_releases_rule ON tracked_episode_releases(rule_id, updated_at DESC);"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_tracked_releases_user ON tracked_episode_releases(user_id, updated_at DESC);"
            )
            conn.commit()

    def _row_to_rule(self, row: sqlite3.Row) -> Dict[str, Any]:
        last_s = int(row["last_season"] or 0)
        last_e = int(row["last_episode"] or 0)
        fetched_s = int(row["fetched_season"] or 0) if "fetched_season" in row.keys() else last_s
        fetched_e = int(row["fetched_episode"] or 0) if "fetched_episode" in row.keys() else last_e
        if (last_s, last_e) > (fetched_s, fetched_e):
            fetched_s, fetched_e = last_s, last_e
        return {
            "id": row["id"],
            "user_id": row["user_id"],
            "title": row["title"],
            "normalized_title": row["normalized_title"],
            "aliases": json.loads(row["aliases_json"] or "[]"),
            "last_season": last_s,
            "last_episode": last_e,
            "fetched_season": fetched_s,
            "fetched_episode": fetched_e,
            "min_quality": int(row["min_quality"] or 0),
            "preferred_quality": int(row["preferred_quality"] or 0),
            "quality_wait_secs": int(row["quality_wait_secs"] if row["quality_wait_secs"] is not None else 25),
            "source_channels": json.loads(row["source_channels_json"] or "[]"),
            "auto_notify": bool(row["auto_notify"]),
            "auto_download": bool(row["auto_download"]),
            "auto_save_me": bool(row["auto_save_me"]),
            "enabled": bool(row["enabled"]),
            "last_scanned_at": float(row["last_scanned_at"] or 0),
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
        }

    def _row_to_detection(self, row: sqlite3.Row) -> Dict[str, Any]:
        cid = str(row["chat_id"])
        mid = int(row["message_id"])
        fname = row["filename"]
        tenant_id = row["user_id"] if row["user_id"] != "default" else None

        grant_token = ""
        try:
            from app.services.vlc_playback import playback_grants

            grant_token = playback_grants.issue(cid, mid, tenant_id=tenant_id)
        except Exception:
            grant_token = ""

        q_suffix = f"?grant={urllib.parse.quote(grant_token)}" if grant_token else ""
        enc_cid = urllib.parse.quote(cid, safe="")
        enc_fname = urllib.parse.quote(fname, safe="")
        return {
            "id": row["id"],
            "rule_id": row["rule_id"],
            "user_id": row["user_id"],
            "series_title": row["series_title"],
            "season": int(row["season"]),
            "episode_start": int(row["episode_start"]),
            "episode_end": int(row["episode_end"]),
            "episode_label": row["episode_label"],
            "chat_id": cid,
            "chat_title": row["chat_title"] or cid,
            "message_id": mid,
            "filename": fname,
            "clean_name": row["clean_name"],
            "file_size": int(row["file_size"] or 0),
            "resolution": int(row["resolution"] or 0),
            "quality_label": row["quality_label"],
            "quality_score": int(row["quality_score"] or 0),
            "status": row["status"],
            "upgrade_count": int(row["upgrade_count"] or 0),
            "previous_quality_label": row["previous_quality_label"],
            "previous_filename": row["previous_filename"],
            "saved_to_me": bool(row["saved_to_me"]),
            "saved_me_message_id": row["saved_me_message_id"],
            "auto_downloaded": bool(row["auto_downloaded"]),
            "manager_used": row["manager_used"],
            "posted_at": float(row["posted_at"] or 0),
            "detected_at": float(row["detected_at"]),
            "updated_at": float(row["updated_at"]),
            "stream_url": f"/stream/{enc_cid}/{mid}/{enc_fname}{q_suffix}",
            "download_url": f"/dl/{enc_cid}/{mid}/{enc_fname}{q_suffix}",
        }


    async def list_rules(self, user_id: str = "default") -> List[Dict[str, Any]]:
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            db.row_factory = sqlite3.Row
            cur = await db.execute(
                "SELECT * FROM tracked_series WHERE user_id = ? ORDER BY updated_at DESC;",
                (user_id,),
            )
            rows = await cur.fetchall()
            return [self._row_to_rule(r) for r in rows]

    async def get_rule(self, rule_id: str, user_id: str = "default") -> Optional[Dict[str, Any]]:
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            db.row_factory = sqlite3.Row
            cur = await db.execute(
                "SELECT * FROM tracked_series WHERE id = ? AND user_id = ? LIMIT 1;",
                (rule_id, user_id),
            )
            row = await cur.fetchone()
            return self._row_to_rule(row) if row else None

    async def list_detections(
        self,
        user_id: str = "default",
        rule_id: Optional[str] = None,
        limit: int = 80,
    ) -> List[Dict[str, Any]]:
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            db.row_factory = sqlite3.Row
            if rule_id:
                cur = await db.execute(
                    """
                    SELECT * FROM tracked_episode_releases
                    WHERE user_id = ? AND rule_id = ?
                    ORDER BY updated_at DESC LIMIT ?;
                    """,
                    (user_id, rule_id, limit),
                )
            else:
                cur = await db.execute(
                    """
                    SELECT * FROM tracked_episode_releases
                    WHERE user_id = ?
                    ORDER BY updated_at DESC LIMIT ?;
                    """,
                    (user_id, limit),
                )
            rows = await cur.fetchall()
            return [self._row_to_detection(r) for r in rows]

    async def _reconcile_rule_cutoff(
        self,
        db: aiosqlite.Connection,
        rule_id: str,
        user_id: str,
        last_season: int,
        last_episode: int,
        now: float,
    ) -> None:
        """Clear active detections <= target cutoff as already watched and sync fetched cursor."""
        await db.execute(
            """
            UPDATE tracked_episode_releases
            SET status = 'watched', updated_at = ?
            WHERE rule_id = ? AND user_id = ? AND status != 'watched'
              AND (
                  season < ?
                  OR (season = ? AND episode_end <= ?)
              );
            """,
            (now, rule_id, user_id, last_season, last_season, last_episode),
        )
        cur = await db.execute(
            """
            SELECT MAX(season * 100000 + episode_end) AS max_pos
            FROM tracked_episode_releases
            WHERE rule_id = ? AND user_id = ? AND status != 'watched';
            """,
            (rule_id, user_id),
        )
        row = await cur.fetchone()
        max_active = int(row["max_pos"]) if (row and row["max_pos"] is not None) else 0
        target_packed = last_season * 100000 + last_episode
        best_packed = max(target_packed, max_active)
        f_season, f_ep = divmod(best_packed, 100000)
        await db.execute(
            """
            UPDATE tracked_series
            SET fetched_season = ?, fetched_episode = ?, updated_at = ?
            WHERE id = ? AND user_id = ?;
            """,
            (f_season, f_ep, now, rule_id, user_id),
        )

    async def upsert_rule(
        self,
        title: str,
        user_id: str = "default",
        aliases: Optional[List[str]] = None,
        last_season: int = 0,
        last_episode: int = 0,
        min_quality: int = 0,
        preferred_quality: int = 0,
        quality_wait_secs: int = 25,
        source_channels: Optional[List[str]] = None,
        auto_notify: bool = True,
        auto_download: bool = False,
        auto_save_me: bool = True,
        enabled: bool = True,
    ) -> Dict[str, Any]:
        cleaned_title = clean_show_title(title) or title.strip()
        norm_key = normalize_show_key(cleaned_title)
        if not norm_key:
            raise ValueError("Show title must contain alphanumeric characters.")

        now = time.time()
        clean_aliases = [a.strip() for a in (aliases or []) if a and a.strip()]
        clean_channels = [str(c).strip() for c in (source_channels or []) if str(c).strip()]
        target_s = max(0, int(last_season))
        target_e = max(0, int(last_episode))

        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            db.row_factory = sqlite3.Row
            cur = await db.execute(
                "SELECT * FROM tracked_series WHERE user_id = ? AND normalized_title = ? LIMIT 1;",
                (user_id, norm_key),
            )
            existing = await cur.fetchone()
            if existing:
                rule_id = existing["id"]
                await db.execute(
                    """
                    UPDATE tracked_series
                    SET title = ?, aliases_json = ?, last_season = ?, last_episode = ?,
                        min_quality = ?, preferred_quality = ?, quality_wait_secs = ?,
                        source_channels_json = ?, auto_notify = ?, auto_download = ?,
                        auto_save_me = ?, enabled = ?, updated_at = ?
                    WHERE id = ? AND user_id = ?;
                    """,
                    (
                        cleaned_title,
                        json.dumps(clean_aliases),
                        target_s,
                        target_e,
                        max(0, int(min_quality)),
                        max(0, int(preferred_quality)),
                        max(0, min(300, int(quality_wait_secs))),
                        json.dumps(clean_channels),
                        int(bool(auto_notify)),
                        int(bool(auto_download)),
                        int(bool(auto_save_me)),
                        int(bool(enabled)),
                        now,
                        rule_id,
                        user_id,
                    ),
                )
                await self._reconcile_rule_cutoff(db, rule_id, user_id, target_s, target_e, now)
            else:
                rule_id = f"ser_{uuid.uuid4().hex[:12]}"
                await db.execute(
                    """
                    INSERT INTO tracked_series (
                        id, user_id, title, normalized_title, aliases_json,
                        last_season, last_episode, fetched_season, fetched_episode,
                        min_quality, preferred_quality, quality_wait_secs,
                        source_channels_json, auto_notify, auto_download,
                        auto_save_me, enabled, last_scanned_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?);
                    """,
                    (
                        rule_id,
                        user_id,
                        cleaned_title,
                        norm_key,
                        json.dumps(clean_aliases),
                        target_s,
                        target_e,
                        target_s,
                        target_e,
                        max(0, int(min_quality)),
                        max(0, int(preferred_quality)),
                        max(0, min(300, int(quality_wait_secs))),
                        json.dumps(clean_channels),
                        int(bool(auto_notify)),
                        int(bool(auto_download)),
                        int(bool(auto_save_me)),
                        int(bool(enabled)),
                        now,
                        now,
                    ),
                )

            hist_pos = await self._find_highest_watched_in_playback_history(
                db, user_id, cleaned_title, clean_aliases
            )
            if hist_pos > (target_s, target_e):
                await db.execute(
                    "UPDATE tracked_series SET last_season = ?, last_episode = ?, updated_at = ? WHERE id = ? AND user_id = ?;",
                    (hist_pos[0], hist_pos[1], now, rule_id, user_id),
                )
                await self._reconcile_rule_cutoff(db, rule_id, user_id, hist_pos[0], hist_pos[1], now)

            await db.commit()
            cur = await db.execute("SELECT * FROM tracked_series WHERE id = ?;", (rule_id,))
            row = await cur.fetchone()
            if row is None:
                raise RuntimeError(f"Failed to reload tracked series rule {rule_id}")
            rule = self._row_to_rule(row)

        await self._emit_state_update("series_tracker:rules_updated", {"rule": rule}, user_id)
        return rule

    async def update_rule(
        self,
        rule_id: str,
        user_id: str = "default",
        patch: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        if not patch:
            return await self.get_rule(rule_id, user_id)

        allowed_scalars = {
            "last_season": lambda v: max(0, int(v)),
            "last_episode": lambda v: max(0, int(v)),
            "min_quality": lambda v: max(0, int(v)),
            "preferred_quality": lambda v: max(0, int(v)),
            "quality_wait_secs": lambda v: max(0, min(300, int(v))),
            "auto_notify": lambda v: int(bool(v)),
            "auto_download": lambda v: int(bool(v)),
            "auto_save_me": lambda v: int(bool(v)),
            "enabled": lambda v: int(bool(v)),
        }

        now = time.time()
        c_title: Optional[str] = None
        norm_k: Optional[str] = None
        aliases_json: Optional[str] = None
        source_channels_json: Optional[str] = None

        if "title" in patch and patch["title"]:
            c_title = clean_show_title(str(patch["title"])) or str(patch["title"]).strip()
            norm_k = normalize_show_key(c_title)
            if not norm_k:
                raise ValueError("Invalid show title.")

        if "aliases" in patch and patch["aliases"] is not None:
            aliases_json = json.dumps([str(a).strip() for a in patch["aliases"] if str(a).strip()])

        if "source_channels" in patch and patch["source_channels"] is not None:
            source_channels_json = json.dumps([str(c).strip() for c in patch["source_channels"] if str(c).strip()])

        scalar_vals: Dict[str, Any] = {}
        cutoff_changed = False
        for col, coerce in allowed_scalars.items():
            if col in patch and patch[col] is not None:
                scalar_vals[col] = coerce(patch[col])
                if col in ("last_season", "last_episode"):
                    cutoff_changed = True

        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            db.row_factory = sqlite3.Row
            await db.execute(
                """
                UPDATE tracked_series
                SET updated_at = ?,
                    title = COALESCE(?, title),
                    normalized_title = COALESCE(?, normalized_title),
                    aliases_json = COALESCE(?, aliases_json),
                    source_channels_json = COALESCE(?, source_channels_json),
                    last_season = COALESCE(?, last_season),
                    last_episode = COALESCE(?, last_episode),
                    min_quality = COALESCE(?, min_quality),
                    preferred_quality = COALESCE(?, preferred_quality),
                    quality_wait_secs = COALESCE(?, quality_wait_secs),
                    auto_notify = COALESCE(?, auto_notify),
                    auto_download = COALESCE(?, auto_download),
                    auto_save_me = COALESCE(?, auto_save_me),
                    enabled = COALESCE(?, enabled)
                WHERE id = ? AND user_id = ?;
                """,
                (
                    now,
                    c_title,
                    norm_k,
                    aliases_json,
                    source_channels_json,
                    scalar_vals.get("last_season"),
                    scalar_vals.get("last_episode"),
                    scalar_vals.get("min_quality"),
                    scalar_vals.get("preferred_quality"),
                    scalar_vals.get("quality_wait_secs"),
                    scalar_vals.get("auto_notify"),
                    scalar_vals.get("auto_download"),
                    scalar_vals.get("auto_save_me"),
                    scalar_vals.get("enabled"),
                    rule_id,
                    user_id,
                ),
            )
            cur = await db.execute(
                "SELECT * FROM tracked_series WHERE id = ? AND user_id = ? LIMIT 1;",
                (rule_id, user_id),
            )
            row = await cur.fetchone()
            if not row:
                await db.commit()
                return None
            if cutoff_changed:
                await self._reconcile_rule_cutoff(
                    db,
                    rule_id,
                    user_id,
                    int(row["last_season"] or 0),
                    int(row["last_episode"] or 0),
                    now,
                )
                cur = await db.execute(
                    "SELECT * FROM tracked_series WHERE id = ? AND user_id = ? LIMIT 1;",
                    (rule_id, user_id),
                )
                row = await cur.fetchone()
            await db.commit()
            if row is None:
                return None
            rule = self._row_to_rule(row)

        await self._emit_state_update("series_tracker:rules_updated", {"rule": rule}, user_id)
        return rule

    async def delete_rule(self, rule_id: str, user_id: str = "default") -> bool:
        for key in list(self._pending_groups.keys()):
            if key[0] == user_id and key[1] == rule_id:
                self._pending_groups.pop(key, None)
                timer = self._pending_timers.pop(key, None)
                if timer:
                    timer.cancel()

        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            cur = await db.execute(
                "DELETE FROM tracked_series WHERE id = ? AND user_id = ?;",
                (rule_id, user_id),
            )
            await db.execute(
                "DELETE FROM tracked_episode_releases WHERE rule_id = ? AND user_id = ?;",
                (rule_id, user_id),
            )
            await db.commit()
            deleted = cur.rowcount > 0

        if deleted:
            await self._emit_state_update(
                "series_tracker:rules_updated",
                {"deleted_rule_id": rule_id},
                user_id,
            )
        return deleted

    async def mark_detection_watched(
        self,
        detection_id: str,
        user_id: str = "default",
        reason: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Mark release watched, clear covered pack/episodes, and advance rule's baseline cutoff."""
        now = time.time()
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            db.row_factory = sqlite3.Row
            cur = await db.execute(
                "SELECT * FROM tracked_episode_releases WHERE id = ? AND user_id = ? LIMIT 1;",
                (detection_id, user_id),
            )
            det_row = await cur.fetchone()
            if not det_row:
                return None

            det_season = int(det_row["season"])
            det_start = int(det_row["episode_start"])
            det_end = int(det_row["episode_end"])
            rule_id = det_row["rule_id"]
            previous_status = det_row["status"]

            await db.execute(
                "UPDATE tracked_episode_releases SET status = 'watched', updated_at = ? WHERE id = ?;",
                (now, detection_id),
            )

            if det_end > det_start > 0:
                await db.execute(
                    """
                    UPDATE tracked_episode_releases
                    SET status = 'watched', updated_at = ?
                    WHERE rule_id = ? AND user_id = ? AND season = ? AND status != 'watched'
                      AND episode_start >= ? AND episode_end <= ?;
                    """,
                    (now, rule_id, user_id, det_season, det_start, det_end),
                )

            rule_cur = await db.execute(
                "SELECT last_season, last_episode, fetched_season, fetched_episode FROM tracked_series WHERE id = ? AND user_id = ? LIMIT 1;",
                (rule_id, user_id),
            )
            r_row = await rule_cur.fetchone()
            prev_last_s = int(r_row["last_season"]) if r_row else 0
            prev_last_e = int(r_row["last_episode"]) if r_row else 0
            new_last_s = prev_last_s
            new_last_e = prev_last_e
            if r_row:
                curr_pos = (new_last_s, new_last_e)
                new_pos = (det_season, det_end)
                if new_pos > curr_pos:
                    new_last_s, new_last_e = new_pos
                curr_fetched = (
                    int(r_row["fetched_season"] or new_last_s),
                    int(r_row["fetched_episode"] or new_last_e),
                )
                f_pos = max(curr_fetched, (new_last_s, new_last_e))
                await db.execute(
                    """
                    UPDATE tracked_series
                    SET last_season = ?, last_episode = ?, fetched_season = ?, fetched_episode = ?, updated_at = ?
                    WHERE id = ?;
                    """,
                    (new_last_s, new_last_e, f_pos[0], f_pos[1], now, rule_id),
                )
                await self._reconcile_rule_cutoff(db, rule_id, user_id, new_last_s, new_last_e, now)

            pack_cur = await db.execute(
                """
                SELECT id, episode_start, episode_end FROM tracked_episode_releases
                WHERE rule_id = ? AND user_id = ? AND season = ? AND status != 'watched'
                  AND episode_end > episode_start AND episode_start > 0;
                """,
                (rule_id, user_id, det_season),
            )
            packs = await pack_cur.fetchall()
            if packs:
                w_cur = await db.execute(
                    """
                    SELECT episode_start, episode_end FROM tracked_episode_releases
                    WHERE rule_id = ? AND user_id = ? AND season = ? AND status = 'watched';
                    """,
                    (rule_id, user_id, det_season),
                )
                watched_eps: Set[int] = set()
                for w in await w_cur.fetchall():
                    ws, we = int(w["episode_start"]), int(w["episode_end"])
                    if ws > 0:
                        watched_eps.update(range(ws, we + 1))
                for pk in packs:
                    ps, pe = int(pk["episode_start"]), int(pk["episode_end"])
                    all_covered = all(
                        (det_season, ep) <= (new_last_s, new_last_e) or ep in watched_eps
                        for ep in range(ps, pe + 1)
                    )
                    if all_covered:
                        await db.execute(
                            "UPDATE tracked_episode_releases SET status = 'watched', updated_at = ? WHERE id = ?;",
                            (now, pk["id"]),
                        )

            await db.commit()

            cur2 = await db.execute("SELECT * FROM tracked_episode_releases WHERE id = ?;", (detection_id,))
            updated = await cur2.fetchone()
            if updated is None:
                return None
            result = self._row_to_detection(updated)

            cur_rule = await db.execute("SELECT * FROM tracked_series WHERE id = ?;", (rule_id,))
            rule_row = await cur_rule.fetchone()
            updated_rule = self._row_to_rule(rule_row) if rule_row else None

        payload: Dict[str, Any] = {
            "detection": result,
            "detection_id": result["id"],
            "rule_id": result["rule_id"],
            "series_title": result["series_title"],
            "episode_label": result["episode_label"],
            "previous_status": previous_status,
            "previous_cutoff": {"season": prev_last_s, "episode": prev_last_e},
        }
        if updated_rule is not None:
            payload["rule"] = updated_rule
        if reason:
            payload["reason"] = reason
        await self._emit_state_update("series_tracker:rules_updated", payload, user_id)
        return result

    async def mark_detection_unwatched(
        self,
        detection_id: str,
        user_id: str = "default",
    ) -> Optional[Dict[str, Any]]:
        """Restore a watched release back to 'detected' and safely roll back cutoff if advanced solely by it."""
        now = time.time()
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            db.row_factory = sqlite3.Row
            cur = await db.execute(
                "SELECT * FROM tracked_episode_releases WHERE id = ? AND user_id = ? LIMIT 1;",
                (detection_id, user_id),
            )
            det_row = await cur.fetchone()
            if not det_row:
                return None

            det_season = int(det_row["season"])
            det_start = int(det_row["episode_start"])
            det_end = int(det_row["episode_end"])
            rule_id = det_row["rule_id"]
            previous_status = det_row["status"]

            await db.execute(
                "UPDATE tracked_episode_releases SET status = 'detected', updated_at = ? WHERE id = ?;",
                (now, detection_id),
            )

            rule_cur = await db.execute(
                "SELECT last_season, last_episode FROM tracked_series WHERE id = ? AND user_id = ? LIMIT 1;",
                (rule_id, user_id),
            )
            r_row = await rule_cur.fetchone()
            if r_row and det_end > 0:
                curr_last_s = int(r_row["last_season"])
                curr_last_e = int(r_row["last_episode"])
                if (curr_last_s, curr_last_e) == (det_season, det_end):
                    w_cur = await db.execute(
                        """
                        SELECT season, episode_end FROM tracked_episode_releases
                        WHERE rule_id = ? AND user_id = ? AND status = 'watched' AND id != ?
                        ORDER BY season DESC, episode_end DESC LIMIT 1;
                        """,
                        (rule_id, user_id, detection_id),
                    )
                    w_row = await w_cur.fetchone()
                    fallback_pos = (det_season, max(0, det_start - 1)) if det_start > 0 else None
                    if w_row:
                        other_pos = (int(w_row["season"]), int(w_row["episode_end"]))
                        rollback_pos = max(other_pos, fallback_pos) if fallback_pos else other_pos
                    else:
                        rollback_pos = fallback_pos

                    if rollback_pos is not None and rollback_pos < (curr_last_s, curr_last_e):
                        await db.execute(
                            """
                            UPDATE tracked_series
                            SET last_season = ?, last_episode = ?, updated_at = ?
                            WHERE id = ? AND user_id = ?;
                            """,
                            (rollback_pos[0], rollback_pos[1], now, rule_id, user_id),
                        )

            await db.commit()

            cur2 = await db.execute("SELECT * FROM tracked_episode_releases WHERE id = ?;", (detection_id,))
            updated = await cur2.fetchone()
            if updated is None:
                return None
            result = self._row_to_detection(updated)

            cur_rule = await db.execute("SELECT * FROM tracked_series WHERE id = ?;", (rule_id,))
            rule_row = await cur_rule.fetchone()
            updated_rule = self._row_to_rule(rule_row) if rule_row else None

        payload: Dict[str, Any] = {
            "detection": result,
            "detection_id": result["id"],
            "rule_id": result["rule_id"],
            "series_title": result["series_title"],
            "episode_label": result["episode_label"],
            "previous_status": previous_status,
            "reason": "unwatched",
        }
        if updated_rule is not None:
            payload["rule"] = updated_rule
        await self._emit_state_update("series_tracker:rules_updated", payload, user_id)
        return result

    async def _find_highest_watched_in_playback_history(
        self,
        db: aiosqlite.Connection,
        user_id: str,
        rule_title: str,
        aliases: List[str],
    ) -> Tuple[int, int]:
        """Return highest (season, episode) with >= 90% progress in playback_history for a show."""
        try:
            cur = await db.execute(
                """
                SELECT filename, display_title, series_title, season_num, episode_num, progress_percent
                FROM playback_history
                WHERE (user_id = ? OR (? = 'default' AND (user_id IS NULL OR user_id = '')))
                  AND progress_percent >= 90.0
                  AND filename != 'thumb';
                """,
                (user_id, user_id),
            )
            rows = await cur.fetchall()
        except sqlite3.OperationalError:
            return (0, 0)

        best: Tuple[int, int] = (0, 0)
        for r in rows:
            fname = r["filename"] or ""
            dtitle = r["display_title"] or ""
            parsed = parse_episode_release(fname, caption=dtitle)
            if (not parsed.is_series or parsed.episode_end <= 0) and r["series_title"] and (r["episode_num"] or 0) > 0:
                s_num = int(r["season_num"] or 1)
                e_num = int(r["episode_num"])
                parsed = parse_episode_release(f"{r['series_title']} S{s_num:02d}E{e_num:02d}")
            if parsed.is_series and parsed.episode_end > 0 and _match_show_tokens(parsed, rule_title, aliases):
                pos = (int(parsed.season), int(parsed.episode_end))
                if pos > best:
                    best = pos
        return best

    async def sync_watched_from_playback_history(
        self,
        user_id: str = "default",
        rule_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Sync highest watched (>= 90%) from playback_history onto active tracked series rules."""
        now = time.time()
        updated_rules: List[Dict[str, Any]] = []
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            db.row_factory = sqlite3.Row
            if rule_id:
                cur = await db.execute(
                    "SELECT * FROM tracked_series WHERE user_id = ? AND id = ? AND enabled = 1;",
                    (user_id, rule_id),
                )
            else:
                cur = await db.execute(
                    "SELECT * FROM tracked_series WHERE user_id = ? AND enabled = 1;",
                    (user_id,),
                )
            rule_rows = await cur.fetchall()
            for r_row in rule_rows:
                rule = self._row_to_rule(r_row)
                hist_pos = await self._find_highest_watched_in_playback_history(
                    db, user_id, rule["title"], rule["aliases"]
                )
                curr_pos = (int(rule["last_season"]), int(rule["last_episode"]))
                if hist_pos > curr_pos:
                    await db.execute(
                        "UPDATE tracked_series SET last_season = ?, last_episode = ?, updated_at = ? WHERE id = ? AND user_id = ?;",
                        (hist_pos[0], hist_pos[1], now, rule["id"], user_id),
                    )
                    await self._reconcile_rule_cutoff(db, rule["id"], user_id, hist_pos[0], hist_pos[1], now)
                    c2 = await db.execute("SELECT * FROM tracked_series WHERE id = ?;", (rule["id"],))
                    u_row = await c2.fetchone()
                    if u_row:
                        updated_rules.append(self._row_to_rule(u_row))
            if updated_rules:
                await db.commit()

        for u_rule in updated_rules:
            await self._emit_state_update("series_tracker:rules_updated", {"rule": u_rule}, user_id)
        return updated_rules

    async def mark_playback_completed(
        self,
        chat_id: Union[int, str],
        message_id: int,
        user_id: str = "default",
        filename: str = "",
        display_title: str = "",
    ) -> int:
        """Auto-mark matching tracked episode(s) watched when playback reaches >= 90%."""
        cleared = 0
        if message_id:
            _, aliases = canonicalize_chat_id(chat_id)
            chat_candidates = list(dict.fromkeys([str(chat_id), *aliases]))

            async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
                db.row_factory = sqlite3.Row
                params: List[Any] = [user_id, json.dumps(chat_candidates), int(message_id), int(message_id)]
                cur = await db.execute(
                    """
                    SELECT id, user_id FROM tracked_episode_releases
                    WHERE user_id = ? AND status != 'watched'
                      AND (
                          (chat_id IN (SELECT value FROM json_each(?)) AND message_id = ?)
                          OR saved_me_message_id = ?
                      );
                    """,
                    tuple(params),
                )
                matches = await cur.fetchall()

            for row in matches:
                res = await self.mark_detection_watched(
                    row["id"],
                    user_id=row["user_id"],
                    reason="playback_completed",
                )
                if res is not None:
                    cleared += 1

        advanced_rules: List[Tuple[Dict[str, Any], Tuple[int, int], str]] = []
        if filename or display_title:
            parsed = parse_episode_release(filename or display_title or "", caption=display_title or "")
            if parsed.is_series and parsed.episode_end > 0 and parsed.normalized_title:
                played_pos = (int(parsed.season), int(parsed.episode_end))
                now = time.time()
                async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
                    db.row_factory = sqlite3.Row
                    cur = await db.execute(
                        "SELECT * FROM tracked_series WHERE user_id = ? AND enabled = 1;",
                        (user_id,),
                    )
                    rule_rows = await cur.fetchall()
                    for r_row in rule_rows:
                        rule = self._row_to_rule(r_row)
                        if not _match_show_tokens(parsed, rule["title"], rule["aliases"]):
                            continue
                        curr_pos = (int(rule["last_season"]), int(rule["last_episode"]))
                        if played_pos > curr_pos:
                            await db.execute(
                                "UPDATE tracked_series SET last_season = ?, last_episode = ?, updated_at = ? WHERE id = ? AND user_id = ?;",
                                (played_pos[0], played_pos[1], now, rule["id"], user_id),
                            )
                            await self._reconcile_rule_cutoff(
                                db, rule["id"], user_id, played_pos[0], played_pos[1], now
                            )
                            c2 = await db.execute("SELECT * FROM tracked_series WHERE id = ?;", (rule["id"],))
                            u_row = await c2.fetchone()
                            if u_row:
                                advanced_rules.append((self._row_to_rule(u_row), curr_pos, parsed.episode_label))
                    if advanced_rules:
                        await db.commit()

                for u_rule, prev_pos, ep_label in advanced_rules:
                    await self._emit_state_update(
                        "series_tracker:rules_updated",
                        {
                            "rule": u_rule,
                            "rule_id": u_rule["id"],
                            "series_title": u_rule["title"],
                            "episode_label": ep_label,
                            "reason": "playback_completed",
                            "previous_cutoff": {"season": prev_pos[0], "episode": prev_pos[1]},
                        },
                        user_id,
                    )

        return cleared + len(advanced_rules)

    async def delete_detection(self, detection_id: str, user_id: str = "default") -> bool:
        """Delete a single detected episode release."""
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            cur = await db.execute(
                "DELETE FROM tracked_episode_releases WHERE id = ? AND user_id = ?;",
                (detection_id, user_id),
            )
            await db.commit()
            deleted = cur.rowcount > 0
        if deleted:
            await self._emit_state_update(
                "series_tracker:rules_updated",
                {"deleted_detection_id": detection_id},
                user_id,
            )
        return deleted

    async def clear_watched_detections(
        self,
        user_id: str = "default",
        rule_id: Optional[str] = None,
    ) -> int:
        """Remove watched detection rows to keep the feed tidy."""
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            if rule_id:
                cur = await db.execute(
                    "DELETE FROM tracked_episode_releases WHERE user_id = ? AND rule_id = ? AND status = 'watched';",
                    (user_id, rule_id),
                )
            else:
                cur = await db.execute(
                    "DELETE FROM tracked_episode_releases WHERE user_id = ? AND status = 'watched';",
                    (user_id,),
                )
            await db.commit()
            count = int(cur.rowcount or 0)
        if count > 0:
            await self._emit_state_update("series_tracker:rules_updated", {"cleared_watched": count}, user_id)
        return count

    async def mark_rule_watched(self, rule_id: str, user_id: str = "default") -> int:
        """Mark all active detections for a rule watched and advance its baseline cutoff."""
        now = time.time()
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            db.row_factory = sqlite3.Row
            cur = await db.execute(
                "SELECT season, episode_end FROM tracked_episode_releases WHERE rule_id = ? AND user_id = ? AND status != 'watched';",
                (rule_id, user_id),
            )
            rows = await cur.fetchall()
            if not rows:
                return 0
            max_pos = max((int(r["season"]), int(r["episode_end"])) for r in rows)
            upd = await db.execute(
                "UPDATE tracked_episode_releases SET status = 'watched', updated_at = ? WHERE rule_id = ? AND user_id = ? AND status != 'watched';",
                (now, rule_id, user_id),
            )
            r_cur = await db.execute(
                "SELECT last_season, last_episode, fetched_season, fetched_episode FROM tracked_series WHERE id = ? AND user_id = ? LIMIT 1;",
                (rule_id, user_id),
            )
            r_row = await r_cur.fetchone()
            if r_row:
                curr_pos = (int(r_row["last_season"]), int(r_row["last_episode"]))
                new_last = max(curr_pos, max_pos)
                curr_fetched = (
                    int(r_row["fetched_season"] or new_last[0]),
                    int(r_row["fetched_episode"] or new_last[1]),
                )
                new_fetched = max(curr_fetched, new_last)
                await db.execute(
                    """
                    UPDATE tracked_series
                    SET last_season = ?, last_episode = ?, fetched_season = ?, fetched_episode = ?, updated_at = ?
                    WHERE id = ?;
                    """,
                    (new_last[0], new_last[1], new_fetched[0], new_fetched[1], now, rule_id),
                )
            await db.commit()
            count = int(upd.rowcount or 0)
        if count > 0:
            await self._emit_state_update("series_tracker:rules_updated", {"rule_id": rule_id}, user_id)
        return count


    def attach_to_client(self, client: Any, user_id: Optional[str] = None) -> None:
        """Attach live Telegram NewMessage listener and start periodic watcher if runtime active."""
        add_fn = getattr(client, "add_event_handler", None)
        if not client or not callable(add_fn) or asyncio.iscoroutinefunction(add_fn):
            return
        uid = str(user_id or getattr(client, "_tenant_user_id", None) or "default")
        existing = self._handlers.get(uid)
        if existing:
            old_client, old_handler = existing
            if old_client is client:
                self.ensure_background_scanner()
                return
            try:
                old_client.remove_event_handler(old_handler)
            except Exception as e:
                logger.debug(f"Could not detach previous series tracker handler: {e}")

        self._clients[uid] = client

        async def _on_new_message(event):
            try:
                await self.process_incoming_event(event, client=client, user_id=uid)
            except Exception as exc:
                logger.debug(f"Series tracker event processing notice: {exc}")

        client.add_event_handler(_on_new_message, events.NewMessage())
        self._handlers[uid] = (client, _on_new_message)
        logger.info(f"SeriesTracker listener attached for user={uid}.")
        self.ensure_background_scanner()

    def ensure_background_scanner(self) -> None:
        """Start periodic sweep loop outside test mode."""
        if os.environ.get("TG_TEST_MODE") == "1":
            return
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._scanner_task is None or self._scanner_task.done():
            from app.task_utils import spawn_background_task
            self._scanner_task = spawn_background_task(
                self._scanner_loop(),
                name="series_tracker_scanner",
                task_logger=logger,
            )

    async def stop(self) -> None:
        """Cancel periodic sweep, pending quality timers, and detach handlers cleanly."""
        if self._scanner_task and not self._scanner_task.done():
            self._scanner_task.cancel()
            await asyncio.gather(self._scanner_task, return_exceptions=True)
        self._scanner_task = None

        for timer in list(self._pending_timers.values()):
            try:
                timer.cancel()
            except Exception:
                pass
        self._pending_timers.clear()
        self._pending_groups.clear()

        for uid, (client, handler) in list(self._handlers.items()):
            try:
                client.remove_event_handler(handler)
            except Exception as e:
                logger.debug(f"SeriesTracker detach error ({uid}): {e}")
        self._handlers.clear()

    async def _get_my_id(self, client: Any, user_id: str) -> Optional[int]:
        if user_id in self._my_ids and self._my_ids[user_id]:
            return self._my_ids[user_id]
        try:
            me = await client.get_me()
            if me and getattr(me, "id", None):
                self._my_ids[user_id] = int(me.id)
                return self._my_ids[user_id]
        except Exception:
            pass
        return None

    def _rule_matches_chat(
        self,
        rule: Dict[str, Any],
        chat_id: Union[int, str],
        username: str = "",
        my_id: Optional[int] = None,
    ) -> bool:
        """Check whether a chat belongs to the rule's watched channel list (empty = all)."""
        channels = rule.get("source_channels") or []
        canon, aliases = canonicalize_chat_id(chat_id, my_id=my_id)

        is_saved = canon == "me" or (my_id is not None and str(chat_id) == str(my_id))
        if not channels:
            return not is_saved

        alias_set = {a.lower() for a in aliases}
        clean_un = (username or "").lower().lstrip("@")
        alias_digits = {a.replace("-100", "").lstrip("-") for a in alias_set if a.lstrip("-").isdigit()}

        for raw in channels:
            rc = str(raw).strip().lower()
            if not rc:
                continue
            r_clean = rc.lstrip("@")
            if rc in alias_set or r_clean in alias_set:
                return True
            if clean_un and r_clean == clean_un:
                return True
            r_digits = rc.replace("-100", "").lstrip("-")
            if r_digits and r_digits in alias_digits:
                return True
        return False

    @staticmethod
    def _is_after_cutoff(
        eff_season: int,
        ep_start: int,
        ep_end: int,
        last_season: int,
        last_ep: int,
    ) -> bool:
        """Check whether `(eff_season, ep_start, ep_end)` comes strictly after `(last_season, last_ep)`."""
        if ep_start == 0 and ep_end == 0:
            return eff_season > last_season or (eff_season == last_season and last_ep == 0)
        return (eff_season, ep_end) > (last_season, last_ep)

    def _evaluate_candidate_against_rule(
        self,
        rule: Dict[str, Any],
        parsed: ParsedRelease,
    ) -> Optional[Tuple[int, int, int, int, str]]:
        """
        Validate episode progression & quality constraints for a rule.

        Returns `(effective_season, ep_start, ep_end, is_valid_marker, ep_label)`
        or `None` if the candidate does not belong or is too old / below min_quality.
        """
        if not parsed.is_series:
            return None

        if not _match_show_tokens(parsed, rule["title"], rule.get("aliases") or []):
            return None

        min_q = int(rule.get("min_quality") or 0)
        if min_q > 0:
            if parsed.resolution > 0:
                if parsed.resolution < min_q:
                    return None
            else:
                is_cam = "CAM" in (parsed.quality_label or "").upper()
                if is_cam:
                    return None
                if min_q >= 2160 and parsed.file_size < 1_200 * 1024 * 1024:
                    return None
                if min_q >= 720 and parsed.file_size < 150 * 1024 * 1024:
                    return None

        last_season = int(rule.get("last_season") or 0)
        last_ep = int(rule.get("last_episode") or 0)

        eff_season = parsed.season
        if not parsed.season_explicit and last_season > 1 and parsed.episode_end > last_ep:
            eff_season = last_season

        if not self._is_after_cutoff(eff_season, parsed.episode_start, parsed.episode_end, last_season, last_ep):
            return None

        if parsed.episode_start == 0 and parsed.episode_end == 0:
            ep_label = f"S{eff_season:02d} Complete"
        elif parsed.episode_end > parsed.episode_start:
            ep_label = f"S{eff_season:02d}E{parsed.episode_start:02d}-{parsed.episode_end:02d}"
        else:
            ep_label = f"S{eff_season:02d}E{parsed.episode_start:02d}"
        return eff_season, parsed.episode_start, parsed.episode_end, 1, ep_label

    async def process_incoming_event(
        self,
        event: Any,
        client: Any = None,
        user_id: str = "default",
    ) -> int:
        """Process a live Telethon NewMessage event against all enabled series rules."""
        message = getattr(event, "message", None)
        msg_id = getattr(message, "id", None) if message else None
        forwarded_set = (
            self._our_forwarded_me_ids
            if user_id == "default"
            else self._our_forwarded_me_ids_by_user.get(user_id, set())
        )
        if not message or msg_id in forwarded_set:
            return 0

        is_vid, fname, size, w, h, duration, caption = _extract_video_metadata(message)
        if not is_vid:
            return 0

        chat_id = getattr(event, "chat_id", None) or getattr(message, "chat_id", None) or 0
        chat = getattr(event, "chat", None)
        if chat is None and hasattr(event, "get_chat"):
            try:
                chat = await event.get_chat()
            except Exception:
                chat = None

        chat_title = (
            getattr(chat, "title", None)
            or f"{getattr(chat, 'first_name', '') or ''} {getattr(chat, 'last_name', '') or ''}".strip()
            or getattr(chat, "username", None)
            or str(chat_id)
        )
        chat_username = getattr(chat, "username", "") or ""
        my_id = await self._get_my_id(client, user_id) if client else None

        rules = [r for r in await self.list_rules(user_id) if r["enabled"]]
        if not rules:
            return 0

        parsed = parse_episode_release(
            fname,
            file_size=size,
            video_width=w,
            video_height=h,
            caption=caption,
            duration=duration,
        )
        if not parsed.is_series:
            return 0

        posted_at = (
            message.date.timestamp()
            if getattr(message, "date", None) and hasattr(message.date, "timestamp")
            else time.time()
        )

        matched_count = 0
        for rule in rules:
            if not self._rule_matches_chat(rule, chat_id, chat_username, my_id=my_id):
                continue
            eval_res = self._evaluate_candidate_against_rule(rule, parsed)
            if not eval_res:
                continue

            eff_season, ep_start, ep_end, _, ep_label = eval_res
            adj_parsed = ParsedRelease(
                **{
                    **parsed.__dict__,
                    "season": eff_season,
                    "episode_label": ep_label,
                }
            )
            cand = PendingCandidate(
                rule_id=rule["id"],
                user_id=user_id,
                chat_id=chat_id,
                chat_title=chat_title,
                message_id=int(message.id),
                parsed=adj_parsed,
                posted_at=posted_at,
                message=message,
                client=client,
                source_peer=chat if chat is not None else chat_id,
            )

            group_key = (user_id, rule["id"], eff_season, ep_start, ep_end)
            await self._enqueue_candidate(group_key, cand, wait_secs=int(rule.get("quality_wait_secs") or 0))
            matched_count += 1

        return matched_count

    async def _enqueue_candidate(
        self,
        group_key: Tuple[str, str, int, int, int],
        cand: PendingCandidate,
        wait_secs: int,
    ) -> None:
        bucket = self._pending_groups.setdefault(group_key, [])
        if any(
            str(existing.chat_id) == str(cand.chat_id) and existing.message_id == cand.message_id
            for existing in bucket
        ):
            return
        bucket.append(cand)

        if wait_secs <= 0:
            await self._flush_episode_group(group_key)
            return

        prev_timer = self._pending_timers.get(group_key)
        if prev_timer:
            prev_timer.cancel()

        loop = asyncio.get_running_loop()

        def _trigger_flush(gk=group_key):
            from app.task_utils import spawn_background_task
            spawn_background_task(self._flush_episode_group(gk), name="series_flush_episode", task_logger=logger)

        self._pending_timers[group_key] = loop.call_later(wait_secs, _trigger_flush)

    async def _flush_episode_group(
        self,
        group_key: Tuple[str, str, int, int, int],
    ) -> Optional[Dict[str, Any]]:
        """Pick highest-quality candidate for an episode group, insert or upgrade DB, and dispatch actions."""
        candidates = self._pending_groups.pop(group_key, [])
        timer = self._pending_timers.pop(group_key, None)
        if timer:
            timer.cancel()
        if not candidates:
            return None

        user_id, rule_id, season, ep_start, ep_end = group_key
        rule = await self.get_rule(rule_id, user_id)
        if not rule or not rule["enabled"]:
            return None

        preferred_q = int(rule.get("preferred_quality") or 0)
        best = max(
            candidates,
            key=lambda c: _selection_sort_key(c.parsed.resolution, c.parsed.quality_score, preferred_q),
        )

        if not self._is_after_cutoff(
            season,
            ep_start,
            ep_end,
            int(rule["last_season"]),
            int(rule["last_episode"]),
        ):
            return None

        now = time.time()
        detection_row: Optional[Dict[str, Any]] = None
        is_upgrade = False

        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            db.row_factory = sqlite3.Row
            cur = await db.execute(
                """
                SELECT * FROM tracked_episode_releases
                WHERE rule_id = ? AND season = ? AND episode_start = ? AND episode_end = ?
                LIMIT 1;
                """,
                (rule_id, season, ep_start, ep_end),
            )
            existing = await cur.fetchone()

            if existing is None:
                if ep_end > ep_start > 0:
                    needed_eps = [
                        ep
                        for ep in range(ep_start, ep_end + 1)
                        if self._is_after_cutoff(
                            season, ep, ep, int(rule["last_season"]), int(rule["last_episode"])
                        )
                    ]
                    if needed_eps:
                        cov_cur = await db.execute(
                            """
                            SELECT episode_start, episode_end, status, resolution, quality_score
                            FROM tracked_episode_releases
                            WHERE rule_id = ? AND season = ? AND episode_start > 0;
                            """,
                            (rule_id, season),
                        )
                        cov_rows = await cov_cur.fetchall()
                        cand_key = _selection_sort_key(
                            best.parsed.resolution,
                            best.parsed.quality_score,
                            preferred_q,
                        )
                        all_covered = True
                        for ep in needed_eps:
                            ep_ok = False
                            for cr in cov_rows:
                                if int(cr["episode_start"]) <= ep <= int(cr["episode_end"]):
                                    if cr["status"] == "watched":
                                        ep_ok = True
                                        break
                                    cr_key = _selection_sort_key(
                                        int(cr["resolution"] or 0),
                                        int(cr["quality_score"] or 0),
                                        preferred_q,
                                    )
                                    if cr_key >= cand_key:
                                        ep_ok = True
                                        break
                            if not ep_ok:
                                all_covered = False
                                break
                        if all_covered:
                            return None

                det_id = f"rel_{uuid.uuid4().hex[:12]}"
                await db.execute(
                    """
                    INSERT INTO tracked_episode_releases (
                        id, rule_id, user_id, series_title, season, episode_start, episode_end,
                        episode_label, chat_id, chat_title, message_id, filename, clean_name,
                        file_size, resolution, quality_label, quality_score, status, upgrade_count,
                        previous_quality_label, previous_filename, saved_to_me, auto_downloaded,
                        posted_at, detected_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'detected', 0, NULL, NULL, 0, 0, ?, ?, ?);
                    """,
                    (
                        det_id,
                        rule_id,
                        user_id,
                        rule["title"],
                        season,
                        ep_start,
                        ep_end,
                        best.parsed.episode_label,
                        str(best.chat_id),
                        best.chat_title,
                        best.message_id,
                        best.parsed.raw_filename,
                        best.parsed.clean_filename,
                        best.parsed.file_size,
                        best.parsed.resolution,
                        best.parsed.quality_label,
                        best.parsed.quality_score,
                        best.posted_at,
                        now,
                        now,
                    ),
                )
                curr_fetched = (int(rule.get("fetched_season") or 0), int(rule.get("fetched_episode") or 0))
                if (season, ep_end) > curr_fetched:
                    await db.execute(
                        "UPDATE tracked_series SET fetched_season = ?, fetched_episode = ?, updated_at = ? WHERE id = ?;",
                        (season, ep_end, now, rule_id),
                    )
                await db.commit()
                cur2 = await db.execute("SELECT * FROM tracked_episode_releases WHERE id = ?;", (det_id,))
                fetched_det = await cur2.fetchone()
                detection_row = self._row_to_detection(fetched_det) if fetched_det is not None else None
            else:
                if existing["status"] == "watched":
                    return None
                existing_key = _selection_sort_key(
                    int(existing["resolution"] or 0),
                    int(existing["quality_score"] or 0),
                    preferred_q,
                )
                best_key = _selection_sort_key(
                    best.parsed.resolution,
                    best.parsed.quality_score,
                    preferred_q,
                )
                if best_key <= existing_key:
                    return None

                is_upgrade = True
                det_id = existing["id"]
                await db.execute(
                    """
                    UPDATE tracked_episode_releases
                    SET chat_id = ?, chat_title = ?, message_id = ?, filename = ?, clean_name = ?,
                        file_size = ?, resolution = ?, quality_label = ?, quality_score = ?,
                        status = 'upgraded', upgrade_count = upgrade_count + 1,
                        previous_quality_label = ?, previous_filename = ?,
                        saved_to_me = 0, auto_downloaded = 0, posted_at = ?, updated_at = ?
                    WHERE id = ?;
                    """,
                    (
                        str(best.chat_id),
                        best.chat_title,
                        best.message_id,
                        best.parsed.raw_filename,
                        best.parsed.clean_filename,
                        best.parsed.file_size,
                        best.parsed.resolution,
                        best.parsed.quality_label,
                        best.parsed.quality_score,
                        existing["quality_label"],
                        existing["filename"],
                        best.posted_at,
                        now,
                        det_id,
                    ),
                )
                await db.commit()
                cur2 = await db.execute("SELECT * FROM tracked_episode_releases WHERE id = ?;", (det_id,))
                fetched_det = await cur2.fetchone()
                detection_row = self._row_to_detection(fetched_det) if fetched_det is not None else None

        if not detection_row:
            return None

        return await self._dispatch_actions(
            rule=rule,
            detection=detection_row,
            client=best.client or self._clients.get(user_id),
            source_peer=best.source_peer,
            is_upgrade=is_upgrade,
        )

    async def _dispatch_actions(
        self,
        rule: Dict[str, Any],
        detection: Dict[str, Any],
        client: Any = None,
        source_peer: Any = None,
        is_upgrade: bool = False,
    ) -> Dict[str, Any]:
        """Run enabled automation actions (notify, save to Saved Messages, download manager)."""
        user_id = rule["user_id"]
        updates: Dict[str, Any] = {}

        if rule.get("auto_save_me") and client is not None and not detection.get("saved_to_me"):
            saved_msg_id = await self._save_detection_to_me(client, user_id, detection, source_peer)
            if saved_msg_id is not None:
                updates["saved_to_me"] = 1
                updates["saved_me_message_id"] = saved_msg_id

        if rule.get("auto_download") and not detection.get("auto_downloaded"):
            dl_path = detection.get("download_url") or ""
            full_dl_url = f"http://{PROXY_HOST}:{PROXY_PORT}{dl_path}"
            try:
                mgr, ok = await auto_send(full_dl_url)
                if ok:
                    updates["auto_downloaded"] = 1
                    updates["manager_used"] = mgr
            except Exception as e:
                logger.warning(f"SeriesTracker auto_download error for {detection['id']}: {e}")

        if updates:
            updates["updated_at"] = time.time()
            async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
                db.row_factory = sqlite3.Row
                await db.execute(
                    """
                    UPDATE tracked_episode_releases
                    SET saved_to_me = COALESCE(?, saved_to_me),
                        saved_me_message_id = COALESCE(?, saved_me_message_id),
                        auto_downloaded = COALESCE(?, auto_downloaded),
                        manager_used = COALESCE(?, manager_used),
                        updated_at = ?
                    WHERE id = ?;
                    """,
                    (
                        updates.get("saved_to_me"),
                        updates.get("saved_me_message_id"),
                        updates.get("auto_downloaded"),
                        updates.get("manager_used"),
                        updates["updated_at"],
                        detection["id"],
                    ),
                )
                await db.commit()
                cur = await db.execute("SELECT * FROM tracked_episode_releases WHERE id = ?;", (detection["id"],))
                reloaded_det = await cur.fetchone()
                if reloaded_det is not None:
                    detection = self._row_to_detection(reloaded_det)

        try:
            from app.services.sniffer_service import sniffer_service

            dl_path = detection.get("download_url") or ""
            full_dl_url = f"http://{PROXY_HOST}:{PROXY_PORT}{dl_path}"
            sniffer_service.publish_external_media(
                chat_id=detection["chat_id"],
                message_id=detection["message_id"],
                filename=detection["filename"],
                size_bytes=detection["file_size"],
                download_url=full_dl_url,
                quality=detection["quality_label"],
                chat_title=detection.get("chat_title") or "",
                manager=detection.get("manager_used") or "Series Watcher",
                status="dispatched" if detection.get("auto_downloaded") else "ready",
            )
        except Exception as e:
            logger.debug(f"Sniffer feed publish skipped for {detection['id']}: {e}")

        if rule.get("auto_notify"):
            prefix = "Quality Upgrade" if is_upgrade else "New Episode"
            prev_q = detection.get("previous_quality_label")
            q_desc = f"{prev_q} -> {detection['quality_label']}" if (is_upgrade and prev_q) else detection["quality_label"]
            notif_title = f"{prefix}: {rule['title']} {detection['episode_label']}"
            notif_body = f"{q_desc} | {detection['clean_name']}"
            send_desktop_notification(
                notif_title,
                notif_body,
                category="download",
                dedup_key=f"series_{detection['id']}_{detection['quality_score']}",
            )
            await self._emit_state_update(
                "series_tracker:episode_upgraded" if is_upgrade else "series_tracker:episode_detected",
                {
                    "detection": detection,
                    "rule": rule,
                    "is_upgrade": is_upgrade,
                    "title": notif_title,
                    "message": notif_body,
                },
                user_id,
            )

        return detection

    async def _save_detection_to_me(
        self,
        client: Any,
        user_id: str,
        detection: Dict[str, Any],
        source_peer: Any = None,
    ) -> Optional[int]:
        """Forward a matched episode release message cleanly to Saved Messages ('me')."""
        my_id = await self._get_my_id(client, user_id)
        cid_str = str(detection["chat_id"])
        canon, _ = canonicalize_chat_id(cid_str, my_id=my_id)
        if canon == "me" or (my_id is not None and cid_str == str(my_id)):
            return None

        try:
            peer = source_peer or await resolve_telegram_entity(client, cid_str)
            res = await client.forward_messages("me", int(detection["message_id"]), peer)
            fwd_msg = res[0] if isinstance(res, list) and res else res
            fwd_id = int(getattr(fwd_msg, "id", 0) or 0)
            if fwd_id:
                user_fwd = self._our_forwarded_me_ids_by_user.setdefault(user_id, set())
                user_fwd.add(fwd_id)
                if len(user_fwd) > 1000:
                    user_fwd.clear()
                if user_id == "default":
                    self._our_forwarded_me_ids.add(fwd_id)
                    if len(self._our_forwarded_me_ids) > 1000:
                        self._our_forwarded_me_ids.clear()
                return fwd_id
        except Exception as e:
            err_str = str(e).upper()
            if "FORWARD" in err_str or "PROTECTED" in err_str or "RESTRICTED" in err_str:
                try:
                    dl_url = f"http://{PROXY_HOST}:{PROXY_PORT}{detection.get('download_url') or ''}"
                    msg_txt = (
                        f"📺 **{detection['series_title']} {detection['episode_label']}** ({detection['quality_label']})\n"
                        f"📁 `{detection['clean_name']}`\n"
                        f"🔒 Source channel restricts forwarding — stream/download:\n`{dl_url}`"
                    )
                    sent = await client.send_message("me", msg_txt)
                    sent_id = int(getattr(sent, "id", 0) or 0)
                    if sent_id:
                        user_fwd = self._our_forwarded_me_ids_by_user.setdefault(user_id, set())
                        user_fwd.add(sent_id)
                        if user_id == "default":
                            self._our_forwarded_me_ids.add(sent_id)
                        return sent_id
                except Exception as send_err:
                    logger.debug(f"Fallback Saved Messages send failed: {send_err}")
            logger.warning(f"Failed saving episode {detection['episode_label']} to Saved Messages: {e}")
        return None

    async def trigger_detection_action(
        self,
        detection_id: str,
        action: str,
        user_id: str = "default",
        client: Any = None,
    ) -> Optional[Dict[str, Any]]:
        """Execute a manual action ('save_me', 'download', 'watched', 'unwatch') on an existing detection."""
        async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
            db.row_factory = sqlite3.Row
            cur = await db.execute(
                "SELECT * FROM tracked_episode_releases WHERE id = ? AND user_id = ? LIMIT 1;",
                (detection_id, user_id),
            )
            row = await cur.fetchone()
            if not row:
                return None
            det = self._row_to_detection(row)

        if action == "watched":
            return await self.mark_detection_watched(detection_id, user_id=user_id)
        if action == "unwatch":
            return await self.mark_detection_unwatched(detection_id, user_id=user_id)

        active_client = client or self._clients.get(user_id)
        now = time.time()
        updates: Dict[str, Any] = {}

        if action == "save_me":
            if not active_client:
                raise RuntimeError("Telegram client is not connected.")
            saved_id = await self._save_detection_to_me(active_client, user_id, det)
            if not saved_id:
                raise RuntimeError("Could not forward or send episode to Saved Messages.")
            updates["saved_to_me"] = 1
            updates["saved_me_message_id"] = saved_id
        elif action == "download":
            full_dl_url = f"http://{PROXY_HOST}:{PROXY_PORT}{det['download_url']}"
            mgr, ok = await auto_send(full_dl_url)
            if not ok:
                raise RuntimeError("No local download manager detected or launch failed.")
            updates["auto_downloaded"] = 1
            updates["manager_used"] = mgr
        else:
            raise ValueError(f"Unsupported action: {action}")

        if updates:
            updates["updated_at"] = now
            async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
                db.row_factory = sqlite3.Row
                await db.execute(
                    """
                    UPDATE tracked_episode_releases
                    SET saved_to_me = COALESCE(?, saved_to_me),
                        saved_me_message_id = COALESCE(?, saved_me_message_id),
                        auto_downloaded = COALESCE(?, auto_downloaded),
                        manager_used = COALESCE(?, manager_used),
                        updated_at = ?
                    WHERE id = ?;
                    """,
                    (
                        updates.get("saved_to_me"),
                        updates.get("saved_me_message_id"),
                        updates.get("auto_downloaded"),
                        updates.get("manager_used"),
                        updates["updated_at"],
                        detection_id,
                    ),
                )
                await db.commit()
                cur = await db.execute("SELECT * FROM tracked_episode_releases WHERE id = ?;", (detection_id,))
                reloaded_det = await cur.fetchone()
                if reloaded_det is not None:
                    det = self._row_to_detection(reloaded_det)

        await self._emit_state_update("series_tracker:rules_updated", {"detection": det}, user_id)
        return det


    def _record_flood_wait(self, user_id: str, fw_error: BaseException, context: str = "scan") -> float:
        """Apply buffered, jittered, escalating FloodWait cooldown for `user_id` and return cooldown seconds."""
        wait_s = max(1, int(getattr(fw_error, "seconds", 10) or 10))
        streak = self._flood_wait_streak_by_user.get(user_id, 0) + 1
        self._flood_wait_streak_by_user[user_id] = streak

        multiplier = min(2 ** (streak - 1), 8)
        jitter = random.uniform(0.0, max(0.0, FLOOD_WAIT_JITTER_SECS))
        cooldown_s = min(
            max(wait_s + FLOOD_WAIT_BUFFER_SECS, float(wait_s) * multiplier) + jitter,
            MAX_FLOOD_WAIT_BACKOFF_SECS,
        )
        new_until = time.monotonic() + cooldown_s
        self._flood_wait_until_by_user[user_id] = max(
            self._flood_wait_until_by_user.get(user_id, 0.0),
            new_until,
        )
        logger.warning(
            f"SeriesTracker FloodWait ({wait_s}s) during {context} "
            f"(user={user_id}, streak={streak}, cooldown={cooldown_s:.1f}s)."
        )
        return cooldown_s

    def _compute_next_scan_delay(self) -> float:
        """Return the sleep interval before the next periodic sweep, extending cleanly after FloodWaits."""
        base = float(max(1, self.scan_interval_secs))
        delay = base
        now_mono = time.monotonic()
        for uid in list(self._clients.keys()) or list(self._flood_wait_streak_by_user.keys()):
            streak = self._flood_wait_streak_by_user.get(uid, 0)
            if streak > 0:
                scaled = min(base * (2 ** min(streak, 3)), MAX_FLOOD_WAIT_BACKOFF_SECS)
                delay = max(delay, scaled)
            fw_rem = self._flood_wait_until_by_user.get(uid, 0.0) - now_mono
            if fw_rem > 0:
                delay = max(delay, fw_rem)
        return delay

    async def _scanner_loop(self) -> None:
        first_run = True
        while True:
            try:
                if first_run:
                    delay = min(self.scan_interval_secs, INITIAL_SCAN_DELAY_SECS)
                    first_run = False
                else:
                    delay = self._compute_next_scan_delay()
                await asyncio.sleep(max(1.0, float(delay)))
                for uid, client in list(self._clients.items()):
                    if not client:
                        continue
                    try:
                        if await client.is_user_authorized():
                            await self.scan_now(user_id=uid, client=client)
                            try:
                                from app.services.show_bot_discovery import show_bot_discovery

                                rules = await self.list_rules(user_id=uid)
                                await show_bot_discovery.check_and_rediscover_stale(
                                    rules=rules,
                                    client=client,
                                    user_id=uid,
                                )
                            except Exception as disc_exc:
                                logger.debug(f"Periodic show discovery skipped for user={uid}: {disc_exc}")
                    except Exception as exc:
                        logger.debug(f"Periodic series scan skipped for user={uid}: {exc}")
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.error(f"SeriesTracker periodic loop error: {exc}")

    @staticmethod
    def _extract_peer_id(entity: Any, fallback: Any = None) -> int:
        if entity == "me":
            return int(fallback) if isinstance(fallback, int) else 0
        try:
            return int(utils.get_peer_id(entity))
        except Exception:
            raw_id = getattr(entity, "id", fallback)
            if isinstance(raw_id, int):
                return raw_id
            if isinstance(raw_id, str) and raw_id.lstrip("-").isdigit():
                return int(raw_id)
            return 0

    @staticmethod
    def _find_rule_matching_cached_chats(rules: List[Dict[str, Any]], max_extra: int = 15) -> List[str]:
        """Find additional chat IDs/usernames from `chats_cache` whose title matches tracked shows."""
        if os.environ.get("TG_TEST_MODE") == "1":
            return []
        rule_tokens: Set[str] = set()
        for r in rules:
            for t in [r.get("title", ""), *(r.get("aliases") or [])]:
                for tok in normalize_show_tokens(t):
                    if len(tok) >= 4:
                        rule_tokens.add(tok)
        if not rule_tokens:
            return []

        extra: List[str] = []
        try:
            from app.routes.chats import _chats_cache

            for c in _chats_cache or []:
                cname = f"{getattr(c, 'name', '') or ''} {getattr(c, 'username', '') or ''}".lower()
                if not cname.strip():
                    continue
                if any(tok in cname for tok in rule_tokens):
                    cid = getattr(c, "canonical_peer_id", None) or getattr(c, "id", None)
                    if cid is not None and str(cid) not in extra:
                        extra.append(str(cid))
                        if len(extra) >= max_extra:
                            break
        except Exception:
            pass

        if len(extra) < max_extra:
            try:
                from app.config import DATA_DIR

                v3_db = DATA_DIR / "tg_power_suite_v3.db"
                if v3_db.exists():
                    with sqlite3.connect(str(v3_db), timeout=2.0) as conn:
                        rows = conn.execute(
                            "SELECT chat_id, chat_title FROM media_index_cursors WHERE COALESCE(excluded, 0) = 0;"
                        ).fetchall()
                    for row_cid, row_title in rows:
                        cname = str(row_title or "").lower()
                        if cname and any(tok in cname for tok in rule_tokens):
                            cid_str = str(row_cid)
                            if cid_str not in extra:
                                extra.append(cid_str)
                                if len(extra) >= max_extra:
                                    break
            except Exception:
                pass
        return extra

    async def _gather_scan_entities(
        self,
        client: Any,
        rules: List[Dict[str, Any]],
        user_id: str,
    ) -> List[Tuple[Any, int, str, str]]:
        """Collect `(entity, chat_id, title, username)` targets needed by active rules."""
        explicit_targets: List[str] = []
        needs_all_chats = False
        for r in rules:
            chs = r.get("source_channels") or []
            if not chs:
                needs_all_chats = True
            else:
                explicit_targets.extend(chs)

        seen_keys: Set[str] = set()
        results: List[Tuple[Any, int, str, str]] = []
        my_id = await self._get_my_id(client, user_id)

        dialogs = []
        try:
            dialogs = await client.get_dialogs(limit=MAX_SCAN_CHATS_PER_SWEEP) or []
        except errors.FloodWaitError as fw:
            self._record_flood_wait(user_id, fw, context="dialog enumeration")
            raise
        except Exception as e:
            logger.debug(f"Dialog enumeration error in series scan: {e}")

        if needs_all_chats:
            try:
                archived = await client.get_dialogs(folder=1, limit=MAX_SCAN_ARCHIVED_CHATS) or []
                if archived:
                    dialogs = list(dialogs) + list(archived)
            except TypeError:
                pass
            except errors.FloodWaitError as fw:
                self._record_flood_wait(user_id, fw, context="archived dialog enumeration")
                raise
            except Exception as e:
                logger.debug(f"Archived dialog enumeration notice in series scan: {e}")

        unresolved: List[str] = []
        for raw in explicit_targets:
            key = str(raw).strip()
            if not key or key.lower() in seen_keys:
                continue
            matched_dialog = None
            key_clean = key.lower().lstrip("@")
            key_digits = key_clean.replace("-100", "").lstrip("-")
            for d in dialogs:
                ent = getattr(d, "entity", None)
                if not ent:
                    continue
                uname = (getattr(ent, "username", "") or "").lower().lstrip("@")
                dcid = self._extract_peer_id(ent, getattr(d, "id", 0))
                dcid_digits = str(dcid).replace("-100", "").lstrip("-")
                if (uname and uname == key_clean) or (key_digits and dcid_digits == key_digits):
                    matched_dialog = (ent, dcid, getattr(d, "name", None) or key, getattr(ent, "username", "") or "")
                    break

            if matched_dialog:
                seen_keys.add(key.lower())
                if matched_dialog[1]:
                    seen_keys.add(str(matched_dialog[1]))
                results.append(matched_dialog)
            else:
                unresolved.append(key)

        for key in unresolved:
            seen_keys.add(key.lower())
            try:
                ent = await resolve_telegram_entity(client, key)
                cid = my_id if ent == "me" and my_id else self._extract_peer_id(ent, key)
                if cid and str(cid) in seen_keys:
                    continue
                if cid:
                    seen_keys.add(str(cid))
                title = "Saved Messages" if ent == "me" else (getattr(ent, "title", None) or getattr(ent, "first_name", None) or key)
                uname = getattr(ent, "username", "") or ""
                results.append((ent, cid or 0, title, uname))
            except Exception as e:
                logger.debug(f"Could not resolve watched source channel {key}: {e}")

        if needs_all_chats:
            for d in dialogs:
                ent = getattr(d, "entity", None)
                if not ent:
                    continue
                cid = self._extract_peer_id(ent, getattr(d, "id", 0))
                if not cid or (my_id and cid == my_id):
                    continue
                uname = getattr(ent, "username", "") or ""
                if str(cid) in seen_keys or (uname and uname.lower() in seen_keys):
                    continue
                seen_keys.add(str(cid))
                if uname:
                    seen_keys.add(uname.lower())
                title = getattr(d, "name", None) or getattr(ent, "title", None) or str(cid)
                results.append((ent, cid, title, uname))

            extra_targets: List[str] = []
            if os.environ.get("TG_TEST_MODE") != "1":
                try:
                    from app.services.sniffer_service import sniffer_service

                    for sc in sniffer_service.active_channels:
                        sc_str = str(sc).strip()
                        if sc_str:
                            extra_targets.append(sc_str)
                except Exception:
                    pass
                extra_targets.extend(self._find_rule_matching_cached_chats(rules))

            for key in extra_targets:
                k_low = key.lower().lstrip("@")
                if not k_low or key.lower() in seen_keys or k_low in seen_keys:
                    continue
                seen_keys.add(key.lower())
                seen_keys.add(k_low)
                try:
                    ent = await resolve_telegram_entity(client, key)
                    cid = my_id if ent == "me" and my_id else self._extract_peer_id(ent, key)
                    if not cid or (my_id and cid == my_id) or str(cid) in seen_keys:
                        continue
                    seen_keys.add(str(cid))
                    title = getattr(ent, "title", None) or getattr(ent, "first_name", None) or key
                    uname = getattr(ent, "username", "") or ""
                    results.append((ent, cid, title, uname))
                except Exception as e:
                    logger.debug(f"Could not resolve extra watched chat {key}: {e}")

        return results

    def _collect_candidates_from_message(
        self,
        msg: Any,
        cid: Union[int, str],
        chat_title: str,
        source_peer: Any,
        relevant_rules: List[Dict[str, Any]],
        user_id: str,
        active_client: Any,
        user_fwd: Set[int],
        seen_msg_keys: Set[Tuple[str, int]],
        batch_groups: Dict[Tuple[str, str, int, int, int], List[PendingCandidate]],
    ) -> None:
        """Evaluate one Telethon message against `relevant_rules` and append matches to `batch_groups`."""
        msg_id = getattr(msg, "id", None)
        if msg_id is None or msg_id in user_fwd:
            return
        dedup_key = (str(cid), int(msg_id))
        if dedup_key in seen_msg_keys:
            return
        seen_msg_keys.add(dedup_key)

        is_vid, fname, size, w, h, duration, caption = _extract_video_metadata(msg)
        if not is_vid:
            return
        parsed = parse_episode_release(
            fname,
            file_size=size,
            video_width=w,
            video_height=h,
            caption=caption,
            duration=duration,
        )
        if not parsed.is_series:
            return

        posted_at = (
            msg.date.timestamp()
            if getattr(msg, "date", None) and hasattr(msg.date, "timestamp")
            else time.time()
        )

        for rule in relevant_rules:
            eval_res = self._evaluate_candidate_against_rule(rule, parsed)
            if not eval_res:
                continue
            eff_season, ep_start, ep_end, _, ep_label = eval_res
            adj_parsed = ParsedRelease(
                **{
                    **parsed.__dict__,
                    "season": eff_season,
                    "episode_label": ep_label,
                }
            )
            gk = (user_id, rule["id"], eff_season, ep_start, ep_end)
            batch_groups.setdefault(gk, []).append(
                PendingCandidate(
                    rule_id=rule["id"],
                    user_id=user_id,
                    chat_id=cid,
                    chat_title=chat_title,
                    message_id=int(msg_id),
                    parsed=adj_parsed,
                    posted_at=posted_at,
                    message=msg,
                    client=active_client,
                    source_peer=source_peer,
                )
            )

    async def _run_global_search(
        self,
        active_client: Any,
        rules: List[Dict[str, Any]],
        user_id: str,
        my_id: Optional[int],
        user_fwd: Set[int],
        seen_msg_keys: Set[Tuple[str, int]],
        batch_groups: Dict[Tuple[str, str, int, int, int], List[PendingCandidate]],
    ) -> int:
        """Use Telegram server-side global message search to find episodes across all chats/history."""
        queries: List[str] = []
        seen_q: Set[str] = set()
        for r in rules:
            for cand_q in [r["title"], *(r.get("aliases") or [])[:1]]:
                q_clean = clean_show_title(cand_q) or str(cand_q).strip()
                q_low = q_clean.lower()
                if len(q_clean) >= 3 and q_low not in seen_q:
                    seen_q.add(q_low)
                    queries.append(q_clean)

        hits = 0
        for query in queries:
            try:
                messages = await active_client.get_messages(
                    None,
                    search=query,
                    limit=GLOBAL_SEARCH_LIMIT_PER_QUERY,
                )
            except TypeError:
                return hits
            except errors.FloodWaitError as fw:
                self._record_flood_wait(user_id, fw, context="global search")
                break
            except Exception as e:
                logger.debug(f"SeriesTracker global search notice for '{query}': {e}")
                continue

            for msg in messages or []:
                hits += 1
                cid = getattr(msg, "chat_id", None) or self._extract_peer_id(getattr(msg, "peer_id", None), 0)
                if not cid:
                    continue
                chat = getattr(msg, "chat", None)
                if chat is None and hasattr(msg, "get_chat"):
                    try:
                        chat = await msg.get_chat()
                    except Exception:
                        chat = None
                username = getattr(chat, "username", "") or ""
                chat_title = (
                    getattr(chat, "title", None)
                    or f"{getattr(chat, 'first_name', '') or ''} {getattr(chat, 'last_name', '') or ''}".strip()
                    or username
                    or str(cid)
                )
                relevant_rules = [
                    r for r in rules if self._rule_matches_chat(r, cid, username, my_id=my_id)
                ]
                if not relevant_rules:
                    continue
                self._collect_candidates_from_message(
                    msg=msg,
                    cid=cid,
                    chat_title=chat_title,
                    source_peer=chat if chat is not None else cid,
                    relevant_rules=relevant_rules,
                    user_id=user_id,
                    active_client=active_client,
                    user_fwd=user_fwd,
                    seen_msg_keys=seen_msg_keys,
                    batch_groups=batch_groups,
                )
            if PER_SEARCH_DELAY_SECS > 0:
                await asyncio.sleep(PER_SEARCH_DELAY_SECS)
        return hits

    async def scan_now(
        self,
        user_id: str = "default",
        rule_id: Optional[str] = None,
        client: Any = None,
        limit_per_chat: int = MAX_SCAN_MSGS_PER_CHAT,
    ) -> Dict[str, Any]:
        """Scan Telegram chats immediately for new/higher-quality episodes."""
        active_client = client or self._clients.get(user_id)
        if not active_client:
            return {"scanned_chats": 0, "global_hits": 0, "matched": 0, "detections": [], "reason": "no_client"}

        now_mono = time.monotonic()
        fw_until = self._flood_wait_until_by_user.get(user_id, 0.0)
        if now_mono < fw_until:
            rem_s = max(1, int(fw_until - now_mono + 0.999))
            return {
                "scanned_chats": 0,
                "global_hits": 0,
                "matched": 0,
                "detections": [],
                "reason": "flood_wait_cooldown",
                "cooldown_remaining": rem_s,
            }

        await self.sync_watched_from_playback_history(user_id=user_id, rule_id=rule_id)
        rules = [r for r in await self.list_rules(user_id) if r["enabled"]]
        if rule_id:
            rules = [r for r in rules if r["id"] == rule_id]
        if not rules:
            return {"scanned_chats": 0, "global_hits": 0, "matched": 0, "detections": [], "reason": "no_enabled_rules"}

        async with self._scan_lock:
            self.is_scanning = True
            matched_detections: List[Dict[str, Any]] = []
            scanned_chats = 0
            global_hits = 0
            last_error: Optional[str] = None
            flood_hit = False
            try:
                my_id = await self._get_my_id(active_client, user_id)
                try:
                    targets = await self._gather_scan_entities(active_client, rules, user_id)
                except errors.FloodWaitError as fw:
                    flood_hit = True
                    wait_s = max(1, int(getattr(fw, "seconds", 10) or 10))
                    last_error = f"FloodWait ({wait_s}s)"
                    targets = []
                batch_groups: Dict[Tuple[str, str, int, int, int], List[PendingCandidate]] = {}
                seen_msg_keys: Set[Tuple[str, int]] = set()
                user_fwd = (
                    self._our_forwarded_me_ids
                    if user_id == "default"
                    else self._our_forwarded_me_ids_by_user.get(user_id, set())
                )

                for entity, cid, chat_title, username in targets:
                    relevant_rules = [
                        r for r in rules if self._rule_matches_chat(r, cid, username, my_id=my_id)
                    ]
                    if not relevant_rules:
                        continue
                    scanned_chats += 1
                    try:
                        messages = await active_client.get_messages(entity, limit=limit_per_chat)
                    except errors.FloodWaitError as fw:
                        flood_hit = True
                        wait_s = max(1, int(getattr(fw, "seconds", 10) or 10))
                        self._record_flood_wait(user_id, fw, context="scan")
                        last_error = f"FloodWait ({wait_s}s)"
                        break
                    except Exception as e:
                        logger.debug(f"SeriesTracker get_messages failed for {chat_title}: {e}")
                        continue

                    for msg in messages or []:
                        self._collect_candidates_from_message(
                            msg=msg,
                            cid=cid,
                            chat_title=chat_title,
                            source_peer=entity,
                            relevant_rules=relevant_rules,
                            user_id=user_id,
                            active_client=active_client,
                            user_fwd=user_fwd,
                            seen_msg_keys=seen_msg_keys,
                            batch_groups=batch_groups,
                        )

                    if PER_CHAT_SCAN_DELAY_SECS > 0:
                        await asyncio.sleep(PER_CHAT_SCAN_DELAY_SECS)

                if not flood_hit:
                    global_hits = await self._run_global_search(
                        active_client=active_client,
                        rules=rules,
                        user_id=user_id,
                        my_id=my_id,
                        user_fwd=user_fwd,
                        seen_msg_keys=seen_msg_keys,
                        batch_groups=batch_groups,
                    )
                    if time.monotonic() < self._flood_wait_until_by_user.get(user_id, 0.0):
                        flood_hit = True
                        last_error = last_error or "FloodWait (global search)"

                if not flood_hit:
                    self._flood_wait_streak_by_user.pop(user_id, None)

                for gk in sorted(batch_groups.keys(), key=lambda k: (k[0], k[1], k[2], k[3], k[4])):
                    cands = batch_groups[gk]
                    self._pending_groups.setdefault(gk, []).extend(cands)
                    timer = self._pending_timers.pop(gk, None)
                    if timer:
                        timer.cancel()
                    det = await self._flush_episode_group(gk)
                    if det:
                        matched_detections.append(det)

                now = time.time()
                self.last_sweep_at = now
                self.last_scan_stats = {
                    "scanned_chats": scanned_chats,
                    "global_hits": global_hits,
                    "matched": len(matched_detections),
                    "last_error": last_error,
                }
                if matched_detections:
                    logger.info(
                        f"SeriesTracker scan complete (user={user_id}): matched={len(matched_detections)}, "
                        f"chats={scanned_chats}, global_hits={global_hits}"
                    )
                async with aiosqlite.connect(str(self.db_path), timeout=10.0) as db:
                    for r in rules:
                        await db.execute(
                            "UPDATE tracked_series SET last_scanned_at = ? WHERE id = ?;",
                            (now, r["id"]),
                        )
                    await db.commit()
            finally:
                self.is_scanning = False

        await self._emit_state_update(
            "series_tracker:scan_complete",
            {
                "scanned_chats": scanned_chats,
                "global_hits": global_hits,
                "matched": len(matched_detections),
                "last_sweep_at": self.last_sweep_at,
            },
            user_id,
        )
        return {
            "scanned_chats": scanned_chats,
            "global_hits": global_hits,
            "matched": len(matched_detections),
            "detections": matched_detections,
            "last_sweep_at": self.last_sweep_at,
        }

    async def _emit_state_update(self, event: str, payload: Dict[str, Any], user_id: str) -> None:
        try:
            from app.socket_handlers import emit_scoped_event

            scoped_uid = None if user_id == "default" else user_id
            await emit_scoped_event(event, payload, user_id=scoped_uid)
        except Exception as exc:
            logger.debug(f"Socket emit skipped ({event}): {exc}")

    def get_status(self) -> Dict[str, Any]:
        return {
            "running": bool(self._handlers) or (self._scanner_task is not None and not self._scanner_task.done()),
            "attached_clients": len(self._handlers),
            "scan_interval_secs": self.scan_interval_secs,
            "is_scanning": self.is_scanning,
            "last_sweep_at": self.last_sweep_at,
            "pending_quality_groups": len(self._pending_groups),
            "last_scan_stats": dict(self.last_scan_stats),
        }


series_tracker = SeriesTrackerService()
