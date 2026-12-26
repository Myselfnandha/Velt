"""Offline Tamil-first CBFC India certificate lookup helper.

Checks, in order:
1. ``CBFC_SNAPSHOT_PATH`` environment variable (if set and non-empty).
2. ``backend/data/cbfc_snapshot.db``
3. ``backend/data/cbfc_snapshot.json``

All lookup errors (missing files, corrupt SQLite/JSON, unexpected schemas)
fail silently and return ``(None, [])``.
"""

from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Iterable, Optional

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = BACKEND_DIR / "data" / "cbfc_snapshot.db"
DEFAULT_JSON_PATH = BACKEND_DIR / "data" / "cbfc_snapshot.json"

_LANG_ALIASES: dict[str, str] = {
    "ta": "ta",
    "tam": "ta",
    "tamil": "ta",
    "en": "en",
    "eng": "en",
    "english": "en",
    "hi": "hi",
    "hin": "hi",
    "hindi": "hi",
    "te": "te",
    "tel": "te",
    "telugu": "te",
    "ml": "ml",
    "mal": "ml",
    "malayalam": "ml",
    "kn": "kn",
    "kan": "kn",
    "kannada": "kn",
    "mr": "mr",
    "mar": "mr",
    "marathi": "mr",
    "bn": "bn",
    "ben": "bn",
    "bengali": "bn",
    "pa": "pa",
    "pan": "pa",
    "punjabi": "pa",
    "gu": "gu",
    "guj": "gu",
    "gujarati": "gu",
}

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2}|21\d{2})\b")
_DESC_SPLIT_RE = re.compile(r"[,;|]+")


def _normalize_title(title: str | None) -> str:
    if not title:
        return ""
    return _NON_ALNUM_RE.sub(" ", str(title).lower()).strip()


def _normalize_language(language: str | None) -> str:
    if not language:
        return ""
    cleaned = _NON_ALNUM_RE.sub("", str(language).lower()).strip()
    if not cleaned:
        return ""
    return _LANG_ALIASES.get(cleaned, cleaned)


def _extract_year(value: object) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, int):
        return value if 1880 <= value <= 2199 else None
    text = str(value).strip()
    if not text:
        return None
    match = _YEAR_RE.search(text)
    if not match:
        return None
    return int(match.group(1))


def _parse_descriptors(value: object) -> list[str]:
    if value is None:
        return []
    raw_items: Iterable[object]
    if isinstance(value, list):
        raw_items = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, list):
                    raw_items = parsed
                else:
                    raw_items = _DESC_SPLIT_RE.split(text)
            except Exception:
                raw_items = _DESC_SPLIT_RE.split(text)
        else:
            raw_items = _DESC_SPLIT_RE.split(text)
    else:
        raw_items = [value]

    seen: set[str] = set()
    result: list[str] = []
    for item in raw_items:
        label = str(item).strip()
        if not label:
            continue
        key = label.lower()
        if key not in seen:
            seen.add(key)
            result.append(label)
    return result


def _resolve_snapshot_path(snapshot_path: str | Path | None = None) -> Optional[Path]:
    if snapshot_path is not None:
        candidate = Path(snapshot_path)
        return candidate if candidate.is_file() else None

    env_path = os.getenv("CBFC_SNAPSHOT_PATH", "").strip()
    if env_path:
        candidate = Path(env_path).expanduser()
        return candidate if candidate.is_file() else None

    if DEFAULT_DB_PATH.is_file():
        return DEFAULT_DB_PATH
    if DEFAULT_JSON_PATH.is_file():
        return DEFAULT_JSON_PATH
    return None


def _score_candidate(
    cand_year: Optional[int],
    cand_lang: str,
    target_year: Optional[int],
    target_lang: str,
) -> Optional[tuple[int, int, int]]:
    """Return sort key (lower is better), or None if candidate should be rejected."""
    if target_year is not None:
        if cand_year is None:
            year_penalty = 2
        else:
            diff = abs(cand_year - target_year)
            if diff > 1:
                return None
            year_penalty = diff
    else:
        year_penalty = 0

    if target_lang:
        if cand_lang == target_lang:
            lang_penalty = 0
        elif cand_lang == "ta":
            lang_penalty = 1
        elif not cand_lang:
            lang_penalty = 2
        else:
            lang_penalty = 3
    else:
        if cand_lang == "ta":
            lang_penalty = 0
        elif not cand_lang:
            lang_penalty = 1
        else:
            lang_penalty = 2

    missing_year_tie = 0 if cand_year is not None else 1
    return (lang_penalty, year_penalty, missing_year_tie)


def _lookup_sqlite(
    db_path: Path,
    norm_title: str,
    target_year: Optional[int],
    target_lang: str,
) -> tuple[Optional[str], list[str]]:
    conn: Optional[sqlite3.Connection] = None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT year, language, norm_language, rating, descriptors_json
            FROM cbfc_certs
            WHERE norm_title = ?
            """,
            (norm_title,),
        ).fetchall()
    except Exception:
        return (None, [])
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    best_key: Optional[tuple[int, int, int]] = None
    best_result: tuple[Optional[str], list[str]] = (None, [])

    for row in rows:
        rating = str(row["rating"] or "").strip()
        if not rating:
            continue
        cand_year = _extract_year(row["year"])
        cand_lang = _normalize_language(row["norm_language"] or row["language"])
        score = _score_candidate(cand_year, cand_lang, target_year, target_lang)
        if score is None:
            continue
        if best_key is None or score < best_key:
            best_key = score
            descriptors = _parse_descriptors(row["descriptors_json"])
            best_result = (rating, descriptors)

    return best_result


def _lookup_json(
    json_path: Path,
    norm_title: str,
    target_year: Optional[int],
    target_lang: str,
) -> tuple[Optional[str], list[str]]:
    try:
        payload = json.loads(json_path.read_text(encoding="utf-8"))
    except Exception:
        return (None, [])

    if isinstance(payload, list):
        records = payload
    elif isinstance(payload, dict):
        records = (
            payload.get("items")
            or payload.get("records")
            or payload.get("entries")
            or []
        )
        if not isinstance(records, list):
            return (None, [])
    else:
        return (None, [])

    best_key: Optional[tuple[int, int, int]] = None
    best_result: tuple[Optional[str], list[str]] = (None, [])

    for entry in records:
        if not isinstance(entry, dict):
            continue
        raw_title = (
            entry.get("title")
            or entry.get("film_name")
            or entry.get("movie_name")
            or entry.get("name")
        )
        if _normalize_title(str(raw_title or "")) != norm_title:
            continue
        rating = str(
            entry.get("rating")
            or entry.get("certificate")
            or entry.get("cert")
            or entry.get("cbfc_rating")
            or ""
        ).strip()
        if not rating:
            continue
        cand_year = _extract_year(
            entry.get("year")
            or entry.get("release_year")
            or entry.get("cert_date")
            or entry.get("date")
        )
        cand_lang = _normalize_language(
            entry.get("language") or entry.get("lang")
        )
        score = _score_candidate(cand_year, cand_lang, target_year, target_lang)
        if score is None:
            continue
        if best_key is None or score < best_key:
            best_key = score
            descriptors = _parse_descriptors(
                entry.get("descriptors")
                or entry.get("content_descriptors")
                or entry.get("warnings")
                or entry.get("reasons")
                or entry.get("notes")
            )
            best_result = (rating, descriptors)

    return best_result


def lookup_cbfc(
    title: str,
    year: int | None = None,
    language: str | None = None,
    snapshot_path: str | Path | None = None,
) -> tuple[str | None, list[str]]:
    """Look up a CBFC India certificate and content descriptors offline.

    Args:
        title: Movie or title name.
        year: Optional release/certificate year (matches within +/- 1 year).
        language: Optional language hint (e.g. ``"ta"`` or ``"tamil"``).
        snapshot_path: Optional explicit path override for the snapshot file.

    Returns:
        ``(rating, descriptors)`` tuple, or ``(None, [])`` when unavailable.
    """
    norm_title = _normalize_title(title)
    if not norm_title:
        return (None, [])

    path = _resolve_snapshot_path(snapshot_path)
    if path is None:
        return (None, [])

    target_year = _extract_year(year)
    target_lang = _normalize_language(language)

    try:
        if path.suffix.lower() == ".json":
            return _lookup_json(path, norm_title, target_year, target_lang)
        return _lookup_sqlite(path, norm_title, target_year, target_lang)
    except Exception:
        return (None, [])


def _pick_csv_field(row: dict[str, str], keys: tuple[str, ...]) -> str:
    lowered = {k.strip().lower(): (v or "") for k, v in row.items() if k is not None}
    for key in keys:
        if key in lowered and lowered[key].strip():
            return lowered[key].strip()
    return ""


def import_cbfc_csv(csv_path: str | Path, db_path: str | Path) -> int:
    """Import a cbfc-watch CSV export into a SQLite snapshot database.

    Creates/updates the ``cbfc_certs`` table and replaces existing rows so the
    resulting database stays clean and deterministic. Returns the count of
    imported records.
    """
    src = Path(csv_path)
    dst = Path(db_path)
    if not src.is_file():
        raise FileNotFoundError(f"CSV file not found: {src}")

    dst.parent.mkdir(parents=True, exist_ok=True)

    rows_to_insert: list[tuple[str, str, Optional[int], str, str, str, str]] = []
    with src.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if not row:
                continue
            title = _pick_csv_field(row, ("title", "film_name", "movie_name", "name"))
            rating = _pick_csv_field(
                row, ("rating", "certificate", "cert", "cbfc_rating")
            )
            norm_title = _normalize_title(title)
            if not norm_title or not rating:
                continue

            year_raw = _pick_csv_field(
                row, ("year", "release_year", "cert_date", "date")
            )
            year = _extract_year(year_raw)
            language = _pick_csv_field(row, ("language", "lang"))
            norm_language = _normalize_language(language)
            desc_raw = _pick_csv_field(
                row,
                (
                    "descriptors",
                    "content_descriptors",
                    "warnings",
                    "reasons",
                    "notes",
                    "cuts",
                ),
            )
            descriptors = _parse_descriptors(desc_raw)
            rows_to_insert.append(
                (
                    title,
                    norm_title,
                    year,
                    language,
                    norm_language,
                    rating,
                    json.dumps(descriptors, ensure_ascii=False),
                )
            )

    conn = sqlite3.connect(str(dst))
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS cbfc_certs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                norm_title TEXT NOT NULL,
                year INTEGER,
                language TEXT,
                norm_language TEXT,
                rating TEXT NOT NULL,
                descriptors_json TEXT NOT NULL DEFAULT '[]'
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_cbfc_norm_title ON cbfc_certs (norm_title)"
        )
        conn.execute("DELETE FROM cbfc_certs")
        conn.executemany(
            """
            INSERT INTO cbfc_certs
                (title, norm_title, year, language, norm_language, rating, descriptors_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            rows_to_insert,
        )
        conn.commit()
    finally:
        conn.close()

    return len(rows_to_insert)
