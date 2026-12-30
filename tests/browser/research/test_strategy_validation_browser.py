from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.research.test_strategy_validation import seed_validation


def test_daily_study_from_plan_to_holdout_ranking_trades_and_reopened_evidence(client, browser_page):
    from playwright.sync_api import expect

    request, _ = seed_validation()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/research?view=validation')
    page.get_by_label('驗證策略', exact=True).select_option('connors_rsi2_long', timeout=8000)
    for label, key in [('開始日', 'start_date'), ('樣本外起日', 'split_date'), ('結束日', 'end_date'),
                       ('持倉上限', 'max_open_positions'), ('每次買入可用現金比例（%）', 'cash_allocation_pct')]:
        page.get_by_label(label, exact=True).fill(str(request[key]))
    page.get_by_role('button', name='開始策略驗證').click()
    expect(page.get_by_role('heading', name='樣本內外比較')).to_be_visible(timeout=25000)
    expect(page.get_by_text('沒有已平倉交易，無法評估單筆期望值。')).to_be_visible()
    page.get_by_role('button', name='檢視樣本內', exact=True).click()
    page.get_by_text('逐日選股紀錄', exact=True).click()
    expect(page.get_by_role('table', name='當日入選名次').get_by_role('row').nth(1)).to_contain_text('2330')
    page.get_by_text('未成交明細', exact=True).click()
    rejected = page.get_by_role('table', name='驗證未成交委託')
    expect(rejected.get_by_text('已達最多持倉數量。', exact=True)).to_be_visible()
    assert 'validation_id=' in page.url
    page.reload()
    expect(page.get_by_role('heading', name='樣本內外比較')).to_be_visible()
    expect(page.get_by_label('驗證策略', exact=True)).to_have_value('connors_rsi2_long')
    page.get_by_role('link', name='精選股票', exact=True).click()
    expect(page.get_by_text('我的最近一次樣本外驗證', exact=True)).to_be_visible()
    page.get_by_role('link', name='查看完整驗證 →', exact=True).click()
    expect(page.get_by_role('heading', name='樣本內外比較')).to_be_visible()
    page.get_by_label('驗證策略', exact=True).select_option('tw_base_breakout_long')
    expect(page.get_by_role('heading', name='樣本內外比較')).to_have_count(0)
    expect(page.get_by_label('我的歷史驗證', exact=True)).to_have_value('')
    page.get_by_label('驗證策略', exact=True).select_option('connors_rsi2_long')
    expect(page.get_by_role('heading', name='樣本內外比較')).to_be_visible()
    page.set_viewport_size({'width': 390, 'height': 850})
    assert page.locator('.strategy-validation').evaluate('el => el.scrollWidth <= el.clientWidth + 1')
