"""
Release Catalog Service (TMDB + TVmaze/OMDb/MDBList Fallback + CBFC + OTT Availability + Watchlist).

Uses only stdlib + already-installed packages (`httpx`, `aiosqlite`, `pydantic`).
All cache and watchlist data live in `SUITE_DB_PATH` (`data/tg_power_suite.db`, WAL mode).
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple
from urllib.parse import urljoin, urlsplit

import aiosqlite
import httpx
from pydantic import BaseModel, Field

import app.config as cfg

try:
    from app.services.cbfc_lookup import lookup_cbfc as _lookup_cbfc
except ImportError:
    _lookup_cbfc = None  # type: ignore[assignment]

try:
    from app.services.wikidata_discovery import discover_wikidata_movies as _discover_wikidata_movies
except ImportError:
    _discover_wikidata_movies = None  # type: ignore[assignment]

logger = logging.getLogger("release_catalog")

TMDB_BASE_URL = "https://api.themoviedb.org/3"
TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p"
MDBLIST_BASE_URL = "https://api.mdblist.com"
OMDB_BASE_URL = "https://www.omdbapi.com"
TVMAZE_BASE_URL = "https://api.tvmaze.com"

TMDB_UNREACHABLE_COOLDOWN_SECS = 60.0
TVMAZE_MAX_ITEMS = 20

# allowlist image proxy hosts to avoid turning /api/releases/image into an open ssrf relay
IMAGE_HOST_ALLOWLIST = frozenset({
    "static.tvmaze.com",
    "m.media-amazon.com",
    "image.tmdb.org",
    "img.omdbapi.com",
})
IMAGE_CACHE_TTL_SECS = 7 * 24 * 3600
IMAGE_MAX_BYTES = 5 * 1024 * 1024
IMAGE_MAX_REDIRECTS = 3
IMAGE_CACHE_MAX_FILES = 500
_IMAGE_CONTENT_TYPE_TO_EXT = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/avif": ".avif",
}
_IMAGE_EXT_TO_CONTENT_TYPE = {
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".avif": "image/avif",
}
_INDIAN_LANGS = frozenset({"ta", "hi", "te", "ml", "kn", "bn", "mr", "pa", "gu", "or", "as"})
_DEFAULT_IMAGE_CACHE_DIR = Path(__file__).resolve().parents[2] / "data" / "release_images"

ATTRIBUTION = {
    "tmdb": "This product uses the TMDB API but is not endorsed or certified by TMDB.",
    "justwatch": "OTT availability data provided by JustWatch via TMDB.",
}

_TVMAZE_LANG_TO_ISO = {
    "english": "en",
    "tamil": "ta",
    "hindi": "hi",
    "telugu": "te",
    "malayalam": "ml",
    "kannada": "kn",
    "bengali": "bn",
    "marathi": "mr",
    "punjabi": "pa",
    "gujarati": "gu",
    "japanese": "ja",
    "korean": "ko",
    "chinese": "zh",
    "mandarin": "zh",
    "cantonese": "zh",
    "spanish": "es",
    "french": "fr",
    "german": "de",
    "italian": "it",
    "portuguese": "pt",
    "russian": "ru",
    "turkish": "tr",
    "arabic": "ar",
    "thai": "th",
    "indonesian": "id",
    "dutch": "nl",
    "polish": "pl",
    "swedish": "sv",
    "norwegian": "no",
    "danish": "da",
    "finnish": "fi",
}

VALID_WINDOWS = (
    "today",
    "this_week",
    "upcoming",
    "this_month",
    "last_month",
    "last_6_months",
    "last_year",
)

SHORT_TTL_WINDOWS = {"today", "this_week", "upcoming"}
TTL_SHORT_SECS = 12 * 3600
TTL_LONG_SECS = 7 * 24 * 3600
TTL_RATINGS_SECS = 24 * 3600
TTL_DETAIL_SECS = 12 * 3600

MediaType = Literal["movie", "series"]
OttKind = Literal["flatrate", "free", "ads", "rent", "buy"]
WatchlistStatus = Literal["watching_ott", "released_ott", "found_telegram"]

_CBFC_CANONICAL_RE = re.compile(
    r"^(U/A\s*(?:7\+|13\+|16\+)?|UA\s*(?:7\+|13\+|16\+)?|U|A|S)$",
    re.IGNORECASE,
)


class CastMember(BaseModel):
    name: str
    character: Optional[str] = None
    profile_url: Optional[str] = None


class Ratings(BaseModel):
    imdb: Optional[float] = None
    imdb_votes: Optional[int] = None
    rt_critics: Optional[int] = None
    rt_audience: Optional[int] = None
    metacritic: Optional[int] = None
    letterboxd: Optional[float] = None
    trakt: Optional[int] = None
    tmdb: Optional[float] = None


class OttProvider(BaseModel):
    name: str
    logo_url: Optional[str] = None
    kind: OttKind


class ReleaseItem(BaseModel):
    tmdb_id: int
    imdb_id: Optional[str] = None
    media_type: MediaType
    title: str
    year: Optional[int] = None
    release_date: Optional[str] = None
    digital_release_date: Optional[str] = None
    in_cinemas: Optional[str] = None
    digital_release: Optional[str] = None
    physical_release: Optional[str] = None
    effective_release_date: Optional[str] = None
    runtime_mins: Optional[int] = None
    seasons_count: Optional[int] = None
    episodes_count: Optional[int] = None
    cbfc_cert: Optional[str] = None
    cbfc_descriptors: List[str] = Field(default_factory=list)
    genres: List[str] = Field(default_factory=list)
    original_language: Optional[str] = None
    overview: str = ""
    poster_url: Optional[str] = None
    backdrop_url: Optional[str] = None
    cast: List[CastMember] = Field(default_factory=list)
    ratings: Ratings = Field(default_factory=Ratings)
    ott_providers: List[OttProvider] = Field(default_factory=list)
    is_on_ott: bool = False
    in_watchlist: bool = False
    watchlist_id: Optional[int] = None


class ReleaseAttribution(BaseModel):
    tmdb: str
    justwatch: str


class ReleaseListResponse(BaseModel):
    configured: bool
    message: Optional[str] = None
    window: str
    region: str
    page: int
    total_results: int
    items: List[ReleaseItem] = Field(default_factory=list)
    attribution: ReleaseAttribution


class WatchlistItem(BaseModel):
    id: int
    media_type: MediaType
    tmdb_id: int
    imdb_id: Optional[str] = None
    title: str
    year: Optional[int] = None
    target_region: str = "IN"
    status: WatchlistStatus = "watching_ott"
    is_on_ott: bool = False
    poster_url: Optional[str] = None
    ott_providers: List[OttProvider] = Field(default_factory=list)
    auto_notify: bool = True
    last_checked_at: Optional[str] = None
    created_at: str


class WatchlistCreateRequest(BaseModel):
    media_type: MediaType
    tmdb_id: int
    title: str
    year: Optional[int] = None
    imdb_id: Optional[str] = None
    target_region: str = "IN"
    auto_notify: bool = True
    poster_url: Optional[str] = None


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _extract_year(date_str: Optional[str]) -> Optional[int]:
    if not date_str:
        return None
    m = re.match(r"^(\d{4})", str(date_str).strip())
    if not m:
        return None
    try:
        return int(m.group(1))
    except ValueError:
        return None


def _tmdb_image(path: Optional[str], size: str) -> Optional[str]:
    if not path:
        return None
    return f"{TMDB_IMAGE_BASE}/{size}{path}"


def get_window_ttl(window: str) -> int:
    return TTL_SHORT_SECS if window in SHORT_TTL_WINDOWS else TTL_LONG_SECS


def compute_window_dates(window: str, ref_date: Optional[date] = None) -> Tuple[date, date]:
    """Compute inclusive (start_date, end_date) for each supported release window."""
    today = ref_date or date.today()
    if window == "today":
        return today, today
    if window == "this_week":
        monday = today - timedelta(days=today.weekday())
        sunday = monday + timedelta(days=6)
        return monday, sunday
    if window == "upcoming":
        return today + timedelta(days=1), today + timedelta(days=60)
    if window == "this_month":
        first = today.replace(day=1)
        if first.month == 12:
            next_first = first.replace(year=first.year + 1, month=1)
        else:
            next_first = first.replace(month=first.month + 1)
        last = next_first - timedelta(days=1)
        return first, last
    if window == "last_month":
        this_first = today.replace(day=1)
        last_prev = this_first - timedelta(days=1)
        first_prev = last_prev.replace(day=1)
        return first_prev, last_prev
    if window == "last_6_months":
        return today - timedelta(days=183), today
    if window == "last_year":
        return today - timedelta(days=365), today
    raise ValueError(f"Unsupported window: {window!r}")


def compute_effective_release_date(
    in_cinemas: Optional[str] = None,
    digital_release: Optional[str] = None,
    physical_release: Optional[str] = None,
) -> Optional[str]:
    """Compute effective consumer release: min(digital_release, physical_release) falling back to in_cinemas."""
    consumer = [d for d in (digital_release, physical_release) if d]
    if consumer:
        return min(consumer)
    return in_cinemas or None


def parse_discrete_dates_from_movie_release_dates(
    release_dates_payload: Optional[Dict[str, Any]],
    region: str = "IN",
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """
    Parse (in_cinemas, digital_release, physical_release) YYYY-MM-DD dates from TMDB `release_dates`.
    Release types: 3 = theatrical (in_cinemas), 4 = digital, 5 = physical.
    """
    if not isinstance(release_dates_payload, dict):
        return None, None, None
    results = release_dates_payload.get("results") or []
    target = region.upper()
    entry_block = next(
        (r for r in results if str(r.get("iso_3166_1", "")).upper() == target),
        None,
    )
    if not entry_block:
        return None, None, None
    release_list = entry_block.get("release_dates") or []
    if not isinstance(release_list, list):
        return None, None, None

    theatrical: List[str] = []
    digital: List[str] = []
    physical: List[str] = []

    for e in release_list:
        if not isinstance(e, dict):
            continue
        rdate_raw = e.get("release_date")
        if not (isinstance(rdate_raw, str) and len(rdate_raw) >= 10):
            continue
        day = rdate_raw[:10]
        rtype = e.get("type")
        if rtype == 3:
            theatrical.append(day)
        elif rtype == 4:
            digital.append(day)
        elif rtype == 5:
            physical.append(day)

    return (
        min(theatrical) if theatrical else None,
        min(digital) if digital else None,
        min(physical) if physical else None,
    )


def _apply_cbfc_fallback(item: ReleaseItem) -> ReleaseItem:
    """Fill missing CBFC cert/descriptors for Indian/Tamil films from optional offline snapshot."""
    if _lookup_cbfc is None or item.cbfc_cert or item.media_type != "movie":
        return item
    lang = (item.original_language or "").strip().lower()
    if lang and lang not in _INDIAN_LANGS:
        return item
    try:
        cert, descs = _lookup_cbfc(item.title, item.year, item.original_language)
        if cert:
            item.cbfc_cert = normalize_cbfc_cert(cert)
        if descs and not item.cbfc_descriptors:
            item.cbfc_descriptors = list(descs)
    except Exception as exc:
        logger.debug("Optional CBFC lookup failed for %r: %s", item.title, exc)
    return item


class ImageProxyError(Exception):
    """Typed error for SSRF-safe image cache failures."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def validate_image_url(raw_url: str) -> str:
    """
    Strictly validate an image URL against HTTPS scheme, no userinfo, standard port 443,
    no IP literals, and exact hostname allowlist.
    Raises ValueError on any violation.
    """
    if not isinstance(raw_url, str):
        raise ValueError("Image URL must be a string")
    url = raw_url.strip()
    if not url:
        raise ValueError("Image URL is required")
    parsed = urlsplit(url)
    if parsed.scheme.lower() != "https":
        raise ValueError("Only https:// image URLs are allowed")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ValueError("URL userinfo is not allowed")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid URL port") from exc
    if port is not None and port != 443:
        raise ValueError("Non-standard ports are not allowed")
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise ValueError("Missing hostname")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("IP address hosts are not allowed")
    if host not in IMAGE_HOST_ALLOWLIST:
        raise ValueError(f"Host {host!r} is not in the image allowlist")
    return url


def _detect_image_ext(content_type: str, url: str) -> str:
    base_ct = content_type.split(";", 1)[0].strip().lower()
    if base_ct in _IMAGE_CONTENT_TYPE_TO_EXT:
        return _IMAGE_CONTENT_TYPE_TO_EXT[base_ct]
    path_lower = urlsplit(url).path.lower()
    for ext in _IMAGE_EXT_TO_CONTENT_TYPE:
        if path_lower.endswith(ext):
            return ext
    return ".jpg"


def _ext_to_content_type(ext: str) -> str:
    return _IMAGE_EXT_TO_CONTENT_TYPE.get(ext.lower(), "application/octet-stream")


def normalize_cbfc_cert(raw_cert: Optional[str]) -> Optional[str]:
    """Normalize Indian CBFC certifications while preserving U/A 7+, U/A 13+, U/A 16+, UA, U, A, S."""
    if not raw_cert:
        return None
    cleaned = re.sub(r"\s+", " ", str(raw_cert).strip())
    if not cleaned:
        return None
    upper = cleaned.upper()
    m_age = re.match(r"^(U/A|UA)\s*-?\s*(7|13|16)\+$", upper)
    if m_age:
        prefix = m_age.group(1)
        age = m_age.group(2)
        return f"{prefix} {age}+" if prefix == "U/A" else f"U/A {age}+"
    if upper in ("U", "UA", "U/A", "A", "S"):
        return upper
    if _CBFC_CANONICAL_RE.match(upper):
        return upper
    return cleaned


def _extract_descriptors(entry: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    raw_desc = entry.get("descriptors")
    if isinstance(raw_desc, list):
        for d in raw_desc:
            if isinstance(d, str) and d.strip():
                out.append(d.strip())
    note = entry.get("note")
    if isinstance(note, str) and note.strip() and not out:
        parts = [p.strip() for p in re.split(r"[,;/|]+", note) if p.strip()]
        for p in parts:
            if len(p) <= 40:
                out.append(p)
    seen = set()
    deduped: List[str] = []
    for item in out:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            deduped.append(item)
    return deduped


def parse_cbfc_from_movie_release_dates(
    release_dates_payload: Optional[Dict[str, Any]],
    region: str = "IN",
) -> Tuple[Optional[str], List[str], Optional[str]]:
    """
    Parse (cbfc_cert, cbfc_descriptors, digital_release_date) from TMDB movie `release_dates`.
    Prefers theatrical release types (3, 2, 1) for certification, and extracts type=4 for digital date.
    """
    if not isinstance(release_dates_payload, dict):
        return None, [], None
    results = release_dates_payload.get("results") or []
    target = region.upper()
    entry_block = next(
        (r for r in results if str(r.get("iso_3166_1", "")).upper() == target),
        None,
    )
    if not entry_block:
        return None, [], None

    release_list = entry_block.get("release_dates") or []
    if not isinstance(release_list, list):
        return None, [], None

    cert: Optional[str] = None
    descriptors: List[str] = []
    digital_dates: List[str] = []

    type_priority = {3: 0, 2: 1, 1: 2, 4: 3, 5: 4, 6: 5}
    sorted_entries = sorted(
        (e for e in release_list if isinstance(e, dict)),
        key=lambda e: type_priority.get(int(e.get("type") or 99), 99),
    )

    for e in sorted_entries:
        rtype = e.get("type")
        rdate_raw = e.get("release_date")
        if rtype == 4 and isinstance(rdate_raw, str) and len(rdate_raw) >= 10:
            digital_dates.append(rdate_raw[:10])
        if cert is None:
            raw_cert = e.get("certification")
            norm = normalize_cbfc_cert(raw_cert)
            if norm:
                cert = norm
                descriptors = _extract_descriptors(e)

    if not descriptors:
        for e in sorted_entries:
            d = _extract_descriptors(e)
            if d:
                descriptors = d
                break

    digital_date = min(digital_dates) if digital_dates else None
    return cert, descriptors, digital_date


def parse_cbfc_from_tv_content_ratings(
    content_ratings_payload: Optional[Dict[str, Any]],
    region: str = "IN",
) -> Tuple[Optional[str], List[str]]:
    """Parse (cbfc_cert, cbfc_descriptors) from TMDB TV `content_ratings`."""
    if not isinstance(content_ratings_payload, dict):
        return None, []
    results = content_ratings_payload.get("results") or []
    target = region.upper()
    entry = next(
        (r for r in results if str(r.get("iso_3166_1", "")).upper() == target),
        None,
    )
    if not entry:
        return None, []
    cert = normalize_cbfc_cert(entry.get("rating"))
    descriptors = _extract_descriptors(entry)
    return cert, descriptors


def parse_ott_providers(
    watch_providers_payload: Optional[Dict[str, Any]],
    region: str = "IN",
) -> List[OttProvider]:
    """Parse TMDB `watch/providers` payload for a single region."""
    if not isinstance(watch_providers_payload, dict):
        return []
    results = watch_providers_payload.get("results") or {}
    region_data = results.get(region.upper()) or results.get(region)
    if not isinstance(region_data, dict):
        return []

    providers: List[OttProvider] = []
    seen = set()
    for kind in ("flatrate", "free", "ads", "rent", "buy"):
        raw_list = region_data.get(kind) or []
        if not isinstance(raw_list, list):
            continue
        for entry in raw_list:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("provider_name") or "").strip()
            if not name:
                continue
            key = (name.lower(), kind)
            if key in seen:
                continue
            seen.add(key)
            providers.append(
                OttProvider(
                    name=name,
                    logo_url=_tmdb_image(entry.get("logo_path"), "w92"),
                    kind=kind,  # type: ignore[arg-type]
                )
            )
    return providers


def _to_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _to_int(val: Any) -> Optional[int]:
    if val is None or isinstance(val, bool):
        return None
    try:
        return int(round(float(val)))
    except (TypeError, ValueError):
        return None


def normalize_mdblist_ratings(
    payload: Optional[Dict[str, Any]],
    tmdb_score: Optional[float] = None,
) -> Ratings:
    """
    Normalize MDBList ratings response into the shared `Ratings` contract.
    Gracefully falls back to `tmdb_score` when MDBList data is missing.
    """
    ratings = Ratings(
        tmdb=round(float(tmdb_score), 1) if tmdb_score is not None else None
    )
    if not isinstance(payload, dict):
        return ratings

    raw_ratings = payload.get("ratings") or []
    if not isinstance(raw_ratings, list):
        return ratings

    for entry in raw_ratings:
        if not isinstance(entry, dict):
            continue
        source = str(entry.get("source") or "").strip().lower()
        value = _to_float(entry.get("value"))
        score = _to_float(entry.get("score"))
        votes = _to_int(entry.get("votes"))

        if source == "imdb":
            if value is not None:
                ratings.imdb = round(value, 1)
            elif score is not None:
                ratings.imdb = round(score / 10.0, 1)
            if votes is not None:
                ratings.imdb_votes = votes
        elif source in ("tomatoes", "rotten_tomatoes", "rt"):
            val = score if score is not None else value
            if val is not None:
                ratings.rt_critics = max(0, min(100, int(round(val))))
        elif source in ("tomatoesaudience", "popcorn", "audience", "rt_audience"):
            val = score if score is not None else value
            if val is not None:
                ratings.rt_audience = max(0, min(100, int(round(val))))
        elif source == "metacritic":
            val = score if score is not None else value
            if val is not None:
                ratings.metacritic = max(0, min(100, int(round(val))))
        elif source == "letterboxd":
            if value is not None:
                if value > 5.0:
                    ratings.letterboxd = round(value / 20.0, 2)
                else:
                    ratings.letterboxd = round(value, 2)
            elif score is not None:
                ratings.letterboxd = round(score / 20.0, 2)
        elif source == "trakt":
            val = score if score is not None else value
            if val is not None:
                ratings.trakt = max(0, min(100, int(round(val))))
        elif source == "tmdb":
            if value is not None:
                ratings.tmdb = round(value / 10.0, 1) if value > 10.0 else round(value, 1)
            elif score is not None and ratings.tmdb is None:
                ratings.tmdb = round(score / 10.0, 1)

    return ratings


def _build_fallback_attribution(
    used_tvmaze: bool = True,
    used_omdb: bool = False,
    used_mdblist: bool = False,
    used_wikidata: bool = False,
) -> ReleaseAttribution:
    sources: List[str] = []
    if used_wikidata:
        sources.append("Wikidata (CC0)")
    if used_tvmaze:
        sources.append("TVmaze")
    if used_omdb:
        sources.append("OMDb")
    if used_mdblist:
        sources.append("MDBList")
    joined = ", ".join(sources) if sources else "fallback sources"
    return ReleaseAttribution(
        tmdb=f"Fallback catalog data provided by {joined}. TMDB is currently unavailable or not configured.",
        justwatch="OTT availability data requires TMDB/JustWatch; showing schedule metadata from fallback sources.",
    )


def _strip_html(raw: Optional[str]) -> str:
    if not raw:
        return ""
    cleaned = re.sub(r"<[^>]+>", "", str(raw))
    return re.sub(r"\s+", " ", cleaned).strip()


def _tvmaze_lang_to_iso(lang_name: Optional[str]) -> Optional[str]:
    if not lang_name:
        return None
    norm = str(lang_name).strip().lower()
    if not norm:
        return None
    return _TVMAZE_LANG_TO_ISO.get(norm, norm[:2] if len(norm) >= 2 else norm)


def _parse_runtime_mins(raw: Any) -> Optional[int]:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = int(round(float(raw)))
        return val if val > 0 else None
    text = str(raw).strip()
    if not text or text.upper() == "N/A":
        return None
    m = re.search(r"(\d+)", text)
    if not m:
        return None
    try:
        val = int(m.group(1))
        return val if val > 0 else None
    except ValueError:
        return None


def _parse_imdb_votes(raw: Any) -> Optional[int]:
    if raw is None or isinstance(raw, bool):
        return None
    text = str(raw).strip().replace(",", "")
    if not text or text.upper() == "N/A":
        return None
    try:
        return int(text)
    except ValueError:
        return None


def normalize_omdb_ratings(
    payload: Optional[Dict[str, Any]],
    base: Optional[Ratings] = None,
) -> Ratings:
    """Merge OMDb ratings into a `Ratings` object without clobbering existing fields."""
    ratings = base.model_copy() if base is not None else Ratings()
    if not isinstance(payload, dict) or payload.get("Response") == "False":
        return ratings

    imdb_raw = payload.get("imdbRating")
    if ratings.imdb is None and imdb_raw and str(imdb_raw).upper() != "N/A":
        val = _to_float(imdb_raw)
        if val is not None:
            ratings.imdb = round(val, 1)

    if ratings.imdb_votes is None:
        votes = _parse_imdb_votes(payload.get("imdbVotes"))
        if votes is not None:
            ratings.imdb_votes = votes

    meta_raw = payload.get("Metascore")
    if ratings.metacritic is None and meta_raw and str(meta_raw).upper() != "N/A":
        mval = _to_int(meta_raw)
        if mval is not None:
            ratings.metacritic = max(0, min(100, mval))

    for entry in (payload.get("Ratings") or []):
        if not isinstance(entry, dict):
            continue
        source = str(entry.get("Source") or "").strip().lower()
        value = str(entry.get("Value") or "").strip()
        if not value or value.upper() == "N/A":
            continue
        if source == "rotten tomatoes" and ratings.rt_critics is None:
            m = re.match(r"^(\d+)\s*%$", value)
            if m:
                ratings.rt_critics = max(0, min(100, int(m.group(1))))
        elif source == "metacritic" and ratings.metacritic is None:
            m = re.match(r"^(\d+)\s*/\s*100$", value)
            if m:
                ratings.metacritic = max(0, min(100, int(m.group(1))))
        elif source == "internet movie database" and ratings.imdb is None:
            m = re.match(r"^([\d.]+)\s*/\s*10$", value)
            if m:
                ratings.imdb = round(float(m.group(1)), 1)

    return ratings


def _tvmaze_show_to_item(
    show: Dict[str, Any],
    release_date: Optional[str] = None,
    episodes_count: Optional[int] = None,
    seasons_count: Optional[int] = None,
    ratings: Optional[Ratings] = None,
) -> ReleaseItem:
    show_id = int(show.get("id") or 0)
    raw_externals = show.get("externals")
    externals = raw_externals if isinstance(raw_externals, dict) else {}
    imdb_val = externals.get("imdb")
    imdb_id = str(imdb_val).strip() if imdb_val else None

    rdate = release_date or show.get("premiered") or None
    rdate_short = rdate[:10] if isinstance(rdate, str) and len(rdate) >= 10 else None
    digital_release = rdate_short
    effective_release_date = compute_effective_release_date(
        in_cinemas=None,
        digital_release=digital_release,
        physical_release=None,
    )
    runtime_mins = _parse_runtime_mins(show.get("runtime") or show.get("averageRuntime"))
    genres = [str(g).strip() for g in (show.get("genres") or []) if isinstance(g, str) and g.strip()]

    raw_image = show.get("image")
    image = raw_image if isinstance(raw_image, dict) else {}
    poster_url = image.get("original") or image.get("medium") or None
    backdrop_url = image.get("original") or None

    cast: List[CastMember] = []
    raw_embedded = show.get("_embedded")
    embedded = raw_embedded if isinstance(raw_embedded, dict) else {}
    raw_cast_val = embedded.get("cast")
    raw_cast = raw_cast_val if isinstance(raw_cast_val, list) else []
    for entry in raw_cast[:15]:
        if not isinstance(entry, dict):
            continue
        raw_person = entry.get("person")
        person = raw_person if isinstance(raw_person, dict) else {}
        raw_char = entry.get("character")
        char = raw_char if isinstance(raw_char, dict) else {}
        name = str(person.get("name") or "").strip()
        if not name:
            continue
        raw_pimg = person.get("image")
        pimg = raw_pimg if isinstance(raw_pimg, dict) else {}
        char_name = char.get("name")
        cast.append(
            CastMember(
                name=name,
                character=str(char_name).strip() or None if char_name else None,
                profile_url=pimg.get("medium") or pimg.get("original") or None,
            )
        )

    item_ratings = ratings.model_copy() if ratings is not None else Ratings()
    tv_rating = _to_float((show.get("rating") or {}).get("average")) if isinstance(show.get("rating"), dict) else None
    if item_ratings.imdb is None and item_ratings.tmdb is None and tv_rating is not None:
        item_ratings.tmdb = round(tv_rating, 1)

    return ReleaseItem(
        tmdb_id=show_id,
        imdb_id=imdb_id,
        media_type="series",
        title=str(show.get("name") or "Untitled"),
        year=_extract_year(show.get("premiered") or rdate),
        release_date=rdate,
        in_cinemas=None,
        digital_release=digital_release,
        physical_release=None,
        effective_release_date=effective_release_date,
        runtime_mins=runtime_mins,
        seasons_count=seasons_count,
        episodes_count=episodes_count,
        genres=genres,
        original_language=_tvmaze_lang_to_iso(show.get("language")),
        overview=_strip_html(show.get("summary")),
        poster_url=poster_url,
        backdrop_url=backdrop_url,
        cast=cast,
        ratings=item_ratings,
        ott_providers=[],
        is_on_ott=False,
    )


def _merge_omdb_into_item(item: ReleaseItem, omdb_data: Dict[str, Any]) -> ReleaseItem:
    if not isinstance(omdb_data, dict) or omdb_data.get("Response") == "False":
        return item

    rated = omdb_data.get("Rated")
    if not item.cbfc_cert and rated and str(rated).strip().upper() != "N/A":
        item.cbfc_cert = normalize_cbfc_cert(str(rated).strip())

    if item.runtime_mins is None:
        item.runtime_mins = _parse_runtime_mins(omdb_data.get("Runtime"))

    plot = omdb_data.get("Plot")
    if not item.overview and plot and str(plot).strip().upper() != "N/A":
        item.overview = str(plot).strip()

    poster = omdb_data.get("Poster")
    if not item.poster_url and poster and str(poster).strip().upper() != "N/A":
        item.poster_url = str(poster).strip()

    if not item.imdb_id:
        imdb_id = omdb_data.get("imdbID")
        if imdb_id and str(imdb_id).strip().upper() != "N/A":
            item.imdb_id = str(imdb_id).strip()

    if not item.cast:
        actors_raw = omdb_data.get("Actors")
        if actors_raw and str(actors_raw).strip().upper() != "N/A":
            for actor in str(actors_raw).split(","):
                name = actor.strip()
                if name:
                    item.cast.append(CastMember(name=name))

    item.ratings = normalize_omdb_ratings(omdb_data, base=item.ratings)
    return item


def _merge_ratings(primary: Ratings, secondary: Ratings) -> Ratings:
    return Ratings(
        imdb=primary.imdb if primary.imdb is not None else secondary.imdb,
        imdb_votes=primary.imdb_votes if primary.imdb_votes is not None else secondary.imdb_votes,
        rt_critics=primary.rt_critics if primary.rt_critics is not None else secondary.rt_critics,
        rt_audience=primary.rt_audience if primary.rt_audience is not None else secondary.rt_audience,
        metacritic=primary.metacritic if primary.metacritic is not None else secondary.metacritic,
        letterboxd=primary.letterboxd if primary.letterboxd is not None else secondary.letterboxd,
        trakt=primary.trakt if primary.trakt is not None else secondary.trakt,
        tmdb=primary.tmdb if primary.tmdb is not None else secondary.tmdb,
    )


def _tvmaze_schedule_dates(start_date: date, end_date: date) -> List[date]:
    total_days = (end_date - start_date).days + 1
    if total_days <= 7:
        return [start_date + timedelta(days=i) for i in range(total_days)]
    if total_days <= 31:
        mid = start_date + timedelta(days=total_days // 2)
        return sorted({start_date, mid, end_date})
    step = max(1, total_days // 3)
    return sorted({start_date, start_date + timedelta(days=step), start_date + timedelta(days=step * 2), end_date})


class ReleaseCatalogService:
    """Async service managing TMDB/TVmaze/OMDb/MDBList discovery, caching, and unified watchlist."""

    def __init__(
        self,
        db_path: Optional[Path] = None,
        client_factory: Optional[Callable[[], httpx.AsyncClient]] = None,
        image_cache_dir: Optional[Path] = None,
    ) -> None:
        self._explicit_db_path = db_path
        self._client_factory = client_factory
        self._explicit_image_cache_dir = image_cache_dir
        self._initialized_dbs: set[str] = set()
        self._init_lock = asyncio.Lock()
        self._tmdb_unreachable_until: float = 0.0

    @property
    def image_cache_dir(self) -> Path:
        if self._explicit_image_cache_dir is not None:
            return Path(self._explicit_image_cache_dir)
        env_dir = (os.getenv("RELEASE_IMAGE_CACHE_DIR") or "").strip()
        if env_dir:
            return Path(env_dir)
        return _DEFAULT_IMAGE_CACHE_DIR

    @property
    def db_path(self) -> Path:
        return Path(self._explicit_db_path) if self._explicit_db_path else Path(cfg.SUITE_DB_PATH)

    def _tmdb_api_key(self) -> str:
        return (os.getenv("TMDB_API_KEY") or getattr(cfg, "TMDB_API_KEY", "") or "").strip()

    def _mdblist_api_key(self) -> str:
        return (os.getenv("MDBLIST_API_KEY") or getattr(cfg, "MDBLIST_API_KEY", "") or "").strip()

    def _omdb_api_key(self) -> str:
        return (os.getenv("OMDB_API_KEY") or getattr(cfg, "OMDB_API_KEY", "") or "").strip()

    def _is_tmdb_temporarily_unreachable(self) -> bool:
        return time.monotonic() < self._tmdb_unreachable_until

    def _mark_tmdb_unreachable(self) -> None:
        self._tmdb_unreachable_until = time.monotonic() + TMDB_UNREACHABLE_COOLDOWN_SECS

    def _clear_tmdb_unreachable(self) -> None:
        self._tmdb_unreachable_until = 0.0

    def _default_region(self) -> str:
        val = (os.getenv("RELEASE_DEFAULT_REGION") or getattr(cfg, "RELEASE_DEFAULT_REGION", "IN") or "IN").strip().upper()
        return val or "IN"

    def _default_langs(self) -> List[str]:
        raw = (os.getenv("RELEASE_DEFAULT_LANGS") or getattr(cfg, "RELEASE_DEFAULT_LANGS", "ta,en,hi,te,ml") or "").strip()
        return [x.strip().lower() for x in raw.split(",") if x.strip()]

    def _make_client(self) -> httpx.AsyncClient:
        if self._client_factory is not None:
            return self._client_factory()
        return httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=6.0))

    @asynccontextmanager
    async def _connect(self):
        path = self.db_path
        path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(str(path), timeout=15.0) as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute("PRAGMA journal_mode=WAL;")
            await conn.execute("PRAGMA synchronous=NORMAL;")
            await conn.execute("PRAGMA busy_timeout=15000;")
            yield conn

    async def ensure_tables(self) -> None:
        key = str(self.db_path.resolve())
        if key in self._initialized_dbs and self.db_path.exists():
            return
        async with self._init_lock:
            if key in self._initialized_dbs and self.db_path.exists():
                return
            async with self._connect() as db:
                await db.execute(
                    """
                    CREATE TABLE IF NOT EXISTS release_cache (
                        cache_key TEXT PRIMARY KEY,
                        payload TEXT NOT NULL,
                        expires_at REAL NOT NULL,
                        updated_at REAL NOT NULL,
                        in_cinemas TEXT,
                        digital_release TEXT,
                        physical_release TEXT
                    )
                    """
                )
                cur = await db.execute("PRAGMA table_info(release_cache)")
                existing_cols = {str(r[1]) for r in await cur.fetchall()}
                for col in ("in_cinemas", "digital_release", "physical_release"):
                    if col not in existing_cols:
                        await db.execute(f"ALTER TABLE release_cache ADD COLUMN {col} TEXT")
                await db.execute(
                    """
                    CREATE TABLE IF NOT EXISTS media_watchlist (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        media_type TEXT NOT NULL,
                        tmdb_id INTEGER NOT NULL,
                        imdb_id TEXT,
                        title TEXT NOT NULL,
                        year INTEGER,
                        target_region TEXT NOT NULL DEFAULT 'IN',
                        status TEXT NOT NULL DEFAULT 'watching_ott',
                        is_on_ott INTEGER NOT NULL DEFAULT 0,
                        poster_url TEXT,
                        ott_providers_json TEXT NOT NULL DEFAULT '[]',
                        auto_notify INTEGER NOT NULL DEFAULT 1,
                        last_checked_at TEXT,
                        created_at TEXT NOT NULL,
                        UNIQUE(media_type, tmdb_id)
                    )
                    """
                )
                await db.commit()
            self._initialized_dbs.add(key)

    async def _cache_get(self, cache_key: str) -> Optional[Any]:
        await self.ensure_tables()
        now = time.time()
        async with self._connect() as db:
            cur = await db.execute(
                "SELECT payload, expires_at FROM release_cache WHERE cache_key = ?",
                (cache_key,),
            )
            row = await cur.fetchone()
        if not row:
            return None
        if float(row["expires_at"]) <= now:
            return None
        try:
            return json.loads(row["payload"])
        except Exception:
            return None

    async def _cache_set(
        self,
        cache_key: str,
        payload: Any,
        ttl_secs: int,
        in_cinemas: Optional[str] = None,
        digital_release: Optional[str] = None,
        physical_release: Optional[str] = None,
    ) -> None:
        await self.ensure_tables()
        now = time.time()
        expires_at = now + ttl_secs
        raw = json.dumps(payload, ensure_ascii=False)
        async with self._connect() as db:
            await db.execute(
                """
                INSERT INTO release_cache (
                    cache_key, payload, expires_at, updated_at,
                    in_cinemas, digital_release, physical_release
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    payload = excluded.payload,
                    expires_at = excluded.expires_at,
                    updated_at = excluded.updated_at,
                    in_cinemas = COALESCE(excluded.in_cinemas, release_cache.in_cinemas),
                    digital_release = COALESCE(excluded.digital_release, release_cache.digital_release),
                    physical_release = COALESCE(excluded.physical_release, release_cache.physical_release)
                """,
                (cache_key, raw, expires_at, now, in_cinemas, digital_release, physical_release),
            )
            await db.commit()

    async def _tmdb_get(
        self,
        client: httpx.AsyncClient,
        path: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        api_key = self._tmdb_api_key()
        if not api_key or self._is_tmdb_temporarily_unreachable():
            return None
        q = dict(params or {})
        q["api_key"] = api_key
        try:
            resp = await client.get(f"{TMDB_BASE_URL}{path}", params=q)
            if resp.status_code == 200:
                self._clear_tmdb_unreachable()
                return resp.json()
            logger.warning("TMDB request %s returned status %s", path, resp.status_code)
            return None
        except (httpx.TimeoutException, httpx.ConnectError) as exc:
            self._mark_tmdb_unreachable()
            logger.warning(
                "TMDB request %s unreachable (%s); activating fallback cooldown for %.0fs",
                path,
                exc,
                TMDB_UNREACHABLE_COOLDOWN_SECS,
            )
            return None
        except Exception as exc:
            logger.warning("TMDB request %s failed: %s", path, exc)
            return None

    async def _tvmaze_get_ex(
        self,
        client: httpx.AsyncClient,
        path: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Optional[Any], bool]:
        """Fetch from TVmaze returning (payload, unreachable_flag)."""
        try:
            resp = await client.get(f"{TVMAZE_BASE_URL}{path}", params=params or None)
            if resp.status_code == 200:
                return resp.json(), False
            logger.debug("TVmaze request %s returned status %s", path, resp.status_code)
            return None, resp.status_code >= 500
        except Exception as exc:
            logger.debug("TVmaze request %s failed: %s", path, exc)
            return None, True

    async def _tvmaze_get(
        self,
        client: httpx.AsyncClient,
        path: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> Optional[Any]:
        data, _ = await self._tvmaze_get_ex(client, path, params=params)
        return data

    async def _fetch_omdb_data(
        self,
        client: httpx.AsyncClient,
        imdb_id: Optional[str] = None,
        title: Optional[str] = None,
        year: Optional[int] = None,
        media_type: Optional[MediaType] = None,
    ) -> Optional[Dict[str, Any]]:
        api_key = self._omdb_api_key()
        if not api_key or (not imdb_id and not title):
            return None

        cache_id = imdb_id or f"{media_type or 'any'}:{(title or '').strip().lower()}:{year or ''}"
        cache_key = f"omdb:{cache_id}"
        cached = await self._cache_get(cache_key)
        if isinstance(cached, dict):
            return cached

        params: Dict[str, Any] = {"apikey": api_key}
        if imdb_id:
            params["i"] = imdb_id
        else:
            params["t"] = title
            if year:
                params["y"] = str(year)
            if media_type == "movie":
                params["type"] = "movie"
            elif media_type == "series":
                params["type"] = "series"

        try:
            resp = await client.get(f"{OMDB_BASE_URL}/", params=params)
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict) and data.get("Response") != "False":
                    await self._cache_set(cache_key, data, TTL_RATINGS_SECS)
                    return data
            else:
                logger.debug("OMDb request returned HTTP %s", resp.status_code)
        except Exception as exc:
            logger.debug("OMDb fetch failed for %s: %s", cache_id, exc)
        return None

    async def _fetch_mdblist_ratings(
        self,
        client: httpx.AsyncClient,
        media_type: MediaType,
        tmdb_id: int,
        imdb_id: Optional[str] = None,
        tmdb_score: Optional[float] = None,
    ) -> Ratings:
        api_key = self._mdblist_api_key()
        if not api_key:
            return Ratings(tmdb=round(float(tmdb_score), 1) if tmdb_score is not None else None)

        cache_key = f"mdblist:{media_type}:{tmdb_id}:{imdb_id or ''}"
        cached = await self._cache_get(cache_key)
        if isinstance(cached, dict):
            return normalize_mdblist_ratings(cached, tmdb_score=tmdb_score)

        params: Dict[str, Any] = {"apikey": api_key}
        if imdb_id:
            params["i"] = imdb_id
        else:
            params["tm"] = str(tmdb_id)
            params["m"] = "movie" if media_type == "movie" else "show"

        try:
            resp = await client.get(f"{MDBLIST_BASE_URL}/", params=params)
            if resp.status_code == 429:
                logger.warning("MDBList rate-limited (429) for %s:%s; falling back to TMDB score", media_type, tmdb_id)
                return Ratings(tmdb=round(float(tmdb_score), 1) if tmdb_score is not None else None)
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict) and data.get("response") is not False:
                    await self._cache_set(cache_key, data, TTL_RATINGS_SECS)
                    return normalize_mdblist_ratings(data, tmdb_score=tmdb_score)
            else:
                logger.debug("MDBList %s:%s returned HTTP %s", media_type, tmdb_id, resp.status_code)
        except Exception as exc:
            logger.debug("MDBList fetch failed for %s:%s: %s", media_type, tmdb_id, exc)

        return Ratings(tmdb=round(float(tmdb_score), 1) if tmdb_score is not None else None)

    def _build_detail_item(
        self,
        media_type: MediaType,
        data: Dict[str, Any],
        region: str,
        ratings: Ratings,
    ) -> ReleaseItem:
        tmdb_id = int(data.get("id") or 0)
        raw_ext_ids = data.get("external_ids")
        ext_ids = raw_ext_ids if isinstance(raw_ext_ids, dict) else {}
        imdb_id = data.get("imdb_id") or ext_ids.get("imdb_id") or None

        if media_type == "movie":
            title = str(data.get("title") or data.get("original_title") or "Untitled")
            release_date = data.get("release_date") or None
            runtime_mins = _to_int(data.get("runtime"))
            seasons_count = None
            episodes_count = None
            cbfc_cert, cbfc_descriptors, digital_release_date = parse_cbfc_from_movie_release_dates(
                data.get("release_dates"),
                region=region,
            )
            in_cinemas, digital_release, physical_release = parse_discrete_dates_from_movie_release_dates(
                data.get("release_dates"),
                region=region,
            )
            if in_cinemas is None and isinstance(release_date, str) and len(release_date) >= 10:
                in_cinemas = release_date[:10]
            if digital_release is None and digital_release_date:
                digital_release = digital_release_date
        else:
            title = str(data.get("name") or data.get("original_name") or "Untitled")
            release_date = data.get("first_air_date") or None
            ep_rt = data.get("episode_run_time") or []
            runtime_mins = _to_int(ep_rt[0]) if isinstance(ep_rt, list) and ep_rt else None
            seasons_count = _to_int(data.get("number_of_seasons"))
            episodes_count = _to_int(data.get("number_of_episodes"))
            cbfc_cert, cbfc_descriptors = parse_cbfc_from_tv_content_ratings(
                data.get("content_ratings"),
                region=region,
            )
            digital_release_date = None
            in_cinemas = None
            digital_release = release_date[:10] if isinstance(release_date, str) and len(release_date) >= 10 else None
            physical_release = None

        effective_release_date = compute_effective_release_date(
            in_cinemas=in_cinemas,
            digital_release=digital_release,
            physical_release=physical_release,
        )

        genres = [
            str(g.get("name")).strip()
            for g in (data.get("genres") or [])
            if isinstance(g, dict) and g.get("name")
        ]

        cast: List[CastMember] = []
        raw_cast = ((data.get("credits") or {}).get("cast") or []) if isinstance(data.get("credits"), dict) else []
        for c in raw_cast[:15]:
            if not isinstance(c, dict):
                continue
            cname = str(c.get("name") or "").strip()
            if not cname:
                continue
            cast.append(
                CastMember(
                    name=cname,
                    character=str(c.get("character")).strip() or None if c.get("character") else None,
                    profile_url=_tmdb_image(c.get("profile_path"), "w185"),
                )
            )

        ott_providers = parse_ott_providers(data.get("watch/providers"), region=region)
        is_on_ott = len(ott_providers) > 0

        item = ReleaseItem(
            tmdb_id=tmdb_id,
            imdb_id=imdb_id,
            media_type=media_type,
            title=title,
            year=_extract_year(release_date),
            release_date=release_date,
            digital_release_date=digital_release_date,
            in_cinemas=in_cinemas,
            digital_release=digital_release,
            physical_release=physical_release,
            effective_release_date=effective_release_date,
            runtime_mins=runtime_mins,
            seasons_count=seasons_count,
            episodes_count=episodes_count,
            cbfc_cert=cbfc_cert,
            cbfc_descriptors=cbfc_descriptors,
            genres=genres,
            original_language=data.get("original_language") or None,
            overview=str(data.get("overview") or ""),
            poster_url=_tmdb_image(data.get("poster_path"), "w500"),
            backdrop_url=_tmdb_image(data.get("backdrop_path"), "w1280"),
            cast=cast,
            ratings=ratings,
            ott_providers=ott_providers,
            is_on_ott=is_on_ott,
        )
        return _apply_cbfc_fallback(item)

    async def _watchlist_lookup_map(self) -> Dict[Tuple[str, int], int]:
        await self.ensure_tables()
        async with self._connect() as db:
            cur = await db.execute("SELECT id, media_type, tmdb_id FROM media_watchlist")
            rows = await cur.fetchall()
        return {(str(r["media_type"]), int(r["tmdb_id"])): int(r["id"]) for r in rows}

    def _row_to_watchlist_item(self, row: aiosqlite.Row) -> WatchlistItem:
        providers_raw = []
        try:
            providers_raw = json.loads(row["ott_providers_json"] or "[]")
        except Exception:
            providers_raw = []
        providers = [OttProvider.model_validate(p) for p in providers_raw if isinstance(p, dict)]
        return WatchlistItem(
            id=int(row["id"]),
            media_type=str(row["media_type"]),  # type: ignore[arg-type]
            tmdb_id=int(row["tmdb_id"]),
            imdb_id=row["imdb_id"] or None,
            title=str(row["title"]),
            year=int(row["year"]) if row["year"] is not None else None,
            target_region=str(row["target_region"] or "IN"),
            status=str(row["status"] or "watching_ott"),  # type: ignore[arg-type]
            is_on_ott=bool(row["is_on_ott"]),
            poster_url=row["poster_url"] or None,
            ott_providers=providers,
            auto_notify=bool(row["auto_notify"]),
            last_checked_at=row["last_checked_at"] or None,
            created_at=str(row["created_at"]),
        )

    async def _enrich_fallback_item(
        self,
        client: httpx.AsyncClient,
        item: ReleaseItem,
    ) -> Tuple[ReleaseItem, bool, bool]:
        used_omdb = False
        used_mdblist = False

        omdb_data = await self._fetch_omdb_data(
            client,
            imdb_id=item.imdb_id,
            title=item.title,
            year=item.year,
            media_type=item.media_type,
        )
        if isinstance(omdb_data, dict):
            used_omdb = True
            item = _merge_omdb_into_item(item, omdb_data)

        if self._mdblist_api_key() and item.imdb_id:
            mdb_ratings = await self._fetch_mdblist_ratings(
                client,
                media_type=item.media_type,
                tmdb_id=item.tmdb_id,
                imdb_id=item.imdb_id,
                tmdb_score=item.ratings.tmdb,
            )
            if any(
                getattr(mdb_ratings, field) is not None
                for field in ("imdb", "rt_critics", "rt_audience", "metacritic", "letterboxd", "trakt")
            ):
                used_mdblist = True
            item.ratings = _merge_ratings(mdb_ratings, item.ratings)

        return item, used_omdb, used_mdblist

    async def _tvmaze_get_detail(
        self,
        client: httpx.AsyncClient,
        show_id: int,
    ) -> Tuple[Optional[ReleaseItem], bool, bool]:
        show_data, _ = await self._tvmaze_get_ex(client, f"/shows/{show_id}", params={"embed": "cast"})
        if not isinstance(show_data, dict):
            return None, False, False

        episodes_data = await self._tvmaze_get(client, f"/shows/{show_id}/episodes")
        episodes_count: Optional[int] = None
        seasons_count: Optional[int] = None
        if isinstance(episodes_data, list):
            episodes_count = len(episodes_data)
            seasons = {
                int(ep["season"])
                for ep in episodes_data
                if isinstance(ep, dict) and ep.get("season") is not None
            }
            if seasons:
                seasons_count = len(seasons)

        item = _tvmaze_show_to_item(
            show_data,
            episodes_count=episodes_count,
            seasons_count=seasons_count,
        )
        return await self._enrich_fallback_item(client, item)

    async def _movie_fallback_from_omdb(
        self,
        client: httpx.AsyncClient,
        tmdb_id: int,
        imdb_id: Optional[str] = None,
        title: Optional[str] = None,
        year: Optional[int] = None,
    ) -> Optional[ReleaseItem]:
        """Try enriching a movie detail lookup via OMDb/MDBList when TMDB is unavailable."""
        if not (self._omdb_api_key() and (imdb_id or title)):
            return None
        omdb_data = await self._fetch_omdb_data(
            client,
            imdb_id=imdb_id,
            title=title,
            year=year,
            media_type="movie",
        )
        if not isinstance(omdb_data, dict):
            return None
        item = ReleaseItem(
            tmdb_id=tmdb_id,
            imdb_id=imdb_id,
            media_type="movie",
            title=str(omdb_data.get("Title") or title or "Untitled"),
            year=year or _extract_year(omdb_data.get("Year")),
            release_date=None,
            genres=[g.strip() for g in str(omdb_data.get("Genre") or "").split(",") if g.strip() and g.strip().upper() != "N/A"],
        )
        item = _merge_omdb_into_item(item, omdb_data)
        if self._mdblist_api_key() and item.imdb_id:
            mdb_ratings = await self._fetch_mdblist_ratings(
                client,
                media_type="movie",
                tmdb_id=tmdb_id,
                imdb_id=item.imdb_id,
                tmdb_score=item.ratings.tmdb,
            )
            item.ratings = _merge_ratings(mdb_ratings, item.ratings)
        return _apply_cbfc_fallback(item)

    async def _get_watchlist_entry(self, media_type: MediaType, tmdb_id: int) -> Optional[WatchlistItem]:
        await self.ensure_tables()
        async with self._connect() as db:
            cur = await db.execute(
                "SELECT * FROM media_watchlist WHERE media_type = ? AND tmdb_id = ?",
                (media_type, int(tmdb_id)),
            )
            row = await cur.fetchone()
        return self._row_to_watchlist_item(row) if row is not None else None

    async def _wikidata_discover_movies(
        self,
        client: httpx.AsyncClient,
        start_date: date,
        end_date: date,
        lang_norm: str,
    ) -> Tuple[List[ReleaseItem], bool, bool, bool]:
        if _discover_wikidata_movies is None:
            return [], False, False, False
        raw_movies, wd_ok = await _discover_wikidata_movies(
            client=client,
            date_from=start_date,
            date_to=end_date,
            lang=lang_norm,
            limit=TVMAZE_MAX_ITEMS,
        )
        if not wd_ok or not raw_movies:
            return [], wd_ok, False, False

        sem = asyncio.Semaphore(4)

        async def _enrich_movie(entry: Dict[str, Any]) -> Tuple[ReleaseItem, bool, bool]:
            rdate = entry.get("release_date")
            item = ReleaseItem(
                tmdb_id=int(entry["tmdb_id"]),
                imdb_id=entry.get("imdb_id") or None,
                media_type="movie",
                title=str(entry.get("title") or "Untitled"),
                year=entry.get("year"),
                release_date=rdate,
                in_cinemas=rdate,
                effective_release_date=rdate,
                runtime_mins=entry.get("runtime_mins"),
                original_language=entry.get("original_language") or None,
                ratings=Ratings(),
                ott_providers=[],
                is_on_ott=False,
            )
            async with sem:
                item, omdb_used, mdb_used = await self._enrich_fallback_item(client, item)
            item = _apply_cbfc_fallback(item)
            return item, omdb_used, mdb_used

        results = await asyncio.gather(*(_enrich_movie(entry) for entry in raw_movies))
        items: List[ReleaseItem] = []
        used_omdb = False
        used_mdblist = False
        for it, omdb_used, mdb_used in results:
            items.append(it)
            used_omdb = used_omdb or omdb_used
            used_mdblist = used_mdblist or mdb_used
        return items, True, used_omdb, used_mdblist

    async def _tvmaze_discover_series(
        self,
        client: httpx.AsyncClient,
        start_date: date,
        end_date: date,
        lang_norm: str,
    ) -> Tuple[List[ReleaseItem], bool, bool, bool]:
        dates = _tvmaze_schedule_dates(start_date, end_date)
        any_ok = False
        shows_by_id: Dict[int, Tuple[Dict[str, Any], Optional[str]]] = {}

        for d in dates:
            payload = await self._tvmaze_get(client, "/schedule", params={"date": d.isoformat()})
            if isinstance(payload, list):
                any_ok = True
                for entry in payload:
                    if not isinstance(entry, dict):
                        continue
                    show = entry.get("show")
                    if not isinstance(show, dict) or not show.get("id"):
                        continue
                    sid = int(show["id"])
                    if lang_norm != "all":
                        show_lang = _tvmaze_lang_to_iso(show.get("language"))
                        if show_lang != lang_norm:
                            continue
                    airdate = entry.get("airdate") or d.isoformat()
                    if sid not in shows_by_id:
                        shows_by_id[sid] = (show, airdate)

        if not any_ok:
            return [], False, False, False

        selected = list(shows_by_id.items())[:TVMAZE_MAX_ITEMS]
        sem = asyncio.Semaphore(4)

        async def _enrich_show(sid: int, base_show: Dict[str, Any], airdate: Optional[str]) -> Tuple[ReleaseItem, bool, bool]:
            async with sem:
                detail_data = await self._tvmaze_get(client, f"/shows/{sid}", params={"embed": "cast"})
                show_obj = detail_data if isinstance(detail_data, dict) else base_show

                episodes_data = await self._tvmaze_get(client, f"/shows/{sid}/episodes")
                episodes_count: Optional[int] = None
                seasons_count: Optional[int] = None
                if isinstance(episodes_data, list):
                    episodes_count = len(episodes_data)
                    seasons = {
                        int(ep["season"])
                        for ep in episodes_data
                        if isinstance(ep, dict) and ep.get("season") is not None
                    }
                    if seasons:
                        seasons_count = len(seasons)

                item = _tvmaze_show_to_item(
                    show_obj,
                    release_date=airdate,
                    episodes_count=episodes_count,
                    seasons_count=seasons_count,
                )
                return await self._enrich_fallback_item(client, item)

        results = await asyncio.gather(*(_enrich_show(sid, sh, ad) for sid, (sh, ad) in selected)) if selected else []
        items: List[ReleaseItem] = []
        used_omdb = False
        used_mdblist = False
        for it, omdb_used, mdb_used in results:
            items.append(it)
            used_omdb = used_omdb or omdb_used
            used_mdblist = used_mdblist or mdb_used

        return items, True, used_omdb, used_mdblist

    async def get_detail_with_status(
        self,
        media_type: MediaType,
        tmdb_id: int,
        region: Optional[str] = None,
    ) -> Tuple[Optional[ReleaseItem], int]:
        """
        Fetch full details for a single movie or series, returning (item, http_status).
        - 200: item found (from TMDB, SQLite release_cache, or TVmaze/OMDb/MDBList fallback)
        - 404: item not found by TMDB or active fallback source
        - 503: TMDB is unconfigured AND no fallback source can serve this lookup
        """
        if media_type not in ("movie", "series"):
            raise ValueError(f"Invalid media_type: {media_type!r}")

        reg = (region or self._default_region()).upper()
        has_tmdb_key = bool(self._tmdb_api_key())
        use_tmdb = has_tmdb_key and not self._is_tmdb_temporarily_unreachable()
        item: Optional[ReleaseItem] = None
        cache_key = f"detail:{media_type}:{tmdb_id}:{reg}"
        fb_cache_key = f"fallback:detail:{media_type}:{tmdb_id}:{reg}"

        if use_tmdb:
            cached = await self._cache_get(cache_key)
            if isinstance(cached, dict):
                try:
                    item = ReleaseItem.model_validate(cached)
                except Exception:
                    item = None

            if item is None:
                tmdb_type = "movie" if media_type == "movie" else "tv"
                append = "credits,release_dates,watch/providers,external_ids" if media_type == "movie" else "credits,content_ratings,watch/providers,external_ids"
                async with self._make_client() as client:
                    data = await self._tmdb_get(
                        client,
                        f"/{tmdb_type}/{tmdb_id}",
                        params={"append_to_response": append},
                    )
                    if isinstance(data, dict):
                        raw_ext_ids = data.get("external_ids")
                        ext_ids = raw_ext_ids if isinstance(raw_ext_ids, dict) else {}
                        imdb_id = data.get("imdb_id") or ext_ids.get("imdb_id") or None
                        tmdb_score = _to_float(data.get("vote_average"))
                        ratings = await self._fetch_mdblist_ratings(
                            client,
                            media_type=media_type,
                            tmdb_id=tmdb_id,
                            imdb_id=imdb_id,
                            tmdb_score=tmdb_score,
                        )
                        item = self._build_detail_item(media_type, data, region=reg, ratings=ratings)
                if item is not None:
                    await self._cache_set(
                        cache_key,
                        item.model_dump(),
                        TTL_DETAIL_SECS,
                        in_cinemas=item.in_cinemas,
                        digital_release=item.digital_release,
                        physical_release=item.physical_release,
                    )

        if item is None:
            for key in (cache_key, fb_cache_key):
                cached = await self._cache_get(key)
                if isinstance(cached, dict):
                    try:
                        item = ReleaseItem.model_validate(cached)
                        break
                    except Exception:
                        item = None

        fallback_unreachable = False
        fallback_attempted = False

        if item is None and media_type == "series" and (not has_tmdb_key or self._is_tmdb_temporarily_unreachable()):
            fallback_attempted = True
            async with self._make_client() as client:
                show_data, unreachable = await self._tvmaze_get_ex(client, f"/shows/{tmdb_id}", params={"embed": "cast"})
                if isinstance(show_data, dict):
                    episodes_data = await self._tvmaze_get(client, f"/shows/{tmdb_id}/episodes")
                    episodes_count: Optional[int] = None
                    seasons_count: Optional[int] = None
                    if isinstance(episodes_data, list):
                        episodes_count = len(episodes_data)
                        seasons = {
                            int(ep["season"])
                            for ep in episodes_data
                            if isinstance(ep, dict) and ep.get("season") is not None
                        }
                        if seasons:
                            seasons_count = len(seasons)
                    base_item = _tvmaze_show_to_item(
                        show_data,
                        episodes_count=episodes_count,
                        seasons_count=seasons_count,
                    )
                    item, _, _ = await self._enrich_fallback_item(client, base_item)
                else:
                    fallback_unreachable = unreachable
            if item is not None:
                await self._cache_set(
                    fb_cache_key,
                    item.model_dump(),
                    TTL_DETAIL_SECS,
                    in_cinemas=item.in_cinemas,
                    digital_release=item.digital_release,
                    physical_release=item.physical_release,
                )

        if item is None and media_type == "movie" and (not has_tmdb_key or self._is_tmdb_temporarily_unreachable()):
            if self._omdb_api_key():
                wl_entry = await self._get_watchlist_entry(media_type, tmdb_id)
                if wl_entry is not None and (wl_entry.imdb_id or wl_entry.title):
                    fallback_attempted = True
                    async with self._make_client() as client:
                        item = await self._movie_fallback_from_omdb(
                            client,
                            tmdb_id=tmdb_id,
                            imdb_id=wl_entry.imdb_id,
                            title=wl_entry.title,
                            year=wl_entry.year,
                        )
                    if item is not None:
                        await self._cache_set(
                            fb_cache_key,
                            item.model_dump(),
                            TTL_DETAIL_SECS,
                            in_cinemas=item.in_cinemas,
                            digital_release=item.digital_release,
                            physical_release=item.physical_release,
                        )

        if item is None:
            if not has_tmdb_key and (not fallback_attempted or fallback_unreachable):
                return None, 503
            return None, 404

        wl_map = await self._watchlist_lookup_map()
        wl_id = wl_map.get((item.media_type, item.tmdb_id))
        item.in_watchlist = wl_id is not None
        item.watchlist_id = wl_id
        return item, 200

    async def get_detail(
        self,
        media_type: MediaType,
        tmdb_id: int,
        region: Optional[str] = None,
    ) -> Optional[ReleaseItem]:
        """Fetch full details for a single movie or series."""
        item, _ = await self.get_detail_with_status(media_type, tmdb_id, region=region)
        return item

    def _find_cached_image(self, digest: str) -> Optional[Path]:
        cache_dir = self.image_cache_dir
        if not cache_dir.exists():
            return None
        for p in cache_dir.glob(f"{digest}.*"):
            if p.is_file() and not p.name.endswith(".tmp"):
                return p
        return None

    def _prune_image_cache(self, now: float) -> None:
        cache_dir = self.image_cache_dir
        if not cache_dir.exists():
            return
        files = [p for p in cache_dir.iterdir() if p.is_file() and not p.name.endswith(".tmp")]
        stale_cutoff = now - (IMAGE_CACHE_TTL_SECS * 2)
        remaining: List[Tuple[float, Path]] = []
        for p in files:
            try:
                mtime = p.stat().st_mtime
                if mtime < stale_cutoff:
                    p.unlink(missing_ok=True)
                else:
                    remaining.append((mtime, p))
            except OSError:
                continue
        if len(remaining) > IMAGE_CACHE_MAX_FILES:
            remaining.sort(key=lambda pair: pair[0])
            for _, p in remaining[: len(remaining) - IMAGE_CACHE_MAX_FILES]:
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass

    async def fetch_cached_image(self, raw_url: str) -> Tuple[bytes, str, str]:
        """
        SSRF-safe local disk image cache.
        Returns (image_bytes, content_type, cache_status) where cache_status is HIT / MISS / STALE.
        Raises ImageProxyError(status_code, detail) on validation, size, content-type, or uncached upstream errors.
        """
        try:
            validated_url = validate_image_url(raw_url)
        except ValueError as exc:
            raise ImageProxyError(400, str(exc)) from exc

        digest = hashlib.sha256(validated_url.encode("utf-8")).hexdigest()
        cached_path = self._find_cached_image(digest)
        now = time.time()

        if cached_path is not None:
            try:
                age = now - cached_path.stat().st_mtime
                if age < IMAGE_CACHE_TTL_SECS:
                    data = cached_path.read_bytes()
                    return data, _ext_to_content_type(cached_path.suffix), "HIT"
            except OSError:
                cached_path = None

        current_url = validated_url
        try:
            async with self._make_client() as client:
                for _ in range(IMAGE_MAX_REDIRECTS + 1):
                    async with client.stream("GET", current_url, follow_redirects=False) as resp:
                        if resp.status_code in (301, 302, 303, 307, 308):
                            location = resp.headers.get("location")
                            if not location:
                                raise ImageProxyError(502, "Upstream redirect missing Location header")
                            next_url = urljoin(current_url, location)
                            try:
                                current_url = validate_image_url(next_url)
                            except ValueError as exc:
                                raise ImageProxyError(400, f"Disallowed redirect target: {exc}") from exc
                            continue

                        if resp.status_code != 200:
                            if cached_path is not None and cached_path.exists():
                                return cached_path.read_bytes(), _ext_to_content_type(cached_path.suffix), "STALE"
                            raise ImageProxyError(502, f"Upstream image returned HTTP {resp.status_code}")

                        content_type = (resp.headers.get("content-type") or "").strip().lower()
                        if not content_type.startswith("image/"):
                            if cached_path is not None and cached_path.exists():
                                return cached_path.read_bytes(), _ext_to_content_type(cached_path.suffix), "STALE"
                            raise ImageProxyError(502, "Upstream response is not an image")

                        cl_raw = resp.headers.get("content-length")
                        if cl_raw and cl_raw.isdigit() and int(cl_raw) > IMAGE_MAX_BYTES:
                            raise ImageProxyError(413, "Image exceeds maximum allowed size")

                        buf = bytearray()
                        async for chunk in resp.aiter_bytes(chunk_size=65536):
                            buf.extend(chunk)
                            if len(buf) > IMAGE_MAX_BYTES:
                                raise ImageProxyError(413, "Image exceeds maximum allowed size")

                        data = bytes(buf)
                        ext = _detect_image_ext(content_type, current_url)
                        cache_dir = self.image_cache_dir
                        cache_dir.mkdir(parents=True, exist_ok=True)
                        target_path = cache_dir / f"{digest}{ext}"
                        tmp_path = cache_dir / f"{digest}.{os.getpid()}.tmp"
                        tmp_path.write_bytes(data)
                        os.replace(tmp_path, target_path)
                        if cached_path is not None and cached_path != target_path:
                            try:
                                cached_path.unlink(missing_ok=True)
                            except OSError:
                                pass
                        self._prune_image_cache(now)
                        return data, _ext_to_content_type(ext), "MISS"

                raise ImageProxyError(502, "Too many redirects fetching image")
        except ImageProxyError:
            raise
        except Exception as exc:
            if cached_path is not None and cached_path.exists():
                return cached_path.read_bytes(), _ext_to_content_type(cached_path.suffix), "STALE"
            raise ImageProxyError(502, f"Failed to fetch image: {exc}") from exc

    async def _list_releases_fallback(
        self,
        window: str,
        media_type: str,
        lang_norm: str,
        reg: str,
        not_on_ott: bool,
        page: int,
        reason: str,
    ) -> ReleaseListResponse:
        start_date, end_date = compute_window_dates(window)
        fb_cache_key = f"fallback:list:{window}:{media_type}:{lang_norm}:{reg}:{page}"
        fb_cached = await self._cache_get(fb_cache_key)

        items: List[ReleaseItem] = []
        total_results = 0
        used_tvmaze = False
        used_wikidata = False
        used_omdb = False
        used_mdblist = False
        fallback_ok = False

        if isinstance(fb_cached, dict) and isinstance(fb_cached.get("items"), list):
            try:
                items = [ReleaseItem.model_validate(x) for x in fb_cached["items"]]
                total_results = int(fb_cached.get("total_results", len(items)))
                used_tvmaze = bool(fb_cached.get("used_tvmaze", False))
                used_wikidata = bool(fb_cached.get("used_wikidata", False))
                used_omdb = bool(fb_cached.get("used_omdb", False))
                used_mdblist = bool(fb_cached.get("used_mdblist", False))
                fallback_ok = True
            except Exception:
                items = []
                total_results = 0

        if not fallback_ok:
            tv_items: List[ReleaseItem] = []
            wd_items: List[ReleaseItem] = []
            tv_ok = False
            wd_ok = False
            async with self._make_client() as client:
                if media_type in ("all", "series"):
                    tv_items, tv_ok, tv_omdb, tv_mdb = await self._tvmaze_discover_series(
                        client,
                        start_date=start_date,
                        end_date=end_date,
                        lang_norm=lang_norm,
                    )
                    used_omdb = used_omdb or tv_omdb
                    used_mdblist = used_mdblist or tv_mdb
                if media_type in ("all", "movie"):
                    wd_items, wd_ok, wd_omdb, wd_mdb = await self._wikidata_discover_movies(
                        client,
                        start_date=start_date,
                        end_date=end_date,
                        lang_norm=lang_norm,
                    )
                    used_omdb = used_omdb or wd_omdb
                    used_mdblist = used_mdblist or wd_mdb

            used_tvmaze = tv_ok and (bool(tv_items) or media_type == "series")
            used_wikidata = wd_ok and (bool(wd_items) or media_type == "movie")
            fallback_ok = tv_ok or wd_ok
            items = wd_items + tv_items
            reverse_sort = window != "upcoming"
            items.sort(key=lambda it: it.release_date or "", reverse=reverse_sort)
            total_results = len(items)
            if fallback_ok:
                await self._cache_set(
                    fb_cache_key,
                    {
                        "total_results": total_results,
                        "items": [it.model_dump() for it in items],
                        "used_tvmaze": used_tvmaze,
                        "used_wikidata": used_wikidata,
                        "used_omdb": used_omdb,
                        "used_mdblist": used_mdblist,
                    },
                    get_window_ttl(window),
                )
            elif media_type == "movie":
                has_enrichment = bool(self._omdb_api_key() or self._mdblist_api_key())
                if has_enrichment:
                    return ReleaseListResponse(
                        configured=True,
                        message=f"{reason} Movie discovery via Wikidata is currently unreachable; showing fallback mode.",
                        window=window,
                        region=reg,
                        page=page,
                        total_results=0,
                        items=[],
                        attribution=_build_fallback_attribution(
                            used_tvmaze=False,
                            used_omdb=bool(self._omdb_api_key()),
                            used_mdblist=bool(self._mdblist_api_key()),
                            used_wikidata=False,
                        ),
                    )

        if not fallback_ok:
            return ReleaseListResponse(
                configured=False,
                message=f"{reason} Fallback sources are currently unreachable.",
                window=window,
                region=reg,
                page=page,
                total_results=0,
                items=[],
                attribution=ReleaseAttribution(**ATTRIBUTION),
            )

        wl_map = await self._watchlist_lookup_map()
        for it in items:
            wl_id = wl_map.get((it.media_type, it.tmdb_id))
            it.in_watchlist = wl_id is not None
            it.watchlist_id = wl_id

        if not_on_ott:
            items = [it for it in items if not it.is_on_ott]

        return ReleaseListResponse(
            configured=True,
            message=reason,
            window=window,
            region=reg,
            page=page,
            total_results=total_results if not not_on_ott else len(items),
            items=items,
            attribution=_build_fallback_attribution(
                used_tvmaze=used_tvmaze,
                used_omdb=used_omdb,
                used_mdblist=used_mdblist,
                used_wikidata=used_wikidata,
            ),
        )

    async def list_releases(
        self,
        window: str = "this_week",
        media_type: str = "all",
        lang: str = "all",
        region: Optional[str] = None,
        not_on_ott: bool = False,
        page: int = 1,
    ) -> ReleaseListResponse:
        """Discover releases for the given window with caching, CBFC, ratings, and OTT availability."""
        if window not in VALID_WINDOWS:
            raise ValueError(f"Invalid window: {window!r}. Must be one of {', '.join(VALID_WINDOWS)}")
        if media_type not in ("all", "movie", "series"):
            raise ValueError(f"Invalid type: {media_type!r}. Must be all, movie, or series")
        page = max(1, int(page))
        reg = (region or self._default_region()).upper()
        lang_norm = (lang or "all").strip().lower()

        if not self._tmdb_api_key():
            return await self._list_releases_fallback(
                window=window,
                media_type=media_type,
                lang_norm=lang_norm,
                reg=reg,
                not_on_ott=not_on_ott,
                page=page,
                reason="TMDB_API_KEY is not configured; using Wikidata (CC0) and TVmaze fallback releases.",
            )

        if self._is_tmdb_temporarily_unreachable():
            return await self._list_releases_fallback(
                window=window,
                media_type=media_type,
                lang_norm=lang_norm,
                reg=reg,
                not_on_ott=not_on_ott,
                page=page,
                reason="TMDB is temporarily unreachable; using Wikidata (CC0) and TVmaze fallback releases.",
            )

        start_date, end_date = compute_window_dates(window)
        start_str = start_date.isoformat()
        end_str = end_date.isoformat()

        cache_key = f"list:{window}:{media_type}:{lang_norm}:{reg}:{page}"
        cached = await self._cache_get(cache_key)

        items: List[ReleaseItem] = []
        total_results = 0

        if isinstance(cached, dict) and isinstance(cached.get("items"), list):
            try:
                items = [ReleaseItem.model_validate(x) for x in cached["items"]]
                total_results = int(cached.get("total_results", len(items)))
            except Exception:
                items = []
                total_results = 0

        if not items and cached is None:
            langs = self._default_langs() if lang_norm == "all" else [lang_norm]
            lang_param = "|".join(langs) if langs else None

            tmdb_had_success = False
            async with self._make_client() as client:
                discovered: List[Tuple[MediaType, Dict[str, Any]]] = []
                if media_type in ("all", "movie"):
                    params: Dict[str, Any] = {
                        "page": page,
                        "region": reg,
                        "primary_release_date.gte": start_str,
                        "primary_release_date.lte": end_str,
                        "sort_by": "primary_release_date.asc" if window == "upcoming" else "popularity.desc",
                    }
                    if lang_param:
                        params["with_original_language"] = lang_param
                    m_data = await self._tmdb_get(client, "/discover/movie", params=params)
                    if isinstance(m_data, dict):
                        tmdb_had_success = True
                        total_results += int(m_data.get("total_results") or 0)
                        for entry in (m_data.get("results") or []):
                            if isinstance(entry, dict) and entry.get("id"):
                                discovered.append(("movie", entry))

                if media_type in ("all", "series") and not self._is_tmdb_temporarily_unreachable():
                    params_tv: Dict[str, Any] = {
                        "page": page,
                        "first_air_date.gte": start_str,
                        "first_air_date.lte": end_str,
                        "sort_by": "first_air_date.asc" if window == "upcoming" else "popularity.desc",
                    }
                    if lang_param:
                        params_tv["with_original_language"] = lang_param
                    t_data = await self._tmdb_get(client, "/discover/tv", params=params_tv)
                    if isinstance(t_data, dict):
                        tmdb_had_success = True
                        total_results += int(t_data.get("total_results") or 0)
                        for entry in (t_data.get("results") or []):
                            if isinstance(entry, dict) and entry.get("id"):
                                discovered.append(("series", entry))

                if not tmdb_had_success and self._is_tmdb_temporarily_unreachable():
                    return await self._list_releases_fallback(
                        window=window,
                        media_type=media_type,
                        lang_norm=lang_norm,
                        reg=reg,
                        not_on_ott=not_on_ott,
                        page=page,
                        reason="TMDB is unreachable; using TVmaze fallback for series releases.",
                    )

                sem = asyncio.Semaphore(6)

                async def _enrich(mtype: MediaType, entry: Dict[str, Any]) -> ReleaseItem:
                    tid = int(entry["id"])
                    async with sem:
                        tmdb_type = "movie" if mtype == "movie" else "tv"
                        append = "credits,release_dates,watch/providers,external_ids" if mtype == "movie" else "credits,content_ratings,watch/providers,external_ids"
                        detail_data = await self._tmdb_get(
                            client,
                            f"/{tmdb_type}/{tid}",
                            params={"append_to_response": append},
                        )
                        if isinstance(detail_data, dict):
                            raw_ext_ids = detail_data.get("external_ids")
                            ext_ids = raw_ext_ids if isinstance(raw_ext_ids, dict) else {}
                            imdb_id = detail_data.get("imdb_id") or ext_ids.get("imdb_id") or None
                            tmdb_score = _to_float(detail_data.get("vote_average"))
                            ratings = await self._fetch_mdblist_ratings(
                                client,
                                media_type=mtype,
                                tmdb_id=tid,
                                imdb_id=imdb_id,
                                tmdb_score=tmdb_score,
                            )
                            return self._build_detail_item(mtype, detail_data, region=reg, ratings=ratings)

                        tmdb_score = _to_float(entry.get("vote_average"))
                        rdate = entry.get("release_date") if mtype == "movie" else entry.get("first_air_date")
                        title = str(entry.get("title") if mtype == "movie" else entry.get("name") or "Untitled")
                        return ReleaseItem(
                            tmdb_id=tid,
                            media_type=mtype,
                            title=title,
                            year=_extract_year(rdate),
                            release_date=rdate or None,
                            original_language=entry.get("original_language") or None,
                            overview=str(entry.get("overview") or ""),
                            poster_url=_tmdb_image(entry.get("poster_path"), "w500"),
                            backdrop_url=_tmdb_image(entry.get("backdrop_path"), "w1280"),
                            ratings=Ratings(tmdb=round(tmdb_score, 1) if tmdb_score is not None else None),
                        )

                if discovered:
                    items = list(await asyncio.gather(*(_enrich(mt, en) for mt, en in discovered)))

            reverse_sort = window != "upcoming"
            items.sort(key=lambda it: it.release_date or "", reverse=reverse_sort)

            await self._cache_set(
                cache_key,
                {
                    "total_results": total_results,
                    "items": [it.model_dump() for it in items],
                },
                get_window_ttl(window),
            )

        wl_map = await self._watchlist_lookup_map()
        for it in items:
            wl_id = wl_map.get((it.media_type, it.tmdb_id))
            it.in_watchlist = wl_id is not None
            it.watchlist_id = wl_id

        if not_on_ott:
            items = [it for it in items if not it.is_on_ott]

        return ReleaseListResponse(
            configured=True,
            window=window,
            region=reg,
            page=page,
            total_results=total_results if not not_on_ott else len(items),
            items=items,
            attribution=ReleaseAttribution(**ATTRIBUTION),
        )

    async def list_watchlist(self) -> List[WatchlistItem]:
        await self.ensure_tables()
        async with self._connect() as db:
            cur = await db.execute(
                "SELECT * FROM media_watchlist ORDER BY created_at DESC, id DESC"
            )
            rows = await cur.fetchall()
        return [self._row_to_watchlist_item(r) for r in rows]

    async def add_to_watchlist(self, req: WatchlistCreateRequest) -> WatchlistItem:
        await self.ensure_tables()
        now_iso = _utc_now_iso()
        target_region = (req.target_region or self._default_region()).strip().upper() or "IN"
        async with self._connect() as db:
            await db.execute(
                """
                INSERT INTO media_watchlist (
                    media_type, tmdb_id, imdb_id, title, year, target_region,
                    status, is_on_ott, poster_url, ott_providers_json, auto_notify,
                    last_checked_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'watching_ott', 0, ?, '[]', ?, NULL, ?)
                ON CONFLICT(media_type, tmdb_id) DO UPDATE SET
                    title = excluded.title,
                    year = COALESCE(excluded.year, media_watchlist.year),
                    imdb_id = COALESCE(excluded.imdb_id, media_watchlist.imdb_id),
                    target_region = excluded.target_region,
                    auto_notify = excluded.auto_notify,
                    poster_url = COALESCE(excluded.poster_url, media_watchlist.poster_url)
                """,
                (
                    req.media_type,
                    int(req.tmdb_id),
                    req.imdb_id,
                    req.title.strip(),
                    req.year,
                    target_region,
                    req.poster_url,
                    1 if req.auto_notify else 0,
                    now_iso,
                ),
            )
            await db.commit()
            cur = await db.execute(
                "SELECT * FROM media_watchlist WHERE media_type = ? AND tmdb_id = ?",
                (req.media_type, int(req.tmdb_id)),
            )
            row = await cur.fetchone()
        assert row is not None
        return self._row_to_watchlist_item(row)

    async def remove_from_watchlist(self, item_id: int) -> bool:
        await self.ensure_tables()
        async with self._connect() as db:
            cur = await db.execute("DELETE FROM media_watchlist WHERE id = ?", (int(item_id),))
            await db.commit()
            return (cur.rowcount or 0) > 0

    async def refresh_watchlist(self) -> Tuple[int, List[WatchlistItem]]:
        """
        Check every watchlist item against TMDB watch/providers.
        Detects `is_on_ott` False -> True transitions and updates status to `released_ott`.
        Returns (checked_count, newly_available_items).
        """
        await self.ensure_tables()
        items = await self.list_watchlist()
        if not items or not self._tmdb_api_key():
            return 0, []

        checked = 0
        newly_available: List[WatchlistItem] = []
        now_iso = _utc_now_iso()

        async with self._make_client() as client:
            for item in items:
                tmdb_type = "movie" if item.media_type == "movie" else "tv"
                wp_data = await self._tmdb_get(client, f"/{tmdb_type}/{item.tmdb_id}/watch/providers")
                checked += 1
                if not isinstance(wp_data, dict):
                    continue

                providers = parse_ott_providers(wp_data, region=item.target_region)
                now_on_ott = len(providers) > 0
                transitioned = (not item.is_on_ott) and now_on_ott
                new_status = item.status
                if now_on_ott and item.status == "watching_ott":
                    new_status = "released_ott"

                providers_json = json.dumps([p.model_dump() for p in providers], ensure_ascii=False)
                async with self._connect() as db:
                    await db.execute(
                        """
                        UPDATE media_watchlist
                        SET is_on_ott = ?,
                            status = ?,
                            ott_providers_json = ?,
                            last_checked_at = ?
                        WHERE id = ?
                        """,
                        (
                            1 if now_on_ott else 0,
                            new_status,
                            providers_json,
                            now_iso,
                            item.id,
                        ),
                    )
                    await db.commit()

                updated = item.model_copy(
                    update={
                        "is_on_ott": now_on_ott,
                        "status": new_status,
                        "ott_providers": providers,
                        "last_checked_at": now_iso,
                    }
                )
                if transitioned:
                    newly_available.append(updated)

        return checked, newly_available


release_catalog_service = ReleaseCatalogService()
