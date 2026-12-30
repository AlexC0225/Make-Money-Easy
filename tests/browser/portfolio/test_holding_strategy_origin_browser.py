from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source
from tests.portfolio.test_holding_strategy_origin import enter_and_switch, next_session


def test_held_stock_shows_original_strategy_despite_a_new_plan(client, browser_page, market_clock, quote_source):
    from playwright.sync_api import expect

    enter_and_switch(client, market_clock, quote_source)
    next_session(market_clock, quote_source)
    assert client.get('/api/v1/stocks/2330/quote?force_refresh=true').json()['executable']
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/investments')
    page.get_by_role('button', name='手動執行計畫', exact=True).click()
    detail = page.get_by_role('region', name='策略任務詳情')
    expect(detail.get_by_text('沿用進場策略 · 康納斯 RSI(2) 日線做多 v1', exact=True)).to_be_visible()
    expect(detail.get_by_text('已評估：賣出', exact=True)).to_be_visible()
    page.reload()
    expect(detail.get_by_text('沿用進場策略 · 康納斯 RSI(2) 日線做多 v1', exact=True)).to_be_visible()
