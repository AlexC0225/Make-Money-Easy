import pytest

from backend.api.deps import get_twstock_client
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.backtests.test_backtest_jobs import job_request, run_worker_once
from tests.market.test_stocks import FakeTwStockClient


@pytest.fixture
def browser_backtest_worker(client):
    # This deployment runs the real standalone worker explicitly after reload.
    yield


def test_member_can_leave_and_reopen_a_queued_job_then_open_its_result(client, browser_page):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    seed_trend_entry_history()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_label('股票代碼 / 投資清單').fill('2330')
    page.get_by_label('回測策略').select_option('sma200_trend')
    page.get_by_label('開始日期').fill('2025-10-08')
    page.get_by_label('結束日期').fill('2025-10-09')
    page.get_by_role('button', name='檢查回測資料', exact=True).click()
    page.get_by_role('button', name='開始回測', exact=True).click()
    detail = page.get_by_role('region', name='回測任務詳情', exact=True)
    expect(detail.get_by_text('排隊中', exact=True)).to_be_visible()
    job_url = page.url
    page.goto(f'{url}/backtests')
    page.get_by_role('link', name='開啟任務', exact=True).click()
    expect(detail.get_by_text('排隊中', exact=True)).to_be_visible()
    page.reload()
    expect(detail.get_by_text('排隊中', exact=True)).to_be_visible()
    run_worker_once()
    expect(detail.get_by_text('已完成', exact=True)).to_be_visible(timeout=10000)
    expect(detail.get_by_role('link', name='查看結果', exact=True)).to_be_visible()
    assert page.url == job_url
    detail.get_by_role('link', name='查看結果', exact=True).click()
    expect(page.get_by_role('region', name='當次有效區間', exact=True)).to_be_visible()


def test_interrupted_job_shows_failure_after_reload_without_a_result_link(client, browser_page):
    from datetime import datetime, timezone
    from playwright.sync_api import expect
    from backend.db.models.backtest_job import BacktestJob
    from backend.db.session import get_session_factory

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    seed_trend_entry_history()
    job = client.post('/api/v1/backtest-jobs', json=job_request()).json()
    with get_session_factory()() as db:
        row = db.get(BacktestJob, job['id'])
        row.status, row.started_at = 'running', datetime.now(timezone.utc)
        db.commit()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f"{url}/backtests?job={job['id']}")
    detail = page.get_by_role('region', name='回測任務詳情', exact=True)
    expect(detail.get_by_text('執行中', exact=True)).to_be_visible()
    run_worker_once('--recover-interrupted')
    page.reload()
    expect(detail.get_by_text('失敗', exact=True)).to_be_visible()
    expect(detail.get_by_role('alert')).to_contain_text('執行程序中斷，本次任務未完成。')
    expect(detail.get_by_role('link', name='查看結果', exact=True)).to_have_count(0)


def test_older_jobs_are_discoverable_and_times_use_taiwan_in_a_foreign_browser(client, browser_page):
    from datetime import datetime, timezone
    from playwright.sync_api import expect
    from backend.db.models.backtest_job import BacktestJob
    from backend.db.session import get_session_factory

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    seed_trend_entry_history()
    oldest = client.post('/api/v1/backtest-jobs', json=job_request()).json()
    with get_session_factory()() as db:
        db.get(BacktestJob, oldest['id']).created_at = datetime(2025, 10, 8, tzinfo=timezone.utc)
        db.commit()
    for _ in range(20):
        assert client.post('/api/v1/backtest-jobs', json=job_request()).status_code == 202
    original_page, url = browser_page
    with original_page.context.browser.new_context(timezone_id='America/Los_Angeles') as context:
        page = context.new_page()
        enter_workspace(client, page, url)
        page.get_by_role('button', name='較早任務', exact=True).click()
        expect(page.get_by_role('link', name='開啟任務', exact=True)).to_have_count(1)
        expect(page.get_by_text('2025/10/8 08:00:00（台灣時間）', exact=False)).to_be_visible()
        page.get_by_role('link', name='開啟任務', exact=True).click()
        detail = page.get_by_role('region', name='回測任務詳情', exact=True)
        expect(detail.get_by_text(f"任務識別：{oldest['id']}", exact=True)).to_be_visible()
        expect(detail.get_by_text('提交時間：2025/10/8 08:00:00（台灣時間）', exact=True)).to_be_visible()
