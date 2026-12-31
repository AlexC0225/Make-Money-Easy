from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source


@pytest.mark.parametrize('price_age', [0, 600, None])
def test_member_switches_from_dated_daily_research_to_quality_labelled_quote_observation(client, browser_page, market_clock, quote_source, price_age):
    from playwright.sync_api import expect

    _, end = seed_trend_entry_history()
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    if price_age is None:
        quote_source['payload'].pop('timestamp')
    else:
        quote_source['payload']['timestamp'] = (market_clock['now'] - timedelta(seconds=price_age)).timestamp()
    batch = client.post('/api/v1/strategies/candidate-batches', json={
        'strategy_name': 'sma200_trend', 'codes': ['2330'],
    }).json()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f"{url}/signals?candidate_batch={batch['id']}")
    stock = page.get_by_role('article', name='股票 2330 研究詳情', exact=True)
    expect(stock.get_by_text('資料粒度：日線（1 日）', exact=True)).to_be_visible()
    expect(stock.get_by_text('價格所屬交易日：2025-10-09；來源僅提供日期，未推定盤中時間。', exact=True)).to_be_visible()
    expect(stock.get_by_text('資料時效：收盤資料，非即時報價', exact=True)).to_be_visible()
    assert '收盤分析 · 日線' in page.get_by_label('研究批次', exact=True).inner_text()
    page.get_by_label('分析情境', exact=True).select_option('intraday')
    expect(page.get_by_role('region', name='候選批次詳情', exact=True)).to_have_count(0)
    expect(page.get_by_role('button', name='盤中回測', exact=True)).to_be_disabled()
    expect(page.get_by_text('尚未建立可驗證的歷史分鐘資料與盤中策略；盤中回測不可用，不會改用日線。', exact=True)).to_be_visible()
    page.get_by_label('盤中觀察股票', exact=True).fill('2330')
    page.get_by_role('button', name='取得觀察報價', exact=True).click()
    observation = page.get_by_role('region', name='盤中報價觀察', exact=True)
    expect(observation.get_by_text('資料粒度：報價快照；不是歷史分鐘線。', exact=True)).to_be_visible()
    expect(observation.get_by_text('價格來源時間：', exact=False)).to_be_visible()
    expect(observation.get_by_text('價格年齡：', exact=False)).to_be_visible()
    reason = ('價格缺少可信的來源時間，不能用於成交。' if price_age is None else
              '價格已過期，不能用於成交。' if price_age else
              '價格在成交時效門檻內；實際成交仍需通過資金與持倉檢查。')
    expect(observation.get_by_text(reason, exact=True)).to_be_visible()
    expect(page.get_by_text('觀察報價已過期，顯示上次成功資料。', exact=True)).to_have_count(0)
    expect(observation.get_by_text('此報價僅供觀察，未執行分鐘線策略或歷史驗證。', exact=True)).to_be_visible()
    page.get_by_label('分析情境', exact=True).select_option('after_close')
    expect(stock.get_by_role('link', name='以此條件回測', exact=True)).to_be_visible()
    expect(observation).to_have_count(0)
    assert client.get('/api/v1/backtests').json() == []
    assert client.get('/api/v1/backtest-jobs').json() == []
    assert client.get('/api/v1/portfolio/orders').json() == []
    assert client.get('/api/v1/portfolio/trades').json() == []


def test_each_explicit_quote_request_refreshes_even_when_returning_to_a_cached_stock(client, browser_page, market_clock, quote_source):
    from playwright.sync_api import expect

    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/signals?candidate_context=intraday')
    for code, price in [('2330', '100'), ('2317', '110'), ('2330', '120')]:
        quote_source['payload']['realtime']['latest_trade_price'] = price
        quote_source['payload']['timestamp'] = market_clock['now'].timestamp()
        page.get_by_label('盤中觀察股票', exact=True).fill(code)
        page.get_by_role('button', name='取得觀察報價', exact=True).click()
        observation = page.get_by_role('region', name='盤中報價觀察', exact=True)
        expect(observation.get_by_role('heading', name=f'{code} · 盤中觀察', exact=True)).to_be_visible()
        expect(observation.get_by_text('觀察價格：', exact=False)).to_contain_text(price)
        expect(page.get_by_text('觀察報價已過期，顯示上次成功資料。', exact=True)).to_have_count(0)
