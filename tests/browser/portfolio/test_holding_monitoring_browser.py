from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source
from tests.portfolio.test_holding_monitoring import prepare_holdings
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace


def test_member_sees_persistent_unevaluated_holding_and_latest_attempt(client, browser_page, market_clock, quote_source):
    from playwright.sync_api import expect
    from backend.db.session import get_engine

    page, url = browser_page
    enter_workspace(client, page, url)
    prepare_holdings(client, market_clock, quote_source, entry_candidate=False)
    with get_engine().begin() as connection:
        connection.exec_driver_sql('DELETE FROM daily_prices')
    page.goto(f'{url}/investments')
    expect(page.get_by_text('尚未執行持倉評估', exact=True)).to_be_visible()
    page.get_by_role('button', name='手動執行計畫', exact=True).click()
    expect(page.get_by_role('region', name='策略任務詳情', exact=True)).to_be_visible()
    holding_row = page.get_by_role('table').filter(has=page.get_by_role('columnheader', name='最近持倉評估')).get_by_role('row').filter(has_text='2330')
    expect(holding_row.get_by_text('未完成評估', exact=True)).to_be_visible()
    expect(holding_row.get_by_text('2025/10/10 10:00:00', exact=True)).to_be_visible()
    expect(holding_row.get_by_text('行情未涵蓋預期資料日，請重新同步。', exact=True)).to_be_visible()
    page.reload()
    expect(holding_row.get_by_text('未完成評估', exact=True)).to_be_visible()
