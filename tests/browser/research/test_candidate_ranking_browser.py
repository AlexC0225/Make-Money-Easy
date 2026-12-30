from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.research.test_candidate_ranking import seed_ranked_trend_candidates
from tests.market.test_daily_data_readiness import market_clock


def test_member_sees_saved_ranking_components_and_filtered_original_rank(client, browser_page, market_clock):
    from playwright.sync_api import expect
    from backend.db.models.stock import Stock
    from backend.db.session import get_session_factory

    seed_ranked_trend_candidates(market_clock)
    with get_session_factory()() as db:
        db.query(Stock).filter_by(code='2330').one().industry = '半導體'
        db.commit()
    batch = client.post('/api/v1/strategies/candidate-batches', json={
        'strategy_name': 'sma200_trend', 'codes': ['2330', '2454', '2317'],
    }).json()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f"{url}/signals?candidate_batch={batch['id']}")
    detail = page.get_by_role('region', name='候選批次詳情')
    expect(detail.get_by_text('條件符合分數，非獲利機率；僅限同策略、情境與批次內比較。', exact=True)).to_be_visible()
    expect(detail.get_by_role('article').nth(0)).to_have_attribute('aria-label', '股票 2317 研究詳情')
    expect(detail.get_by_role('article').nth(1)).to_have_attribute('aria-label', '股票 2454 研究詳情')
    stock = page.get_by_role('article', name='股票 2330 研究詳情', exact=True)
    expect(stock.get_by_text('批次第 3 名 · 條件符合分數 5.333185 分', exact=True)).to_be_visible()
    stock.get_by_text('檢視評分組成', exact=True).click()
    expect(stock.get_by_role('cell', name='收盤價高於200 日簡單移動平均線', exact=True)).to_be_visible()
    expect(stock.get_by_role('cell', name='90.19', exact=True)).to_be_visible()
    expect(stock.get_by_text('規則版本：entry_margin_v2', exact=True)).to_be_visible()
    expect(stock.get_by_text('總分保留 6 位小數；同分依股票代碼遞增。', exact=True)).to_be_visible()
    page.get_by_label('產業', exact=True).select_option('半導體')
    expect(detail.get_by_role('article')).to_have_count(1)
    expect(stock.get_by_text('批次第 3 名 · 條件符合分數 5.333185 分', exact=True)).to_be_visible()
    page.reload()
    expect(stock.get_by_text('批次第 3 名 · 條件符合分數 5.333185 分', exact=True)).to_be_visible()


def test_old_and_unknown_results_never_show_a_fabricated_candidate_score(client, browser_page, market_clock):
    from copy import deepcopy
    from playwright.sync_api import expect
    from backend.db.models.candidate_batch import CandidateBatch
    from backend.db.session import get_session_factory

    seed_ranked_trend_candidates(market_clock)
    batch = client.post('/api/v1/strategies/candidate-batches', json={
        'strategy_name': 'sma200_trend', 'codes': ['2330', '2454', '2317'],
    }).json()
    with get_session_factory()() as db:
        row = db.query(CandidateBatch).filter_by(id=batch['id']).one()
        old_result = deepcopy(row.result_json)
        old_result['results'][0]['signal'] = 'UNKNOWN_FUTURE_SIGNAL'
        row.result_json = old_result
        db.commit()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f"{url}/signals?candidate_batch={batch['id']}")
    unknown = page.get_by_role('article', name='股票 2317 研究詳情', exact=True)
    expect(unknown.get_by_text('此結果不提供候選分數。', exact=True)).to_be_visible()
    expect(unknown.get_by_text('檢視評分組成', exact=True)).to_have_count(0)
    with get_session_factory()() as db:
        row = db.query(CandidateBatch).filter_by(id=batch['id']).one()
        legacy = deepcopy(row.result_json)
        legacy.pop('ranking_policy')
        for item in legacy['results']:
            item.pop('ranking')
        row.result_json = legacy
        db.commit()
    page.reload()
    stock = page.get_by_role('article', name='股票 2330 研究詳情', exact=True)
    expect(stock.get_by_text('此舊批次未保存評分，請重新分析以建立新版排序。', exact=True)).to_be_visible()
    expect(page.get_by_text('檢視評分組成', exact=True)).to_have_count(0)
