import pytest

from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.research.test_candidate_backtest import candidate_source
from tests.market.test_daily_data_readiness import market_clock
from backend.api.deps import get_twstock_client
from tests.market.test_stocks import FakeTwStockClient


@pytest.mark.parametrize('strategy_name,history_count', [('connors_rsi2_long', '200'), ('hybrid_tw_strategy', '60')])
def test_candidate_conditions_reach_a_private_backtest_and_link_back_to_source(client, browser_page, market_clock, strategy_name, history_count):
    from playwright.sync_api import expect

    batch, start, end = candidate_source(client, market_clock, strategy_name)
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f"{url}/signals?candidate_batch={batch['id']}&candidate_strategy={strategy_name}")
    page.get_by_role('article', name='股票 2330 研究詳情').get_by_role('link', name='以此條件回測').click()
    source = page.get_by_role('region', name='候選回測條件', exact=True)
    expect(source).to_contain_text('策略版本 1')
    expect(source).to_contain_text('收盤分析')
    source.get_by_text('完整策略參數', exact=True).click()
    expect(source.get_by_text('最低歷史筆數', exact=True)).to_be_visible()
    expect(source.locator('dt').filter(has_text='最低歷史筆數').locator('..').locator('dd')).to_have_text(history_count)
    expect(page.get_by_label('股票代碼 / 投資清單')).to_have_value('2330')
    expect(page.get_by_label('股票代碼 / 投資清單')).to_be_disabled()
    expect(page.get_by_label('回測策略', exact=True)).to_have_value(strategy_name)
    expect(page.get_by_label('回測策略', exact=True)).to_be_disabled()
    page.get_by_label('開始日期').fill(start.isoformat())
    page.get_by_label('結束日期').fill(end.isoformat())
    page.get_by_label('初始資金').fill('100142')
    page.get_by_role('button', name='檢查回測資料', exact=True).click()
    expect(page.get_by_role('region', name='執行前資料預檢')).to_contain_text('2025-10-08 ～ 2025-10-09')
    page.get_by_role('button', name='開始回測', exact=True).click()
    job = page.get_by_role('region', name='回測任務詳情', exact=True)
    expect(job.get_by_text('已完成', exact=True)).to_be_visible(timeout=15000)
    saved = page.get_by_role('region', name='歷史實驗設定', exact=True)
    expect(saved).to_contain_text('100,142')
    page.reload()
    expect(saved.get_by_role('link', name='查看來源候選批次')).to_be_visible()
    saved.get_by_role('link', name='查看來源候選批次').click()
    expect(page.get_by_role('article', name='股票 2330 研究詳情')).to_be_visible()
    expect(page.get_by_label('候選策略', exact=True)).to_have_value(strategy_name)
    assert client.get('/api/v1/portfolio/trades').json() == []


@pytest.mark.parametrize('damage', ['version', 'missing_parameters'])
def test_unavailable_candidate_version_explains_why_and_requires_explicit_general_research(client, browser_page, market_clock, damage):
    from copy import deepcopy
    from playwright.sync_api import expect
    from backend.db.models.candidate_batch import CandidateBatch
    from backend.db.session import get_session_factory

    batch, _, _ = candidate_source(client, market_clock, 'hybrid_tw_strategy')
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    with get_session_factory()() as db:
        row = db.query(CandidateBatch).filter_by(id=batch['id']).one()
        snapshot = deepcopy(row.snapshot_json)
        if damage == 'version':
            snapshot['strategy']['version'] = 'unavailable-old-version'
        else:
            del snapshot['strategy']['parameters']
        row.snapshot_json = snapshot
        db.commit()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f"{url}/backtests?candidate_batch={batch['id']}&candidate_code=2330")
    source = page.get_by_role('region', name='候選回測條件', exact=True)
    message = ('原候選的策略版本或參數目前不可用，不會替換為目前版本。' if damage == 'version'
               else '原候選未保存完整策略條件，請重新分析。')
    expect(source.get_by_role('alert')).to_have_text(message)
    if damage == 'version':
        expect(source).to_contain_text('策略版本 unavailable-old-version')
    expect(page.get_by_role('button', name='開始回測', exact=True)).to_have_count(0)
    assert client.get('/api/v1/backtest-jobs').json() == []
    source.get_by_role('link', name='查看來源候選批次').click()
    expect(page.get_by_role('article', name='股票 2330 研究詳情')).to_be_visible()
    page.go_back()
    expect(source.get_by_role('alert')).to_have_text(message)
    source.get_by_role('link', name='另建一般回測').click()
    expect(page.get_by_label('股票代碼 / 投資清單')).to_be_enabled()
    expect(page.get_by_role('region', name='候選回測條件')).to_have_count(0)


def test_failed_candidate_refresh_keeps_conditions_and_draft_with_visible_retry(client, browser_page, market_clock):
    import re
    from playwright.sync_api import expect

    batch, _, _ = candidate_source(client, market_clock)
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f"{url}/backtests?candidate_batch={batch['id']}&candidate_code=2330")
    source = page.get_by_role('region', name='候選回測條件', exact=True)
    expect(source).to_contain_text('策略版本 1')
    page.get_by_label('初始資金').fill('123456')
    endpoint = '**/api/v1/strategies/candidate-batches/*/backtest-context?*'
    page.route(endpoint, lambda route: route.fulfill(status=503, json={'detail': 'temporary failure'}))
    page.get_by_role('button', name='重新整理候選回測條件', exact=True).click()
    notice = page.get_by_label('候選回測條件讀取狀態', exact=True)
    expect(notice.get_by_role('alert')).to_contain_text('更新失敗，顯示上次成功資料。')
    expect(notice.get_by_text(re.compile('最後成功時間：.*（台灣時間）'))).to_be_visible()
    expect(source).to_contain_text('策略版本 1')
    expect(page.get_by_label('初始資金')).to_have_value('123456')
    page.unroute(endpoint)
    page.get_by_role('button', name='重試候選回測條件', exact=True).click()
    expect(notice.get_by_role('alert')).to_have_count(0)
    expect(page.get_by_label('初始資金')).to_have_value('123456')
