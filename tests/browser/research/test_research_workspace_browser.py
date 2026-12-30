from datetime import datetime
from zoneinfo import ZoneInfo

from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.backtests.test_backtest_funds import seed_rsi_entry_history
from tests.market.test_daily_data_readiness import market_clock
from backend.db.models.market_data import DailyPrice
from backend.db.session import get_session_factory
from backend.api.deps import get_twstock_client
from tests.market.test_stocks import FakeTwStockClient


def test_two_primary_destinations_and_stock_research_stays_in_workspace(client, browser_page, market_clock):
    from playwright.sync_api import expect

    _, end = seed_rsi_entry_history()
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    with get_session_factory()() as db:
        db.query(DailyPrice).update({'turnover': 100_000_000})
        db.commit()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/research')
    primary = page.get_by_role('navigation', name='主要功能')
    expect(primary.get_by_role('link')).to_have_count(2)
    expect(primary.get_by_role('link', name='股票研究', exact=True)).to_be_visible()
    expect(primary.get_by_role('link', name='我的投資', exact=True)).to_be_visible()
    expect(page.get_by_label('候選策略', exact=True)).to_have_value('tw_trend_strength_long')
    page.get_by_label('候選策略', exact=True).select_option('connors_rsi2_long')
    page.get_by_role('button', name='更新精選清單', exact=True).click()
    row = page.get_by_role('article', name='股票 2330 研究詳情', exact=True)
    expect(row).to_be_visible()
    row.get_by_role('link', name='以此條件回測', exact=True).click()
    expect(page.get_by_role('heading', name='股票研究', exact=True)).to_be_visible()
    expect(page.get_by_label('股票代碼 / 投資清單', exact=True)).to_have_value('2330')
    expect(page.get_by_role('heading', name='回測設定', exact=True)).to_be_visible()
    primary.get_by_role('link', name='我的投資', exact=True).click()
    expect(page.get_by_role('heading', name='目前持倉', exact=True)).to_be_visible()
    expect(page.get_by_role('heading', name='模擬委託與拒單', exact=True)).to_be_visible()


def test_candidate_identity_survives_tabs_submission_and_result_link(client, browser_page, market_clock):
    from playwright.sync_api import expect

    start, end = seed_rsi_entry_history(('2454',))
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    batch = client.post('/api/v1/strategies/candidate-batches', json={'strategy_name': 'connors_rsi2_long'}).json()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f"{url}/research?candidate_batch={batch['id']}")
    page.get_by_role('article', name='股票 2454 研究詳情').get_by_role('link', name='以此條件回測').click()
    page.get_by_role('link', name='行情與理由', exact=True).click()
    expect(page.get_by_role('combobox', name='股票代碼', exact=True)).to_have_value('2454')
    page.get_by_role('link', name='回測驗證', exact=True).click()
    page.get_by_label('開始日期', exact=True).fill(start.isoformat())
    page.get_by_label('結束日期', exact=True).fill(end.isoformat())
    page.get_by_role('button', name='檢查回測資料', exact=True).click()
    page.get_by_role('button', name='開始回測', exact=True).click()
    job = page.get_by_role('region', name='回測任務詳情', exact=True)
    expect(job.get_by_text('已完成', exact=True)).to_be_visible(timeout=15000)
    page.get_by_role('link', name='行情與理由', exact=True).click()
    expect(page.get_by_role('combobox', name='股票代碼', exact=True)).to_have_value('2454')
    page.get_by_role('link', name='回測驗證', exact=True).click()
    job.get_by_role('link', name='查看結果', exact=True).click()
    page.get_by_role('link', name='行情與理由', exact=True).click()
    expect(page.get_by_role('combobox', name='股票代碼', exact=True)).to_have_value('2454')


def test_editing_general_backtest_uses_the_submitted_stock_identity(client, browser_page, market_clock):
    from playwright.sync_api import expect

    start, end = seed_rsi_entry_history(('2330', '2454'))
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/research?view=backtest&symbol=2454')
    page.get_by_label('股票代碼 / 投資清單', exact=True).fill('2330')
    page.get_by_label('回測策略', exact=True).select_option('connors_rsi2_long')
    page.get_by_label('開始日期', exact=True).fill(start.isoformat())
    page.get_by_label('結束日期', exact=True).fill(end.isoformat())
    page.get_by_role('button', name='檢查回測資料', exact=True).click()
    page.get_by_role('button', name='開始回測', exact=True).click()
    job = page.get_by_role('region', name='回測任務詳情', exact=True)
    expect(job.get_by_text('已完成', exact=True)).to_be_visible(timeout=15000)
    expect(page.get_by_text('目前研究：2330', exact=True)).to_be_visible()
    page.get_by_role('link', name='行情與理由', exact=True).click()
    expect(page.get_by_role('combobox', name='股票代碼', exact=True)).to_have_value('2330')
    page.get_by_role('combobox', name='股票代碼', exact=True).fill('2454')
    expect(page.get_by_text('目前研究：2454', exact=True)).to_be_visible()
    page.get_by_role('link', name='回測驗證', exact=True).click()
    expect(page.get_by_label('股票代碼 / 投資清單', exact=True)).to_have_value('2454')
