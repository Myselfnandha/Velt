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

def test_dock_breakpoint_boundary_1023_vs_1024(browser_context):
    page = browser_context.new_page()
    page.goto(BASE_URL)
    page.wait_for_selector("#cinema-files-catalog", timeout=15000)

    page.set_viewport_size({"width": 1023, "height": 900})
    page.wait_for_timeout(200)

    data_1023 = page.evaluate("""() => {
        const leftDock = document.querySelector('aside.slide-in-from-left-3');
        const docW = document.documentElement.scrollWidth;
        const winW = window.innerWidth;
        const pos = leftDock ? window.getComputedStyle(leftDock).position : null;
        return { docW, winW, pos, hasLeft: !!leftDock };
    }""")

    assert data_1023["docW"] <= data_1023["winW"] + 1
    assert data_1023["pos"] == "fixed"

    page.set_viewport_size({"width": 1024, "height": 900})
    page.wait_for_selector('aside.slide-in-from-right-3', timeout=5000)
    page.wait_for_timeout(200)

    data_1024 = page.evaluate("""() => {
        const leftDock = document.querySelector('aside.slide-in-from-left-3');
        const rightDock = document.querySelector('aside.slide-in-from-right-3');
        const catalog = document.querySelector('#cinema-files-catalog');

        const docW = document.documentElement.scrollWidth;
        const winW = window.innerWidth;

        const leftPos = leftDock ? window.getComputedStyle(leftDock).position : null;
        const rightPos = rightDock ? window.getComputedStyle(rightDock).position : null;

        const lRect = leftDock ? leftDock.getBoundingClientRect() : null;
        const rRect = rightDock ? rightDock.getBoundingClientRect() : null;
        const cRect = catalog ? catalog.getBoundingClientRect() : null;

        return {
            docW,
            winW,
            leftPos,
            rightPos,
            lRect,
            rRect,
            cRect
        };
    }""")

    assert data_1024["docW"] <= data_1024["winW"] + 1
    assert data_1024["leftPos"] == "static"
    assert data_1024["rightPos"] == "static"
    assert 235 <= data_1024["lRect"]["width"] <= 365
    assert 185 <= data_1024["rRect"]["width"] <= 265
    assert data_1024["cRect"]["width"] >= 480
    assert data_1024["lRect"]["right"] <= data_1024["cRect"]["left"] + 2
    assert data_1024["cRect"]["right"] <= data_1024["rRect"]["left"] + 2

    # Verify engineered dock close/open toggle round-trip via permanent dock toggle button
    page.click('button[aria-controls="telegram-chat-dock"]')
    page.wait_for_selector('button[aria-label="Open Channels & Chats Sidebar"]', timeout=3000)
    assert page.locator('aside#telegram-chat-dock').count() == 0

    page.click('button[aria-label="Open Channels & Chats Sidebar"]')
    page.wait_for_selector('aside#telegram-chat-dock', timeout=3000)
    assert page.locator('aside#telegram-chat-dock').count() == 1

    page.click('button[aria-controls="telegram-chat-dock"]')
    page.wait_for_selector('button[aria-label="Open Channels & Chats Sidebar"]', timeout=3000)
    page.click('button[aria-controls="telegram-chat-dock"]')
    page.wait_for_selector('aside#telegram-chat-dock', timeout=3000)

    # Verify Continue Watching dock uses the same toolbar close/open toggle without a side rail
    page.wait_for_selector('aside#continue-watching-dock', timeout=3000)
    page.click('button[aria-controls="continue-watching-dock"]')
    page.wait_for_selector('button[aria-label="Open Continue Watching"]', timeout=3000)
    assert page.locator('aside#continue-watching-dock').count() == 0

    page.click('button[aria-controls="continue-watching-dock"]')
    page.wait_for_selector('aside#continue-watching-dock', timeout=3000)
    assert page.locator('aside#continue-watching-dock').count() == 1

    page.close()

def test_dock_upper_bound_at_ultra_wide_viewports(browser_context):
    page = browser_context.new_page()
    page.goto(BASE_URL)
    page.wait_for_selector("#cinema-files-catalog", timeout=15000)

    for width in [1920, 2560]:
        page.set_viewport_size({"width": width, "height": 1080})
        page.wait_for_timeout(200)

        widths = page.evaluate("""() => {
            const leftDock = document.querySelector('aside.slide-in-from-left-3');
            const rightDock = document.querySelector('aside.slide-in-from-right-3');
            const catalog = document.querySelector('#cinema-files-catalog');

            const lRect = leftDock ? leftDock.getBoundingClientRect() : null;
            const rRect = rightDock ? rightDock.getBoundingClientRect() : null;
            const cRect = catalog ? catalog.getBoundingClientRect() : null;

            return {
                leftWidth: lRect ? lRect.width : 0,
                rightWidth: rRect ? rRect.width : 0,
                catWidth: cRect ? cRect.width : 0,
                docWidth: document.documentElement.scrollWidth,
                winWidth: window.innerWidth
            };
        }""")

        assert widths["docWidth"] <= widths["winWidth"] + 1
        assert widths["leftWidth"] <= 365
        assert widths["rightWidth"] <= 265
        assert widths["catWidth"] > (width - 680)

    page.close()

def test_element_hit_testing_checkbox_above_hover_overlay(browser_context):
    page = browser_context.new_page()
    page.goto(BASE_URL)
    page.wait_for_selector("#cinema-files-catalog", timeout=15000)

    cards = page.locator(".group.relative.rounded-2xl")
    assert cards.count() > 0

    first_card = cards.first
    first_card.scroll_into_view_if_needed()
    first_card.hover()
    page.wait_for_timeout(200)

    # Standalone checkbox buttons must never overlay cards; the grid card itself acts as the checkbox in Selection Mode
    assert page.locator(".cinema-media-card button.backdrop-blur-md").count() == 0

    page.locator('button[aria-label="Show checkboxes for grid selection"]').click()
    page.wait_for_timeout(150)

    hit_test = page.evaluate("""() => {
        const card = document.querySelector('.group.relative.rounded-2xl');
        if (!card) return null;

        const rect = card.getBoundingClientRect();
        const centerX = rect.left + rect.width / 2;
        const centerY = rect.top + 24;

        const topEl = document.elementFromPoint(centerX, centerY);
        const isSelfOrInside = topEl && (topEl === card || card.contains(topEl));

        const overlay = card.querySelector('.absolute.inset-0.bg-black\\\\/50') || card.querySelector('.group-hover\\\\:opacity-100');
        const overlayPointerEvents = overlay ? window.getComputedStyle(overlay).pointerEvents : null;

        return {
            role: card.getAttribute('role'),
            isSelfOrInside,
            topTag: topEl ? topEl.tagName : null,
            topClass: topEl ? topEl.className : null,
            overlayPointerEvents,
        };
    }""")

    assert hit_test is not None
    assert hit_test["role"] == "checkbox"
    assert hit_test["isSelfOrInside"], f"Hit test failed: element at card top is {hit_test['topTag']}.{hit_test['topClass']}"
    assert hit_test["overlayPointerEvents"] == "none"

    page.locator('button[aria-label="Hide grid selection checkboxes"]').click()
    page.close()

def test_movie_and_series_view_checkbox_event_isolation(browser_context):
    page = browser_context.new_page()
    page.goto(BASE_URL)
    page.wait_for_selector('[role="tablist"][aria-label="Video category filters"]', timeout=15000)

    playback_intercepted = []
    def on_request(req):
        url = req.url
        if "/api/media/vlc/launch" in url or "/api/media/play" in url:
            playback_intercepted.append(url)
        elif "/stream/" in url and not url.endswith("/thumb") and "/thumb" not in url:
            playback_intercepted.append(url)

    page.on("request", on_request)

    page.locator('button[aria-label="Show checkboxes for grid selection"]').click()
    page.wait_for_timeout(150)

    movie_tab = page.locator('button[role="tab"]:has-text("Movies")')
    assert movie_tab.count() > 0
    movie_tab.click()
    page.wait_for_timeout(400)

    movie_cards = page.locator('[role="checkbox"]')
    if movie_cards.count() > 0:
        card = movie_cards.first
        card.scroll_into_view_if_needed()

        before_count = len(playback_intercepted)
        card.click()
        page.wait_for_timeout(200)

        assert card.get_attribute("aria-checked") == "true"
        assert len(playback_intercepted) == before_count
        assert page.locator('[role="dialog"]').count() == 0

        card.click()
        page.wait_for_timeout(200)
        assert card.get_attribute("aria-checked") == "false"
        assert len(playback_intercepted) == before_count

    series_tab = page.locator('button[role="tab"]:has-text("Series / Episodes")')
    assert series_tab.count() > 0
    series_tab.click()
    page.wait_for_timeout(400)

    series_cards = page.locator('[role="checkbox"]')
    if series_cards.count() > 0:
        card = series_cards.first
        card.scroll_into_view_if_needed()

        before_count = len(playback_intercepted)
        card.click()
        page.wait_for_timeout(200)

        assert card.get_attribute("aria-checked") == "true"
        assert len(playback_intercepted) == before_count
        assert page.locator('[role="dialog"]').count() == 0

        card.click()
        page.wait_for_timeout(200)
        assert card.get_attribute("aria-checked") == "false"
        assert len(playback_intercepted) == before_count

    page.locator('button[aria-label="Hide grid selection checkboxes"]').click()
    page.close()

def test_category_tab_occlusion_of_navigation_controls_under_edge_widths(browser_context):
    page = browser_context.new_page()
    page.goto(BASE_URL)
    page.wait_for_selector('[role="tablist"][aria-label="Video category filters"]', timeout=15000)

    occlusion_records = []

    for width in [768, 900, 1024, 1200]:
        page.set_viewport_size({"width": width, "height": 900})
        page.wait_for_timeout(250)

        info = page.evaluate("""() => {
            const tabs = document.querySelector('[role="tablist"][aria-label="Video category filters"]');
            const rightControls = document.querySelector('.ml-auto');
            if (!tabs || !rightControls) return null;

            const tRect = tabs.getBoundingClientRect();
            const rRect = rightControls.getBoundingClientRect();

            const isHorizontallyOverlapping = (tRect.right > rRect.left && tRect.left < rRect.right);
            const isVerticallyOverlapping = (tRect.bottom > rRect.top && tRect.top < rRect.bottom);

            const viewModeLarge = rightControls.querySelector('button[aria-label="Switch to large grid layout"]');
            let topElAtLarge = null;
            if (viewModeLarge) {
                const lr = viewModeLarge.getBoundingClientRect();
                const top = document.elementFromPoint(lr.left + lr.width / 2, lr.top + lr.height / 2);
                topElAtLarge = top ? { tag: top.tagName, text: top.innerText, ariaLabel: top.getAttribute('aria-label') } : null;
            }

            return {
                width: window.innerWidth,
                tRect: { left: tRect.left, right: tRect.right, top: tRect.top, bottom: tRect.bottom },
                rRect: { left: rRect.left, right: rRect.right, top: rRect.top, bottom: rRect.bottom },
                isHorizontallyOverlapping,
                isVerticallyOverlapping,
                topElAtLarge
            };
        }""")

        assert info is not None
        if info["isHorizontallyOverlapping"] and info["isVerticallyOverlapping"]:
            occlusion_records.append(info)

    assert len(occlusion_records) == 0, f"Detected UI occlusion of navigation controls by centered category tabs: {occlusion_records}"
    page.close()
