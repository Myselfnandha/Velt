import asyncio
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
from sqlalchemy import select

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db.models.user import AppUser
from app.db.session import get_sessionmaker
from app.auth_v3.session_service import SessionService

pytestmark = pytest.mark.playwright
BASE_URL = "http://localhost:8088"


async def _create_test_session():
    sm = get_sessionmaker()
    async with sm() as session:
        res = await session.execute(select(AppUser).limit(1))
        user = res.scalar_one_or_none()
        if not user:
            return None, None, None
        raw_token, sess = await SessionService.create_session(session, user.id)
        await session.commit()
        return raw_token, str(sess.id), str(user.id)


async def _revoke_test_session(sess_id: str, user_id: str):
    sm = get_sessionmaker()
    async with sm() as session:
        await SessionService.revoke_session(session, uuid.UUID(sess_id), uuid.UUID(user_id))
        await session.commit()


@pytest.fixture(scope="module")
def browser_context():
    raw_token, sess_id, user_id = asyncio.run(_create_test_session())
    if not raw_token:
        pytest.skip("No AppUser found in database for Playwright session")
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            context.add_cookies([{"name": "tg_session", "value": raw_token, "url": BASE_URL}])
            yield context
            browser.close()
    finally:
        if sess_id and user_id:
            asyncio.run(_revoke_test_session(sess_id, user_id))


def _mock_catalog_payload():
    now_2026 = int(datetime(2026, 5, 10, 12, 0, tzinfo=timezone.utc).timestamp())
    ts_2024 = int(datetime(2024, 7, 15, 12, 0, tzinfo=timezone.utc).timestamp())
    ts_2022 = int(datetime(2022, 3, 20, 12, 0, tzinfo=timezone.utc).timestamp())
    return {
        "chat_id": "me",
        "canonical_chat_id": "me",
        "count": 5,
        "videos": [
            {
                "chat_id": "me",
                "message_id": 5005,
                "filename": "SKLink files Jailer 2 (2026).mkv",
                "size": 1_800_000_000,
                "duration": 7200,
                "width": 1920,
                "height": 1080,
                "resolution": "1080p",
                "date": now_2026,
            },
            {
                "chat_id": "me",
                "message_id": 5004,
                "filename": "Celebrity Master Chef (2026) S01 EP28 TRUE 10.mkv",
                "size": 900_000_000,
                "duration": 2740,
                "width": 1920,
                "height": 1080,
                "resolution": "1080p",
                "date": now_2026 - 3600,
            },
            {
                "chat_id": "me",
                "message_id": 5003,
                "filename": "SKLink files Heart Beat (2026) S03 EP 65 68 combined.mkv",
                "size": 1_200_000_000,
                "duration": 3100,
                "width": 1280,
                "height": 720,
                "resolution": "720p",
                "date": now_2026 - 7200,
            },
            {
                "chat_id": "me",
                "message_id": 5006,
                "filename": "SKLink Office Heart Beat (2026) S03 EP 45 48 TR.mkv",
                "size": 1_150_000_000,
                "duration": 3000,
                "width": 1920,
                "height": 1080,
                "resolution": "1080p",
                "date": now_2026 - 7800,
            },
            {
                "chat_id": "me",
                "message_id": 5007,
                "filename": "SonyTamizh Heart Beat (2025) S02 EP 73 76 108.mkv",
                "size": 1_250_000_000,
                "duration": 3050,
                "width": 1920,
                "height": 1080,
                "resolution": "1080p",
                "date": now_2026 - 8200,
            },
            {
                "chat_id": "me",
                "message_id": 5008,
                "filename": "SKLink Office The Court (2026) S01 EP 17 20 TRU.mkv",
                "size": 980_000_000,
                "duration": 2500,
                "width": 1920,
                "height": 1080,
                "resolution": "1080p",
                "date": now_2026 - 8600,
            },
            {
                "chat_id": "me",
                "message_id": 5009,
                "filename": "Movies Tamizhaa Stranger Things (2025) S05 EP 05 07.mkv",
                "size": 1_600_000_000,
                "duration": 3600,
                "width": 1920,
                "height": 1080,
                "resolution": "1080p",
                "date": now_2026 - 9000,
            },
            {
                "chat_id": "me",
                "message_id": 5010,
                "filename": "Stranger Things (2025) V3S05EP 08 HDR.mkv",
                "size": 1_700_000_000,
                "duration": 3700,
                "width": 1920,
                "height": 1080,
                "resolution": "1080p",
                "date": now_2026 - 9200,
            },
            {
                "chat_id": "me",
                "message_id": 5011,
                "filename": "org Lost in Space S03E08 Audio.mkv",
                "size": 850_000_000,
                "duration": 2800,
                "width": 1920,
                "height": 1080,
                "resolution": "1080p",
                "date": now_2026 - 9500,
            },
            {
                "chat_id": "me",
                "message_id": 5012,
                "filename": "Space S01E10 HindiNewMovies Hin Eng.mkv",
                "size": 650_000_000,
                "duration": 2100,
                "width": 1280,
                "height": 720,
                "resolution": "720p",
                "date": now_2026 - 9800,
            },
            {
                "chat_id": "me",
                "message_id": 5013,
                "filename": "Team HDT Viduthalai Part 1 (2024) 1.mkv",
                "size": 2_100_000_000,
                "duration": 9000,
                "width": 1920,
                "height": 1080,
                "resolution": "1080p",
                "date": ts_2024 + 3600,
            },
            {
                "chat_id": "me",
                "message_id": 5014,
                "filename": "ViP LinkzZ Hitler (2024) 1 x2.mkv",
                "size": 1_500_000_000,
                "duration": 7200,
                "width": 1920,
                "height": 1080,
                "resolution": "1080p",
                "date": ts_2024 + 7200,
            },
            {
                "chat_id": "me",
                "message_id": 5002,
                "filename": "Older.Upload.Movie.2025.720p.mp4",
                "size": 1_100_000_000,
                "duration": 6400,
                "width": 1280,
                "height": 720,
                "resolution": "720p",
                "date": ts_2024,
            },
            {
                "chat_id": "me",
                "message_id": 5000,
                "filename": "Avengers Endgame (2019) Tam T.mkv",
                "size": 3_740_000_000,
                "duration": 10800,
                "width": 1920,
                "height": 1080,
                "resolution": "1080p",
                "date": now_2026 - 10800,
            },
            {
                "chat_id": "me",
                "message_id": 5001,
                "filename": "Classic.Feature.1080p.mkv",
                "size": 2_200_000_000,
                "duration": 5900,
                "width": 1920,
                "height": 1080,
                "resolution": "1080p",
                "date": ts_2022,
            },
        ],
    }


def test_grid_badges_vlc_movies_series_and_settings_layout(browser_context):
    page = browser_context.new_page()
    mock_data = _mock_catalog_payload()

    def _route_videos(route):
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(mock_data),
        )

    page.route("**/api/media/videos/**", _route_videos)
    page.goto(BASE_URL, wait_until="domcontentloaded")
    page.wait_for_selector("#cinema-files-catalog", timeout=15000)

    # Ensure mocked cards rendered in All Videos grid
    page.wait_for_selector("text=S01", timeout=10000)
    page.wait_for_selector("text=EP28", timeout=10000)
    page.wait_for_selector("text=EP65-68", timeout=10000)

    # 1. Verify Season (left) and Episode (right) split badges and no Year overlay badge
    overlay_check = page.evaluate("""() => {
        const s01 = Array.from(document.querySelectorAll('span')).find(el => el.textContent?.trim() === 'S01');
        const ep28 = Array.from(document.querySelectorAll('span')).find(el => el.textContent?.trim() === 'EP28');
        const cardOverlay = s01 ? s01.closest('.z-40') : null;
        const yearBadges = cardOverlay
            ? Array.from(cardOverlay.querySelectorAll('span')).filter(el => /^(19|20)\\d{2}$/.test(el.textContent?.trim() || ''))
            : [];
        const vlcBtn = Array.from(document.querySelectorAll('button')).find(btn => btn.getAttribute('aria-label')?.includes('Play') && btn.textContent?.includes('VLC'));
        const fdmBtn = Array.from(document.querySelectorAll('button')).find(btn => btn.getAttribute('aria-label')?.includes('FDM'));
        const dlLink = Array.from(document.querySelectorAll('a')).find(a => a.getAttribute('aria-label')?.startsWith('Download'));
        const card = vlcBtn?.closest('.cinema-media-card');
        const titleEl = card?.querySelector('.line-clamp-1');
        const footerEl = vlcBtn?.parentElement;
        const vlcBg = vlcBtn ? getComputedStyle(vlcBtn).backgroundColor : null;
        const fdmBg = fdmBtn ? getComputedStyle(fdmBtn).backgroundColor : null;
        const dlBg = dlLink ? getComputedStyle(dlLink).backgroundColor : null;
        const vlcRect = vlcBtn?.getBoundingClientRect();
        const fdmRect = fdmBtn?.getBoundingClientRect();
        const dlRect = dlLink?.getBoundingClientRect();
        const titleRect = titleEl?.getBoundingClientRect();
        const footerRect = footerEl?.getBoundingClientRect();
        return {
            hasBoth: Boolean(s01 && ep28),
            sBox: s01 ? s01.getBoundingClientRect() : null,
            eBox: ep28 ? ep28.getBoundingClientRect() : null,
            yearCount: yearBadges.length,
            vlcBg,
            fdmBg,
            dlBg,
            vlcWidth: vlcRect ? vlcRect.width : 0,
            fdmWidth: fdmRect ? fdmRect.width : 0,
            dlWidth: dlRect ? dlRect.width : 0,
            vlcHeight: vlcRect ? vlcRect.height : 0,
            fdmHeight: fdmRect ? fdmRect.height : 0,
            titleHeight: titleRect ? titleRect.height : 0,
            titleToFooterGap: (footerRect && titleRect) ? (footerRect.top - titleRect.bottom) : 999,
            gridText: document.querySelector('#cinema-files-catalog')?.textContent || '',
        };
    }""")
    assert overlay_check["hasBoth"] is True
    assert overlay_check["eBox"]["x"] > overlay_check["sBox"]["x"] + overlay_check["sBox"]["width"]
    assert overlay_check["yearCount"] == 0, f"Unexpected year badge in thumbnail overlay: {overlay_check}"
    assert overlay_check["vlcBg"] != "rgba(0, 0, 0, 0)" and overlay_check["vlcBg"] == overlay_check["fdmBg"] == overlay_check["dlBg"], (
        f"VLC button pill bg should match FDM and DL: {overlay_check}"
    )
    assert abs(overlay_check["vlcWidth"] - overlay_check["fdmWidth"]) <= 2, f"VLC and FDM button widths should match: {overlay_check}"
    assert abs(overlay_check["fdmWidth"] - overlay_check["dlWidth"]) <= 2, f"FDM and DL button widths should match: {overlay_check}"
    assert abs(overlay_check["vlcHeight"] - overlay_check["fdmHeight"]) <= 1, f"VLC and FDM button heights should match: {overlay_check}"
    assert overlay_check["titleHeight"] <= 24, f"Grid title should be compact single-line without blank space: {overlay_check}"
    assert overlay_check["titleToFooterGap"] <= 16, f"Grid title-to-footer gap should be compact: {overlay_check}"
    assert "Heart Beat" in overlay_check["gridText"]
    assert "files Heart Beat" not in overlay_check["gridText"]
    assert "Celebrity Master Chef" in overlay_check["gridText"]
    assert "TRUE 10" not in overlay_check["gridText"]
    assert "Jailer 2" in overlay_check["gridText"]

    # Verify Fit, Dense & Files Table View VLC pill consistency too
    for mode_label in [
        "Switch to screen-fit compact grid",
        "Switch to dense grid layout",
        "Switch to files table layout",
    ]:
        mode_btn = page.locator(f'button[aria-label="{mode_label}"]').first
        assert mode_btn.count() == 1, f"Missing view toggle button: {mode_label}"
        mode_btn.click()
        page.wait_for_timeout(150)
        vlc_info = page.evaluate("""() => {
            const vlcBtn = Array.from(document.querySelectorAll('button')).find(btn => (btn.getAttribute('title') || '').includes('VLC') && btn.textContent?.includes('VLC'));
            const card = vlcBtn?.closest('.cinema-media-card');
            const btnRect = vlcBtn?.getBoundingClientRect();
            const cardRect = card?.getBoundingClientRect();
            return {
                bg: vlcBtn ? getComputedStyle(vlcBtn).backgroundColor : null,
                fitsCard: !cardRect || !btnRect || (btnRect.right <= cardRect.right + 1 && vlcBtn.scrollWidth <= vlcBtn.clientWidth + 2),
            };
        }""")
        assert vlc_info["bg"] and vlc_info["bg"] != "rgba(0, 0, 0, 0)", f"{mode_label} VLC button should have secondary pill bg: {vlc_info}"
        assert vlc_info["fitsCard"] is True, f"{mode_label} VLC button should fit compact card without clipping: {vlc_info}"
    large_btn = page.locator('button[aria-label="Switch to large grid layout"]').first
    assert large_btn.count() == 1
    large_btn.click()
    page.wait_for_timeout(150)

    # Verify inline selection action buttons appear to the left of Done with no dedicated second bar
    page.locator('button[aria-label="Show checkboxes for grid selection"]').click()
    page.wait_for_timeout(150)
    checkboxes = page.locator('#cinema-media-grid [role="checkbox"]')
    assert checkboxes.count() >= 2
    checkboxes.nth(0).click()
    checkboxes.nth(1).click()
    page.wait_for_timeout(150)

    for vp, expect_labels in [
        ({"width": 1280, "height": 800}, False),
        ({"width": 1440, "height": 900}, True),
        ({"width": 1920, "height": 1080}, True),
    ]:
        page.set_viewport_size(vp)
        page.wait_for_timeout(150)
        sel_layout = page.evaluate("""() => {
            const group = document.querySelector('[role="group"][aria-label="Selected video actions"]');
            const doneBtn = document.querySelector('button[aria-label="Hide grid selection checkboxes"]');
            const headerBar = doneBtn ? doneBtn.closest('.rounded-xl') : null;
            const m3uBtn = group?.querySelector('button[aria-label="Export selected videos as .M3U playlist"]');
            const fdmSelBtn = group?.querySelector('button[aria-label="Download selected videos with FDM"]');
            const clearBtn = group?.querySelector('button[aria-label="Clear selection"]');
            const gRect = group?.getBoundingClientRect();
            const dRect = doneBtn?.getBoundingClientRect();
            const hRect = headerBar?.getBoundingClientRect();
            const m3uLabel = m3uBtn?.querySelector('span');
            const fdmLabel = fdmSelBtn?.querySelector('span');
            const clearLabel = clearBtn?.querySelector('span');
            const isVisible = (el) => Boolean(el && getComputedStyle(el).display !== 'none');
            return {
                hasGroup: Boolean(group && m3uBtn && fdmSelBtn && clearBtn && doneBtn),
                hasDedicatedBar: document.body.innerText.includes('video(s) selected'),
                isLeftOfDone: Boolean(gRect && dRect && gRect.right <= dRect.left + 1),
                sameRowAsDone: Boolean(gRect && dRect && Math.abs(gRect.top - dRect.top) <= 6),
                headerSingleRow: Boolean(hRect && hRect.height <= 64),
                overflowX: document.documentElement.scrollWidth > window.innerWidth,
                labelsVisible: isVisible(m3uLabel) && isVisible(fdmLabel) && isVisible(clearLabel),
            };
        }""")
        assert sel_layout["hasGroup"] is True, f"Missing inline selection action buttons at {vp}: {sel_layout}"
        assert sel_layout["hasDedicatedBar"] is False, f"Dedicated selection bar should be removed: {sel_layout}"
        assert sel_layout["isLeftOfDone"] is True, f"Selection actions must sit to the left of Done at {vp}: {sel_layout}"
        assert sel_layout["sameRowAsDone"] is True, f"Selection actions should be on the same row as Done at {vp}: {sel_layout}"
        assert sel_layout["headerSingleRow"] is True, f"Header wrapped instead of staying single line at {vp}: {sel_layout}"
        assert sel_layout["overflowX"] is False, f"Horizontal overflow at {vp}: {sel_layout}"
        assert sel_layout["labelsVisible"] is expect_labels, f"Short labels mismatch at {vp}: {sel_layout}"

    page.locator('button[aria-label="Clear selection"]').click()
    page.wait_for_timeout(120)
    assert page.locator('[role="group"][aria-label="Selected video actions"]').count() == 0
    page.locator('button[aria-label="Hide grid selection checkboxes"]').click()
    page.wait_for_timeout(120)

    # 2. Movies Category: Split View default, no Bundled/Flat Movies buttons, upload-year descending sort
    page.locator('button[role="tab"]:has-text("Movies")').click()
    page.wait_for_selector("select[aria-label='Sort Movie Collections By']", timeout=5000)

    movies_state = page.evaluate("""() => {
        const buttons = Array.from(document.querySelectorAll('button')).map(b => b.textContent?.trim() || '');
        const sortVal = document.querySelector("select[aria-label='Sort Movie Collections By']")?.value;
        const collectionButtons = buttons.filter(t => /Movies/.test(t));
        const bodyText = document.body.innerText;
        const movieVlcBtn = Array.from(document.querySelectorAll('button[title="Play in VLC"]')).find(b => b.textContent?.includes('VLC'));
        const movieVlcBg = movieVlcBtn ? getComputedStyle(movieVlcBtn).backgroundColor : null;
        return {
            hasBundledBtn: buttons.includes('Bundled'),
            hasFlatMoviesBtn: buttons.includes('Flat Movies'),
            hasSelectCollectionLabel: bodyText.includes('Select Collection'),
            sortVal,
            movieVlcBg,
            collectionText: collectionButtons.join(' | '),
        };
    }""")
    assert movies_state["hasBundledBtn"] is False
    assert movies_state["hasFlatMoviesBtn"] is False
    assert movies_state["hasSelectCollectionLabel"] is True
    assert movies_state["sortVal"] == "upload-year-desc"
    if movies_state["movieVlcBg"] is not None:
        assert movies_state["movieVlcBg"] != "rgba(0, 0, 0, 0)", f"Movies Split VLC button should use secondary pill bg: {movies_state}"
    idx_2026 = movies_state["collectionText"].find("2026 Movies")
    idx_2025 = movies_state["collectionText"].find("2025 Movies")
    idx_2022 = movies_state["collectionText"].find("2022 Movies")
    idx_2019 = movies_state["collectionText"].find("2019 Movies")
    assert idx_2026 != -1 and idx_2025 != -1 and idx_2022 != -1 and idx_2019 != -1
    assert idx_2026 < idx_2025 < idx_2022 < idx_2019, f"Expected descending year order from filename & upload year: {movies_state['collectionText']}"

    # 3. Series / Episodes Category: wider Web Series dock, filename-based canonical series grouping, no Flat Episodes
    page.set_viewport_size({"width": 1440, "height": 900})
    page.locator('button[role="tab"]:has-text("Series / Episodes")').click()
    page.wait_for_selector("button:has-text('Stacked Bundles')", timeout=5000)
    page.wait_for_timeout(200)
    series_check = page.evaluate("""() => {
        const buttons = Array.from(document.querySelectorAll('button')).map(b => b.textContent?.trim() || '');
        const dockHeader = Array.from(document.querySelectorAll('span')).find(s => /Web Series \\(\\d+\\)/.test(s.textContent?.trim() || ''));
        const dockEl = dockHeader ? dockHeader.closest('.shrink-0') : null;
        const dockRect = dockEl ? dockEl.getBoundingClientRect() : null;
        const showTitles = dockEl
            ? Array.from(dockEl.querySelectorAll('button .font-semibold')).map(el => el.textContent?.trim() || '')
            : [];
        return {
            hasFlatEpisodes: buttons.includes('Flat Episodes'),
            hasSplitView: buttons.includes('Split View'),
            hasStackedBundles: buttons.includes('Stacked Bundles'),
            dockWidth: dockRect ? Math.round(dockRect.width) : 0,
            showTitles,
        };
    }""")
    assert series_check["hasFlatEpisodes"] is False
    assert series_check["hasSplitView"] is True
    assert series_check["hasStackedBundles"] is True
    assert series_check["dockWidth"] >= 270, f"Web Series dock should be slightly wider (~288px at 1440px): {series_check}"
    expected_shows = ["Celebrity Master Chef", "Heart Beat", "The Court", "Stranger Things", "Lost in Space", "Space"]
    for title in expected_shows:
        assert title in series_check["showTitles"], f"Missing canonical show '{title}' in {series_check['showTitles']}"
    for forbidden in ["SKLink Office Heart Beat", "SonyTamizh Heart Beat", "SKLink Office The Court", "Stranger Things V3", "org Lost in Space", "Viduthalai", "Hitler"]:
        assert forbidden not in series_check["showTitles"], f"Dirty/false-positive show '{forbidden}' leaked into {series_check['showTitles']}"
    assert len(series_check["showTitles"]) == len(expected_shows), f"Unexpected duplicate/fragmented shows: {series_check['showTitles']}"

    # 4. Settings Grid Alignment & Smooth Scrolling
    settings_nav = page.locator("button:has-text('Settings'), [role='tab']:has-text('Settings')").first
    settings_nav.click()
    page.wait_for_timeout(400)

    for vp in [{"width": 1280, "height": 800}, {"width": 1920, "height": 1080}]:
        page.set_viewport_size(vp)
        page.wait_for_timeout(200)
        settings_layout = page.evaluate("""() => {
            const heading = Array.from(document.querySelectorAll('h1,h2')).find(h => h.textContent?.includes('Settings'));
            const container = heading?.closest('.w-full');
            const grid = container?.querySelector('.grid');
            const cards = grid ? Array.from(grid.children).map(el => el.getBoundingClientRect()) : [];
            const distinctLefts = new Set(cards.map(r => Math.round(r.left)));
            const scrollHost = container?.closest('.overflow-y-auto');
            if (scrollHost) scrollHost.scrollTop = 180;
            return {
                hasGrid: Boolean(grid),
                cardCount: cards.length,
                distinctColCount: distinctLefts.size,
                overflowX: document.documentElement.scrollWidth > window.innerWidth,
                canScrollY: scrollHost ? scrollHost.scrollHeight > scrollHost.clientHeight : false,
                scrolledTop: scrollHost ? scrollHost.scrollTop : 0,
                hasSmoothScroll: scrollHost ? scrollHost.className.includes('cinema-scroll-smooth') : false,
            };
        }""")
        assert settings_layout["hasGrid"] is True
        assert settings_layout["overflowX"] is False
        assert settings_layout["distinctColCount"] >= 2, f"Cards should spread into multi-column grid at {vp}: {settings_layout}"
        assert settings_layout["hasSmoothScroll"] is True

    # 5. Multi-Account Turbo (3-account cap) + Single-flight QR start + 2FA hint/Back/410 recovery + Primary OTP 2FA
    mock_sec_status = {
        "enabled": True,
        "authenticated": True,
        "primary_authenticated": True,
        "total_logged_in": 2,
        "max_extra_accounts": 2,
        "user": {
            "slot": 2,
            "id": 2002,
            "name": "Second Account",
            "first_name": "Second",
            "username": "second_tg",
            "phone": "+919******2222",
            "is_premium": False,
        },
        "accounts": [
            {
                "slot": 2,
                "id": 2002,
                "name": "Second Account",
                "first_name": "Second",
                "username": "second_tg",
                "phone": "+919******2222",
                "is_premium": False,
            },
        ],
    }

    turbo_qr_start_count = 0
    turbo_qr_poll_count = 0

    def _handle_turbo_qr_start(route):
        nonlocal turbo_qr_start_count, turbo_qr_poll_count
        turbo_qr_start_count += 1
        turbo_qr_poll_count = 0
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"status": "waiting", "slot": 3, "qr_image": "data:image/png;base64,iVBORw0KGgo="}),
        )

    def _handle_turbo_qr_status(route):
        nonlocal turbo_qr_poll_count
        turbo_qr_poll_count += 1
        if turbo_qr_poll_count == 1:
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({
                    "status": "2fa_required",
                    "slot": 3,
                    "hint": "turbo-hint",
                    "message": "2FA required",
                }),
            )
            return
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"status": "waiting", "slot": 3}),
        )

    page.route(
        "**/api/auth/secondary/status",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(mock_sec_status),
        ),
    )
    page.route("**/api/auth/turbo/accounts/add/qr/start", _handle_turbo_qr_start)
    page.route("**/api/auth/turbo/accounts/add/qr/status", _handle_turbo_qr_status)
    page.route(
        "**/api/auth/turbo/accounts/add/cancel",
        lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"status": "cancelled"})),
    )
    page.route(
        "**/api/auth/turbo/accounts/add/session-string",
        lambda route: route.fulfill(
            status=409,
            content_type="application/json",
            body=json.dumps({"detail": "This Telegram account (@second_tg) is already logged in as your Turbo Account #2. Please connect a different Telegram account."}),
        ),
    )

    page.reload(wait_until="domcontentloaded")
    page.locator("button:has-text('Settings'), [role='tab']:has-text('Settings')").first.click()
    page.wait_for_selector("text=Second Account", timeout=10000)
    page.wait_for_selector("text=2x Active", timeout=5000)

    page.get_by_role("button", name="Add Another Account").first.click()
    page.wait_for_selector("text=Add Another Turbo Account", timeout=5000)
    page.wait_for_selector("text=max 3 total", timeout=5000)

    # 5a. Poll transitions QR -> 2FA (showing hint), Back button returns cleanly to Scan QR tab, and only 1 initial start happened
    page.wait_for_selector("text=Hint: turbo-hint", timeout=5000)
    assert turbo_qr_start_count == 1, f"Expected single-flight initial QR start, got {turbo_qr_start_count}"
    page.get_by_role("button", name="Back").click()
    page.wait_for_selector("img[alt='Secondary Account QR Login']", timeout=5000)

    # 5b. Verify String tab submits to add-account endpoint & surfaces duplicate rejection cleanly
    page.get_by_role("button", name="String", exact=True).click()
    page.locator("textarea").fill("duplicate_session_test_token")
    page.get_by_role("button", name="Link Secondary Account").or_(page.locator("button[type='submit']")).click()
    page.wait_for_selector("text=already logged in", timeout=5000)
    page.keyboard.press("Escape")

    # 5c. Primary AuthModal: single-flight QR, Phone OTP -> 2fa_required transition, 410 expiry reset
    primary_qr_starts = 0
    auth_ok_after_otp = False

    def _mock_auth_status(route):
        payload = {"authenticated": True, "first_name": "Demo", "username": "demo_user"} if auth_ok_after_otp else {"authenticated": False}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(payload))

    page.route("**/api/auth/status", _mock_auth_status)
    page.route(
        "**/api/auth/qr/start",
        lambda route: (
            globals().__setitem__("_unused", 0),
            route.fulfill(status=200, content_type="application/json", body=json.dumps({"status": "waiting", "qr_image": "data:image/png;base64,iVBORw0KGgo="})),
        ),
    )

    def _handle_primary_qr_start(route):
        nonlocal primary_qr_starts
        primary_qr_starts += 1
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"status": "waiting", "qr_image": "data:image/png;base64,iVBORw0KGgo="}))

    page.unroute("**/api/auth/qr/start")
    page.route("**/api/auth/qr/start", _handle_primary_qr_start)
    page.route("**/api/auth/qr/status", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"status": "waiting"})))
    page.route("**/api/auth/qr/cancel", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"status": "cancelled"})))
    page.route("**/api/auth/send-code", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"success": True, "phone_code_hash": "h123"})))
    page.route("**/api/auth/sign-in", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"status": "2fa_required", "hint": "otp-hint"})))
    page.route("**/api/auth/2fa", lambda route: route.fulfill(status=410, content_type="application/json", body=json.dumps({"detail": "Telegram 2FA session expired. Please sign in again."})))

    page.reload(wait_until="domcontentloaded")
    page.locator("header button").filter(has_text="Connect Telegram").or_(page.locator("button:has-text('Sign In')")).first.click()
    page.wait_for_selector("text=Connect Telegram MTProto", timeout=5000)
    page.wait_for_timeout(400)
    assert primary_qr_starts == 1, f"Expected single primary QR start, got {primary_qr_starts}"

    page.get_by_role("button", name="Phone Number").click()
    page.locator("input[type='tel']").fill("+919876543210")
    page.get_by_role("button", name="Send Verification Code").click()
    page.wait_for_selector("text=Verification Code", timeout=5000)

    page.locator("input[placeholder='12345']").fill("54321")
    page.get_by_role("button", name="Sign In").click()
    page.wait_for_selector("text=2FA Cloud Password", timeout=5000)
    page.wait_for_selector("text=Hint: otp-hint", timeout=5000)

    # 410 expiry returns user out of broken 2FA form back to phone step
    page.locator("input[type='password']").fill("badpw")
    page.get_by_role("button", name="Unlock Account").click()
    page.wait_for_selector("text=Telegram 2FA session expired", timeout=5000)
    page.wait_for_selector("text=Send Verification Code", timeout=5000)

    page.close()
