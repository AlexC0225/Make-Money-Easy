"""Daily close page with real local API and isolated public data."""
from backend.db.session import get_session_factory
from backend.services.market import daily_data_readiness, us_monitor
from backend.services.market.us_daily import Bar
from backend.services.market.us_sessions import expected_close, sessions_through
from tests.browser.accounts.test_local_mode_browser import local_workspace
from tests.market.test_market_coverage import DAYS, NOW, seed


SOURCE = 'https://openapi.twse.com.tw/v1/opendata/t187ap04_L'


def _event(name, code, subject, category):
    return dict(name=name, symbol=code, announced_at=NOW.isoformat(), published=NOW.date().isoformat(),
                fetched_at=NOW.isoformat(), category=category, source=SOURCE, subject=subject,
                description=name + '的公告全文', origin='archive')


def _us_movers(*, now, movers_only):
    assert movers_only
    day = expected_close(now)
    bars = [Bar(d, 100, 110, 90, 108, 500) for d in sessions_through(day, 21)]
    bars[-1] = Bar(day, 100, 115, 99, 112, 1000)
    stock = dict(name='Apple Inc.', bars=bars, as_of=day.isoformat())
    return dict(expected_date=day.isoformat(), movers=['AAPL'], stocks={'AAPL': stock},
                movers_sources=['https://finance.yahoo.com/markets/stocks/gainers/'], movers_issue=None)


def test_public_market_page_with_no_account_snapshot(local_workspace, browser_page, monkeypatch):
    from playwright.sync_api import expect

    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    monkeypatch.setattr(us_monitor, 'read_us_monitor', _us_movers)
    with get_session_factory()() as db:
        seed(db, '2330', DAYS[-21:], last=104, industry='半導體業')
        seed(db, '2317', DAYS[-21:], last=97, industry='電子業')
        db.commit()
    page, url = browser_page
    requests = []
    page.on('request', lambda request: requests.append(request.url))
    events = dict(live_available=False, warning='僅能查看本機存檔。', source=SOURCE,
                  rows=[_event('甲公司', '2330', '取得訂單', '營運'), _event('乙公司', '2317', '更正公告', '澄清與更正')])
    page.route('**/market/events', lambda route: route.fulfill(json=events))
    page.goto(url + '/research?view=market')
    desk = page.locator('.market-pulse')
    expect(desk.get_by_role('heading', name='市場盤後')).to_be_visible()
    expect(desk.get_by_text('50.0%', exact=True)).to_be_visible()
    expect(desk.get_by_text('2 億', exact=True)).to_be_visible()
    assert all(value not in desk.inner_text() for value in ('CCC', 'YA', '現金', '持股'))
    desk.get_by_role('button', name='電子業').click()
    expect(desk.locator('a[href="/research?view=chart&symbol=2317"]').first).to_be_visible()
    expect(desk.get_by_text('僅能查看本機存檔。')).to_be_visible()
    desk.get_by_role('button', name='營運', exact=True).click()
    expect(desk.get_by_text('更正公告')).to_have_count(0)
    desk.get_by_text('展開核對', exact=True).click()
    expect(desk.get_by_text('甲公司的公告全文')).to_be_visible()
    expect(desk.locator('a[href="' + SOURCE + '"]').first).to_be_visible()
    expect(desk.get_by_role('link', name='核對基本面')).to_have_attribute('href', '/research?view=revenue&symbol=2330')
    expect(desk.get_by_role('link', name='基本面與營收')).to_have_count(0)
    desk.get_by_role('button', name='美股 · 異動榜').click()
    expect(desk.get_by_text('1 檔放量突破', exact=False)).to_be_visible()
    expect(desk.locator('a[href="/research?view=us&symbol=AAPL"]').first).to_be_visible()
    expect(desk.get_by_text('最新事件')).to_have_count(0)
    page.set_viewport_size({'width': 375, 'height': 800})
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
    desk.get_by_role('button', name='台股 · 上市與上櫃').click()
    expect(desk.locator('a[href="/research?view=candidates"]')).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
    assert not any(path in request for request in requests
                   for path in ('/api/v1/personal-assets', '/api/v1/desk/opportunities', '/api/v1/market/coverage'))

    # Stock pages may request coverage and account data. Only the market overview above is public.
    def expect_taiwan_filters():
        expect(desk.get_by_role('button', name='電子業')).to_have_attribute('aria-pressed', 'true')
        expect(desk.get_by_role('button', name='營運', exact=True)).to_have_attribute('aria-pressed', 'true')
        expect(desk.get_by_text('更正公告')).to_have_count(0)
        expect(desk.locator('.pulse-leaders a[href="/research?view=chart&symbol=2317"]')).to_be_visible()

    expect_taiwan_filters()
    desk.locator('.pulse-leaders a').first.click()
    page.wait_for_url('**/research?view=chart&symbol=2317*')
    page.go_back()
    expect_taiwan_filters()
    desk.get_by_role('button', name='美股 · 異動榜').click()
    desk.locator('.pulse-leaders a[href="/research?view=us&symbol=AAPL"]').click()
    page.wait_for_url('**/research?view=us&symbol=AAPL*')
    page.go_back()
    expect(desk.get_by_role('button', name='美股 · 異動榜')).to_have_attribute('aria-pressed', 'true')
    expect(desk.locator('.pulse-leaders a[href="/research?view=us&symbol=AAPL"]')).to_be_visible()
    page.set_viewport_size({'width': 1440, 'height': 900})
    desk.get_by_role('button', name='台股 · 上市與上櫃').click()
    expect_taiwan_filters()
    page.route('**/market/revenue', lambda route: route.fulfill(status=503, json={}))
    desk.get_by_text('展開核對', exact=True).click()
    desk.get_by_role('link', name='核對基本面').click()
    page.wait_for_url('**/research?view=revenue&symbol=2330*')
    page.go_back()
    expect_taiwan_filters()
    desk.get_by_role('button', name='全部', exact=True).click()
    expect(desk.get_by_text('更正公告')).to_be_visible()


def test_market_summary_and_event_outages_are_independent(local_workspace, browser_page, monkeypatch):
    from playwright.sync_api import expect

    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    with get_session_factory()() as db:
        seed(db, '2330', DAYS[-2:], last=104, industry='半導體業')
        db.commit()
    page, url = browser_page
    page.route('**/market/events', lambda route: route.fulfill(status=503, json={}))
    page.route('**/desk/pulse', lambda route: route.fulfill(status=503, json={}))
    page.goto(url + '/research?view=market')
    desk = page.locator('.market-pulse')
    expect(desk.get_by_role('button', name='重試事件')).to_be_visible()
    expect(desk.get_by_role('button', name='重試市場摘要')).to_be_visible()
    page.unroute('**/desk/pulse')
    desk.get_by_role('button', name='重試市場摘要').click()
    expect(desk.get_by_text('100.0%', exact=True)).to_be_visible()
    expect(desk.get_by_text('量比待核對')).to_be_visible()
    desk.get_by_role('button', name='美股 · 異動榜').click()
    expect(desk.get_by_text('美股異動榜未核對', exact=False)).to_be_visible()
    expect(desk.get_by_text('0 檔放量突破', exact=False)).to_have_count(0)
    desk.get_by_role('button', name='回到台股').click()
    expect(desk.get_by_text('100.0%', exact=True)).to_be_visible()
