import pytest

from app.api.deps import get_twstock_client
from tests.browser.test_backtest_funds_browser import enter_workspace
from tests.test_backtest_funds import seed_rsi_entry_history
from tests.test_daily_data_readiness import market_clock
from tests.test_stocks import FakeTwStockClient


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_member_checks_warmup_before_running_and_sees_saved_effective_interval(client, browser_page, market_clock):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    seed_rsi_entry_history()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_label('股票代碼 / 投資清單').fill('2330')
    page.get_by_label('回測策略').select_option('connors_rsi2_long')
    page.get_by_label('開始日期').fill('2025-01-02')
    page.get_by_label('結束日期').fill('2025-10-07')
    expect(page.get_by_role('button', name='開始回測', exact=True)).to_be_disabled()
    page.get_by_role('button', name='檢查回測資料', exact=True).click()
    expect(page.get_by_text('需要至少 200 筆暖機行情，目前只有 199 筆。', exact=True)).to_be_visible()
    expect(page.get_by_role('button', name='開始回測', exact=True)).to_be_disabled()
    page.get_by_label('結束日期').fill('2025-10-09')
    expect(page.get_by_text('條件已變更，請重新檢查回測資料。', exact=True)).to_be_visible()
    page.get_by_role('button', name='檢查回測資料', exact=True).click()
    report = page.get_by_role('region', name='執行前資料預檢', exact=True)
    expect(report.get_by_text('整體有效區間：2025-10-08 ～ 2025-10-09', exact=True)).to_be_visible()
    expect(report.get_by_text('暖機使有效起點延後；要求區間並非完整測試期間。', exact=True)).to_be_visible()
    page.get_by_role('button', name='開始回測', exact=True).click()
    saved = page.get_by_role('region', name='當次有效區間', exact=True)
    expect(saved.get_by_text('整體有效區間：2025-10-08 ～ 2025-10-09', exact=True)).to_be_visible()
    expect(saved.get_by_text('要求區間：2025-01-02 ～ 2025-10-09', exact=True)).to_be_visible()
    page.reload()
    expect(saved.get_by_text('整體有效區間：2025-10-08 ～ 2025-10-09', exact=True)).to_be_visible()
