#!/usr/bin/env python3
"""Build a trimmed, compact IMDb SQLite snapshot from official IMDb TSV datasets.

This script is **dry-run safe by default**: pass ``--execute`` to download
datasets, write the SQLite database, or run any Telegram channel action.

Official dataset URLs (used only when ``--execute`` is set and local files are
not supplied):
  - https://datasets.imdbws.com/title.ratings.tsv.gz
  - https://datasets.imdbws.com/title.basics.tsv.gz

Optional Telegram backup/restore flags (never invoked automatically; they reuse
the existing Telethon session in ``backend/sessions/`` only when explicitly run
with ``--execute``):
  - ``--create-private-channel``
  - ``--upload-channel <id>``
  - ``--download-channel <id>``

Security note: this script never prints session strings, API hashes, tokens, or
phone numbers.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import gzip
import os
import re
import sqlite3
import sys
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional, TextIO

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT_PATH = BACKEND_DIR / "data" / "imdb_compact.db"
DEFAULT_SESSION_PATH = BACKEND_DIR / "sessions" / "tg_suite_user_session"

IMDB_RATINGS_URL = "https://datasets.imdbws.com/title.ratings.tsv.gz"
IMDB_TITLES_URL = "https://datasets.imdbws.com/title.basics.tsv.gz"

VALID_SECTIONS = ("ratings", "titles")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _normalize_title(title: str | None) -> str:
    if not title:
        return ""
    return _NON_ALNUM_RE.sub(" ", str(title).lower()).strip()


def _parse_int(value: str | None) -> Optional[int]:
    if value is None:
        return None
    text = value.strip()
    if not text or text == r"\N":
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _parse_float(value: str | None) -> Optional[float]:
    if value is None:
        return None
    text = value.strip()
    if not text or text == r"\N":
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _parse_only(raw: str) -> set[str]:
    selected: set[str] = set()
    for part in raw.split(","):
        item = part.strip().lower()
        if not item:
            continue
        if item not in VALID_SECTIONS:
            raise ValueError(
                f"Invalid --only value '{item}'. Expected comma-separated subset of: {', '.join(VALID_SECTIONS)}"
            )
        selected.add(item)
    if not selected:
        raise ValueError("--only must include at least one of: ratings, titles")
    return selected


def _open_tsv(path: Path) -> TextIO:
    if path.suffix.lower() == ".gz":
        return gzip.open(path, "rt", encoding="utf-8", errors="replace", newline="")
    return path.open("r", encoding="utf-8", errors="replace", newline="")


def _download_file(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "TG_TOOL-sync-imdb-dataset/1.0"},
    )
    with urllib.request.urlopen(req, timeout=120) as resp, tmp_path.open("wb") as out:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
    os.replace(tmp_path, dest)
    return dest


def build_compact_db(
    output_path: str | Path,
    only: Iterable[str] = ("ratings", "titles"),
    min_year: Optional[int] = None,
    ratings_path: Optional[str | Path] = None,
    titles_path: Optional[str | Path] = None,
) -> dict[str, int]:
    """Build a compact IMDb SQLite DB from local TSV/TSV.GZ files.

    Writes to a temporary file next to ``output_path`` and atomically replaces
    ``output_path`` on success.
    """
    sections = _parse_only(",".join(only)) if not isinstance(only, str) else _parse_only(only)
    dst = Path(output_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    include_ratings = "ratings" in sections
    include_titles = "titles" in sections

    if include_titles and titles_path is None:
        raise ValueError("titles_path is required when 'titles' is selected")
    if include_ratings and ratings_path is None:
        raise ValueError("ratings_path is required when 'ratings' is selected")

    fd, tmp_name = tempfile.mkstemp(prefix=".imdb_compact_", suffix=".db", dir=str(dst.parent))
    os.close(fd)
    tmp_db = Path(tmp_name)

    titles_count = 0
    ratings_count = 0
    kept_tconsts: Optional[set[str]] = None

    try:
        conn = sqlite3.connect(str(tmp_db))
        try:
            conn.execute("PRAGMA journal_mode = OFF")
            conn.execute("PRAGMA synchronous = OFF")
            conn.execute(
                """
                CREATE TABLE dataset_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )

            if include_titles and titles_path is not None:
                conn.execute(
                    """
                    CREATE TABLE title_basics (
                        tconst TEXT PRIMARY KEY,
                        title_type TEXT,
                        primary_title TEXT,
                        original_title TEXT,
                        norm_title TEXT,
                        start_year INTEGER,
                        runtime_minutes INTEGER,
                        genres TEXT
                    )
                    """
                )
                kept_tconsts = set() if include_ratings else None
                batch: list[tuple] = []
                with _open_tsv(Path(titles_path)) as handle:
                    reader = csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
                    for row in reader:
                        tconst = (row.get("tconst") or "").strip()
                        if not tconst:
                            continue
                        start_year = _parse_int(row.get("startYear"))
                        if min_year is not None and (start_year is None or start_year < min_year):
                            continue
                        primary_title = (row.get("primaryTitle") or "").strip()
                        original_title = (row.get("originalTitle") or "").strip()
                        title_type = (row.get("titleType") or "").strip()
                        runtime = _parse_int(row.get("runtimeMinutes"))
                        genres = (row.get("genres") or "").strip()
                        if genres == r"\N":
                            genres = ""
                        batch.append(
                            (
                                tconst,
                                title_type,
                                primary_title,
                                original_title,
                                _normalize_title(primary_title or original_title),
                                start_year,
                                runtime,
                                genres,
                            )
                        )
                        if kept_tconsts is not None:
                            kept_tconsts.add(tconst)
                        titles_count += 1
                        if len(batch) >= 5000:
                            conn.executemany(
                                """
                                INSERT OR REPLACE INTO title_basics
                                    (tconst, title_type, primary_title, original_title,
                                     norm_title, start_year, runtime_minutes, genres)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                batch,
                            )
                            batch.clear()
                if batch:
                    conn.executemany(
                        """
                        INSERT OR REPLACE INTO title_basics
                            (tconst, title_type, primary_title, original_title,
                             norm_title, start_year, runtime_minutes, genres)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        batch,
                    )
                conn.execute(
                    "CREATE INDEX idx_title_basics_norm_title ON title_basics (norm_title)"
                )
                conn.execute(
                    "CREATE INDEX idx_title_basics_year ON title_basics (start_year)"
                )

            if include_ratings and ratings_path is not None:
                conn.execute(
                    """
                    CREATE TABLE title_ratings (
                        tconst TEXT PRIMARY KEY,
                        average_rating REAL NOT NULL,
                        num_votes INTEGER NOT NULL
                    )
                    """
                )
                batch = []
                with _open_tsv(Path(ratings_path)) as handle:
                    reader = csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
                    for row in reader:
                        tconst = (row.get("tconst") or "").strip()
                        if not tconst:
                            continue
                        if kept_tconsts is not None and tconst not in kept_tconsts:
                            continue
                        avg_rating = _parse_float(row.get("averageRating"))
                        num_votes = _parse_int(row.get("numVotes"))
                        if avg_rating is None or num_votes is None:
                            continue
                        batch.append((tconst, avg_rating, num_votes))
                        ratings_count += 1
                        if len(batch) >= 5000:
                            conn.executemany(
                                """
                                INSERT OR REPLACE INTO title_ratings
                                    (tconst, average_rating, num_votes)
                                VALUES (?, ?, ?)
                                """,
                                batch,
                            )
                            batch.clear()
                if batch:
                    conn.executemany(
                        """
                        INSERT OR REPLACE INTO title_ratings
                            (tconst, average_rating, num_votes)
                        VALUES (?, ?, ?)
                        """,
                        batch,
                    )

            meta_rows = [
                ("generated_at", datetime.now(timezone.utc).isoformat()),
                ("sections", ",".join(sorted(sections))),
                ("min_year", "" if min_year is None else str(min_year)),
                ("titles_count", str(titles_count)),
                ("ratings_count", str(ratings_count)),
            ]
            conn.executemany(
                "INSERT INTO dataset_meta (key, value) VALUES (?, ?)",
                meta_rows,
            )
            conn.commit()
        finally:
            conn.close()

        os.replace(tmp_db, dst)
        return {"titles": titles_count, "ratings": ratings_count}
    except Exception:
        if tmp_db.exists():
            try:
                tmp_db.unlink()
            except OSError:
                pass
        raise


def _load_telegram_credentials() -> tuple[int, str]:
    api_id_raw = os.getenv("TG_API_ID") or os.getenv("API_ID") or ""
    api_hash = os.getenv("TG_API_HASH") or os.getenv("API_HASH") or ""
    if not api_id_raw or not api_hash:
        raise RuntimeError(
            "Telegram API credentials missing in environment (set TG_API_ID and TG_API_HASH)."
        )
    return int(api_id_raw), api_hash


async def _run_telegram_action(args: argparse.Namespace) -> None:
    """Optional Telegram channel actions (never called unless explicitly requested with --execute)."""
    from telethon import TelegramClient
    from telethon.tl.functions.channels import CreateChannelRequest

    session_file = Path(args.session)
    expected_sqlite = Path(f"{session_file}.session")
    if not expected_sqlite.is_file():
        raise FileNotFoundError(f"Telethon session file not found: {expected_sqlite}")

    api_id, api_hash = _load_telegram_credentials()
    client = TelegramClient(str(session_file), api_id, api_hash)
    await client.connect()
    try:
        if not await client.is_user_authorized():
            raise RuntimeError("Telethon session is not authorized. Log in first.")

        if args.create_private_channel:
            result = await client(
                CreateChannelRequest(
                    title=args.channel_title,
                    about="Private backup channel for compact IMDb SQLite snapshots.",
                    megagroup=False,
                )
            )
            channel = result.chats[0]
            print(f"Created private channel with id: {channel.id}")

        if args.upload_channel is not None:
            output_path = Path(args.output)
            if not output_path.is_file():
                raise FileNotFoundError(f"Snapshot file not found for upload: {output_path}")
            entity = await client.get_entity(args.upload_channel)
            await client.send_file(
                entity,
                str(output_path),
                caption=f"IMDb compact snapshot ({output_path.name})",
                force_document=True,
            )
            print(f"Uploaded {output_path.name} to channel {args.upload_channel}")

        if args.download_channel is not None:
            output_path = Path(args.output)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            entity = await client.get_entity(args.download_channel)
            target_msg = None
            async for msg in client.iter_messages(entity, limit=20):
                if msg.document and msg.file and (msg.file.name or "").endswith(".db"):
                    target_msg = msg
                    break
            if target_msg is None:
                raise RuntimeError(
                    f"No .db snapshot document found in recent messages of channel {args.download_channel}"
                )
            tmp_path = output_path.with_suffix(output_path.suffix + ".part")
            await client.download_media(target_msg, file=str(tmp_path))
            os.replace(tmp_path, output_path)
            print(f"Downloaded snapshot from channel {args.download_channel} to {output_path}")
    finally:
        await client.disconnect()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build a trimmed IMDb SQLite snapshot (dry-run by default; pass --execute to run)."
    )
    parser.add_argument(
        "--only",
        default="ratings,titles",
        help="Comma-separated dataset sections to include: ratings,titles (default: ratings,titles).",
    )
    parser.add_argument(
        "--min-year",
        type=int,
        default=None,
        help="Optional minimum startYear for title_basics (and matching title_ratings when titles is included).",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT_PATH),
        help=f"Output SQLite DB path (default: {DEFAULT_OUTPUT_PATH}).",
    )
    parser.add_argument(
        "--ratings-file",
        default=None,
        help="Optional local path to title.ratings.tsv or title.ratings.tsv.gz.",
    )
    parser.add_argument(
        "--titles-file",
        default=None,
        help="Optional local path to title.basics.tsv or title.basics.tsv.gz.",
    )
    parser.add_argument(
        "--source-dir",
        default=str(BACKEND_DIR / "data" / "imdb_raw"),
        help="Directory to cache downloaded IMDb .tsv.gz files when --execute is set.",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Actually download/build/perform requested Telegram actions. Without this flag, only prints a dry-run plan.",
    )
    parser.add_argument(
        "--create-private-channel",
        action="store_true",
        help="Create a private Telegram channel for snapshot backups (requires --execute).",
    )
    parser.add_argument(
        "--channel-title",
        default="TG_TOOL IMDb Compact",
        help="Title used with --create-private-channel.",
    )
    parser.add_argument(
        "--upload-channel",
        type=int,
        default=None,
        help="Upload the output SQLite snapshot to this Telegram channel ID (requires --execute).",
    )
    parser.add_argument(
        "--download-channel",
        type=int,
        default=None,
        help="Download the latest .db snapshot from this Telegram channel ID (requires --execute).",
    )
    parser.add_argument(
        "--session",
        default=str(DEFAULT_SESSION_PATH),
        help=f"Telethon session path without .session suffix (default: {DEFAULT_SESSION_PATH}).",
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    sections = _parse_only(args.only)

    has_tg_action = bool(
        args.create_private_channel
        or args.upload_channel is not None
        or args.download_channel is not None
    )
    should_build = args.download_channel is None

    if not args.execute:
        print("[DRY-RUN] No downloads, database writes, or Telegram actions were performed.")
        print(f"  sections : {','.join(sorted(sections))}")
        print(f"  min_year : {args.min_year if args.min_year is not None else 'none'}")
        print(f"  output   : {args.output}")
        if should_build:
            if "ratings" in sections:
                print(f"  ratings  : {args.ratings_file or IMDB_RATINGS_URL}")
            if "titles" in sections:
                print(f"  titles   : {args.titles_file or IMDB_TITLES_URL}")
        if has_tg_action:
            print(f"  session  : {args.session}.session")
            if args.create_private_channel:
                print(f"  telegram : create private channel '{args.channel_title}'")
            if args.upload_channel is not None:
                print(f"  telegram : upload to channel {args.upload_channel}")
            if args.download_channel is not None:
                print(f"  telegram : download from channel {args.download_channel}")
        print("Re-run with --execute to perform these actions.")
        return 0

    if args.download_channel is not None:
        asyncio.run(_run_telegram_action(args))
        return 0

    source_dir = Path(args.source_dir)
    ratings_path = Path(args.ratings_file) if args.ratings_file else None
    titles_path = Path(args.titles_file) if args.titles_file else None

    if "ratings" in sections and ratings_path is None:
        ratings_path = _download_file(IMDB_RATINGS_URL, source_dir / "title.ratings.tsv.gz")
    if "titles" in sections and titles_path is None:
        titles_path = _download_file(IMDB_TITLES_URL, source_dir / "title.basics.tsv.gz")

    counts = build_compact_db(
        output_path=args.output,
        only=sections,
        min_year=args.min_year,
        ratings_path=ratings_path,
        titles_path=titles_path,
    )
    print(
        f"Built {args.output} (titles={counts['titles']}, ratings={counts['ratings']})"
    )

    if has_tg_action:
        asyncio.run(_run_telegram_action(args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
