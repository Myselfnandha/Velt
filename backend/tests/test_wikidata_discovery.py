"""Unit & integration tests for Wikidata SPARQL (CC0) discovery adapter (zero live network)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, List

import httpx
import pytest

from app.services import release_catalog as rc_mod
from app.services import wikidata_discovery as wd_mod
from app.services.release_catalog import ReleaseCatalogService
from app.services.wikidata_discovery import (
    LANG_TO_QID,
    WIKIDATA_SPARQL_ENDPOINT,
    WIKIDATA_USER_AGENT,
    build_wikidata_sparql_query,
    discover_wikidata_media,
    discover_wikidata_movies,
    is_wikidata_temporarily_unreachable,
    parse_wikidata_bindings,
    reset_wikidata_cooldown,
    wikidata_qid_to_synthetic_id,
)


def _mock_client_factory(handler: Callable[[httpx.Request], httpx.Response]):
    def _factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    return _factory


def _sample_sparql_response(bindings: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"head": {"vars": ["item", "itemLabel", "pubDate", "lang", "imdbId", "duration"]}, "results": {"bindings": bindings}}


@pytest.fixture(autouse=True)
def _clean_cooldown():
    reset_wikidata_cooldown()
    yield
    reset_wikidata_cooldown()


# keep generated sparql well-formed so wikidata doesnt reject escaped titles
class TestSparqlQueryBuilder:
    def test_movie_query_with_language_filter(self):
        q = build_wikidata_sparql_query(
            media_type="movie",
            date_from="2026-12-01",
            date_to=date(2026, 12, 31),
            lang="ta",
            limit=15,
        )
        assert "wdt:P31 wd:Q11424" in q
        assert "wdt:P577 ?pubDate" in q
        assert "wdt:P364 wd:Q5885" in q
        assert "OPTIONAL { ?item wdt:P345 ?imdbId . }" in q
        assert "OPTIONAL { ?item wdt:P2047 ?duration . }" in q
        assert 'wikibase:language "en,ta"' in q
        assert '"2026-12-01T00:00:00Z"^^xsd:dateTime' in q
        assert '"2026-12-31T23:59:59Z"^^xsd:dateTime' in q
        assert "LIMIT 15" in q

    def test_series_query_all_languages(self):
        q = build_wikidata_sparql_query(
            media_type="series",
            date_from="2026-12-10",
            date_to="2026-12-20",
            lang="all",
            limit=20,
        )
        assert "wdt:P31 wd:Q5398426" in q
        assert "OPTIONAL { ?item wdt:P364 ?lang . }" in q

    @pytest.mark.parametrize(
        "iso,qid",
        [("ta", "Q5885"), ("en", "Q1860"), ("hi", "Q1568"), ("te", "Q8097"), ("ml", "Q36236"), ("kn", "Q33673")],
    )
    def test_all_language_qid_mappings(self, iso: str, qid: str):
        assert LANG_TO_QID[iso] == qid
        q = build_wikidata_sparql_query("movie", "2026-12-01", "2026-12-07", lang=iso)
        assert f"wd:{qid}" in q

    def test_limit_clamped_to_1_50(self):
        assert "LIMIT 1" in build_wikidata_sparql_query("movie", "2026-12-01", "2026-12-07", limit=0)
        assert "LIMIT 1" in build_wikidata_sparql_query("movie", "2026-12-01", "2026-12-07", limit=-99)
        assert "LIMIT 50" in build_wikidata_sparql_query("movie", "2026-12-01", "2026-12-07", limit=999)

    def test_reversed_dates_swapped(self):
        q = build_wikidata_sparql_query("movie", "2026-12-20", "2026-12-10")
        assert '"2026-12-10T00:00:00Z"^^xsd:dateTime' in q
        assert '"2026-12-20T23:59:59Z"^^xsd:dateTime' in q

    @pytest.mark.parametrize(
        "bad_date",
        [
            '2026-12-01" || true) } #',
            "2026-13-01",
            "2026-02-30",
            "01-12-2026",
            "",
        ],
    )
    def test_rejects_invalid_or_injected_dates(self, bad_date: str):
        with pytest.raises(ValueError):
            build_wikidata_sparql_query("movie", bad_date, "2026-12-31")

    @pytest.mark.parametrize("bad_lang", ['ta" } ; DROP', "english", "fr", "123"])
    def test_rejects_invalid_or_unsupported_lang(self, bad_lang: str):
        with pytest.raises(ValueError):
            build_wikidata_sparql_query("movie", "2026-12-01", "2026-12-31", lang=bad_lang)

    def test_rejects_invalid_media_type(self):
        with pytest.raises(ValueError):
            build_wikidata_sparql_query("anime", "2026-12-01", "2026-12-31")


# synthetic ids need to stay stable across reruns for deduping
class TestSyntheticIdAndParsing:
    def test_synthetic_id_is_stable_negative(self):
        assert wikidata_qid_to_synthetic_id("Q123456") == -123456
        assert wikidata_qid_to_synthetic_id("http://www.wikidata.org/entity/Q9999999") == -9999999
        assert wikidata_qid_to_synthetic_id("Q123456") < 0

    @pytest.mark.parametrize("bad_qid", ["", "12345", "Q0", "P345"])
    def test_invalid_qid_raises(self, bad_qid: str):
        with pytest.raises(ValueError):
            wikidata_qid_to_synthetic_id(bad_qid)

    def test_parse_bindings_deduplicates_and_validates(self):
        payload = _sample_sparql_response(
            [
                {
                    "item": {"value": "http://www.wikidata.org/entity/Q555123"},
                    "itemLabel": {"value": "Coolie"},
                    "pubDate": {"value": "2026-12-20T00:00:00Z"},
                    "lang": {"value": "http://www.wikidata.org/entity/Q5885"},
                    "imdbId": {"value": "not-an-imdb-id"},
                    "duration": {"value": "168"},
                },
                {
                    "item": {"value": "http://www.wikidata.org/entity/Q555123"},
                    "itemLabel": {"value": "Coolie"},
                    "pubDate": {"value": "2026-12-20T00:00:00Z"},
                    "imdbId": {"value": "tt27441481"},
                },
                {
                    "item": {"value": "http://www.wikidata.org/entity/Q999000"},
                    "itemLabel": {"value": "Q999000"},
                    "pubDate": {"value": "2026-12-19T00:00:00Z"},
                },
            ]
        )
        items = parse_wikidata_bindings(payload, media_type="movie")
        assert len(items) == 1
        it = items[0]
        assert it["qid"] == "Q555123"
        assert it["tmdb_id"] == -555123
        assert it["title"] == "Coolie"
        assert it["year"] == 2026
        assert it["release_date"] == "2026-12-20"
        assert it["original_language"] == "ta"
        assert it["imdb_id"] == "tt27441481"
        assert it["runtime_mins"] == 168


@pytest.mark.asyncio
async def test_discover_headers_and_cooldown():
    calls = 0

    def ok_handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert str(request.url).startswith(WIKIDATA_SPARQL_ENDPOINT)
        assert request.headers.get("User-Agent") == WIKIDATA_USER_AGENT
        assert request.headers.get("Accept") == "application/sparql-results+json"
        return httpx.Response(
            200,
            json=_sample_sparql_response(
                [
                    {
                        "item": {"value": "http://www.wikidata.org/entity/Q1001"},
                        "itemLabel": {"value": "Tamil Film"},
                        "pubDate": {"value": "2026-12-18T00:00:00Z"},
                        "imdbId": {"value": "tt1234567"},
                    }
                ]
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(ok_handler)) as client:
        items, ok = await discover_wikidata_movies(client, "2026-12-15", "2026-12-25", lang="ta", limit=10)
        assert ok is True
        assert len(items) == 1
        assert items[0]["tmdb_id"] == -1001
        assert items[0]["original_language"] == "ta"
        assert calls == 1

        empty_items, empty_ok = await discover_wikidata_media(client, "movie", "2026-12-15", "2026-12-25", lang="fr")
        assert empty_ok is True
        assert empty_items == []
        assert calls == 1

    fail_calls = 0

    def fail_handler(request: httpx.Request) -> httpx.Response:
        nonlocal fail_calls
        fail_calls += 1
        raise httpx.ReadTimeout("timed out", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail_handler)) as client:
        items1, ok1 = await discover_wikidata_movies(client, "2026-12-15", "2026-12-25")
        assert ok1 is False and items1 == []
        assert is_wikidata_temporarily_unreachable() is True
        assert fail_calls == 1

        items2, ok2 = await discover_wikidata_movies(client, "2026-12-15", "2026-12-25")
        assert ok2 is False and items2 == []
        assert fail_calls == 1


# verify wikidata movies and tvmaze series merge cleanly without clobbering each other
@pytest.mark.asyncio
async def test_release_catalog_integrates_wikidata_movies_and_tvmaze_series(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.delenv("TMDB_API_KEY", raising=False)
    monkeypatch.setattr(rc_mod.cfg, "TMDB_API_KEY", "")
    monkeypatch.setenv("OMDB_API_KEY", "fake-omdb")
    monkeypatch.setenv("MDBLIST_API_KEY", "fake-mdb")
    monkeypatch.setattr(
        rc_mod,
        "_lookup_cbfc",
        lambda title, year, lang: ("U/A 16+", ["Action"]) if title == "Coolie" else (None, []),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "query.wikidata.org/sparql" in url:
            return httpx.Response(
                200,
                json=_sample_sparql_response(
                    [
                        {
                            "item": {"value": "http://www.wikidata.org/entity/Q555123"},
                            "itemLabel": {"value": "Coolie"},
                            "pubDate": {"value": "2026-12-22T00:00:00Z"},
                            "lang": {"value": "http://www.wikidata.org/entity/Q5885"},
                            "imdbId": {"value": "tt27441481"},
                            "duration": {"value": "168"},
                        }
                    ]
                ),
            )
        if "api.tvmaze.com/schedule" in url:
            return httpx.Response(
                200,
                json=[
                    {
                        "airdate": "2026-12-23",
                        "show": {
                            "id": 82,
                            "name": "Severance",
                            "language": "English",
                            "premiered": "2026-12-23",
                            "rating": {"average": 8.7},
                            "externals": {"imdb": "tt11280740"},
                        },
                    }
                ],
            )
        if "api.tvmaze.com/shows/82/episodes" in url:
            return httpx.Response(200, json=[{"id": 1, "season": 1}])
        if "api.tvmaze.com/shows/82" in url:
            return httpx.Response(
                200,
                json={
                    "id": 82,
                    "name": "Severance",
                    "language": "English",
                    "premiered": "2026-12-23",
                    "rating": {"average": 8.7},
                    "externals": {"imdb": "tt11280740"},
                },
            )
        if "www.omdbapi.com" in url:
            return httpx.Response(
                200,
                json={
                    "Response": "True",
                    "Title": "Coolie",
                    "imdbID": "tt27441481",
                    "imdbRating": "8.1",
                    "imdbVotes": "12,345",
                    "Plot": "Action drama.",
                },
            )
        if "api.mdblist.com" in url:
            return httpx.Response(
                200,
                json={
                    "response": True,
                    "ratings": [{"source": "tomatoes", "score": 85}],
                },
            )
        return httpx.Response(404)

    svc = ReleaseCatalogService(
        db_path=tmp_path / "suite.db",
        client_factory=_mock_client_factory(handler),
    )

    resp = await svc.list_releases(window="this_week", media_type="all", lang="all", region="IN")
    assert resp.configured is True
    assert len(resp.items) == 2

    movie = next(i for i in resp.items if i.media_type == "movie")
    series = next(i for i in resp.items if i.media_type == "series")
    assert movie.tmdb_id == -555123
    assert movie.title == "Coolie"
    assert movie.original_language == "ta"
    assert movie.imdb_id == "tt27441481"
    assert movie.runtime_mins == 168
    assert movie.cbfc_cert == "U/A 16+"
    assert movie.cbfc_descriptors == ["Action"]
    assert movie.ratings.imdb == 8.1
    assert movie.ratings.rt_critics == 85

    assert series.tmdb_id == 82
    assert series.title == "Severance"

    assert "Wikidata (CC0)" in resp.attribution.tmdb
    assert "TVmaze" in resp.attribution.tmdb
    assert "OMDb" in resp.attribution.tmdb
    assert "MDBList" in resp.attribution.tmdb
    assert resp.attribution.justwatch
