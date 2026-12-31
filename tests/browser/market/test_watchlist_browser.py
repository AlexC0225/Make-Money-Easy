from backend.api.deps import get_twstock_client
from backend.db.models.watchlist import ResearchExclusion, WatchlistItem
from backend.db.session import get_session_factory
from backend.services.market import daily_data_readiness
from tests.browser.qa_artifacts import capture
from tests.browser.accounts.test_local_mode_browser import local_workspace  # noqa: F401
from tests.market.test_stocks import FakeTwStockClient
from tests.portfolio.test_holding_technicals import NOW, _history


def test_shared_watch_quotes_filter_navigation_removal_and_outage(local_workspace, browser_page, client, monkeypatch):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    with get_session_factory()() as db:
        for symbol, close in [('2330', 95), ('2317', 100)]:
            bars = _history(db, symbol, close)
            db.add(WatchlistItem(user_id=1, stock_id=bars[-1].stock_id))
            if symbol == '2330':
                db.add(ResearchExclusion(user_id=1, stock_id=bars[-1].stock_id))
        db.commit()
    page, url = browser_page
    calls = []
    page.on('request', lambda r: calls.append(r.url))
    page.goto(url + '/research?view=watchlist&owner=YA')
    table = page.get_by_role('table', name='台股關注清單')
    expect(table).to_contain_text('-5.00%')
    expect(table).to_contain_text('0.00%')
    expect(table).to_contain_text(NOW.date().isoformat())
    expect(table.get_by_role('img')).to_have_count(2)
    expect(table).to_contain_text('已排除研究')
    assert len([x for x in calls if '/watchlist/quotes' in x]) == 1
    assert not any('/market/intraday' in x for x in calls)
    table.get_by_role('button', name='單日漲跌').click()
    expect(table.locator('tbody tr').first).to_contain_text('2317')
    table.get_by_role('button', name='單日漲跌').click()
    expect(table.locator('tbody tr').first).to_contain_text('2330')
    tape = table.get_by_role('link', name='2330 分時走勢').get_attribute('href')
    assert all(x in tape for x in ('market=TW', 'symbol=2330', 'owner=YA', 'group=watch'))
    page.get_by_text('已排除的台股', exact=False).click()
    page.get_by_role('button', name='恢復參考').click()
    expect(table).not_to_contain_text('已排除研究')
    switch = page.get_by_role('group', name='關注市場')
    switch.get_by_role('button', name='美股').click()
    expect(table).to_have_count(0)
    expect(page.get_by_text('尚未關注美股。', exact=False)).to_be_visible()
    page.get_by_label('美股代碼', exact=True).fill('brk.b')
    page.get_by_role('button', name='加入關注').click()
    us = page.get_by_role('table', name='美股關注清單')
    expect(us).to_contain_text('BRK-B')
    expect(us.locator('.wl-close')).to_have_text('—')
    expect(us.locator('.wl-issue')).to_be_visible()
    expect(us).not_to_contain_text('2330')
    expect(us.get_by_role('img')).to_have_count(0)
    assert 'market=US' in us.get_by_role('link', name='BRK-B 分時走勢').get_attribute('href')
    page.get_by_role('group', name='帳戶範圍').get_by_role('button', name='CCC').click()
    expect(us).to_be_visible()
    assert 'owner=CCC' in us.get_by_role('link', name='BRK-B 分時走勢').get_attribute('href')
    us.get_by_role('button', name='移除關注 BRK-B').click()
    expect(us).to_have_count(0)
    page.get_by_role('button', name='復原', exact=True).click()
    expect(us).to_contain_text('BRK-B')
    expect(us.locator('tbody tr')).to_have_count(1)
    link = us.get_by_role('link', name='BRK-B 分時走勢').get_attribute('href')
    assert 'market=US' in link and 'owner=CCC' in link
    capture(page, 'market-watch-restore')
    switch.get_by_role('button', name='台股').click()
    expect(table).to_contain_text('-5.00%')
    for width in (320, 390, 768, 1100):
        page.set_viewport_size({'width': width, 'height': 850})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
        assert table.evaluate('t => t.scrollWidth <= t.clientWidth + 1')
    page.route('**/watchlist/quotes?*', lambda route: route.fulfill(status=503, json={}))
    reload_button = page.get_by_role('button', name='重新讀取清單與收盤資料')
    reload_button.click()
    expect(page.get_by_role('alert')).to_contain_text('暫時讀不到收盤資料')
    expect(table).not_to_contain_text('-5.00%')
    expect(table.get_by_role('link', name='2330 分時走勢')).to_be_visible()
    page.unroute('**/watchlist/quotes?*')
    reload_button.click()
    expect(table).to_contain_text('-5.00%')
