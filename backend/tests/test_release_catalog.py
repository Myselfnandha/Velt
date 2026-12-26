"""Focused unit & API tests for TPot.G Release Tracker backend."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import release_catalog as rc_mod
from app.services.release_catalog import (
    IMAGE_CACHE_TTL_SECS,
    IMAGE_MAX_BYTES,
    ReleaseCatalogService,
    ReleaseItem,
    VALID_WINDOWS,
    WatchlistCreateRequest,
    compute_effective_release_date,
    compute_window_dates,
    get_window_ttl,
    normalize_cbfc_cert,
    normalize_mdblist_ratings,
    normalize_omdb_ratings,
    parse_cbfc_from_movie_release_dates,
    parse_cbfc_from_tv_content_ratings,
    parse_discrete_dates_from_movie_release_dates,
    parse_ott_providers,
    validate_image_url,
)


def _mock_client_factory(handler: Callable[[httpx.Request], httpx.Response]):
    def _factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    return _factory


def _sample_movie_detail(
    tmdb_id: int = 101,
    title: str = "Vikram",
    cert: str = "U/A 16+",
    digital_date: str = "2026-12-20T00:00:00.000Z",
    ott_providers: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    wp_in: dict[str, Any] = {}
    if ott_providers:
        wp_in["flatrate"] = ott_providers
    return {
        "id": tmdb_id,
        "imdb_id": "tt9179430",
        "title": title,
        "release_date": "2026-12-18",
        "runtime": 175,
        "original_language": "ta",
        "overview": "Action thriller.",
        "poster_path": "/poster.jpg",
        "backdrop_path": "/backdrop.jpg",
        "vote_average": 8.3,
        "genres": [{"id": 28, "name": "Action"}],
        "credits": {
            "cast": [
                {"name": "Kamal Haasan", "character": "Vikram", "profile_path": "/kh.jpg"},
            ]
        },
        "release_dates": {
            "results": [
                {
                    "iso_3166_1": "IN",
                    "release_dates": [
                        {
                            "type": 3,
                            "certification": cert,
                            "release_date": "2026-12-18T00:00:00.000Z",
                            "descriptors": ["Violence", "Strong Language"],
                        },
                        {
                            "type": 4,
                            "certification": cert,
                            "release_date": digital_date,
                        },
                    ],
                }
            ]
        },
        "watch/providers": {"results": {"IN": wp_in}},
        "external_ids": {"imdb_id": "tt9179430"},
    }


def _sample_tv_detail(tmdb_id: int = 202, name: str = "Suzhal") -> dict[str, Any]:
    return {
        "id": tmdb_id,
        "name": name,
        "first_air_date": "2026-12-19",
        "episode_run_time": [45],
        "number_of_seasons": 2,
        "number_of_episodes": 16,
        "original_language": "ta",
        "overview": "Crime drama.",
        "poster_path": "/tv_poster.jpg",
        "backdrop_path": "/tv_backdrop.jpg",
        "vote_average": 8.1,
        "genres": [{"id": 18, "name": "Drama"}],
        "credits": {"cast": [{"name": "Kathir", "character": "Sakkarai", "profile_path": None}]},
        "content_ratings": {
            "results": [{"iso_3166_1": "IN", "rating": "U/A 13+", "descriptors": ["Suspense"]}]
        },
        "watch/providers": {
            "results": {
                "IN": {
                    "flatrate": [{"provider_name": "Amazon Prime Video", "logo_path": "/prime.png"}],
                    "rent": [{"provider_name": "Apple TV", "logo_path": "/apple.png"}],
                }
            }
        },
        "external_ids": {"imdb_id": "tt2085059"},
    }


# date windows and cache ttls drive whether we re-hit upstream apis
class TestWindowAndTtl:
    def test_all_seven_windows_compute_valid_ranges(self):
        ref = date(2026, 12, 23)
        expected = {
            "today": (date(2026, 12, 23), date(2026, 12, 23)),
            "this_week": (date(2026, 12, 21), date(2026, 12, 27)),
            "upcoming": (date(2026, 12, 24), date(2026, 12, 23) + timedelta(days=60)),
            "this_month": (date(2026, 12, 1), date(2026, 12, 31)),
            "last_month": (date(2026, 11, 1), date(2026, 11, 30)),
            "last_6_months": (date(2026, 12, 23) - timedelta(days=183), date(2026, 12, 23)),
            "last_year": (date(2026, 12, 23) - timedelta(days=365), date(2026, 12, 23)),
        }
        assert set(VALID_WINDOWS) == set(expected.keys())
        for w, (exp_start, exp_end) in expected.items():
            start, end = compute_window_dates(w, ref_date=ref)
            assert (start, end) == (exp_start, exp_end)
            assert start <= end

    def test_invalid_window_raises(self):
        with pytest.raises(ValueError):
            compute_window_dates("invalid_window")

    def test_window_ttl_values(self):
        for short_w in ("today", "this_week", "upcoming"):
            assert get_window_ttl(short_w) == 12 * 3600
        for long_w in ("this_month", "last_month", "last_6_months", "last_year"):
            assert get_window_ttl(long_w) == 7 * 24 * 3600


# cbfc cert strings are messy in the wild; guard the regex edge cases
class TestCbfcParsing:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("U/A 7+", "U/A 7+"),
            ("U/A 13+", "U/A 13+"),
            ("U/A 16+", "U/A 16+"),
            ("U/A13+", "U/A 13+"),
            ("UA 16+", "U/A 16+"),
            ("UA", "UA"),
            ("U", "U"),
            ("A", "A"),
            ("S", "S"),
        ],
    )
    def test_normalize_all_indian_cbfc_certs(self, raw: str, expected: str):
        assert normalize_cbfc_cert(raw) == expected

    def test_movie_release_dates_cbfc_and_digital_date(self):
        payload = _sample_movie_detail(cert="U/A 16+", digital_date="2026-12-25T00:00:00.000Z")["release_dates"]
        cert, descs, digital = parse_cbfc_from_movie_release_dates(payload, region="IN")
        assert cert == "U/A 16+"
        assert descs == ["Violence", "Strong Language"]
        assert digital == "2026-12-25"

    def test_tv_content_ratings_cbfc(self):
        payload = _sample_tv_detail()["content_ratings"]
        cert, descs = parse_cbfc_from_tv_content_ratings(payload, region="IN")
        assert cert == "U/A 13+"
        assert descs == ["Suspense"]

    def test_ott_providers_parsing(self):
        payload = _sample_tv_detail()["watch/providers"]
        providers = parse_ott_providers(payload, region="IN")
        assert len(providers) == 2
        assert providers[0].name == "Amazon Prime Video"
        assert providers[0].kind == "flatrate"
        assert providers[0].logo_url == "https://image.tmdb.org/t/p/w92/prime.png"
        assert providers[1].kind == "rent"
        assert parse_ott_providers(payload, region="US") == []


# ratings come from mixed scales, so normalize before merging into catalog rows
class TestMdblistRatings:
    def test_normalize_full_mdblist_payload(self):
        payload = {
            "response": True,
            "ratings": [
                {"source": "imdb", "value": 8.3, "score": 83, "votes": 125000},
                {"source": "tomatoes", "score": 88},
                {"source": "tomatoesaudience", "score": 91},
                {"source": "metacritic", "score": 74},
                {"source": "letterboxd", "value": 4.1},
                {"source": "trakt", "score": 82},
                {"source": "tmdb", "value": 8.2},
            ],
        }
        ratings = normalize_mdblist_ratings(payload, tmdb_score=7.9)
        assert ratings.imdb == 8.3
        assert ratings.imdb_votes == 125000
        assert ratings.rt_critics == 88
        assert ratings.rt_audience == 91
        assert ratings.metacritic == 74
        assert ratings.letterboxd == 4.1
        assert ratings.trakt == 82
        assert ratings.tmdb == 8.2

    def test_missing_mdblist_falls_back_to_tmdb(self):
        ratings = normalize_mdblist_ratings(None, tmdb_score=7.46)
        assert ratings.tmdb == 7.5
        assert ratings.imdb is None
        assert ratings.rt_critics is None


@pytest.mark.asyncio
async def test_missing_tmdb_key_returns_unconfigured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("TMDB_API_KEY", raising=False)
    monkeypatch.delenv("OMDB_API_KEY", raising=False)
    monkeypatch.delenv("MDBLIST_API_KEY", raising=False)
    monkeypatch.setattr(rc_mod.cfg, "TMDB_API_KEY", "")
    monkeypatch.setattr(rc_mod.cfg, "OMDB_API_KEY", "")
    monkeypatch.setattr(rc_mod.cfg, "MDBLIST_API_KEY", "")

    def unreachable_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline in unit test", request=request)

    svc = ReleaseCatalogService(
        db_path=tmp_path / "suite.db",
        client_factory=_mock_client_factory(unreachable_handler),
    )
    resp = await svc.list_releases(window="this_week")
    assert resp.configured is False
    assert resp.items == []
    assert resp.attribution.tmdb
    assert resp.attribution.justwatch


@pytest.mark.asyncio
async def test_list_releases_all_windows_and_mdblist_429_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("TMDB_API_KEY", "fake-tmdb")
    monkeypatch.setenv("MDBLIST_API_KEY", "fake-mdb")

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.mdblist.com" in url:
            return httpx.Response(429, json={"error": "rate limited"})
        if "/discover/movie" in url:
            return httpx.Response(
                200,
                json={"total_results": 1, "results": [{"id": 101, "title": "Vikram", "release_date": "2026-12-18", "vote_average": 8.3}]},
            )
        if "/discover/tv" in url:
            return httpx.Response(
                200,
                json={"total_results": 1, "results": [{"id": 202, "name": "Suzhal", "first_air_date": "2026-12-19", "vote_average": 8.1}]},
            )
        if "/movie/101" in url:
            return httpx.Response(200, json=_sample_movie_detail(101))
        if "/tv/202" in url:
            return httpx.Response(200, json=_sample_tv_detail(202))
        return httpx.Response(404)

    svc = ReleaseCatalogService(
        db_path=tmp_path / "suite.db",
        client_factory=_mock_client_factory(handler),
    )

    for window in VALID_WINDOWS:
        resp = await svc.list_releases(window=window, media_type="all", lang="all", region="IN")
        assert resp.configured is True
        assert resp.window == window
        assert len(resp.items) == 2
        movie = next(i for i in resp.items if i.media_type == "movie")
        series = next(i for i in resp.items if i.media_type == "series")
        assert movie.cbfc_cert == "U/A 16+"
        assert movie.is_on_ott is False
        assert movie.ratings.tmdb == 8.3
        assert movie.ratings.imdb is None
        assert series.cbfc_cert == "U/A 13+"
        assert series.is_on_ott is True

    filtered = await svc.list_releases(window="this_week", not_on_ott=True)
    assert [i.tmdb_id for i in filtered.items] == [101]


@pytest.mark.asyncio
async def test_watchlist_crud_and_ott_transition(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TMDB_API_KEY", "fake-tmdb")
    ott_available = False

    def handler(request: httpx.Request) -> httpx.Response:
        if "/movie/555/watch/providers" in str(request.url):
            if ott_available:
                return httpx.Response(
                    200,
                    json={
                        "results": {
                            "IN": {
                                "flatrate": [
                                    {"provider_name": "Netflix", "logo_path": "/netflix.png"}
                                ]
                            }
                        }
                    },
                )
            return httpx.Response(200, json={"results": {"IN": {}}})
        return httpx.Response(404)

    svc = ReleaseCatalogService(
        db_path=tmp_path / "suite.db",
        client_factory=_mock_client_factory(handler),
    )

    created = await svc.add_to_watchlist(
        WatchlistCreateRequest(
            media_type="movie",
            tmdb_id=555,
            title="Test Movie",
            year=2026,
            imdb_id="tt1234567",
            target_region="IN",
            auto_notify=True,
        )
    )
    assert created.status == "watching_ott"
    assert created.is_on_ott is False

    items = await svc.list_watchlist()
    assert len(items) == 1
    assert items[0].id == created.id

    checked, newly = await svc.refresh_watchlist()
    assert checked == 1
    assert newly == []

    ott_available = True
    checked, newly = await svc.refresh_watchlist()
    assert checked == 1
    assert len(newly) == 1
    assert newly[0].is_on_ott is True
    assert newly[0].status == "released_ott"
    assert newly[0].ott_providers[0].name == "Netflix"

    checked, newly = await svc.refresh_watchlist()
    assert checked == 1
    assert newly == []

    assert await svc.remove_from_watchlist(created.id) is True
    assert await svc.remove_from_watchlist(created.id) is False
    assert await svc.list_watchlist() == []


def test_releases_routes_smoke(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("TMDB_API_KEY", raising=False)
    monkeypatch.delenv("OMDB_API_KEY", raising=False)
    monkeypatch.delenv("MDBLIST_API_KEY", raising=False)
    monkeypatch.setattr(rc_mod.cfg, "TMDB_API_KEY", "")
    monkeypatch.setattr(rc_mod.cfg, "OMDB_API_KEY", "")
    monkeypatch.setattr(rc_mod.cfg, "MDBLIST_API_KEY", "")
    monkeypatch.setattr(rc_mod.release_catalog_service, "_explicit_db_path", tmp_path / "api_suite.db")

    def unreachable_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline in unit test", request=request)

    monkeypatch.setattr(rc_mod.release_catalog_service, "_client_factory", _mock_client_factory(unreachable_handler))

    with TestClient(app) as client:
        res = client.get("/api/releases?window=this_week&type=all&lang=all&region=IN&not_on_ott=false&page=1")
        assert res.status_code == 200
        data = res.json()
        assert data["configured"] is False
        assert data["window"] == "this_week"
        assert data["items"] == []

        wl_res = client.get("/api/releases/watchlist")
        assert wl_res.status_code == 200
        assert wl_res.json() == {"items": []}

        add_res = client.post(
            "/api/releases/watchlist",
            json={
                "media_type": "movie",
                "tmdb_id": 777,
                "title": "API Movie",
                "year": 2026,
                "target_region": "IN",
                "auto_notify": True,
            },
        )
        assert add_res.status_code == 200
        item_id = add_res.json()["item"]["id"]

        del_res = client.delete(f"/api/releases/watchlist/{item_id}")
        assert del_res.status_code == 200
        assert del_res.json() == {"ok": True}

        det_res = client.get("/api/releases/movie/777?region=IN")
        assert det_res.status_code == 503


def _sample_tvmaze_show(show_id: int = 82, name: str = "Severance") -> dict[str, Any]:
    return {
        "id": show_id,
        "name": name,
        "language": "English",
        "genres": ["Drama", "Thriller"],
        "premiered": "2026-12-20",
        "runtime": 50,
        "averageRuntime": 50,
        "rating": {"average": 8.7},
        "externals": {"imdb": "tt11280740"},
        "image": {
            "medium": "https://static.tvmaze.com/uploads/images/medium_portrait/1/1.jpg",
            "original": "https://static.tvmaze.com/uploads/images/original_untouched/1/1.jpg",
        },
        "summary": "<p>Employees undergo a <b>surgical</b> memory procedure.</p>",
        "_embedded": {
            "cast": [
                {
                    "person": {
                        "name": "Adam Scott",
                        "image": {"medium": "https://static.tvmaze.com/uploads/images/medium_portrait/2/2.jpg"},
                    },
                    "character": {"name": "Mark Scout"},
                }
            ]
        },
    }


def _sample_omdb_payload() -> dict[str, Any]:
    return {
        "Response": "True",
        "Title": "Severance",
        "Rated": "TV-MA",
        "Runtime": "50 min",
        "Actors": "Adam Scott, Britt Lower",
        "Plot": "Mark leads a team of office workers.",
        "Poster": "https://m.media-amazon.com/images/poster.jpg",
        "imdbID": "tt11280740",
        "imdbRating": "8.7",
        "imdbVotes": "210,500",
        "Metascore": "83",
        "Ratings": [
            {"Source": "Internet Movie Database", "Value": "8.7/10"},
            {"Source": "Rotten Tomatoes", "Value": "97%"},
            {"Source": "Metacritic", "Value": "83/100"},
        ],
    }


def test_normalize_omdb_ratings():
    ratings = normalize_omdb_ratings(_sample_omdb_payload())
    assert ratings.imdb == 8.7
    assert ratings.imdb_votes == 210500
    assert ratings.rt_critics == 97
    assert ratings.metacritic == 83


@pytest.mark.asyncio
async def test_missing_tmdb_key_falls_back_to_tvmaze_zero_keys(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.delenv("TMDB_API_KEY", raising=False)
    monkeypatch.delenv("OMDB_API_KEY", raising=False)
    monkeypatch.delenv("MDBLIST_API_KEY", raising=False)
    monkeypatch.setattr(rc_mod.cfg, "TMDB_API_KEY", "")
    monkeypatch.setattr(rc_mod.cfg, "OMDB_API_KEY", "")
    monkeypatch.setattr(rc_mod.cfg, "MDBLIST_API_KEY", "")

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.tvmaze.com/schedule" in url:
            return httpx.Response(200, json=[{"airdate": "2026-12-23", "show": _sample_tvmaze_show(82)}])
        if "api.tvmaze.com/shows/82/episodes" in url:
            return httpx.Response(
                200,
                json=[
                    {"id": 1, "season": 1},
                    {"id": 2, "season": 1},
                    {"id": 3, "season": 2},
                ],
            )
        if "api.tvmaze.com/shows/82" in url:
            return httpx.Response(200, json=_sample_tvmaze_show(82))
        return httpx.Response(404)

    svc = ReleaseCatalogService(
        db_path=tmp_path / "suite.db",
        client_factory=_mock_client_factory(handler),
    )

    resp = await svc.list_releases(window="today", media_type="series", lang="all", region="IN")
    assert resp.configured is True
    assert len(resp.items) == 1
    item = resp.items[0]
    assert item.title == "Severance"
    assert item.imdb_id == "tt11280740"
    assert item.runtime_mins == 50
    assert item.seasons_count == 2
    assert item.episodes_count == 3
    assert item.original_language == "en"
    assert item.genres == ["Drama", "Thriller"]
    assert item.overview == "Employees undergo a surgical memory procedure."
    assert item.cast[0].name == "Adam Scott"
    assert item.cast[0].character == "Mark Scout"
    assert item.ratings.tmdb == 8.7
    assert "TVmaze" in resp.attribution.tmdb


@pytest.mark.asyncio
async def test_missing_tmdb_key_falls_back_to_tvmaze_omdb_mdblist(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.delenv("TMDB_API_KEY", raising=False)
    monkeypatch.setattr(rc_mod.cfg, "TMDB_API_KEY", "")
    monkeypatch.setenv("OMDB_API_KEY", "fake-omdb")
    monkeypatch.setenv("MDBLIST_API_KEY", "fake-mdb")

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.tvmaze.com/schedule" in url:
            return httpx.Response(200, json=[{"airdate": "2026-12-23", "show": _sample_tvmaze_show(82)}])
        if "api.tvmaze.com/shows/82/episodes" in url:
            return httpx.Response(200, json=[{"id": 1, "season": 1}, {"id": 2, "season": 2}])
        if "api.tvmaze.com/shows/82" in url:
            return httpx.Response(200, json=_sample_tvmaze_show(82))
        if "www.omdbapi.com" in url:
            return httpx.Response(200, json=_sample_omdb_payload())
        if "api.mdblist.com" in url:
            return httpx.Response(
                200,
                json={
                    "response": True,
                    "ratings": [
                        {"source": "imdb", "value": 8.7, "votes": 210500},
                        {"source": "tomatoes", "score": 97},
                        {"source": "tomatoesaudience", "score": 90},
                        {"source": "metacritic", "score": 83},
                        {"source": "letterboxd", "value": 4.3},
                        {"source": "trakt", "score": 86},
                    ],
                },
            )
        return httpx.Response(404)

    svc = ReleaseCatalogService(
        db_path=tmp_path / "suite.db",
        client_factory=_mock_client_factory(handler),
    )

    resp = await svc.list_releases(window="today", media_type="all", lang="en", region="IN")
    assert resp.configured is True
    assert len(resp.items) == 1
    item = resp.items[0]
    assert item.ratings.imdb == 8.7
    assert item.ratings.rt_critics == 97
    assert item.ratings.rt_audience == 90
    assert item.ratings.metacritic == 83
    assert item.ratings.letterboxd == 4.3
    assert item.ratings.trakt == 86
    assert item.cbfc_cert == "TV-MA"
    assert "TVmaze" in resp.attribution.tmdb
    assert "OMDb" in resp.attribution.tmdb
    assert "MDBList" in resp.attribution.tmdb


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "exc_factory",
    [
        lambda req: httpx.ConnectError("connection refused", request=req),
        lambda req: httpx.ReadTimeout("timed out", request=req),
    ],
)
async def test_tmdb_network_error_triggers_fallback_with_cooldown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    exc_factory: Callable[[httpx.Request], Exception],
):
    monkeypatch.setenv("TMDB_API_KEY", "fake-tmdb")
    monkeypatch.delenv("OMDB_API_KEY", raising=False)
    monkeypatch.delenv("MDBLIST_API_KEY", raising=False)
    tmdb_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal tmdb_calls
        url = str(request.url)
        if "api.themoviedb.org" in url:
            tmdb_calls += 1
            raise exc_factory(request)
        if "api.tvmaze.com/schedule" in url:
            return httpx.Response(200, json=[{"airdate": "2026-12-23", "show": _sample_tvmaze_show(82)}])
        if "api.tvmaze.com/shows/82/episodes" in url:
            return httpx.Response(200, json=[{"id": 1, "season": 1}])
        if "api.tvmaze.com/shows/82" in url:
            return httpx.Response(200, json=_sample_tvmaze_show(82))
        return httpx.Response(404)

    svc = ReleaseCatalogService(
        db_path=tmp_path / "suite.db",
        client_factory=_mock_client_factory(handler),
    )

    resp1 = await svc.list_releases(window="today", media_type="all", lang="all", region="IN")
    assert resp1.configured is True
    assert len(resp1.items) == 1
    assert resp1.items[0].title == "Severance"
    assert "TVmaze" in resp1.attribution.tmdb
    assert tmdb_calls == 1

    resp2 = await svc.get_detail("series", 82, region="IN")
    assert resp2 is not None
    assert resp2.title == "Severance"
    assert resp2.episodes_count == 1
    assert tmdb_calls == 1


# older sqlite files lack the split release columns; make sure migration fills them cleanly
class TestDiscreteReleaseColumnsAndMigration:
    def test_compute_effective_release_date(self):
        assert compute_effective_release_date("2026-10-01", "2026-12-10", "2026-12-05") == "2026-12-05"
        assert compute_effective_release_date("2026-10-01", "2026-12-01", "2026-12-15") == "2026-12-01"
        assert compute_effective_release_date("2026-10-01", "2026-11-20", None) == "2026-11-20"
        assert compute_effective_release_date("2026-10-01", None, "2026-11-25") == "2026-11-25"
        assert compute_effective_release_date("2026-10-01", None, None) == "2026-10-01"
        assert compute_effective_release_date(None, None, None) is None

    def test_parse_discrete_dates_from_movie_release_dates(self):
        payload = {
            "results": [
                {
                    "iso_3166_1": "IN",
                    "release_dates": [
                        {"type": 3, "release_date": "2026-10-18T00:00:00.000Z"},
                        {"type": 3, "release_date": "2026-10-20T00:00:00.000Z"},
                        {"type": 4, "release_date": "2026-12-01T00:00:00.000Z"},
                        {"type": 5, "release_date": "2026-11-25T00:00:00.000Z"},
                    ],
                }
            ]
        }
        in_cinemas, digital, physical = parse_discrete_dates_from_movie_release_dates(payload, region="IN")
        assert in_cinemas == "2026-10-18"
        assert digital == "2026-12-01"
        assert physical == "2026-11-25"
        assert compute_effective_release_date(in_cinemas, digital, physical) == "2026-11-25"

    @pytest.mark.asyncio
    async def test_legacy_release_cache_migrates_without_data_loss(self, tmp_path: Path):
        db_path = tmp_path / "legacy.db"
        conn = sqlite3.connect(str(db_path))
        conn.execute(
            """
            CREATE TABLE release_cache (
                cache_key TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                expires_at REAL NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )
        now = time.time()
        conn.execute(
            "INSERT INTO release_cache (cache_key, payload, expires_at, updated_at) VALUES (?, ?, ?, ?)",
            ("detail:movie:1:IN", json.dumps({"title": "Legacy"}), now + 3600, now),
        )
        conn.commit()
        conn.close()

        svc = ReleaseCatalogService(db_path=db_path)
        await svc.ensure_tables()

        conn = sqlite3.connect(str(db_path))
        cols = {row[1] for row in conn.execute("PRAGMA table_info(release_cache)").fetchall()}
        assert {"in_cinemas", "digital_release", "physical_release"}.issubset(cols)
        row = conn.execute(
            "SELECT payload, in_cinemas, digital_release, physical_release FROM release_cache WHERE cache_key = ?",
            ("detail:movie:1:IN",),
        ).fetchone()
        conn.close()
        assert row is not None
        assert json.loads(row[0])["title"] == "Legacy"
        assert row[1:] == (None, None, None)

    @pytest.mark.asyncio
    async def test_tmdb_detail_persists_discrete_dates_to_cache_columns(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ):
        monkeypatch.setenv("TMDB_API_KEY", "fake-tmdb")
        monkeypatch.delenv("MDBLIST_API_KEY", raising=False)
        db_path = tmp_path / "suite.db"

        def handler(request: httpx.Request) -> httpx.Response:
            if "/movie/101" in str(request.url):
                data = _sample_movie_detail(101, digital_date="2026-12-22T00:00:00.000Z")
                data["release_dates"]["results"][0]["release_dates"].append(
                    {"type": 5, "release_date": "2026-12-28T00:00:00.000Z"}
                )
                return httpx.Response(200, json=data)
            return httpx.Response(404)

        svc = ReleaseCatalogService(db_path=db_path, client_factory=_mock_client_factory(handler))
        item = await svc.get_detail("movie", 101, region="IN")
        assert item is not None
        assert item.in_cinemas == "2026-12-18"
        assert item.digital_release == "2026-12-22"
        assert item.physical_release == "2026-12-28"
        assert item.effective_release_date == "2026-12-22"

        conn = sqlite3.connect(str(db_path))
        row = conn.execute(
            "SELECT in_cinemas, digital_release, physical_release FROM release_cache WHERE cache_key = ?",
            ("detail:movie:101:IN",),
        ).fetchone()
        conn.close()
        assert row == ("2026-12-18", "2026-12-22", "2026-12-28")


# when tmdb misses or lacks a key, detail views should still degrade gracefully
class TestDetailEndpointFallback:
    def test_detail_series_fallback_and_404_and_503_without_tmdb_key(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ):
        monkeypatch.delenv("TMDB_API_KEY", raising=False)
        monkeypatch.delenv("OMDB_API_KEY", raising=False)
        monkeypatch.delenv("MDBLIST_API_KEY", raising=False)
        monkeypatch.setattr(rc_mod.cfg, "TMDB_API_KEY", "")
        monkeypatch.setattr(rc_mod.cfg, "OMDB_API_KEY", "")
        monkeypatch.setattr(rc_mod.cfg, "MDBLIST_API_KEY", "")
        monkeypatch.setattr(rc_mod.release_catalog_service, "_explicit_db_path", tmp_path / "detail_fb.db")

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if "api.tvmaze.com/shows/82/episodes" in url:
                return httpx.Response(200, json=[{"id": 1, "season": 1}, {"id": 2, "season": 2}])
            if "api.tvmaze.com/shows/82" in url:
                return httpx.Response(200, json=_sample_tvmaze_show(82))
            if "api.tvmaze.com/shows/99999" in url:
                return httpx.Response(404)
            raise httpx.ConnectError("unreachable", request=request)

        monkeypatch.setattr(rc_mod.release_catalog_service, "_client_factory", _mock_client_factory(handler))

        with TestClient(app) as client:
            res_ok = client.get("/api/releases/series/82?region=IN")
            assert res_ok.status_code == 200
            body = res_ok.json()
            assert body["title"] == "Severance"
            assert body["digital_release"] == "2026-12-20"
            assert body["effective_release_date"] == "2026-12-20"

            res_404 = client.get("/api/releases/series/99999?region=IN")
            assert res_404.status_code == 404

            res_503 = client.get("/api/releases/movie/777?region=IN")
            assert res_503.status_code == 503

    @pytest.mark.asyncio
    async def test_detail_movie_serves_from_sqlite_cache_and_omdb_watchlist_fallback(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ):
        monkeypatch.delenv("TMDB_API_KEY", raising=False)
        monkeypatch.setattr(rc_mod.cfg, "TMDB_API_KEY", "")
        monkeypatch.setenv("OMDB_API_KEY", "fake-omdb")
        monkeypatch.delenv("MDBLIST_API_KEY", raising=False)

        def handler(request: httpx.Request) -> httpx.Response:
            if "www.omdbapi.com" in str(request.url):
                return httpx.Response(200, json=_sample_omdb_payload())
            raise httpx.ConnectError("offline", request=request)

        svc = ReleaseCatalogService(
            db_path=tmp_path / "movie_fb.db",
            client_factory=_mock_client_factory(handler),
        )

        cached_item = ReleaseItem(
            tmdb_id=101,
            media_type="movie",
            title="Cached Film",
            year=2026,
            in_cinemas="2026-12-01",
            effective_release_date="2026-12-01",
        )
        await svc._cache_set("detail:movie:101:IN", cached_item.model_dump(), 3600, in_cinemas="2026-12-01")
        got_cached, status_cached = await svc.get_detail_with_status("movie", 101, region="IN")
        assert status_cached == 200
        assert got_cached is not None and got_cached.title == "Cached Film"

        await svc.add_to_watchlist(
            WatchlistCreateRequest(
                media_type="movie",
                tmdb_id=555,
                imdb_id="tt11280740",
                title="Severance Movie",
                year=2026,
                target_region="IN",
            )
        )
        got_omdb, status_omdb = await svc.get_detail_with_status("movie", 555, region="IN")
        assert status_omdb == 200
        assert got_omdb is not None
        assert got_omdb.ratings.imdb == 8.7

        got_series, status_series = await svc.get_detail_with_status("series", 12345, region="IN")
        assert got_series is None
        assert status_series == 503


# image proxy fetches user/upstream urls so block private nets and redirects
class TestImageCacheAndSsrfProtection:
    @pytest.mark.parametrize(
        "bad_url",
        [
            "http://image.tmdb.org/t/p/w500/poster.jpg",
            "https://evil.example.com/poster.jpg",
            "https://image.tmdb.org.evil.com/t/p/w500/poster.jpg",
            "https://sub.image.tmdb.org/t/p/w500/poster.jpg",
            "https://127.0.0.1/poster.jpg",
            "https://10.0.0.1/poster.jpg",
            "https://169.254.169.254/latest/meta-data",
            "https://[::1]/poster.jpg",
            "https://user:pass@image.tmdb.org/t/p/w500/poster.jpg",
            "https://image.tmdb.org:8443/t/p/w500/poster.jpg",
            "file:///etc/passwd",
            "",
        ],
    )
    def test_validate_image_url_rejects_ssrf(self, bad_url: str):
        with pytest.raises(ValueError):
            validate_image_url(bad_url)

    def test_image_route_ssrf_cache_hit_and_stale_fallback(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ):
        cache_dir = tmp_path / "release_images"
        monkeypatch.setattr(rc_mod.release_catalog_service, "_explicit_image_cache_dir", cache_dir)
        upstream_calls = 0
        upstream_mode = "ok"
        fake_jpeg = b"\xff\xd8\xff\xe0" + b"JPEGDATA"

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal upstream_calls
            upstream_calls += 1
            url = str(request.url)
            if upstream_mode == "redirect_evil":
                return httpx.Response(302, headers={"Location": "https://evil.example.com/steal.jpg"})
            if upstream_mode == "redirect_loopback":
                return httpx.Response(302, headers={"Location": "http://127.0.0.1/secret"})
            if upstream_mode == "not_image":
                return httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html>nope</html>")
            if upstream_mode == "too_big":
                return httpx.Response(
                    200,
                    headers={"content-type": "image/jpeg"},
                    content=b"x" * (IMAGE_MAX_BYTES + 10),
                )
            if upstream_mode == "fail":
                return httpx.Response(503)
            if "image.tmdb.org" in url:
                return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=fake_jpeg)
            return httpx.Response(404)

        monkeypatch.setattr(rc_mod.release_catalog_service, "_client_factory", _mock_client_factory(handler))
        valid_url = "https://image.tmdb.org/t/p/w500/abc.jpg"

        with TestClient(app) as client:
            r_bad = client.get("/api/releases/image", params={"url": "https://127.0.0.1/secret.jpg"})
            assert r_bad.status_code == 400
            r_http = client.get("/api/releases/image", params={"url": "http://image.tmdb.org/t/p/w500/abc.jpg"})
            assert r_http.status_code == 400
            assert upstream_calls == 0

            upstream_mode = "redirect_evil"
            r_redir = client.get("/api/releases/image", params={"url": valid_url})
            assert r_redir.status_code == 400
            upstream_mode = "redirect_loopback"
            r_redir2 = client.get("/api/releases/image", params={"url": valid_url})
            assert r_redir2.status_code == 400

            upstream_mode = "not_image"
            r_html = client.get("/api/releases/image", params={"url": valid_url})
            assert r_html.status_code == 502

            upstream_mode = "too_big"
            r_big = client.get("/api/releases/image", params={"url": valid_url})
            assert r_big.status_code == 413

            upstream_mode = "ok"
            calls_before = upstream_calls
            r1 = client.get("/api/releases/image", params={"url": valid_url})
            assert r1.status_code == 200
            assert r1.content == fake_jpeg
            assert r1.headers["content-type"].startswith("image/jpeg")
            assert r1.headers["x-image-cache"] == "MISS"
            assert upstream_calls == calls_before + 1
            cached_files = list(cache_dir.glob("*.jpg"))
            assert len(cached_files) == 1

            r2 = client.get("/api/releases/image", params={"url": valid_url})
            assert r2.status_code == 200
            assert r2.content == fake_jpeg
            assert r2.headers["x-image-cache"] == "HIT"
            assert upstream_calls == calls_before + 1

            old_ts = time.time() - (IMAGE_CACHE_TTL_SECS + 60)
            os.utime(cached_files[0], (old_ts, old_ts))
            upstream_mode = "fail"
            r3 = client.get("/api/releases/image", params={"url": valid_url})
            assert r3.status_code == 200
            assert r3.content == fake_jpeg
            assert r3.headers["x-image-cache"] == "STALE"


def test_optional_cbfc_fallback_helper(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        rc_mod,
        "_lookup_cbfc",
        lambda title, year, lang: ("U/A 16+", ["Violence", "Action"]),
    )
    item = ReleaseItem(
        tmdb_id=999,
        media_type="movie",
        title="Vikram",
        year=2022,
        original_language="ta",
    )
    updated = rc_mod._apply_cbfc_fallback(item)
    assert updated.cbfc_cert == "U/A 16+"
    assert updated.cbfc_descriptors == ["Violence", "Action"]

    en_item = ReleaseItem(
        tmdb_id=1000,
        media_type="movie",
        title="Inception",
        year=2010,
        original_language="en",
    )
    assert rc_mod._apply_cbfc_fallback(en_item).cbfc_cert is None
