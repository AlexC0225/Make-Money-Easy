from backend.api.deps import get_twstock_client
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_stocks import FakeTwStockClient
from tests.research.test_technical_workspace import BREAKOUT, MOMENTUM, TREND, seed_pattern


def test_review_price_evidence_and_size_a_position(client, browser_page, market_clock):
    from playwright.sync_api import expect
    from backend.db.session import get_session_factory
    from backend.db.models.market_data import DailyPrice

    seed_pattern(market_clock)
    with get_session_factory()() as db:
        for i, bar in enumerate(db.query(DailyPrice).order_by(DailyPrice.trade_date)):
            bar.open_price = bar.close_price + (0.8 if i % 5 in (1, 3) else -0.7)
        db.commit()
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/research?view=chart&symbol=2330&candidate_strategy={TREND}')
    chart = page.get_by_role('region', name='日線技術分析')
    expect(chart.get_by_role('img', name='日 K 線與成交量')).to_be_visible()
    expect(chart.get_by_text('符合進場條件', exact=True)).to_be_visible()
    expect(chart.get_by_text('收盤價高於200 日簡單移動平均線', exact=True)).to_be_visible()
    expect(chart.get_by_text('持有理由', exact=True)).to_be_visible()
    expect(chart.get_by_text('退出條件', exact=True)).to_be_visible()
    expect(chart.get_by_text('20 日均量', exact=True)).to_be_visible()
    chart.get_by_role('button', name='20 日', exact=True).click()
    expect(chart.locator('[data-candle]')).to_have_count(20)
    chart.get_by_label('試算資金（元）').fill('100000')
    chart.get_by_label('單筆風險（%）').fill('1')
    chart.get_by_label('預計進場價').fill('100')
    chart.get_by_label('預計退出價').fill('95')
    expect(chart.get_by_role('status', name='試算結果')).to_contain_text('180 股')
    chart.get_by_label('預計退出價').fill('105')
    expect(chart.get_by_role('status', name='試算結果')).to_contain_text('退出價須低於進場價')
    chart.get_by_label('技術分析策略').select_option(BREAKOUT)
    expect(chart.get_by_text('收盤價高於前 20 日最高價', exact=True)).to_be_visible()
    expect(chart.locator('.daily-chart__levels')).to_be_visible()
    assert BREAKOUT in page.url
    chart.get_by_label('技術分析策略').select_option(MOMENTUM)
    expect(chart.get_by_text('21 個交易日前收盤價高於252 個交易日前收盤價', exact=True)).to_be_visible()
    expect(chart.locator('.daily-chart__levels')).to_have_count(0)
    expect(chart.get_by_label('預計退出價')).to_have_value('')
    page.set_viewport_size({'width': 390, 'height': 850})
    expect(chart.get_by_role('img', name='日 K 線與成交量')).to_be_visible()
    assert chart.evaluate('(node) => node.scrollWidth <= node.clientWidth + 1')


def test_saved_strategy_takes_priority_over_unsaved_draft_and_last_backtest(client, browser_page):
    from playwright.sync_api import expect

    page, url = browser_page
    enter_workspace(client, page, url)
    page.evaluate("localStorage.setItem('mme-backtest-strategy', 'donchian_20_10')")
    page.goto(f'{url}/dashboard')
    plan = page.get_by_role('combobox', name='目前策略', exact=True)
    plan.select_option(TREND)
    page.get_by_role('button', name='儲存策略設定', exact=True).click()
    expect(page.get_by_text('設定已儲存並生效。', exact=True)).to_be_visible()
    plan.select_option(BREAKOUT)
    page.get_by_role('link', name='檢視此策略回測', exact=True).click(timeout=5000)
    expect(page.get_by_label('回測策略', exact=True)).to_have_value(TREND)
