from tests.browser.test_backtest_funds_browser import enter_workspace
from tests.test_candidate_backtest import candidate_source
from tests.test_daily_data_readiness import market_clock
from app.api.deps import get_twstock_client
from tests.test_stocks import FakeTwStockClient


def test_candidate_conditions_reach_a_private_backtest_and_link_back_to_source(client, browser_page, market_clock):
    from playwright.sync_api import expect

    batch, start, end = candidate_source(client, market_clock)
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f"{url}/signals?candidate_batch={batch['id']}")
    page.get_by_role('article', name='股票 2330 研究詳情').get_by_role('link', name='以此條件回測').click()
    source = page.get_by_role('region', name='候選回測條件', exact=True)
    expect(source).to_contain_text('策略版本 1')
    expect(source).to_contain_text('收盤分析')
    source.get_by_text('完整策略參數', exact=True).click()
    expect(source.get_by_text('入場 RSI 門檻', exact=True)).to_be_visible()
    expect(source.locator('dt').filter(has_text='入場 RSI 門檻').locator('..').locator('dd')).to_have_text('5')
    expect(page.get_by_label('股票代碼 / 投資清單')).to_have_value('2330')
    expect(page.get_by_label('股票代碼 / 投資清單')).to_be_disabled()
    expect(page.get_by_label('回測策略', exact=True)).to_have_value('connors_rsi2_long')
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
    expect(saved.get_by_role('link', name='查看來源候選批次')).to_have_attribute('href', f"/signals?candidate_batch={batch['id']}")
    page.reload()
    expect(saved.get_by_role('link', name='查看來源候選批次')).to_be_visible()
    saved.get_by_role('link', name='查看來源候選批次').click()
    expect(page.get_by_role('article', name='股票 2330 研究詳情')).to_be_visible()
    assert client.get('/api/v1/portfolio/trades').json() == []


def test_unavailable_candidate_version_explains_why_and_requires_explicit_general_research(client, browser_page, market_clock):
    from copy import deepcopy
    from playwright.sync_api import expect
    from app.db.models.candidate_batch import CandidateBatch
    from app.db.session import get_session_factory

    batch, _, _ = candidate_source(client, market_clock)
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    with get_session_factory()() as db:
        row = db.query(CandidateBatch).filter_by(id=batch['id']).one()
        snapshot = deepcopy(row.snapshot_json)
        snapshot['strategy']['version'] = 'unavailable-old-version'
        row.snapshot_json = snapshot
        db.commit()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f"{url}/backtests?candidate_batch={batch['id']}&candidate_code=2330")
    source = page.get_by_role('region', name='候選回測條件', exact=True)
    expect(source.get_by_role('alert')).to_have_text('原候選的策略版本或參數目前不可用，不會替換為目前版本。')
    expect(source).to_contain_text('策略版本 unavailable-old-version')
    expect(page.get_by_role('button', name='開始回測', exact=True)).to_have_count(0)
    assert client.get('/api/v1/backtest-jobs').json() == []
    source.get_by_role('link', name='另建一般回測').click()
    expect(page.get_by_label('股票代碼 / 投資清單')).to_be_enabled()
    expect(page.get_by_role('region', name='候選回測條件')).to_have_count(0)
