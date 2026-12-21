"""
Comprehensive unit & API tests for SeriesTrackerService and `/api/series-tracker` routes.
"""

from __future__ import annotations

import asyncio
import datetime
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["TG_TEST_MODE"] = "1"

from telethon.tl.types import DocumentAttributeFilename, DocumentAttributeVideo

from app.main import app
from app.services.series_tracker import (
    SeriesTrackerService,
    clean_show_title,
    compute_quality_rank,
    parse_episode_release,
)


def _make_video_msg(
    msg_id: int,
    filename: str,
    size: int = 450 * 1024 * 1024,
    width: int = 0,
    height: int = 0,
    date_offset_sec: int = 0,
    duration: int = 1800,
    caption: str = "",
    chat_id: int = 0,
    chat: Any = None,
):
    attrs = [DocumentAttributeFilename(file_name=filename)]
    if width or height or duration:
        attrs.append(DocumentAttributeVideo(duration=duration, w=width, h=height))
    doc = SimpleNamespace(attributes=attrs)
    file_obj = SimpleNamespace(name=filename, size=size, mime_type="video/x-matroska")
    msg_date = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=date_offset_sec)
    return SimpleNamespace(
        id=msg_id,
        media=SimpleNamespace(document=doc),
        document=doc,
        file=file_obj,
        date=msg_date,
        raw_text=caption,
        message=caption,
        chat_id=chat_id,
        chat=chat,
    )


def _make_fake_client(my_id: int = 99999, dialogs_data=None, messages_by_chat=None):
    client = MagicMock()
    client.get_me = AsyncMock(return_value=SimpleNamespace(id=my_id, first_name="Tester", username="tester"))
    client.is_user_authorized = AsyncMock(return_value=True)
    client.add_event_handler = MagicMock()
    client.remove_event_handler = MagicMock()

    fwd_counter = {"next": 7000}

    async def _forward(dest, msg_id, from_peer):
        fwd_counter["next"] += 1
        return [SimpleNamespace(id=fwd_counter["next"])]

    client.forward_messages = AsyncMock(side_effect=_forward)
    dialogs = dialogs_data or []
    client.get_dialogs = AsyncMock(return_value=dialogs)

    msgs_map = messages_by_chat or {}

    async def _get_messages(entity, limit=25):
        eid = getattr(entity, "id", entity)
        return list(msgs_map.get(eid, []))[:limit]

    async def _resolve_lookup(k):
        k_clean = str(k).lstrip("@").lower()
        for d in dialogs:
            ent = getattr(d, "entity", None)
            if not ent:
                continue
            uname = (getattr(ent, "username", "") or "").lower().lstrip("@")
            if str(getattr(ent, "id", "")) == str(k) or (uname and uname == k_clean):
                return ent
        return SimpleNamespace(id=k if isinstance(k, int) else 0, title=str(k), username=k_clean)

    client.get_messages = AsyncMock(side_effect=_get_messages)
    client.get_entity = AsyncMock(side_effect=_resolve_lookup)
    client.get_input_entity = AsyncMock(side_effect=_resolve_lookup)
    return client


def test_parse_episode_release_and_show_cleaning():
    p1 = parse_episode_release(
        "SKLink Office Heart Beat (2025) S02 EP 77 80 COMBINED 1080p WEB-DL HEVC.mkv",
        file_size=2_300_000_000,
    )
    assert p1.is_series is True
    assert p1.show_title == "Heart Beat"
    assert p1.normalized_title == "heartbeat"
    assert p1.season == 2
    assert p1.episode_start == 77
    assert p1.episode_end == 80
    assert p1.episode_label == "S02E77-80"
    assert p1.resolution == 1080
    assert "WEB-DL" in p1.quality_label
    assert "HEVC" in p1.quality_label

    # Ensure size unit "700 MB" is not captured as an episode range end
    p2 = parse_episode_release("Heart Beat S03 EP 01 700 MB 720p.mkv", file_size=700_000_000)
    assert p2.season == 3
    assert p2.episode_start == 1
    assert p2.episode_end == 1
    assert p2.resolution == 720

    # Video metadata dimensions should infer resolution when filename lacks resolution text
    _, q_label, _ = compute_quality_rank("Heart Beat S03E02.mp4", file_size=1_200_000_000, video_width=1920, video_height=1080)
    assert "1080p" in q_label

    assert clean_show_title("@MoviesHub Heart.Beat (2025) S03E05") == "Heart Beat"


def test_scan_picks_highest_quality_across_chats_and_upgrades_later(tmp_path):
    async def _run():
        tracker = SeriesTrackerService(db_path=tmp_path / "tracker.db")
        try:
            rule = await tracker.upsert_rule(
                title="Heart Beat",
                last_season=2,
                last_episode=80,
                quality_wait_secs=0,
                auto_notify=True,
                auto_save_me=True,
                auto_download=True,
            )

            ch_low = SimpleNamespace(id=-100111, title="Fast Releases", username="fastrel")
            ch_high = SimpleNamespace(id=-100222, title="HD Hub", username="hdhub")
            dialogs = [
                SimpleNamespace(entity=ch_low, name="Fast Releases", id=-100111),
                SimpleNamespace(entity=ch_high, name="HD Hub", id=-100222),
            ]

            msgs_scan_1 = {
                -100111: [
                    _make_video_msg(10, "Heart Beat S02 EP 80 1080p.mkv"),  # Equal to baseline -> skip
                    _make_video_msg(11, "Heart Beat S03 EP 01 480p.mkv", size=200 * 1024 * 1024),
                    _make_video_msg(12, "True Love S03 EP 01 1080p.mkv", size=900 * 1024 * 1024),  # Unrelated show
                ],
                -100222: [
                    _make_video_msg(21, "SKLink Office Heart Beat (2025) S03 EP 01 720p WEBRip.mkv", size=450 * 1024 * 1024),
                    _make_video_msg(22, "SonyTamizh Heart Beat S03E01 1080p WEB-DL HEVC.mkv", size=850 * 1024 * 1024),
                    _make_video_msg(23, "Heart Beat S03E01 Subtitle.srt", size=50 * 1024),  # Non-video ignored
                ],
            }
            client = _make_fake_client(dialogs_data=dialogs, messages_by_chat=msgs_scan_1)

            emitted = []
            with patch("app.services.series_tracker.send_desktop_notification") as mock_notif, \
                 patch("app.services.series_tracker.auto_send", new=AsyncMock(return_value=("fdm", True))) as mock_fdm, \
                 patch.object(tracker, "_emit_state_update", side_effect=lambda ev, payload, uid: emitted.append((ev, payload))):

                res1 = await tracker.scan_now(client=client)
                assert res1["matched"] == 1
                det = res1["detections"][0]
                assert det["episode_label"] == "S03E01"
                assert det["message_id"] == 22
                assert det["resolution"] == 1080
                assert det["saved_to_me"] is True
                assert det["auto_downloaded"] is True
                assert det["manager_used"] == "fdm"
                assert client.forward_messages.await_count == 1
                assert mock_fdm.await_count == 1
                assert mock_notif.call_count == 1
                assert any(ev == "series_tracker:episode_detected" for ev, _ in emitted)

                # Scan 2: Lower/equal release -> ignored without duplicate forward/FDM
                msgs_scan_1[-100111].append(_make_video_msg(15, "Heart Beat S03E01 720p.mkv", size=400 * 1024 * 1024))
                res2 = await tracker.scan_now(client=client)
                assert res2["matched"] == 0
                assert client.forward_messages.await_count == 1

                # Scan 3: Higher 2160p 4K release arrives -> upgrade!
                msgs_scan_1[-100222].append(_make_video_msg(29, "Heart Beat S03E01 2160p 4K WEB-DL HEVC.mkv", size=2_200_000_000))
                res3 = await tracker.scan_now(client=client)
                assert res3["matched"] == 1
                upgraded = res3["detections"][0]
                assert upgraded["status"] == "upgraded"
                assert upgraded["upgrade_count"] == 1
                assert upgraded["resolution"] == 2160
                assert "1080p" in (upgraded["previous_quality_label"] or "")
                assert client.forward_messages.await_count == 2
                assert mock_fdm.await_count == 2
                assert any(ev == "series_tracker:episode_upgraded" for ev, _ in emitted)

                # Mark watched advances cutoff so rule position tracks S03E01
                watched = await tracker.mark_detection_watched(upgraded["id"])
                assert watched["status"] == "watched"
                updated_rule = await tracker.get_rule(rule["id"])
                assert (updated_rule["last_season"], updated_rule["last_episode"]) == (3, 1)
        finally:
            await tracker.stop()

    asyncio.run(_run())


def test_live_event_processing_and_self_forward_guard(tmp_path):
    async def _run():
        tracker = SeriesTrackerService(db_path=tmp_path / "live.db")
        try:
            await tracker.upsert_rule(
                title="Heart Beat",
                last_season=2,
                last_episode=80,
                quality_wait_secs=0,
                auto_save_me=True,
                auto_download=False,
            )
            client = _make_fake_client(my_id=55555)
            tracker.attach_to_client(client)

            # Live episode missing Sxx ("EP81") continues from S02 -> S02E81
            chat = SimpleNamespace(id=-100999, title="Series Drops", username="seriesdrops")
            ev = SimpleNamespace(
                chat_id=-100999,
                chat=chat,
                message=_make_video_msg(101, "Heart Beat EP81 1080p.mkv", size=600 * 1024 * 1024),
            )
            with patch("app.services.series_tracker.send_desktop_notification"), \
                 patch.object(tracker, "_emit_state_update", new=AsyncMock()):
                matched = await tracker.process_incoming_event(ev, client=client)
                assert matched == 1

            detections = await tracker.list_detections()
            assert len(detections) == 1
            assert detections[0]["episode_label"] == "S02E81"
            fwd_id = detections[0]["saved_me_message_id"]
            assert fwd_id in tracker._our_forwarded_me_ids

            # Replayed forwarded copy in Saved Messages is ignored cleanly
            me_chat = SimpleNamespace(id=55555, first_name="Saved", username="tester")
            self_ev = SimpleNamespace(
                chat_id=55555,
                chat=me_chat,
                message=_make_video_msg(fwd_id, "Heart Beat EP81 1080p.mkv"),
            )
            assert await tracker.process_incoming_event(self_ev, client=client) == 0
        finally:
            await tracker.stop()

    asyncio.run(_run())


def test_single_word_show_and_channel_scope_isolation(tmp_path):
    async def _run():
        tracker = SeriesTrackerService(db_path=tmp_path / "scope.db")
        try:
            await tracker.upsert_rule(
                title="Love",
                last_season=1,
                last_episode=2,
                min_quality=720,
                source_channels=["@LoveChannel"],
                quality_wait_secs=0,
            )

            allowed_ch = SimpleNamespace(id=-100300, title="Love Channel", username="LoveChannel")
            other_ch = SimpleNamespace(id=-100301, title="Other", username="OtherChannel")
            dialogs = [
                SimpleNamespace(entity=other_ch, name="Other", id=-100301),
                SimpleNamespace(entity=allowed_ch, name="Love Channel", id=-100300),
            ]
            msgs = {
                -100301: [_make_video_msg(1, "Love S01E03 1080p.mkv")],  # Wrong channel
                -100300: [
                    _make_video_msg(2, "True Love S01E03 1080p.mkv"),     # Single-word guard: non-match
                    _make_video_msg(3, "Love S01E03 480p.mkv"),          # Below min_quality=720 -> skip
                    _make_video_msg(4, "Love S01E03 720p.mkv"),          # Exact match
                ],
            }
            client = _make_fake_client(dialogs_data=dialogs, messages_by_chat=msgs)

            with patch("app.services.series_tracker.send_desktop_notification"), \
                 patch.object(tracker, "_emit_state_update", new=AsyncMock()):
                res = await tracker.scan_now(client=client)
                assert res["scanned_chats"] == 1
                assert res["matched"] == 1
                assert res["detections"][0]["message_id"] == 4
        finally:
            await tracker.stop()

    asyncio.run(_run())


def test_series_tracker_api_routes_and_auth_gate(tmp_path):
    from app.routes import series_tracker as st_route

    isolated = SeriesTrackerService(db_path=tmp_path / "api_tracker.db")
    fake_client = _make_fake_client(
        dialogs_data=[
            SimpleNamespace(
                entity=SimpleNamespace(id=-100444, title="Cinema Drops", username="cinemadrops"),
                name="Cinema Drops",
                id=-100444,
            )
        ],
        messages_by_chat={
            -100444: [
                _make_video_msg(50, "Heart Beat S03E02 1080p WEB-DL.mkv", size=950 * 1024 * 1024),
            ]
        },
    )

    with patch.object(st_route, "series_tracker", isolated), \
         patch("app.routes.series_tracker._resolve_caller_scope", new=AsyncMock(return_value=("default", fake_client))), \
         patch("app.services.series_tracker.send_desktop_notification"), \
         patch("app.services.series_tracker.auto_send", new=AsyncMock(return_value=("fdm", True))):

        with TestClient(app) as tc:
            # Verify auth gate rejects unauthenticated non-loopback caller
            unauth = tc.get("/api/series-tracker/state", headers={"X-Forwarded-For": "203.0.113.10"})
            assert unauth.status_code in (401, 403)

            res = tc.post(
                "/api/series-tracker/rules",
                json={
                    "title": "Heart Beat",
                    "last_season": 2,
                    "last_episode": 80,
                    "quality_wait_secs": 0,
                    "auto_save_me": True,
                    "auto_download": False,
                    "scan_now": True,
                },
            )
            assert res.status_code == 200
            body = res.json()
            assert body["success"] is True
            rule_id = body["rule"]["id"]
            assert body["scan"]["matched"] == 1

            state = tc.get("/api/series-tracker/state").json()
            assert len(state["rules"]) == 1
            assert len(state["detections"]) == 1
            det_id = state["detections"][0]["id"]

            dl_res = tc.post(f"/api/series-tracker/detections/{det_id}/actions/download")
            assert dl_res.status_code == 200
            assert dl_res.json()["detection"]["auto_downloaded"] is True

            patch_res = tc.patch(f"/api/series-tracker/rules/{rule_id}", json={"enabled": False})
            assert patch_res.status_code == 200
            assert patch_res.json()["rule"]["enabled"] is False

            del_res = tc.delete(f"/api/series-tracker/rules/{rule_id}")
            assert del_res.status_code == 200
            assert tc.get("/api/series-tracker/rules").json() == []


def test_real_world_telegram_patterns_and_bitrate_inference():
    # Parenthesized episode range
    p_paren = parse_episode_release("Heart beat (2026) S03 EP (73-76) HQ HDRip.mkv", file_size=900_000_000)
    assert p_paren.is_series is True
    assert p_paren.show_title == "Heart beat"
    assert p_paren.season == 3
    assert p_paren.episode_start == 73
    assert p_paren.episode_end == 76
    assert p_paren.episode_label == "S03E73-76"

    # Glued language token immediately after episode number
    p_glued = parse_episode_release("ViP LinkZz Celebrity Master Chef (2026) S01 EP15Tamil.mkv", file_size=750_000_000)
    assert p_glued.is_series is True
    assert p_glued.normalized_title == "celebritymasterchef"
    assert p_glued.season == 1
    assert p_glued.episode_start == 15

    # Truncated quality suffix ("TRUE WEB-DL - 10.mkv") -> 1080p
    p_trunc = parse_episode_release("Celebrity Master Chef (2026) S01 EP29 Tamil TRUE WEB-DL - 10.mkv", file_size=1_554_258_111)
    assert p_trunc.is_series is True
    assert p_trunc.episode_start == 29
    assert p_trunc.episode_end == 29
    assert p_trunc.resolution == 1080
    assert "WEB-DL" in p_trunc.quality_label

    # Bitrate inference when filename & video_height omit resolution
    p_bps = parse_episode_release(
        "CineTamilOfficial Celebrity Master Chef (2026) S01 EP33 TRUE.mkv",
        file_size=1_290_194_998,
        duration=3290,
    )
    assert p_bps.is_series is True
    assert p_bps.resolution == 1080
    assert p_bps.episode_start == 33

    # Caption fallback when filename is generic
    p_cap = parse_episode_release(
        "video_228.mp4",
        file_size=520_000_000,
        caption="1. Heart beat (2026) S03 EP (73-76) 1080p WEB-DL",
    )
    assert p_cap.is_series is True
    assert p_cap.normalized_title == "heartbeat"
    assert p_cap.season == 3
    assert p_cap.episode_start == 73
    assert p_cap.episode_end == 76
    assert p_cap.resolution == 1080

    # Trailers/teasers must be excluded
    p_trailer = parse_episode_release("Heart Beat Season 4 Official Teaser 1080p.mp4", file_size=50_000_000)
    assert p_trailer.is_series is False

    # Complete season packs
    p_pack = parse_episode_release("Heart Beat S04 Complete 1080p WEB-DL.mkv", file_size=4_000_000_000)
    assert p_pack.is_series is True
    assert p_pack.season == 4
    assert p_pack.episode_start == 0
    assert p_pack.episode_end == 0
    assert p_pack.episode_label == "S04 Complete"


def test_untagged_hd_not_dropped_by_min_quality_and_chronological_archived_global_scan(tmp_path):
    async def _run():
        tracker = SeriesTrackerService(db_path=tmp_path / "realworld.db")
        try:
            rule_hb = await tracker.upsert_rule(
                title="Heart Beat",
                last_season=3,
                last_episode=72,
                min_quality=720,
                quality_wait_secs=0,
                auto_save_me=True,
                auto_download=False,
            )
            rule_chef = await tracker.upsert_rule(
                title="Celebrity Master Chef",
                last_season=1,
                last_episode=28,
                min_quality=720,
                quality_wait_secs=0,
                auto_save_me=True,
                auto_download=False,
            )

            # OnlyHD4U is in main dialogs, with untagged resolutions (w=0, h=0, dur=0)
            ch_onlyhd = SimpleNamespace(id=-1002348798377, title="ONLYHD4U", username="ONLYHD4U")
            # Archived channel (folder=1) has Chef EP30-EP33
            ch_chef_arch = SimpleNamespace(id=-1004368436938, title="Celebrity Master Chef Tamil", username="cinetamil")
            # Deep bot outside dialog sweep found only via global search
            ch_bot_deep = SimpleNamespace(id=8564928510, title="SkxMovie Bot", username="SkxMoviezs_Bot")

            main_dialogs = [SimpleNamespace(entity=ch_onlyhd, name="ONLYHD4U", id=-1002348798377)]
            archived_dialogs = [SimpleNamespace(entity=ch_chef_arch, name="Celebrity Master Chef Tamil", id=-1004368436938)]

            msgs_by_chat = {
                -1002348798377: [
                    # E76 in 3 untagged sizes (503MB > 245MB > 130MB); 130MB (<150MB) ignored by min_quality=720
                    _make_video_msg(11994, "ONLYHD4U Heart Beat S03E76 A Birthday to Remember.mkv", size=130_925_736, duration=0),
                    _make_video_msg(11989, "ONLYHD4U Heart Beat S03E76 A Birthday to Remember.mkv", size=245_373_109, duration=0),
                    _make_video_msg(11984, "ONLYHD4U Heart Beat S03E76 A Birthday to Remember.mkv", size=503_427_857, duration=0),
                    _make_video_msg(11983, "ONLYHD4U Heart Beat S03E75 A Painful Reminder.mkv", size=319_602_961, duration=0),
                    _make_video_msg(11982, "ONLYHD4U Heart Beat S03E74 Uncertain Celebrations.mkv", size=396_644_840, duration=0),
                    _make_video_msg(11981, "ONLYHD4U Heart Beat S03E73 Under Watch.mkv", size=324_779_406, duration=0),
                ],
                -1004368436938: [
                    _make_video_msg(232, "CineTamilOfficial Celebrity Master Chef (2026) S01 EP33 TRUE.mkv", size=1_290_194_998, duration=3290),
                    _make_video_msg(219, "CineTamilOfficial Celebrity Master Chef (2026) S01 EP32 TRUE.mkv", size=1_620_638_801, duration=4147),
                ],
            }
            global_search_msgs = [
                _make_video_msg(
                    15223,
                    "Celebrity Master Chef (2026) S01 EP29 Tamil TRUE WEB-DL - 10.mkv",
                    size=1_554_258_111,
                    duration=3200,
                    chat_id=8564928510,
                    chat=ch_bot_deep,
                )
            ]

            client = _make_fake_client(dialogs_data=main_dialogs, messages_by_chat=msgs_by_chat)

            async def _get_dialogs(limit=80, folder=None):
                if folder == 1:
                    return archived_dialogs[:limit]
                return main_dialogs[:limit]

            async def _get_messages(entity, limit=50, search=None):
                if entity is None and search:
                    q = search.lower()
                    return [m for m in global_search_msgs if q in (m.file.name or "").lower()][:limit]
                eid = getattr(entity, "id", entity)
                return list(msgs_by_chat.get(eid, []))[:limit]

            client.get_dialogs = AsyncMock(side_effect=_get_dialogs)
            client.get_messages = AsyncMock(side_effect=_get_messages)

            with patch("app.services.series_tracker.send_desktop_notification"), \
                 patch.object(tracker, "_emit_state_update", new=AsyncMock()):
                res = await tracker.scan_now(client=client)

            assert res["matched"] == 7  # HB E73..E76 (4) + Chef E29, E32, E33 (3)
            hb_dets = [d for d in res["detections"] if d["rule_id"] == rule_hb["id"]]
            assert [d["episode_label"] for d in hb_dets] == ["S03E73", "S03E74", "S03E75", "S03E76"]
            assert hb_dets[-1]["message_id"] == 11984  # Picked 503MB over 245MB/130MB

            chef_dets = [d for d in res["detections"] if d["rule_id"] == rule_chef["id"]]
            assert [d["episode_label"] for d in chef_dets] == ["S01E29", "S01E32", "S01E33"]
            assert all(d["resolution"] == 1080 for d in chef_dets)

            # Mark all watched for Heart Beat advances cutoff to S03E76
            marked = await tracker.mark_rule_watched(rule_hb["id"])
            assert marked == 4
            updated_hb = await tracker.get_rule(rule_hb["id"])
            assert (updated_hb["last_season"], updated_hb["last_episode"]) == (3, 76)

            cleared = await tracker.clear_watched_detections(rule_id=rule_hb["id"])
            assert cleared == 4
        finally:
            await tracker.stop()

    asyncio.run(_run())


def test_series_tracker_extended_api_endpoints(tmp_path):
    from app.routes import series_tracker as st_route

    isolated = SeriesTrackerService(db_path=tmp_path / "ext_api.db")
    ch = SimpleNamespace(id=-100777, title="Series Drops", username="seriesdrops")
    msgs = {
        -100777: [
            _make_video_msg(1, "Heart Beat S03E73 1080p.mkv", size=600 * 1024 * 1024),
            _make_video_msg(2, "Heart Beat S03E74 1080p.mkv", size=610 * 1024 * 1024),
        ]
    }
    fake_client = _make_fake_client(
        dialogs_data=[SimpleNamespace(entity=ch, name="Series Drops", id=-100777)],
        messages_by_chat=msgs,
    )

    with patch.object(st_route, "series_tracker", isolated), \
         patch("app.routes.series_tracker._resolve_caller_scope", new=AsyncMock(return_value=("default", fake_client))), \
         patch("app.services.series_tracker.send_desktop_notification"), \
         patch("app.services.series_tracker.auto_send", new=AsyncMock(return_value=("fdm", True))):

        with TestClient(app) as tc:
            # Create with high cutoff first (no matches), then lower cutoff via PATCH + scan_now=True
            res = tc.post(
                "/api/series-tracker/rules",
                json={"title": "Heart Beat", "last_season": 3, "last_episode": 75, "quality_wait_secs": 0, "scan_now": True},
            )
            assert res.status_code == 200
            rule_id = res.json()["rule"]["id"]
            assert res.json()["scan"]["matched"] == 0

            patch_res = tc.patch(
                f"/api/series-tracker/rules/{rule_id}",
                json={"last_episode": 72, "scan_now": True},
            )
            assert patch_res.status_code == 200
            assert patch_res.json()["scan"]["matched"] == 2

            mark_res = tc.post(f"/api/series-tracker/rules/{rule_id}/mark-watched")
            assert mark_res.status_code == 200
            assert mark_res.json()["marked_count"] == 2
            assert mark_res.json()["rule"]["last_episode"] == 74

            clear_res = tc.post(f"/api/series-tracker/detections/clear-watched?rule_id={rule_id}")
            assert clear_res.status_code == 200
            assert clear_res.json()["cleared"] == 2

            # Trigger another scan after adding E75 and test delete detection endpoint
            msgs[-100777].append(_make_video_msg(3, "Heart Beat S03E75 1080p.mkv", size=620 * 1024 * 1024))
            scan_res = tc.post("/api/series-tracker/scan", json={"rule_id": rule_id})
            assert scan_res.status_code == 200
            assert scan_res.json()["matched"] == 1
            det_id = scan_res.json()["detections"][0]["id"]

            del_det = tc.delete(f"/api/series-tracker/detections/{det_id}")
            assert del_det.status_code == 200
            assert tc.get("/api/series-tracker/state").json()["detections"] == []


def test_dual_cursor_backfill_pack_dedup_sniffer_feed_and_playback_autoclear(tmp_path):
    async def _run():
        from app.services import playback_tracker as pt_mod
        from app.services import series_tracker as st_mod
        from app.services.sniffer_service import sniffer_service

        tracker = SeriesTrackerService(db_path=tmp_path / "grill_me.db")
        orig_feed = list(sniffer_service.recent_feed)
        try:
            rule = await tracker.upsert_rule(
                title="Heart Beat",
                last_season=3,
                last_episode=72,
                min_quality=720,
                quality_wait_secs=0,
                auto_save_me=False,
                auto_download=False,
            )
            assert (rule["last_season"], rule["last_episode"]) == (3, 72)
            assert (rule["fetched_season"], rule["fetched_episode"]) == (3, 72)

            ch = SimpleNamespace(id=-100555, title="Series Hub", username="serieshub")
            msgs = {
                -100555: [
                    _make_video_msg(10, "Heart Beat S03E76 1080p.mkv", size=600 * 1024 * 1024),
                ]
            }
            client = _make_fake_client(
                dialogs_data=[SimpleNamespace(entity=ch, name="Series Hub", id=-100555)],
                messages_by_chat=msgs,
            )

            with patch("app.services.series_tracker.send_desktop_notification"), \
                 patch.object(tracker, "_emit_state_update", new=AsyncMock()), \
                 patch.object(sniffer_service, "_emit_feed_update", wraps=sniffer_service._emit_feed_update) as mock_feed:

                # 1. E76 arrives first: fetched cursor advances to S03E76 while target stays S03E72
                res1 = await tracker.scan_now(client=client)
                assert res1["matched"] == 1
                r1 = await tracker.get_rule(rule["id"])
                assert (r1["last_season"], r1["last_episode"]) == (3, 72)
                assert (r1["fetched_season"], r1["fetched_episode"]) == (3, 76)
                assert mock_feed.call_count == 1
                assert any(x["message_id"] == 10 and x["chat_id"] == "-100555" for x in sniffer_service.recent_feed)

                # 2. Out-of-order E73 and E74 arrive later -> backfilled cleanly!
                msgs[-100555].extend([
                    _make_video_msg(11, "Heart Beat S03E73 1080p.mkv", size=580 * 1024 * 1024),
                    _make_video_msg(12, "Heart Beat S03E74 1080p.mkv", size=590 * 1024 * 1024),
                ])
                res2 = await tracker.scan_now(client=client)
                assert res2["matched"] == 2
                assert [d["episode_label"] for d in res2["detections"]] == ["S03E73", "S03E74"]

                # 3. Redundant lower/equal combined pack S03E73-74 (720p) is skipped
                msgs[-100555].append(_make_video_msg(13, "Heart Beat S03E73-74 720p.mkv", size=700 * 1024 * 1024))
                res3 = await tracker.scan_now(client=client)
                assert res3["matched"] == 0

                # 4. Raising target cutoff (72 -> 73) auto-clears S03E73 as watched
                updated = await tracker.update_rule(rule["id"], patch={"last_episode": 73})
                assert updated["last_episode"] == 73
                active_labels = [d["episode_label"] for d in await tracker.list_detections() if d["status"] != "watched"]
                assert active_labels == ["S03E76", "S03E74"] or set(active_labels) == {"S03E74", "S03E76"}

                # 5. Playback reaching >= 98% via PlaybackTracker auto-clears E74 and advances target to E74
                pb = pt_mod.playback_tracker
                with patch.object(st_mod, "series_tracker", tracker):
                    await pb.aupdate_progress(
                        chat_id="-100555",
                        message_id=12,
                        filename="Heart Beat S03E74 1080p.mkv",
                        last_position_seconds=990.0,
                        duration_seconds=1000.0,
                        file_size=590 * 1024 * 1024,
                    )

                active_after_pb = [d["episode_label"] for d in await tracker.list_detections() if d["status"] != "watched"]
                assert active_after_pb == ["S03E76"]
                r_final = await tracker.get_rule(rule["id"])
                assert (r_final["last_season"], r_final["last_episode"]) == (3, 74)
                assert (r_final["fetched_season"], r_final["fetched_episode"]) == (3, 76)
        finally:
            sniffer_service.recent_feed = orig_feed
            await tracker.stop()

    asyncio.run(_run())


def test_playback_90_percent_title_se_autoupdate_and_monotonic_rewatch(tmp_path):
    async def _run():
        from app.services import playback_tracker as pt_mod
        from app.services import series_tracker as st_mod

        tracker = SeriesTrackerService(db_path=tmp_path / "pb90.db")
        emitted = []
        try:
            rule = await tracker.upsert_rule(
                title="Heart Beat",
                aliases=["HB"],
                last_season=3,
                last_episode=72,
                quality_wait_secs=0,
                auto_save_me=False,
                auto_download=False,
            )

            # Seed an active detection for S03E73 so we can verify covered detections <= cutoff are marked watched
            ch = SimpleNamespace(id=-100555, title="Series Hub", username="serieshub")
            msgs = {-100555: [_make_video_msg(101, "Heart Beat S03E73 1080p.mkv", size=600 * 1024 * 1024)]}
            client = _make_fake_client(
                dialogs_data=[SimpleNamespace(entity=ch, name="Series Hub", id=-100555)],
                messages_by_chat=msgs,
            )
            with patch("app.services.series_tracker.send_desktop_notification"), \
                 patch.object(tracker, "_emit_state_update", side_effect=lambda ev, payload, uid: emitted.append((ev, payload))):
                await tracker.scan_now(client=client)

                pb = pt_mod.playback_tracker
                with patch.object(st_mod, "series_tracker", tracker):
                    # 1. 89% playback should NOT advance the rule
                    await pb.aupdate_progress(
                        chat_id="-100999",
                        message_id=5001,
                        filename="Heart Beat S03E75 1080p.mkv",
                        last_position_seconds=890.0,
                        duration_seconds=1000.0,
                        file_size=500 * 1024 * 1024,
                    )
                    r_89 = await tracker.get_rule(rule["id"])
                    assert (r_89["last_season"], r_89["last_episode"]) == (3, 72)

                    # 2. 90% playback from an unrelated chat_id/message_id matches by title+S/E and advances to S03E75
                    await pb.aupdate_progress(
                        chat_id="-100999",
                        message_id=5002,
                        filename="Heart Beat S03E75 1080p.mkv",
                        last_position_seconds=900.0,
                        duration_seconds=1000.0,
                        file_size=500 * 1024 * 1024,
                    )
                    r_90 = await tracker.get_rule(rule["id"])
                    assert (r_90["last_season"], r_90["last_episode"]) == (3, 75)
                    # Covered detection S03E73 should now be marked 'watched'
                    dets = await tracker.list_detections(rule_id=rule["id"])
                    assert all(d["status"] == "watched" for d in dets)
                    assert any(
                        ev == "series_tracker:rules_updated" and payload.get("rule", {}).get("last_episode") == 75
                        for ev, payload in emitted
                    )

                    # 3. Rewatching an earlier episode (S03E71 at 95%) must NOT move cutoff backward
                    emitted.clear()
                    await pb.aupdate_progress(
                        chat_id="-100999",
                        message_id=5003,
                        filename="HB S03E71 720p.mkv",
                        last_position_seconds=950.0,
                        duration_seconds=1000.0,
                        file_size=400 * 1024 * 1024,
                    )
                    r_rewatch = await tracker.get_rule(rule["id"])
                    assert (r_rewatch["last_season"], r_rewatch["last_episode"]) == (3, 75)
                    assert emitted == []
        finally:
            await tracker.stop()

    asyncio.run(_run())


def test_playback_history_sync_on_create_and_refresh(tmp_path):
    async def _run():
        import sqlite3

        db_file = tmp_path / "sync_hist.db"
        tracker = SeriesTrackerService(db_path=db_file)
        try:
            # Populate playback_history table in the same DB with >=90% and <90% entries
            with sqlite3.connect(str(db_file)) as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS playback_history (
                        id TEXT PRIMARY KEY,
                        user_id TEXT DEFAULT 'default',
                        chat_id TEXT NOT NULL,
                        message_id INTEGER NOT NULL,
                        filename TEXT NOT NULL,
                        display_title TEXT,
                        file_size INTEGER DEFAULT 0,
                        duration_seconds REAL DEFAULT 0,
                        last_position_seconds REAL DEFAULT 0,
                        progress_percent REAL DEFAULT 0,
                        last_watched_at REAL NOT NULL,
                        is_series INTEGER DEFAULT 0,
                        series_title TEXT,
                        season_num INTEGER,
                        episode_num INTEGER,
                        thumbnail_url TEXT,
                        last_chunk_index INTEGER DEFAULT 0,
                        last_byte_offset INTEGER DEFAULT 0
                    )
                    """
                )
                conn.execute(
                    """
                    INSERT INTO playback_history
                        (id, user_id, chat_id, message_id, filename, display_title, progress_percent, last_watched_at)
                    VALUES
                        ('h1', 'default', '-100111', 1, 'Severance S02E04 1080p.mkv', 'Severance S02E04', 92.5, 1000.0),
                        ('h2', 'default', '-100111', 2, 'Severance S02E06 1080p.mkv', 'Severance S02E06', 84.0, 1001.0)
                    """
                )
                conn.commit()

            # 1. Creating rule with lower cutoff (S02E01) syncs from playback_history to S02E04 (ignoring 84% E06)
            rule = await tracker.upsert_rule(title="Severance", last_season=2, last_episode=1)
            assert (rule["last_season"], rule["last_episode"]) == (2, 4)

            # 2. Adding a newer >= 90% entry and calling sync_watched_from_playback_history advances to S02E07
            with sqlite3.connect(str(db_file)) as conn:
                conn.execute(
                    """
                    INSERT INTO playback_history
                        (id, user_id, chat_id, message_id, filename, display_title, progress_percent, last_watched_at)
                    VALUES
                        ('h3', 'default', '-100111', 3, 'Severance S02E07 1080p.mkv', 'Severance S02E07', 91.0, 1002.0)
                    """
                )
                conn.commit()

            updated = await tracker.sync_watched_from_playback_history()
            assert len(updated) == 1
            assert (updated[0]["last_season"], updated[0]["last_episode"]) == (2, 7)
        finally:
            await tracker.stop()

    asyncio.run(_run())


def test_flood_wait_backoff_jitter_cooldown_and_reset(tmp_path):
    async def _run():
        from telethon import errors
        from app.services import series_tracker as st_mod

        tracker = SeriesTrackerService(db_path=tmp_path / "fw.db")
        tracker.scan_interval_secs = 300
        try:
            await tracker.upsert_rule(
                title="Heart Beat",
                last_season=3,
                last_episode=1,
                quality_wait_secs=0,
                auto_save_me=False,
                auto_download=False,
            )

            ch1 = SimpleNamespace(id=-100101, title="Channel One", username="chone")
            ch2 = SimpleNamespace(id=-100102, title="Channel Two", username="chtwo")
            dialogs = [
                SimpleNamespace(entity=ch1, name="Channel One", id=-100101),
                SimpleNamespace(entity=ch2, name="Channel Two", id=-100102),
            ]
            client = _make_fake_client(dialogs_data=dialogs, messages_by_chat={})
            tracker._clients["default"] = client

            fw_err = errors.FloodWaitError(request=None, capture=7)
            client.get_messages = AsyncMock(side_effect=fw_err)

            with patch.object(st_mod.random, "uniform", return_value=2.0), \
                 patch.object(tracker, "_emit_state_update", new=AsyncMock()):
                # First FloodWait during scan
                res1 = await tracker.scan_now(client=client)
                assert res1["scanned_chats"] == 1  # Aborted before hitting ch2
                assert tracker._flood_wait_streak_by_user["default"] == 1
                assert tracker.last_scan_stats["last_error"] == "FloodWait (7s)"
                # Next periodic sweep delay doubles (300 -> 600)
                assert tracker._compute_next_scan_delay() == 600.0
                # Calling scan_now during cooldown skips API calls completely
                calls_before = client.get_messages.await_count
                res_cd = await tracker.scan_now(client=client)
                assert res_cd["reason"] == "flood_wait_cooldown"
                assert res_cd["cooldown_remaining"] > 0
                assert client.get_messages.await_count == calls_before

                # Simulate cooldown expiry -> second consecutive FloodWait escalates backoff
                tracker._flood_wait_until_by_user["default"] = 0.0
                await tracker.scan_now(client=client)
                assert tracker._flood_wait_streak_by_user["default"] == 2
                assert tracker._compute_next_scan_delay() == 1200.0

                # Simulate cooldown expiry + clean sweep -> streak resets cleanly
                tracker._flood_wait_until_by_user["default"] = 0.0
                client.get_messages = AsyncMock(return_value=[])
                res_ok = await tracker.scan_now(client=client)
                assert res_ok["scanned_chats"] == 2
                assert "default" not in tracker._flood_wait_streak_by_user
                assert tracker._compute_next_scan_delay() == 300.0
        finally:
            await tracker.stop()

    asyncio.run(_run())


def test_flood_wait_during_dialog_enumeration_aborts_sweep(tmp_path):
    async def _run():
        from telethon import errors
        from app.services import series_tracker as st_mod

        tracker = SeriesTrackerService(db_path=tmp_path / "fw_dialogs.db")
        tracker.scan_interval_secs = 300
        try:
            await tracker.upsert_rule(
                title="Heart Beat",
                last_season=3,
                last_episode=1,
                quality_wait_secs=0,
                auto_save_me=False,
                auto_download=False,
            )

            client = _make_fake_client(dialogs_data=[], messages_by_chat={})
            fw_err = errors.FloodWaitError(request=None, capture=12)
            client.get_dialogs = AsyncMock(side_effect=fw_err)
            client.get_messages = AsyncMock(return_value=[])

            with patch.object(st_mod.random, "uniform", return_value=1.5), \
                 patch.object(tracker, "_emit_state_update", new=AsyncMock()):
                res = await tracker.scan_now(client=client)
                assert res["scanned_chats"] == 0
                assert client.get_messages.await_count == 0
                assert tracker._flood_wait_streak_by_user["default"] == 1
                assert tracker.last_scan_stats["last_error"] == "FloodWait (12s)"
                assert tracker._compute_next_scan_delay() == 600.0
        finally:
            await tracker.stop()

    asyncio.run(_run())
