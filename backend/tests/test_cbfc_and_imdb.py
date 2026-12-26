"""Focused offline tests for CBFC lookup and compact IMDb dataset sync."""

from __future__ import annotations

import gzip
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.cbfc_lookup import import_cbfc_csv, lookup_cbfc  # noqa: E402


def _load_sync_imdb_module():
    script_path = BACKEND_DIR / "scripts" / "sync_imdb_dataset.py"
    spec = importlib.util.spec_from_file_location("sync_imdb_dataset", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["sync_imdb_dataset"] = module
    spec.loader.exec_module(module)
    return module


def _write_tsv_gz(path: Path, lines: list[str]) -> Path:
    with gzip.open(path, "wt", encoding="utf-8", newline="") as handle:
        for line in lines:
            handle.write(line + "\n")
    return path


def test_lookup_cbfc_missing_file_returns_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    missing = tmp_path / "does_not_exist.db"
    monkeypatch.setenv("CBFC_SNAPSHOT_PATH", str(missing))
    assert lookup_cbfc("Vikram", year=2022, language="ta") == (None, [])


def test_lookup_cbfc_malformed_files_return_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    bad_db = tmp_path / "bad.db"
    bad_db.write_text("not a sqlite database", encoding="utf-8")
    monkeypatch.setenv("CBFC_SNAPSHOT_PATH", str(bad_db))
    assert lookup_cbfc("Vikram", year=2022, language="ta") == (None, [])

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{broken json", encoding="utf-8")
    monkeypatch.setenv("CBFC_SNAPSHOT_PATH", str(bad_json))
    assert lookup_cbfc("Vikram", year=2022, language="ta") == (None, [])


def test_import_cbfc_csv_and_tamil_first_lookup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    csv_path = tmp_path / "cbfc_watch.csv"
    csv_path.write_text(
        "\n".join(
            [
                "title,year,language,certificate,descriptors",
                'Master,2021,Hindi,UA,"Mild Violence"',
                'Master,2021,Tamil,UA,"Violence, Substance Abuse"',
                'Jailer,2023,Tamil,UA,"Action Violence"',
                'Asuran,2019,Tamil,A,"Strong Violence, Language"',
            ]
        ),
        encoding="utf-8",
    )
    db_path = tmp_path / "cbfc_snapshot.db"
    count = import_cbfc_csv(csv_path, db_path)
    assert count == 4

    monkeypatch.setenv("CBFC_SNAPSHOT_PATH", str(db_path))

    assert lookup_cbfc("Master", year=2021, language="ta") == (
        "UA",
        ["Violence", "Substance Abuse"],
    )
    assert lookup_cbfc("master!", year=2021, language="tamil") == (
        "UA",
        ["Violence", "Substance Abuse"],
    )
    assert lookup_cbfc("Master", year=2021) == (
        "UA",
        ["Violence", "Substance Abuse"],
    )

    assert lookup_cbfc("Master", year=2021, language="hi") == (
        "UA",
        ["Mild Violence"],
    )

    assert lookup_cbfc("Jailer", year=2024, language="ta") == ("UA", ["Action Violence"])
    assert lookup_cbfc("Jailer", year=2022, language="ta") == ("UA", ["Action Violence"])
    assert lookup_cbfc("Jailer", year=2025, language="ta") == (None, [])


def test_lookup_cbfc_json_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    json_path = tmp_path / "cbfc_snapshot.json"
    json_path.write_text(
        json.dumps(
            [
                {
                    "title": "Kaithi",
                    "year": 2019,
                    "language": "Tamil",
                    "rating": "UA",
                    "descriptors": ["Violence", "Threat"],
                }
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("CBFC_SNAPSHOT_PATH", str(json_path))
    assert lookup_cbfc("kaithi", year=2019, language="ta") == ("UA", ["Violence", "Threat"])


def test_sync_imdb_dry_run_is_safe(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    mod = _load_sync_imdb_module()
    out_db = tmp_path / "imdb_compact.db"
    rc = mod.main(["--only", "ratings,titles", "--min-year", "2020", "--output", str(out_db)])
    assert rc == 0
    assert not out_db.exists()
    captured = capsys.readouterr().out
    assert "[DRY-RUN]" in captured


def test_sync_imdb_builds_compact_db_with_min_year(tmp_path: Path):
    mod = _load_sync_imdb_module()
    titles_gz = _write_tsv_gz(
        tmp_path / "title.basics.tsv.gz",
        [
            "tconst\ttitleType\tprimaryTitle\toriginalTitle\tisAdult\tstartYear\tendYear\truntimeMinutes\tgenres",
            "tt0001\tmovie\tClassic Film\tClassic Film\t0\t1995\t\\N\t120\tDrama",
            "tt0002\tmovie\tVikram\tVikram\t0\t2022\t\\N\t175\tAction,Thriller",
            "tt0003\tmovie\tMaharaja\tMaharaja\t0\t2024\t\\N\t141\tCrime,Drama",
        ],
    )
    ratings_gz = _write_tsv_gz(
        tmp_path / "title.ratings.tsv.gz",
        [
            "tconst\taverageRating\tnumVotes",
            "tt0001\t8.1\t50000",
            "tt0002\t8.3\t75000",
            "tt0003\t8.5\t60000",
        ],
    )
    out_db = tmp_path / "imdb_compact.db"

    rc = mod.main(
        [
            "--only",
            "ratings,titles",
            "--min-year",
            "2020",
            "--ratings-file",
            str(ratings_gz),
            "--titles-file",
            str(titles_gz),
            "--output",
            str(out_db),
            "--execute",
        ]
    )
    assert rc == 0
    assert out_db.is_file()

    conn = sqlite3.connect(str(out_db))
    try:
        titles = conn.execute("SELECT tconst, primary_title, start_year FROM title_basics ORDER BY tconst").fetchall()
        ratings = conn.execute("SELECT tconst, average_rating, num_votes FROM title_ratings ORDER BY tconst").fetchall()
    finally:
        conn.close()

    assert titles == [("tt0002", "Vikram", 2022), ("tt0003", "Maharaja", 2024)]
    assert ratings == [("tt0002", 8.3, 75000), ("tt0003", 8.5, 60000)]


def test_sync_imdb_respects_only_ratings_and_only_titles(tmp_path: Path):
    mod = _load_sync_imdb_module()
    titles_gz = _write_tsv_gz(
        tmp_path / "title.basics.tsv.gz",
        [
            "tconst\ttitleType\tprimaryTitle\toriginalTitle\tisAdult\tstartYear\tendYear\truntimeMinutes\tgenres",
            "tt0010\tmovie\tOld Movie\tOld Movie\t0\t2001\t\\N\t100\tDrama",
            "tt0011\tmovie\tNew Movie\tNew Movie\t0\t2023\t\\N\t110\tAction",
        ],
    )
    ratings_gz = _write_tsv_gz(
        tmp_path / "title.ratings.tsv.gz",
        [
            "tconst\taverageRating\tnumVotes",
            "tt0010\t7.0\t1000",
            "tt0011\t7.8\t2000",
        ],
    )

    ratings_only_db = tmp_path / "ratings_only.db"
    assert (
        mod.main(
            [
                "--only",
                "ratings",
                "--ratings-file",
                str(ratings_gz),
                "--output",
                str(ratings_only_db),
                "--execute",
            ]
        )
        == 0
    )
    conn = sqlite3.connect(str(ratings_only_db))
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert "title_ratings" in tables
        assert "title_basics" not in tables
        assert conn.execute("SELECT COUNT(*) FROM title_ratings").fetchone()[0] == 2
    finally:
        conn.close()

    titles_only_db = tmp_path / "titles_only.db"
    assert (
        mod.main(
            [
                "--only",
                "titles",
                "--min-year",
                "2020",
                "--titles-file",
                str(titles_gz),
                "--output",
                str(titles_only_db),
                "--execute",
            ]
        )
        == 0
    )
    conn = sqlite3.connect(str(titles_only_db))
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert "title_basics" in tables
        assert "title_ratings" not in tables
        assert conn.execute("SELECT tconst FROM title_basics").fetchall() == [("tt0011",)]
    finally:
        conn.close()
