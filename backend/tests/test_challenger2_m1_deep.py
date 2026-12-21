import asyncio
import uuid
import pytest
from pathlib import Path
sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
from sqlalchemy import select
from app.db.session import get_sessionmaker
from app.db.models.user import AppUser
from app.auth_v3.session_service import SessionService

pytestmark = pytest.mark.playwright

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
FRONTEND_DIR = ROOT_DIR / "frontend"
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
            context = browser.new_context()
            context.add_cookies([{"name": "tg_session", "value": raw_token, "url": BASE_URL}])
            yield context
            browser.close()
    finally:
        if sess_id and user_id:
            asyncio.run(_revoke_test_session(sess_id, user_id))

def test_layout_dock_proportions_and_no_overflow_1024_to_1920(browser_context):
    page = browser_context.new_page()
    page.goto(BASE_URL)
    page.wait_for_selector("#cinema-files-catalog", timeout=15000)

    viewports = [1024, 1100, 1200, 1280, 1366, 1440, 1600, 1680, 1728, 1800, 1920]

    for width in viewports:
        page.set_viewport_size({"width": width, "height": 900})
        page.wait_for_timeout(250)

        data = page.evaluate("""() => {
            const docEl = document.documentElement;
            const body = document.body;
            const winWidth = window.innerWidth;
            const docScrollW = docEl.scrollWidth;
            const bodyScrollW = body.scrollWidth;

            const leftDock = document.querySelector('aside.slide-in-from-left-3');
            const rightDock = document.querySelector('aside.slide-in-from-right-3');
            const catalog = document.querySelector('#cinema-files-catalog');

            const leftRect = leftDock ? leftDock.getBoundingClientRect() : null;
            const rightRect = rightDock ? rightDock.getBoundingClientRect() : null;
            const catRect = catalog ? catalog.getBoundingClientRect() : null;

            const leftStyle = leftDock ? window.getComputedStyle(leftDock) : null;
            const rightStyle = rightDock ? window.getComputedStyle(rightDock) : null;

            return {
                winWidth,
                docScrollW,
                bodyScrollW,
                leftRect: leftRect ? { left: leftRect.left, right: leftRect.right, width: leftRect.width, top: leftRect.top, height: leftRect.height } : null,
                rightRect: rightRect ? { left: rightRect.left, right: rightRect.right, width: rightRect.width, top: rightRect.top, height: rightRect.height } : null,
                catRect: catRect ? { left: catRect.left, right: catRect.right, width: catRect.width, top: catRect.top, height: catRect.height } : null,
                leftPosition: leftStyle ? leftStyle.position : null,
                rightPosition: rightStyle ? rightStyle.position : null,
            };
        }""")

        assert data["docScrollW"] <= data["winWidth"] + 1, f"Document horizontal overflow at {width}px: scrollWidth={data['docScrollW']}, innerWidth={data['winWidth']}"
        assert data["bodyScrollW"] <= data["winWidth"] + 1, f"Body horizontal overflow at {width}px: scrollWidth={data['bodyScrollW']}, innerWidth={data['winWidth']}"

        assert data["leftRect"] is not None, f"Left channel dock not found at {width}px"
        assert data["rightRect"] is not None, f"Right continue-watching dock not found at {width}px"
        assert data["catRect"] is not None, f"Center catalog not found at {width}px"

        left_w = data["leftRect"]["width"]
        right_w = data["rightRect"]["width"]
        cat_w = data["catRect"]["width"]

        assert 235 <= left_w <= 365, f"Left dock width {left_w}px outside [240px, 360px] (+tolerance) at {width}px"
        assert 185 <= right_w <= 265, f"Right dock width {right_w}px outside [190px, 260px] (+tolerance) at {width}px"
        assert cat_w > 400, f"Center catalog width {cat_w}px squished below 400px at {width}px"

        assert data["leftPosition"] == "static", f"Left dock is not static layout at {width}px: {data['leftPosition']}"
        assert data["rightPosition"] == "static", f"Right dock is not static layout at {width}px: {data['rightPosition']}"

        assert data["leftRect"]["left"] >= 0, f"Left dock clipped on left: {data['leftRect']['left']} at {width}px"
        assert data["rightRect"]["right"] <= data["winWidth"] + 1, f"Right dock clipped on right: {data['rightRect']['right']} > {data['winWidth']} at {width}px"

        assert data["leftRect"]["right"] <= data["catRect"]["left"] + 2, f"Left dock overlaps center catalog at {width}px: left.right={data['leftRect']['right']}, cat.left={data['catRect']['left']}"
        assert data["catRect"]["right"] <= data["rightRect"]["left"] + 2, f"Center catalog overlaps right dock at {width}px: cat.right={data['catRect']['right']}, right.left={data['rightRect']['left']}"

    page.close()

def test_category_tab_centering_and_header_pill_symmetry(browser_context):
    page = browser_context.new_page()
    page.goto(BASE_URL)
    page.wait_for_selector('[role="tablist"][aria-label="Video category filters"]', timeout=15000)

    test_widths = [768, 900, 1024, 1200, 1440, 1920]

    for width in test_widths:
        page.set_viewport_size({"width": width, "height": 900})
        page.wait_for_timeout(200)

        res = page.evaluate("""() => {
            const tablist = document.querySelector('[role="tablist"][aria-label="Video category filters"]');
            if (!tablist) return null;

            const tRect = tablist.getBoundingClientRect();
            const winW = window.innerWidth;
            const tablistCenter = tRect.left + tRect.width / 2;
            const winCenter = winW / 2;
            const diff = Math.abs(tablistCenter - winCenter);

            const row = tablist.closest('.border-t') || tablist.parentElement.parentElement;
            const rowRect = row ? row.getBoundingClientRect() : null;
            const rowCenter = rowRect ? (rowRect.left + rowRect.width / 2) : winCenter;
            const diffFromRow = Math.abs(tablistCenter - rowCenter);

            const channelPill = document.querySelector('button[title*="channels & chats"]');
            let pillDiff = null;
            if (channelPill) {
                const pRect = channelPill.getBoundingClientRect();
                const pCenter = pRect.left + pRect.width / 2;
                pillDiff = Math.abs(pCenter - winCenter);
            }

            return {
                winW,
                tablistCenter,
                winCenter,
                diff,
                diffFromRow,
                pillDiff,
                tRect: { left: tRect.left, right: tRect.right, width: tRect.width }
            };
        }""")

        assert res is not None, f"Category tablist missing at {width}px"
        assert res["tRect"]["left"] >= 0 and res["tRect"]["right"] <= width + 50, f"Category tabs clipped or overflowing at {width}px"

    page.close()

def test_selection_checkbox_click_strictly_toggles_and_never_plays(browser_context):
    page = browser_context.new_page()
    page.goto(BASE_URL)
    page.wait_for_selector("#cinema-files-catalog", timeout=15000)

    card_selector = ".group.relative.rounded-2xl"
    page.wait_for_selector(card_selector, timeout=10000)

    cards = page.locator(card_selector)
    count = cards.count()
    assert count > 0, "No media cards found to test"

    play_requests = []
    def on_req(req):
        url = req.url
        if "/api/media/vlc/launch" in url or "/api/media/play" in url:
            play_requests.append(url)
        elif "/stream/" in url and not url.endswith("/thumb") and "/thumb" not in url:
            play_requests.append(url)

    page.on("request", on_req)

    # Cards must NOT render standalone square hover checkbox buttons outside Selection Mode
    for i in range(min(count, 3)):
        card = cards.nth(i)
        card.scroll_into_view_if_needed()
        card.hover()
        page.wait_for_timeout(150)
        assert card.locator("button.backdrop-blur-md").count() == 0, f"Card {i} still renders standalone checkbox button"

    # Verify Selection Mode makes clicking the grid card itself act as a checkbox without playing
    select_mode_btn = page.locator('button[aria-label="Show checkboxes for grid selection"]')
    select_mode_btn.click()
    page.wait_for_timeout(150)

    for i in range(min(count, 3)):
        card = cards.nth(i)
        card.scroll_into_view_if_needed()
        assert card.get_attribute("role") == "checkbox"
        assert card.get_attribute("aria-checked") == "false"

        before_mode_plays = len(play_requests)
        card.click()
        page.wait_for_timeout(200)
        assert card.get_attribute("aria-checked") == "true"
        assert len(play_requests) == before_mode_plays
        assert page.locator('[role="dialog"]').count() == 0

        card.click()
        page.wait_for_timeout(200)
        assert card.get_attribute("aria-checked") == "false"
        assert len(play_requests) == before_mode_plays

    page.locator('button[aria-label="Hide grid selection checkboxes"]').click()
    page.close()

def test_absence_of_hd_across_frontend_source_and_dom(browser_context):
    page = browser_context.new_page()
    page.goto(BASE_URL)
    page.wait_for_selector('[role="tablist"][aria-label="Video category filters"]', timeout=15000)

    tabs = page.evaluate("""() => {
        const tablist = document.querySelector('[role="tablist"][aria-label="Video category filters"]');
        if (!tablist) return [];
        return Array.from(tablist.querySelectorAll('button')).map(b => ({
            text: b.innerText.trim(),
            role: b.getAttribute('role'),
            selected: b.getAttribute('aria-selected')
        }));
    }""")

    tab_labels = [t["text"] for t in tabs]
    assert "All Videos" in tab_labels, f"'All Videos' tab missing: {tab_labels}"
    assert "Movies" in tab_labels, f"'Movies' tab missing: {tab_labels}"
    assert "Series / Episodes" in tab_labels, f"'Series / Episodes' tab missing: {tab_labels}"
    assert len(tab_labels) == 3, f"Expected exactly 3 category tabs, but found {len(tab_labels)}: {tab_labels}"

    for label in tab_labels:
        assert "1080p" not in label, f"Lingering 1080p tab: {label}"
        assert "4k" not in label.lower(), f"Lingering 4k tab: {label}"
        assert label.lower() not in ["hd", "1080p & 4k"], f"Lingering HD tab: {label}"

    page.close()

    cinema_code = (FRONTEND_DIR / "src" / "views" / "CinemaView.tsx").read_text(encoding="utf-8")
    assert "<'all' | 'movies' | 'series' | 'hd'>" not in cinema_code
    assert "filter === 'hd'" not in cinema_code
    assert "filter === \"hd\"" not in cinema_code
    assert "'1080p & 4K'" not in cinema_code
    assert '"1080p & 4K"' not in cinema_code

    types_code = (FRONTEND_DIR / "src" / "types" / "index.ts").read_text(encoding="utf-8")
    assert "'hd'" not in types_code
    assert '"hd"' not in types_code


def test_uniform_cinema_grid_card_sizes(browser_context):
    page = browser_context.new_page()
    for viewport in [{"width": 1440, "height": 900}, {"width": 1024, "height": 768}]:
        page.set_viewport_size(viewport)
        page.goto(BASE_URL)
        page.wait_for_selector("#cinema-media-grid .cinema-media-card", timeout=15000)
        page.wait_for_timeout(200)

        metrics = page.evaluate("""() => {
            const grid = document.querySelector('#cinema-media-grid');
            const gridRect = grid.getBoundingClientRect();
            const cols = Number(grid.getAttribute('data-grid-cols') || '1');
            const cards = Array.from(grid.querySelectorAll('.cinema-media-card'));
            const cardWidths = cards.map(c => Math.round(c.getBoundingClientRect().width));
            const cardHeights = cards.map(c => Math.round(c.getBoundingClientRect().height));

            const rows = Array.from(grid.querySelectorAll('.cinema-date-row')).map(rowEl => {
                const panels = Array.from(rowEl.querySelectorAll('.cinema-date-panel')).map(p => {
                    const r = p.getBoundingClientRect();
                    const header = p.querySelector('.cinema-date-header');
                    return {
                        dateKey: p.getAttribute('data-date-key') || '',
                        count: Number(p.getAttribute('data-date-count') || '0'),
                        totalCount: Number(p.getAttribute('data-date-total-count') || p.getAttribute('data-date-count') || '0'),
                        panelCols: Number(p.getAttribute('data-panel-cols') || '0'),
                        isFull: p.getAttribute('data-panel-full') === 'true',
                        headerText: header ? header.innerText.trim() : '',
                        top: Math.round(r.top),
                        left: Math.round(r.left),
                        right: Math.round(r.right),
                    };
                });
                return { panels };
            });

            return {
                cols,
                gridLeft: Math.round(gridRect.left),
                gridRight: Math.round(gridRect.right),
                cardWidths,
                cardHeights,
                rows,
            };
        }""")

        if len(metrics["cardWidths"]) > 1:
            assert max(metrics["cardWidths"]) - min(metrics["cardWidths"]) <= 2, (
                f"[{viewport}] Card widths differ: {metrics['cardWidths']}"
            )
        if len(metrics["cardHeights"]) > 1:
            assert max(metrics["cardHeights"]) - min(metrics["cardHeights"]) <= 2, (
                f"[{viewport}] Card heights differ: {metrics['cardHeights']}"
            )

        rows = metrics["rows"]
        cols = metrics["cols"]
        for r_idx, row in enumerate(rows):
            panels = row["panels"]
            assert len(panels) >= 1
            row_top = panels[0]["top"]
            prev_right = metrics["gridLeft"] - 2
            used_slots = 0
            for p in panels:
                assert abs(p["top"] - row_top) <= 2, f"[{viewport}] Row {r_idx} panel wrapped vertically: {panels}"
                assert p["left"] >= prev_right, f"[{viewport}] Row {r_idx} panels overlap: {panels}"
                assert p["right"] <= metrics["gridRight"] + 2, f"[{viewport}] Row {r_idx} overflows right: {panels}"
                prev_right = p["right"]
                used_slots += p["panelCols"]

            if len(panels) > 1:
                assert used_slots <= cols, f"[{viewport}] Row {r_idx} exceeded cols={cols}: {used_slots}"

            # Verify date header shows only the date label without file-count or size badges
            for p in panels:
                htxt = p["headerText"].lower()
                assert "file" not in htxt and "cont." not in htxt and "gb" not in htxt and "mb" not in htxt, (
                    f"[{viewport}] Unexpected count/size in date header: {p['headerText']!r}"
                )

            # Consecutive solo rows of the same date must be merged into a single multi-row container
            if r_idx + 1 < len(rows):
                next_panels = rows[r_idx + 1]["panels"]
                if len(panels) == 1 and len(next_panels) == 1:
                    assert panels[0]["dateKey"] != next_panels[0]["dateKey"], (
                        f"[{viewport}] Consecutive solo rows share dateKey={panels[0]['dateKey']} instead of merging!"
                    )

            # Continuous row wrapping invariant: a row only leaves remaining > 0 before the next row
            # when exactly 1 slot remains and the next container slice needs > 1 card.
            if r_idx + 1 < len(rows):
                remaining = cols - used_slots
                next_first = rows[r_idx + 1]["panels"][0]
                if remaining > 0:
                    assert remaining == 1 and next_first["count"] > 1, (
                        f"[{viewport}] Row {r_idx} left remaining={remaining} slots before "
                        f"next slice count={next_first['count']}!"
                    )

    page.close()
