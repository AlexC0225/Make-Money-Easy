from datetime import timedelta

from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from backend.services.market.twstock_client import TwStockClient


def test_member_sees_cached_price_age_and_execution_restriction(client, browser_page, market_clock, quote_source, monkeypatch):
    from playwright.sync_api import expect

    monkeypatch.setattr(TwStockClient, 'get_history_range', lambda *args, **kwargs: [])
    assert client.get('/api/v1/stocks/2330/quote?force_refresh=true').status_code == 200
    market_clock['now'] += timedelta(minutes=10)
    quote_source['payload']['timestamp'] = market_clock['now'].timestamp()
    quote_source['payload']['realtime']['latest_trade_price'] = '-'
    assert client.get('/api/v1/stocks/2330/quote?force_refresh=true').json()['freshness_status'] == 'stale'
    page, url = browser_page
    timezone_session = page.context.new_cdp_session(page)
    timezone_session.send('Emulation.setTimezoneOverride', {'timezoneId': 'America/New_York'})
    enter_workspace(client, page, url)
    page.goto(f'{url}/dashboard')
    page.get_by_role('button', name='重新整理報價', exact=True).click()
    expect(page.get_by_text('價格已過期，不能用於成交。', exact=True)).to_be_visible()
    expect(page.get_by_text('價格來源時間：2026/3/30 10:00:00（台灣時間）', exact=True)).to_be_visible()
    expect(page.get_by_text('系統取得時間：2026/3/30 10:10:00（台灣時間）', exact=True)).to_be_visible()
    expect(page.get_by_text('目前顯示的是快取報價。', exact=True)).to_be_visible()
    expect(page.get_by_text('成交時效上限：120 秒', exact=True)).to_be_visible()


def test_price_becomes_visibly_stale_even_when_auto_refresh_is_paused(client, browser_page, market_clock, quote_source, monkeypatch):
    from playwright.sync_api import expect
    from backend.config import get_settings

    monkeypatch.setenv('MME_QUOTE_MAX_AGE_SECONDS', '2')
    get_settings.cache_clear()
    monkeypatch.setattr(TwStockClient, 'get_history_range', lambda *args, **kwargs: [])
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/dashboard')
    page.get_by_role('button', name='已啟用自動刷新', exact=True).click()
    page.get_by_role('button', name='重新整理報價', exact=True).click()
    expect(page.get_by_text('價格在成交時效門檻內；實際成交仍需通過資金與持倉檢查。', exact=True)).to_be_visible()
    expect(page.get_by_text('價格已過期，不能用於成交。', exact=True)).to_be_visible(timeout=6000)
    def offline(_):
        raise RuntimeError('provider offline')
    monkeypatch.setattr('backend.services.market.twstock_client.twstock.realtime.get', offline)
    page.get_by_role('link', name='股票研究', exact=True).click()
    page.get_by_role('link', name='行情與理由', exact=True).click()
    with page.expect_response(lambda response: '/stocks/2330/quote' in response.url):
        page.get_by_role('button', name='重新整理報價', exact=True).click()
    expect(page.locator('.quote-card .info-card strong')).to_be_visible()
    assert page.locator('.quote-card .info-card strong').inner_text() == '價格已過期，不能用於成交。'
