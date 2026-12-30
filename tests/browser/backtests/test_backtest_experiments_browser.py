import re

import pytest

from backend.api.deps import get_twstock_client
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.backtests.test_backtest_funds import run_trend_backtest, seed_legacy_backtest, seed_trend_entry_history
from tests.market.test_stocks import FakeTwStockClient


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_member_opens_stable_experiment_url_and_reruns_original_snapshot(client, browser_page):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    start, end = seed_trend_entry_history()
    original = run_trend_backtest(client, start, end, initial_cash=100_142)
    page, url = browser_page
    enter_workspace(client, page, url)
    history_requests = []
    page.on('request', lambda request: history_requests.append(request.url) if '/history-range' in request.url else None)
    page.goto(f"{url}/backtests/{original['id']}")
    expect(page.get_by_role('heading', name='實驗設定（歷史快照）', exact=True)).to_be_visible()
    expect(page.get_by_text('保存的本金：$100,142', exact=True)).to_be_visible()
    expect(page.get_by_text('保存行情：2330，共 201 筆', exact=True)).to_be_visible()
    page.get_by_label('初始資金', exact=True).fill('10000')
    expect(page.get_by_text('保存的本金：$100,142', exact=True)).to_be_visible()
    page.get_by_role('button', name='依原快照重跑', exact=True).click()
    expect(page.get_by_role('link', name=f"來源回測 #{original['id']}", exact=True)).to_be_visible()
    expect(page).to_have_url(re.compile(r'/backtests/\d+$'))
    assert page.url != f"{url}/backtests/{original['id']}"
    page.reload()
    expect(page.get_by_text('保存的本金：$100,142', exact=True)).to_be_visible()
    assert history_requests == []
    assert client.get(f"/api/v1/backtests/{original['id']}").json() == original


def test_member_can_page_to_older_results_and_legacy_results_explain_missing_snapshot(client, browser_page):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    seed_trend_entry_history()
    oldest = seed_legacy_backtest()
    for _ in range(12):
        seed_legacy_backtest()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_role('button', name='較早紀錄', exact=True).click()
    entry = page.get_by_role('button').filter(has=page.get_by_text(f'回測 #{oldest}', exact=True))
    expect(entry).to_be_visible()
    entry.click()
    expect(page).to_have_url(re.compile(f'/backtests/{oldest}(?:\\?|$)'))
    expect(page.get_by_text('舊回測未保存完整實驗快照，無法原樣重跑。', exact=True)).to_be_visible()
    expect(page.get_by_role('button', name='依原快照重跑', exact=True)).to_be_disabled()
    page.get_by_role('button', name='最新紀錄', exact=True).click()
    expect(page.get_by_text('回測 #13', exact=True)).to_be_visible()


@pytest.mark.parametrize('browser_cpu_rate', [1, 6], ids=['normal_browser', 'busy_browser'])
def test_switching_history_keeps_pending_rerun_visible_and_does_not_redirect_later(client, browser_page, browser_cpu_rate):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    start, end = seed_trend_entry_history()
    original = run_trend_backtest(client, start, end, initial_cash=100_142)
    other = run_trend_backtest(client, start, end, initial_cash=10_000)
    page, url = browser_page
    page.context.new_cdp_session(page).send('Emulation.setCPUThrottlingRate', {'rate': browser_cpu_rate})
    enter_workspace(client, page, url)
    page.goto(f"{url}/backtests/{original['id']}")
    pending = []
    page.route('**/api/v1/backtests/*/rerun', lambda route: pending.append(route))
    try:
        page.get_by_role('button', name='依原快照重跑', exact=True).click()
        expect(page.get_by_role('button', name='重跑中…', exact=True)).to_be_disabled()
        page.get_by_role('button').filter(has=page.get_by_text(f"回測 #{other['id']}", exact=True)).click()
        expect(page).to_have_url(f"{url}/backtests/{other['id']}")
        expect(page.get_by_role('button', name='重跑中…', exact=True)).to_be_disabled()
        pending.pop().continue_()
        expect(page.get_by_role('button', name='依原快照重跑', exact=True)).to_be_enabled()
        expect(page).to_have_url(f"{url}/backtests/{other['id']}")
        results = client.get('/api/v1/backtests').json()
        assert len(results) == 3
        assert results[0]['source_result_id'] == original['id']
    finally:
        for route in pending:
            route.abort()
