from backend.api.deps import get_twstock_client
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.browser.backtests.test_backtest_jobs_browser import browser_backtest_worker
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.market.test_stocks import FakeTwStockClient
from tests.backtests.test_backtest_jobs import job_request, run_worker_once


def fill_request(page):
    page.get_by_label('股票代碼 / 投資清單').fill('2330')
    page.get_by_label('回測策略').select_option('sma200_trend')
    page.get_by_label('開始日期').fill('2025-10-08')
    page.get_by_label('結束日期').fill('2025-10-09')
    page.get_by_role('button', name='檢查回測資料', exact=True).click()


def test_lost_submission_response_can_be_retried_after_reload_without_duplicate_job(client, browser_page):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    seed_trend_entry_history()
    page, url = browser_page
    enter_workspace(client, page, url)
    lost = []

    def lose_first_response(route):
        if route.request.method == 'POST' and not lost:
            response = route.fetch()
            assert response.status == 202
            lost.append(response.json()['id'])
            route.abort('failed')
        else:
            route.continue_()

    page.route('**/api/v1/backtest-jobs', lose_first_response)
    try:
        page.get_by_label('以投組模式回測').check()
        page.get_by_label('以投組模式回測').uncheck()
        fill_request(page)
        page.get_by_role('button', name='開始回測', exact=True).click()
        expect(page.get_by_text('連線失敗，請檢查網路後重試。', exact=True)).to_be_visible()
        assert len(client.get('/api/v1/backtest-jobs').json()) == 1
        page.reload()
        fill_request(page)
        page.get_by_role('button', name='開始回測', exact=True).click()
        detail = page.get_by_role('region', name='回測任務詳情', exact=True)
        expect(detail.get_by_text(f'任務識別：{lost[0]}', exact=True)).to_be_visible()
        assert len(client.get('/api/v1/backtest-jobs').json()) == 1
        with page.expect_response(lambda response: response.request.method == 'POST' and response.url.endswith('/backtest-jobs')):
            page.get_by_role('button', name='開始回測', exact=True).click()
        assert len(client.get('/api/v1/backtest-jobs').json()) == 1
        with page.expect_response(lambda response: response.request.method == 'POST' and response.url.endswith('/backtest-jobs')) as new_submission:
            page.get_by_role('button', name='另建相同條件回測', exact=True).click()
        assert new_submission.value.json()['id'] != lost[0]
        assert len(client.get('/api/v1/backtest-jobs').json()) == 2
    finally:
        page.unroute('**/api/v1/backtest-jobs', lose_first_response)


def test_failed_job_retry_keeps_source_and_survives_a_lost_response(client, browser_page):
    from datetime import datetime, timezone
    from playwright.sync_api import expect
    from backend.db.models.backtest_job import BacktestJob
    from backend.db.session import get_session_factory

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    seed_trend_entry_history()
    original = client.post('/api/v1/backtest-jobs', json=job_request()).json()
    with get_session_factory()() as db:
        row = db.get(BacktestJob, original['id'])
        row.status, row.started_at = 'running', datetime.now(timezone.utc)
        db.commit()
    run_worker_once('--recover-interrupted')
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f"{url}/backtests?job={original['id']}")
    lost = []

    def lose_retry_response(route):
        if not lost:
            response = route.fetch()
            assert response.status == 202
            lost.append(response.json()['id'])
            route.abort('failed')
        else:
            route.continue_()

    page.route('**/api/v1/backtest-jobs/*/retry', lose_retry_response)
    try:
        page.get_by_role('button', name='重試此任務', exact=True).click()
        expect(page.get_by_text('連線失敗，請檢查網路後重試。', exact=True)).to_be_visible()
        page.reload()
        page.get_by_role('button', name='重試此任務', exact=True).click()
        detail = page.get_by_role('region', name='回測任務詳情', exact=True)
        expect(detail.get_by_text(f'任務識別：{lost[0]}', exact=True)).to_be_visible()
        expect(detail.get_by_text('排隊中', exact=True)).to_be_visible()
        run_worker_once()
        expect(detail.get_by_text('已完成', exact=True)).to_be_visible(timeout=10000)
        detail.get_by_role('link', name='原失敗任務', exact=True).click()
        expect(detail.get_by_text('失敗', exact=True)).to_be_visible()
        assert len(client.get('/api/v1/backtest-jobs').json()) == 2
        assert len(client.get('/api/v1/backtests').json()) == 1
    finally:
        page.unroute('**/api/v1/backtest-jobs/*/retry', lose_retry_response)
