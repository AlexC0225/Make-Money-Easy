from app.api.deps import get_twstock_client
from tests.browser.test_backtest_funds_browser import enter_workspace
from tests.test_automation_job_results import prepare_mixed_execution
from tests.test_daily_data_readiness import market_clock
from tests.test_quote_freshness import quote_source
from tests.test_durable_job_progress import MixedHistoryClient


def test_sync_partial_result_survives_navigation_and_can_be_found_after_clearing_banner(client, browser_page):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = MixedHistoryClient
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/setup')
    page.get_by_label('覆蓋同步標的').fill('2330,2317')
    page.get_by_label('開始日期', exact=True).fill('2026-03-24')
    page.get_by_label('結束日期', exact=True).fill('2026-03-26')
    page.get_by_role('button', name='同步歷史資料', exact=True).click()
    expect(page.get_by_text('部分完成', exact=True)).to_be_visible()
    page.get_by_role('link', name='工作臺', exact=True).click()
    expect(page.get_by_text('同步歷史區間部分完成', exact=True)).to_be_visible()
    page.reload()
    expect(page.get_by_text('同步歷史區間部分完成', exact=True)).to_be_visible()
    page.get_by_role('link', name='前往同步頁', exact=True).click()
    page.get_by_role('button', name='清除同步狀態', exact=True).click()
    history = page.get_by_role('region', name='同步任務歷史', exact=True)
    history.get_by_role('button', name='查看同步結果', exact=True).first.click()
    detail = page.get_by_role('region', name='同步任務詳情', exact=True)
    expect(detail.get_by_text('部分完成', exact=True)).to_be_visible()
    expect(detail.get_by_text('History source unavailable for 2317.', exact=True)).to_be_visible()


def test_member_can_reopen_actual_execution_counts_after_reload(client, browser_page, market_clock, quote_source, monkeypatch):
    from playwright.sync_api import expect

    prepare_mixed_execution(client, market_clock, quote_source, monkeypatch)
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/dashboard')
    page.get_by_role('button', name='手動執行計畫', exact=True).click()
    detail = page.get_by_role('region', name='策略任務詳情', exact=True)
    expect(detail.get_by_text('部分完成', exact=True)).to_be_visible()
    expect(detail.get_by_text('評估 4 · 符合條件 3 · 成交 1 · 跳過 1 · 失敗 3', exact=True)).to_be_visible()
    expect(detail.get_by_text('無法取得可用報價，未執行成交。', exact=True)).to_be_visible()
    page.reload()
    expect(detail.get_by_text('評估 4 · 符合條件 3 · 成交 1 · 跳過 1 · 失敗 3', exact=True)).to_be_visible()
    page.get_by_role('link', name='策略訊號', exact=True).click()
    page.get_by_role('link', name='工作臺', exact=True).click()
    history = page.get_by_role('region', name='策略任務歷史', exact=True)
    history.get_by_role('button', name='查看策略結果', exact=True).first.click()
    expect(detail.get_by_text('部分完成', exact=True)).to_be_visible()
