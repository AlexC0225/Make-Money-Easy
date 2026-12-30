from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.trading.test_automation_job_results import prepare_mixed_execution
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source


def test_member_sees_replayed_execution_and_original_after_reloading(client, browser_page, market_clock, quote_source, monkeypatch):
    from playwright.sync_api import expect

    prepare_mixed_execution(client, market_clock, quote_source, monkeypatch)
    first = client.post('/api/v1/jobs/run/automation').json()
    original = next(row['execution_identity']['original_signal_id'] for row in first['execution_details'] if row['code'] == '2317')
    for code in ['2330', '2454', '0050', '6505']:
        assert client.delete(f'/api/v1/watchlist/{code}').status_code == 204
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/investments')
    page.get_by_role('button', name='手動執行計畫', exact=True).click()
    detail = page.get_by_role('region', name='策略任務詳情', exact=True)
    expect(detail.get_by_text(f'讀取原執行 #{original}（本次未新增成交）', exact=True)).to_be_visible()
    expect(detail.get_by_text('評估 2 · 符合條件 2 · 成交 0 · 跳過 2 · 失敗 3', exact=True)).to_be_visible()
    page.reload()
    expect(detail.get_by_text(f'讀取原執行 #{original}（本次未新增成交）', exact=True)).to_be_visible()
    expect(detail.get_by_role('row').filter(has_text='2317').get_by_text('已處理重送：1 次', exact=True)).to_be_visible()
    history = client.get('/api/v1/strategies/signals?scope=personal&latest_only=false').json()
    assert next(row for row in history if row['id'] == original)['execution_identity']['replay_count'] == 1
    assert len(client.get('/api/v1/portfolio/trades').json()) == 1
