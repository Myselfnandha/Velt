"""
Zero-key Wikidata SPARQL (CC0) discovery adapter for movies and TV series.

Used as a free fallback when TMDB_API_KEY is missing or TMDB is temporarily
unreachable. Strictly validates all inputs before constructing SPARQL queries
(zero raw user-string interpolation).
"""

from __future__ import annotations

import logging
import re
import time
from datetime import date
from typing import Any, Dict, List, Optional, Tuple, Union

import httpx

logger = logging.getLogger("wikidata_discovery")

WIKIDATA_SPARQL_ENDPOINT = "https://query.wikidata.org/sparql"
WIKIDATA_USER_AGENT = "TPotG-ReleaseCatalog/1.0 (self-hosted)"
WIKIDATA_TIMEOUT = httpx.Timeout(10.0, connect=5.0)
WIKIDATA_UNREACHABLE_COOLDOWN_SECS = 60.0

WIKIDATA_MAX_LIMIT = 50
WIKIDATA_DEFAULT_LIMIT = 20

MEDIA_TYPE_TO_QID: Dict[str, str] = {
    "movie": "Q11424",
    "series": "Q5398426",
}

LANG_TO_QID: Dict[str, str] = {
    "ta": "Q5885",
    "en": "Q1860",
    "hi": "Q1568",
    "te": "Q8097",
    "ml": "Q36236",
    "kn": "Q33673",
}

QID_TO_LANG: Dict[str, str] = {qid: iso for iso, qid in LANG_TO_QID.items()}

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_QID_RE = re.compile(r"Q(\d+)$")
_IMDB_ID_RE = re.compile(r"^tt\d{5,}$")

_wikidata_unreachable_until: float = 0.0


def is_wikidata_temporarily_unreachable() -> bool:
    """Return True if Wikidata SPARQL is currently in its unreachable cooldown window."""
    return time.monotonic() < _wikidata_unreachable_until


def _mark_wikidata_unreachable() -> None:
    global _wikidata_unreachable_until
    _wikidata_unreachable_until = time.monotonic() + WIKIDATA_UNREACHABLE_COOLDOWN_SECS


def _clear_wikidata_unreachable() -> None:
    global _wikidata_unreachable_until
    _wikidata_unreachable_until = 0.0


def reset_wikidata_cooldown() -> None:
    """Reset the module-level unreachable cooldown (primarily for tests)."""
    _clear_wikidata_unreachable()


def _validate_iso_date(value: Union[date, str], field_name: str) -> str:
    if isinstance(value, date):
        return value.isoformat()
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a date or YYYY-MM-DD string")
    text = value.strip()
    if not _ISO_DATE_RE.fullmatch(text):
        raise ValueError(f"{field_name} must match YYYY-MM-DD format")
    return date.fromisoformat(text).isoformat()


def _validate_limit(limit: int) -> int:
    try:
        num = int(limit)
    except (TypeError, ValueError) as exc:
        raise ValueError("limit must be an integer") from exc
    return max(1, min(WIKIDATA_MAX_LIMIT, num))


def _normalize_lang(lang: Optional[str]) -> Optional[str]:
    if lang is None:
        return None
    norm = str(lang).strip().lower()
    if not norm or norm == "all":
        return None
    if norm in LANG_TO_QID:
        return norm
    if not re.fullmatch(r"[a-z]{2,3}", norm):
        raise ValueError(f"Invalid language code: {lang!r}")
    return norm


def wikidata_qid_to_synthetic_id(qid: str) -> int:
    """
    Convert a Wikidata QID (e.g. 'Q123456') into a stable negative numeric ID.

    TMDB and TVmaze IDs are strictly positive integers, so negative synthetic IDs
    guarantee zero collisions in release_cache and media_watchlist.
    """
    if not isinstance(qid, str):
        raise ValueError(f"Invalid Wikidata QID: {qid!r}")
    m = _QID_RE.search(qid.strip())
    if not m:
        raise ValueError(f"Invalid Wikidata QID: {qid!r}")
    num = int(m.group(1))
    if num <= 0:
        raise ValueError(f"Invalid Wikidata QID number: {qid!r}")
    # negative ids keep wikidata items from colliding with positive tmdb/tvmaze ids
    return -num


def build_wikidata_sparql_query(
    media_type: str,
    date_from: Union[date, str],
    date_to: Union[date, str],
    lang: Optional[str] = "all",
    limit: int = WIKIDATA_DEFAULT_LIMIT,
) -> str:
    """
    Build a strictly validated SPARQL query for Wikidata films or TV series.

    Every interpolated value comes from an explicit allowlist, validated ISO date,
    or bounded integer (1..50).
    """
    if media_type not in MEDIA_TYPE_TO_QID:
        raise ValueError(f"Unsupported media_type for Wikidata: {media_type!r}")
    type_qid = MEDIA_TYPE_TO_QID[media_type]

    start_iso = _validate_iso_date(date_from, "date_from")
    end_iso = _validate_iso_date(date_to, "date_to")
    if start_iso > end_iso:
        start_iso, end_iso = end_iso, start_iso

    safe_limit = _validate_limit(limit)
    lang_norm = _normalize_lang(lang)

    if lang_norm is not None:
        if lang_norm not in LANG_TO_QID:
            raise ValueError(f"Unsupported Wikidata language code: {lang_norm!r}")
        lang_clause = f"  ?item wdt:P364 wd:{LANG_TO_QID[lang_norm]} ."
    else:
        lang_clause = "  OPTIONAL { ?item wdt:P364 ?lang . }"

    return (
        "SELECT ?item ?itemLabel ?pubDate ?lang ?imdbId ?duration WHERE {\n"
        f"  ?item wdt:P31 wd:{type_qid} ;\n"
        "        wdt:P577 ?pubDate .\n"
        f'  FILTER(?pubDate >= "{start_iso}T00:00:00Z"^^xsd:dateTime && '
        f'?pubDate <= "{end_iso}T23:59:59Z"^^xsd:dateTime)\n'
        f"{lang_clause}\n"
        "  OPTIONAL { ?item wdt:P345 ?imdbId . }\n"
        "  OPTIONAL { ?item wdt:P2047 ?duration . }\n"
        '  SERVICE wikibase:label { bd:serviceParam wikibase:language "en,ta". }\n'
        "}\n"
        "ORDER BY DESC(?pubDate)\n"
        f"LIMIT {safe_limit}"
    )


def _binding_value(row: Dict[str, Any], key: str) -> Optional[str]:
    cell = row.get(key)
    if not isinstance(cell, dict):
        return None
    val = cell.get("value")
    if val is None:
        return None
    text = str(val).strip()
    return text or None


def _extract_qid(uri: Optional[str]) -> Optional[str]:
    if not uri:
        return None
    m = _QID_RE.search(uri.strip())
    return f"Q{m.group(1)}" if m else None


def _parse_iso_date_prefix(raw: Optional[str]) -> Optional[str]:
    if not raw or len(raw) < 10:
        return None
    prefix = raw[:10]
    if not _ISO_DATE_RE.fullmatch(prefix):
        return None
    try:
        return date.fromisoformat(prefix).isoformat()
    except ValueError:
        return None


def _parse_duration_mins(raw: Optional[str]) -> Optional[int]:
    if not raw:
        return None
    try:
        val = int(round(float(raw)))
    except (TypeError, ValueError):
        return None
    return val if 1 <= val <= 1000 else None


def parse_wikidata_bindings(
    payload: Any,
    media_type: str = "movie",
    fallback_lang: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Parse SPARQL JSON results into deduplicated normalized media dicts."""
    if not isinstance(payload, dict):
        return []
    results = payload.get("results")
    if not isinstance(results, dict):
        return []
    bindings = results.get("bindings")
    if not isinstance(bindings, list):
        return []

    by_qid: Dict[str, Dict[str, Any]] = {}
    fallback_iso = _normalize_lang(fallback_lang) if fallback_lang else None

    for row in bindings:
        if not isinstance(row, dict):
            continue
        qid = _extract_qid(_binding_value(row, "item"))
        if not qid:
            continue

        label = _binding_value(row, "itemLabel")
        if not label or label == qid:
            continue

        pub_date = _parse_iso_date_prefix(_binding_value(row, "pubDate"))
        year = int(pub_date[:4]) if pub_date else None

        lang_qid = _extract_qid(_binding_value(row, "lang"))
        lang_iso = QID_TO_LANG.get(lang_qid) if lang_qid else fallback_iso

        imdb_raw = _binding_value(row, "imdbId")
        imdb_id = imdb_raw if imdb_raw and _IMDB_ID_RE.fullmatch(imdb_raw) else None

        runtime_mins = _parse_duration_mins(_binding_value(row, "duration"))

        if qid not in by_qid:
            by_qid[qid] = {
                "qid": qid,
                "tmdb_id": wikidata_qid_to_synthetic_id(qid),
                "media_type": media_type,
                "title": label,
                "year": year,
                "release_date": pub_date,
                "original_language": lang_iso,
                "imdb_id": imdb_id,
                "runtime_mins": runtime_mins,
            }
        else:
            existing = by_qid[qid]
            if not existing["release_date"] and pub_date:
                existing["release_date"] = pub_date
                existing["year"] = year
            if not existing["original_language"] and lang_iso:
                existing["original_language"] = lang_iso
            if not existing["imdb_id"] and imdb_id:
                existing["imdb_id"] = imdb_id
            if existing["runtime_mins"] is None and runtime_mins is not None:
                existing["runtime_mins"] = runtime_mins

    return list(by_qid.values())


async def discover_wikidata_media(
    client: httpx.AsyncClient,
    media_type: str,
    date_from: Union[date, str],
    date_to: Union[date, str],
    lang: Optional[str] = "all",
    limit: int = WIKIDATA_DEFAULT_LIMIT,
) -> Tuple[List[Dict[str, Any]], bool]:
    """
    Query Wikidata SPARQL for films or TV series in [date_from, date_to].

    Returns (items, ok) where ok=True indicates the SPARQL endpoint responded
    successfully (even if 0 items matched), and ok=False indicates failure or
    active unreachable cooldown.
    """
    if is_wikidata_temporarily_unreachable():
        return [], False

    lang_norm = _normalize_lang(lang)
    if lang_norm is not None and lang_norm not in LANG_TO_QID:
        return [], True

    query = build_wikidata_sparql_query(
        media_type=media_type,
        date_from=date_from,
        date_to=date_to,
        lang=lang_norm or "all",
        limit=limit,
    )
    headers = {
        "User-Agent": WIKIDATA_USER_AGENT,
        "Accept": "application/sparql-results+json",
    }

    try:
        resp = await client.get(
            WIKIDATA_SPARQL_ENDPOINT,
            params={"query": query},
            headers=headers,
            timeout=WIKIDATA_TIMEOUT,
        )
        if resp.status_code == 200:
            _clear_wikidata_unreachable()
            items = parse_wikidata_bindings(
                resp.json(),
                media_type=media_type,
                fallback_lang=lang_norm,
            )
            return items, True
        logger.debug("Wikidata SPARQL returned HTTP %s", resp.status_code)
        if resp.status_code >= 500:
            _mark_wikidata_unreachable()
        return [], False
    except (httpx.TimeoutException, httpx.ConnectError) as exc:
        _mark_wikidata_unreachable()
        logger.debug(
            "Wikidata SPARQL unreachable (%s); activating cooldown for %.0fs",
            exc,
            WIKIDATA_UNREACHABLE_COOLDOWN_SECS,
        )
        return [], False
    except Exception as exc:
        logger.debug("Wikidata SPARQL query failed: %s", exc)
        return [], False


async def discover_wikidata_movies(
    client: httpx.AsyncClient,
    date_from: Union[date, str],
    date_to: Union[date, str],
    lang: Optional[str] = "all",
    limit: int = WIKIDATA_DEFAULT_LIMIT,
) -> Tuple[List[Dict[str, Any]], bool]:
    """Convenience wrapper to discover films (wd:Q11424) from Wikidata SPARQL."""
    return await discover_wikidata_media(
        client=client,
        media_type="movie",
        date_from=date_from,
        date_to=date_to,
        lang=lang,
        limit=limit,
    )
