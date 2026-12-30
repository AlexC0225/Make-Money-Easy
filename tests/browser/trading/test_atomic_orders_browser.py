from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source
from tests.trading.test_atomic_orders import prepare_buy
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace


def test_member_sees_rejected_order_and_original_strategy_reason(client, browser_page, market_clock, quote_source):
    from playwright.sync_api import expect

    page, url = browser_page
    enter_workspace(client, page, url)
    request = prepare_buy(client, market_clock, quote_source)
    quote_source['payload']['realtime']['latest_trade_price'] = '300'
    assert client.post('/api/v1/strategies/run', json=request).json()['execution']['status'] == 'REJECTED'
    page.goto(f'{url}/signals')
    expect(page.get_by_role('heading', name='個人持倉行動', exact=True)).to_be_visible()
    expect(page.get_by_text('策略理由：收盤價 100 高於200 日簡單移動平均線 90.215。', exact=True)).to_be_visible()
    expect(page.get_by_text('執行結果：已拒絕，可用資金不足以支付買入金額與費用。', exact=True)).to_be_visible()
    expect(page.get_by_role('heading', name='模擬委託與拒單', exact=True)).to_be_visible()
    order_row = page.get_by_role('row').filter(has_text='可用資金不足以支付買入金額與費用。')
    expect(order_row.get_by_role('cell', name='已拒絕', exact=True)).to_be_visible()
    expect(order_row.get_by_role('cell', name='0', exact=True)).to_be_visible()
    page.reload()
    expect(page.get_by_role('row').filter(has_text='可用資金不足以支付買入金額與費用。')).to_be_visible()
