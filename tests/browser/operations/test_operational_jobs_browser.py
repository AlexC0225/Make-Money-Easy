from backend.api.deps import get_twstock_client
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.trading.test_automation_job_results import prepare_mixed_execution
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source
from tests.operations.test_durable_job_progress import InvalidStockSource, MixedHistoryClient
from tests.market.test_stocks import FakeTwStockClient


def test_failed_sync_does_not_claim_to_be_running_after_reload(client, browser_page):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = InvalidStockSource
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/setup')
    page.get_by_role('button', name='更新股票池', exact=True).click()
    expect(page.get_by_text('更新股票池失敗', exact=True)).to_be_visible()
    expect(page.locator('.global-sync-banner')).not_to_contain_text('目前正在同步')
    page.reload()
    expect(page.get_by_text('更新股票池失敗', exact=True)).to_be_visible()
    expect(page.locator('.global-sync-banner')).not_to_contain_text('目前正在同步')
    expect(page.get_by_text('失敗。逐檔結果與錯誤原因保存在同步任務歷史。', exact=True)).to_be_visible()


def test_skipped_sync_history_explains_the_reason_in_chinese_after_reload(client, browser_page):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    request = {'codes': ['2330'], 'start_date': '2026-03-24', 'end_date': '2026-03-26'}
    assert client.post('/api/v1/jobs/sync/history-range', json=request).status_code == 200
    repeated = client.post('/api/v1/jobs/sync/history-range', json=request)
    assert repeated.status_code == 200, repeated.text
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f"{url}/setup?sync_run={repeated.json()['run_id']}")
    detail = page.get_by_role('region', name='同步任務詳情', exact=True)
    expect(detail.get_by_text('指定期間的歷史資料已備妥，略過重複同步。', exact=True)).to_be_visible()
    page.reload()
    expect(detail.get_by_text('指定期間的歷史資料已備妥，略過重複同步。', exact=True)).to_be_visible()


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
    page.get_by_role('link', name='我的投資', exact=True).click()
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
    expect(detail).to_contain_text('無法取得可用報價，未執行成交。')
    page.reload()
    expect(detail.get_by_text('評估 4 · 符合條件 3 · 成交 1 · 跳過 1 · 失敗 3', exact=True)).to_be_visible()
    page.get_by_role('link', name='股票研究', exact=True).click()
    page.get_by_role('link', name='我的投資', exact=True).click()
    history = page.get_by_role('region', name='策略任務歷史', exact=True)
    history.get_by_role('button', name='查看策略結果', exact=True).first.click()
    expect(detail.get_by_text('部分完成', exact=True)).to_be_visible()
