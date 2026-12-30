from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from backend.api.deps import get_twstock_client
from tests.auth_helpers import TEST_PASSWORD
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.backtests.test_backtest_funds import seed_rsi_entry_history
from tests.market.test_daily_data_readiness import market_clock
from tests.portfolio.test_member_portfolio import second_member
from tests.market.test_stocks import FakeTwStockClient


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_member_sees_shared_market_reason_separate_from_personal_holding_action(client, browser_page, market_clock):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    _, end = seed_rsi_entry_history()
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    with second_member(client)[0] as member:
        assert member.post('/api/v1/portfolio/bootstrap', json={
            'username': 'second', 'email': 'second@example.com',
            'initial_cash': 777_000, 'available_cash': 687_000,
            'positions': [{'code': '2330', 'quantity': 1000, 'avg_cost': 90, 'market_price': 100}],
        }).status_code == 200
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/signals')
    market = page.locator('section').filter(has=page.get_by_role('heading', name='市場股票候選', exact=True))
    personal = page.locator('section').filter(has=page.get_by_role('heading', name='個人持倉行動', exact=True))
    page.get_by_label('分析股票', exact=True).fill('2330')
    page.get_by_label('分析策略', exact=True).select_option('connors_rsi2_long')
    page.get_by_role('button', name='更新市場分析', exact=True).click()
    expect(market.get_by_text('策略理由：收盤價高於 200 日均線，且 RSI(2) 低於 5。', exact=True)).to_be_visible()
    page.get_by_role('button', name='更新個人行動', exact=True).click()
    expect(personal.get_by_text('策略理由：收盤價高於 200 日均線，且 RSI(2) 低於 5。', exact=True)).to_be_visible()
    page.get_by_role('button', name='登出', exact=True).click()
    page.get_by_label('帳號', exact=True).fill('second')
    page.get_by_label('密碼', exact=True).fill(TEST_PASSWORD)
    page.get_by_role('button', name='登入', exact=True).click()
    expect(page.get_by_role('link', name='股票研究', exact=True)).to_be_visible()
    page.goto(f'{url}/signals')
    expect(personal.get_by_text('尚無你的個人持倉行動，請更新分析或執行已啟用計畫。', exact=True)).to_be_visible()
    page.get_by_label('分析股票', exact=True).fill('2330')
    expect(page.get_by_label('分析策略', exact=True)).to_be_visible()
    page.get_by_label('分析策略', exact=True).select_option('connors_rsi2_long')
    page.get_by_role('button', name='更新個人行動', exact=True).click()
    expect(personal.get_by_text('策略理由：收盤價高於策略進場參考價，符合出場條件。', exact=True)).to_be_visible()
    expect(personal.get_by_text('分析時持倉：1,000 股；策略進場參考價 90。', exact=True)).to_be_visible()
    expect(personal.get_by_text('執行結果：尚未要求模擬交易。', exact=True)).to_be_visible()
    expect(market.get_by_text('策略理由：收盤價高於 200 日均線，且 RSI(2) 低於 5。', exact=True)).to_be_visible()
    assert page.context.request.get(f'{url}/api/v1/portfolio/trades').json() == []
