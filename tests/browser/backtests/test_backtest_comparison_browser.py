import pytest

from backend.api.deps import get_twstock_client
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.backtests.test_backtest_funds import run_trend_backtest, seed_trend_entry_history
from tests.market.test_stocks import FakeTwStockClient
from tests.market.test_daily_data_readiness import market_clock


@pytest.mark.parametrize('second_cash,status', [(100_142, '保存條件相容，可並列研究'), (200_000, '條件不同，請先檢視差異')])
def test_member_selects_results_and_sees_comparison_conditions_and_retained_benchmark(client, browser_page, second_cash, status):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    start, end = seed_trend_entry_history()
    first = run_trend_backtest(client, start, end, initial_cash=100_142)
    second = run_trend_backtest(client, start, end, initial_cash=second_cash)
    page, url = browser_page
    enter_workspace(client, page, url)
    compare = page.get_by_role('button', name='比較已選回測', exact=True)
    expect(compare).to_be_disabled()
    page.get_by_label(f"加入比較：回測 #{first['id']}", exact=True).check()
    expect(compare).to_be_disabled()
    page.get_by_label(f"加入比較：回測 #{second['id']}", exact=True).check()
    compare.click()
    expect(page.get_by_role('heading', name='回測比較', exact=True)).to_be_visible()
    expect(page.get_by_text(status, exact=True)).to_be_visible()
    conditions = page.get_by_role('table', name='保存的比較條件', exact=True)
    expect(conditions).to_contain_text('收盤分析')
    expect(conditions).to_contain_text('2025-10-08')
    expect(conditions).to_contain_text(first['data_version'])
    expect(conditions).to_contain_text('100,142')
    baseline = page.get_by_role('region', name=f"回測 #{first['id']} 的策略與持有基準", exact=True)
    expect(baseline).to_contain_text('同股票池期初等權買入持有')
    expect(baseline).to_contain_text('不代表整體市場')
    expect(baseline.get_by_role('table', name='策略與基準績效', exact=True)).to_contain_text('100,000')
    if second_cash != 100_142:
        expect(page.get_by_role('region', name='比較差異', exact=True)).to_contain_text('初始資金')
    page.reload()
    expect(page.get_by_text(status, exact=True)).to_be_visible()
    assert client.get('/api/v1/portfolio/trades').json() == []


def test_incomplete_policy_is_explicitly_unknown_in_comparison_details(client, browser_page):
    from copy import deepcopy
    from playwright.sync_api import expect
    from backend.db.models.strategy import BacktestResult
    from backend.db.session import get_session_factory

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    start, end = seed_trend_entry_history()
    results = [run_trend_backtest(client, start, end, initial_cash=100_142) for _ in range(2)]
    with get_session_factory()() as db:
        for result in results:
            row = db.get(BacktestResult, result['id'])
            saved = deepcopy(row.result_json)
            del saved['execution_policy']['fee_rate']
            row.result_json = saved
        db.commit()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f"{url}/backtests/compare?ids={results[0]['id']},{results[1]['id']}")
    expect(page.get_by_text('比較資訊不足，不能判定相容', exact=True)).to_be_visible()
    conditions = page.get_by_role('table', name='保存的比較條件', exact=True)
    conditions.get_by_text('完整成交政策', exact=True).first.click()
    expect(conditions.get_by_text('手續費率未記錄，不以目前費率補算。', exact=True).first).to_be_visible()
    expect(conditions).not_to_contain_text('NaN')


def test_old_result_without_benchmark_still_shows_saved_strategy_performance(client, browser_page):
    from copy import deepcopy
    from playwright.sync_api import expect
    from backend.db.models.strategy import BacktestResult
    from backend.db.session import get_session_factory

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    start, end = seed_trend_entry_history()
    first = run_trend_backtest(client, start, end, initial_cash=100_142)
    second = run_trend_backtest(client, start, end, initial_cash=100_142)
    with get_session_factory()() as db:
        row = db.get(BacktestResult, first['id'])
        saved = deepcopy(row.result_json)
        del saved['benchmark']
        row.result_json = saved
        db.commit()
    original = client.get(f"/api/v1/backtests/{first['id']}").json()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f"{url}/backtests/compare?ids={first['id']},{second['id']}")
    report = page.get_by_role('region', name=f"回測 #{first['id']} 的策略與持有基準", exact=True)
    expect(report).to_contain_text('持有基準未保存')
    performance = report.get_by_role('table', name='策略與基準績效', exact=True)
    expect(performance.get_by_role('row', name='期末淨值 $100,000 未記錄', exact=True)).to_be_visible()
    expect(performance.get_by_role('row', name='手續費 $142 未記錄', exact=True)).to_be_visible()
    expect(report.get_by_role('heading', name='淨值曲線', exact=True)).to_be_visible()
    expect(report.get_by_role('heading', name='回撤曲線', exact=True)).to_be_visible()
    assert client.get(f"/api/v1/backtests/{first['id']}").json() == original


def test_comparison_selection_survives_history_paging_from_a_candidate_source(client, browser_page, market_clock):
    from playwright.sync_api import expect
    from tests.research.test_candidate_backtest import candidate_source
    from tests.backtests.test_backtest_funds import seed_legacy_backtest

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    batch, _, _ = candidate_source(client, market_clock)
    ids = [seed_legacy_backtest() for _ in range(13)]
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f"{url}/backtests?candidate_batch={batch['id']}&candidate_code=2330")
    source = page.get_by_role('region', name='候選回測條件', exact=True)
    expect(source).to_be_visible()
    page.get_by_label(f'加入比較：回測 #{ids[-1]}', exact=True).check()
    page.get_by_role('button', name='較早紀錄', exact=True).click()
    page.get_by_label(f'加入比較：回測 #{ids[0]}', exact=True).check()
    expect(source).to_be_visible()
    page.get_by_role('button', name='比較已選回測', exact=True).click()
    expect(page).to_have_url(f'{url}/backtests/compare?ids={ids[-1]},{ids[0]}')
    expect(page.get_by_text('比較資訊不足，不能判定相容', exact=True)).to_be_visible()
