from urllib.parse import parse_qs, urlsplit

import pytest

from backend.api.deps import get_twstock_client
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_stocks import FakeTwStockClient


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
@pytest.mark.parametrize('submission_response_delay_ms', [0, 6000], ids=['normal_response', 'slow_response'])
def test_member_checks_warmup_before_running_and_sees_saved_effective_interval(client, browser_page, market_clock, submission_response_delay_ms):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    seed_trend_entry_history()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_label('股票代碼 / 投資清單').fill('2330')
    page.get_by_label('回測策略').select_option('sma200_trend')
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
    # Delay only delivery of the real HTTP response; the API and worker still run.
    page.evaluate('''(delay) => {
        const send = window.fetch.bind(window);
        window.fetch = async (...args) => {
            const response = await send(...args);
            if (args[0] === '/api/v1/backtest-jobs' && args[1]?.method === 'POST') {
                await new Promise(resolve => setTimeout(resolve, delay));
            }
            return response;
        };
    }''', submission_response_delay_ms)
    page.get_by_role('button', name='開始回測', exact=True).click()
    job = page.get_by_role('region', name='回測任務詳情', exact=True)
    expect(job.get_by_text('已完成', exact=True)).to_be_visible(timeout=15000)
    saved = page.get_by_role('region', name='當次有效區間', exact=True)
    expect(saved.get_by_text('整體有效區間：2025-10-08 ～ 2025-10-09', exact=True)).to_be_visible()
    expect(saved.get_by_text('要求區間：2025-01-02 ～ 2025-10-09', exact=True)).to_be_visible()
    job_id = parse_qs(urlsplit(page.url).query)['job'][0]
    # A document load finishes before the saved job and report are fetched.
    with page.expect_response(f'**/backtest-jobs/{job_id}') as lookup:
        page.reload()
    assert lookup.value.ok
    restored = lookup.value.json()
    assert restored['id'] == job_id and restored['result_id'] is not None
    expect(job.get_by_text('已完成', exact=True)).to_be_visible()
    expect(saved.get_by_text('整體有效區間：2025-10-08 ～ 2025-10-09', exact=True)).to_be_visible()


def test_member_sees_liquidity_gaps_in_preflight_and_the_saved_report(client, browser_page, market_clock):
    from datetime import date
    from sqlalchemy import update
    from playwright.sync_api import expect
    from backend.db.models.market_data import DailyPrice
    from backend.db.session import get_session_factory

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    seed_trend_entry_history()
    with get_session_factory()() as db:
        db.execute(update(DailyPrice).where(DailyPrice.trade_date == date(2025, 10, 9)).values(volume=None, turnover=None))
        db.commit()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_label('股票代碼 / 投資清單').fill('2330')
    page.get_by_label('回測策略').select_option('sma200_trend')
    page.get_by_label('開始日期').fill('2025-10-08')
    page.get_by_label('結束日期').fill('2025-10-09')
    page.get_by_role('button', name='檢查回測資料', exact=True).click()
    report = page.get_by_role('region', name='執行前資料預檢', exact=True)
    report.get_by_text('資料缺漏與排除日期', exact=True).click()
    expect(report.get_by_text('量額缺漏：2025-10-09（成交量、成交額）', exact=True)).to_be_visible()
    page.get_by_role('button', name='開始回測', exact=True).click()
    saved = page.get_by_role('region', name='當次有效區間', exact=True)
    saved.get_by_text('資料缺漏與排除日期', exact=True).click()
    expect(saved.get_by_text('量額缺漏：2025-10-09（成交量、成交額）', exact=True)).to_be_visible()


def test_pending_preflight_cannot_enable_execution_for_an_edited_form(client, browser_page, market_clock):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    seed_trend_entry_history()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_label('股票代碼 / 投資清單').fill('2330')
    page.get_by_label('回測策略').select_option('sma200_trend')
    page.get_by_label('開始日期').fill('2025-10-08')
    page.get_by_label('結束日期').fill('2025-10-09')
    pending = []
    page.route('**/api/v1/backtests/preflight', lambda route: pending.append(route))
    try:
        page.get_by_role('button', name='檢查回測資料', exact=True).click()
        expect(page.get_by_role('button', name='檢查資料中…', exact=True)).to_be_disabled()
        page.get_by_label('股票代碼 / 投資清單').fill('9999')
        expect(page.get_by_role('button', name='檢查資料中…', exact=True)).to_be_disabled()
        pending.pop().continue_()
        expect(page.get_by_text('條件已變更，請重新檢查回測資料。', exact=True)).to_be_visible()
        expect(page.get_by_role('button', name='開始回測', exact=True)).to_be_disabled()
        assert client.get('/api/v1/backtests').json() == []
    finally:
        for route in pending:
            route.abort()


def test_older_preflight_without_liquidity_evidence_remains_readable_as_unknown(client, browser_page, market_clock):
    from copy import deepcopy
    from playwright.sync_api import expect
    from backend.db.models.strategy import BacktestResult
    from backend.db.session import get_session_factory
    from tests.backtests.test_backtest_funds import run_trend_backtest

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    start, end = seed_trend_entry_history()
    original = run_trend_backtest(client, start, end, initial_cash=100_142)
    with get_session_factory()() as db:
        row = db.get(BacktestResult, original['id'])
        snapshot = deepcopy(row.experiment_json)
        del snapshot['data_preflight']['stocks'][0]['liquidity_gaps']
        del snapshot['data_preflight']['stocks'][0]['nontradable_dates']
        row.experiment_json = snapshot
        db.commit()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f"{url}/backtests/{original['id']}")
    saved = page.get_by_role('region', name='當次有效區間', exact=True)
    saved.get_by_text('資料缺漏與排除日期', exact=True).click()
    expect(saved.get_by_text('量額缺漏：此舊預檢未保存證據。', exact=True)).to_be_visible()
    expect(saved.get_by_text('零量或不可交易日期：此舊預檢未保存證據。', exact=True)).to_be_visible()
    assert client.get(f"/api/v1/backtests/{original['id']}").json()['result'] == original['result']
