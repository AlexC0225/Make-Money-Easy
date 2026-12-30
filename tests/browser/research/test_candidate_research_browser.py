from datetime import datetime
from zoneinfo import ZoneInfo

from backend.api.deps import get_twstock_client
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.backtests.test_backtest_funds import seed_rsi_entry_history
from tests.market.test_daily_data_readiness import market_clock
from tests.portfolio.test_member_portfolio import second_member
from tests.market.test_stocks import FakeTwStockClient


def test_member_can_inspect_candidate_evidence_reopen_it_and_follow_the_stock(client, browser_page, market_clock):
    from playwright.sync_api import expect

    _, end = seed_rsi_entry_history(('2330', '2317'))
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    other = second_member(client)[0]
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/signals')
    page.get_by_label('分析股票', exact=True).fill('2330,2317,9999')
    page.get_by_label('分析策略', exact=True).select_option('connors_rsi2_long')
    page.get_by_role('button', name='更新市場分析', exact=True).click()
    batch = page.get_by_role('region', name='候選批次詳情', exact=True)
    expect(batch.get_by_text('評估範圍：2317、2330、9999', exact=True)).to_be_visible()
    expect(batch.get_by_text('策略理由：股票尚未同步，未納入評估。', exact=True)).to_be_visible()
    stock = page.get_by_role('article', name='股票 2330 研究詳情', exact=True)
    stock.get_by_text('檢視條件與風險', exact=True).click()
    expect(stock.get_by_role('cell', name='RSI(2) 低於入場門檻', exact=True)).to_be_visible()
    expect(stock.get_by_text('資料日期：2025-10-09', exact=True)).to_be_visible()
    expect(stock.get_by_text('價格調整方式尚未確認；除權息與資料修訂可能改變指標。', exact=True)).to_be_visible()
    stock.get_by_role('button', name='加入我的自選股', exact=True).click()
    expect(stock.get_by_role('button', name='已在我的自選股', exact=True)).to_be_disabled()
    assert [item['code'] for item in client.get('/api/v1/watchlist').json()] == ['2330']
    with other as member:
        assert member.get('/api/v1/watchlist').json() == []
    page.reload()
    expect(stock.get_by_text('資料日期：2025-10-09', exact=True)).to_be_visible()
    stock.get_by_role('link', name='查看行情', exact=True).click()
    expect(page).to_have_url(f'{url}/dashboard?symbol=2330')
    expect(page.get_by_role('combobox', name='股票代碼', exact=True)).to_have_value('2330')


def test_candidate_filters_never_restore_an_older_stock_or_mix_intraday_results(client, browser_page, market_clock):
    from playwright.sync_api import expect
    from backend.db.models.stock import Stock
    from backend.db.session import get_session_factory

    _, end = seed_rsi_entry_history(('2330', '2317'))
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    with get_session_factory()() as db:
        db.query(Stock).filter_by(code='2330').one().industry = '半導體業'
        db.query(Stock).filter_by(code='2317').one().industry = '電腦業'
        db.commit()
    request = {'strategy_name': 'connors_rsi2_long', 'codes': ['2330', '2317']}
    older = client.post('/api/v1/strategies/candidate-batches', json=request).json()
    newer = client.post('/api/v1/strategies/candidate-batches', json={**request, 'codes': ['2317']}).json()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f"{url}/signals?candidate_batch={older['id']}")
    page.get_by_label('產業', exact=True).select_option('半導體業')
    expect(page.get_by_role('article', name='股票 2330 研究詳情', exact=True)).to_be_visible()
    expect(page.get_by_role('article', name='股票 2317 研究詳情', exact=True)).to_have_count(0)
    page.get_by_label('研究批次', exact=True).select_option(newer['id'])
    expect(page.get_by_text('此批次沒有符合產業篩選的股票。', exact=True)).to_be_visible()
    expect(page.get_by_role('article', name='股票 2330 研究詳情', exact=True)).to_have_count(0)
    page.get_by_label('分析情境', exact=True).select_option('intraday')
    expect(page.get_by_text('現有策略使用日線，尚無盤中研究能力；不以收盤結果代替盤中訊號。', exact=True)).to_be_visible()
    expect(page.get_by_role('region', name='候選批次詳情', exact=True)).to_have_count(0)
    page.get_by_label('候選策略', exact=True).select_option('hybrid_tw_strategy')
    expect(page.get_by_text('目前沒有符合策略與情境的候選批次，請更新市場分析。', exact=True)).to_be_visible()


def test_candidate_validation_identifies_stock_field_and_keeps_draft(client, browser_page):
    from playwright.sync_api import expect

    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/signals')
    stock_input = page.get_by_label('分析股票', exact=True)
    for draft, message in [
        (',，、', '請輸入至少一個股票代碼。'),
        (','.join(str(1000 + index) for index in range(201)), '一次最多分析 200 檔股票。'),
    ]:
        stock_input.fill(draft)
        page.get_by_role('button', name='更新市場分析', exact=True).click()
        expect(stock_input).to_have_attribute('aria-invalid', 'true')
        expect(stock_input).to_have_attribute('aria-describedby', 'signal-analysis-codes-error')
        expect(page.get_by_role('alert').filter(has_text=message)).to_be_visible()
        expect(stock_input).to_have_value(draft)
    stock_input.fill('9999')
    page.get_by_role('button', name='更新市場分析', exact=True).click()
    expect(page.get_by_role('region', name='候選批次詳情')).to_be_visible()
    expect(stock_input).to_have_attribute('aria-invalid', 'false')
    expect(page.get_by_text('一次最多分析 200 檔股票。', exact=True)).to_have_count(0)
