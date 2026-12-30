from backend.api.deps import get_twstock_client
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.market.test_daily_data_readiness import market_clock
from tests.research.test_research_history import HistoricalFeed


def test_member_prepares_missing_history_from_backtest_without_setting_sync_ranges(client, browser_page, market_clock):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = HistoricalFeed
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_label('股票代碼 / 投資清單').fill('2330')
    page.get_by_label('回測策略').select_option('connors_rsi2_long')
    page.get_by_label('開始日期').fill('2025-10-08')
    page.get_by_label('結束日期').fill('2025-10-10')
    page.get_by_role('button', name='自動補齊並檢查', exact=True).click(timeout=5000)
    expect(page.get_by_text('2330 已補入 201 筆日線', exact=True)).to_be_visible()
    expect(page.get_by_text('整體有效區間：2025-10-08 ～ 2025-10-09')).to_be_visible()
    expect(page.get_by_role('button', name='開始回測', exact=True)).to_be_enabled()
    page.get_by_label('開始日期').fill('2025-10-07')
    expect(page.get_by_role('button', name='開始回測', exact=True)).to_be_disabled()
    expect(page.get_by_text('2330 已補入 201 筆日線', exact=True)).not_to_be_visible()
