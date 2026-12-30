from tests.backtests.test_personal_capital import snapshot
from tests.browser.accounts.test_local_mode_browser import local_workspace
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.research.test_strategy_validation import seed_validation


def configure(page, request):
    page.get_by_text('調整期間、股票範圍與成本', exact=True).click()
    for label, key in [('開始日', 'start_date'), ('樣本外起日', 'split_date'), ('結束日', 'end_date'),
                       ('持倉上限', 'max_open_positions'), ('每次買入可用現金比例（%）', 'cash_allocation_pct')]:
        page.get_by_label(label, exact=True).fill(str(request[key]))


def test_daily_study_from_plan_to_holdout_ranking_trades_and_reopened_evidence(client, browser_page):
    from playwright.sync_api import expect

    request, _ = seed_validation()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/research?view=validation')
    page.get_by_label('驗證策略', exact=True).select_option('sma200_trend', timeout=8000)
    configure(page, request)
    page.get_by_role('button', name='開始策略驗證').click()
    comparison = page.get_by_role('group', name='樣本內外比較')
    expect(comparison).to_be_visible(timeout=25000)
    expect(page.get_by_text('樣本外證據不足', exact=False)).to_be_visible()
    page.get_by_role('button', name='檢視樣本內', exact=True).click()
    page.get_by_text('逐日選股紀錄', exact=True).click()
    expect(page.get_by_role('table', name='當日入選名次').get_by_role('row').nth(1)).to_contain_text('2330')
    page.get_by_text('未成交明細', exact=True).click()
    rejected = page.get_by_role('table', name='驗證未成交委託')
    expect(rejected.get_by_text('已達最多持倉數量。', exact=True)).to_be_visible()
    assert 'validation_id=' in page.url
    page.reload()
    expect(comparison).to_be_visible()
    expect(page.get_by_label('驗證策略', exact=True)).to_have_value('sma200_trend')
    page.get_by_role('link', name='精選股票', exact=True).click()
    expect(page.get_by_text('我的最近一次樣本外驗證', exact=True)).to_be_visible()
    page.get_by_role('link', name='查看完整驗證 →', exact=True).click()
    expect(comparison).to_be_visible()
    page.get_by_label('驗證策略', exact=True).select_option('donchian_20_10')
    expect(comparison).to_have_count(0)
    page.get_by_text('歷史驗證 · 最近', exact=False).click()
    expect(page.get_by_label('我的歷史驗證', exact=True)).to_have_value('')
    page.get_by_label('驗證策略', exact=True).select_option('sma200_trend')
    expect(comparison).to_be_visible()
    page.set_viewport_size({'width': 390, 'height': 850})
    assert page.locator('.strategy-validation').evaluate('el => el.scrollWidth <= el.clientWidth + 1')


def test_local_daily_validation_uses_selected_cash_and_preserves_history(local_workspace, browser_page):
    from playwright.sync_api import expect

    request, _ = seed_validation()
    snapshot()
    page, url = browser_page
    page.goto(f'{url}/research?view=validation&candidate_strategy=sma200_trend&owner=both')
    panel = page.locator('.strategy-validation')
    expect(panel.get_by_label('驗證策略', exact=True)).to_have_count(0)
    expect(panel.locator('.budget-number')).to_contain_text('100,142 TWD')
    expect(panel.get_by_label('開始日', exact=True)).to_be_hidden()
    configure(panel, request)
    with page.expect_request(lambda r: r.method == 'POST' and r.url.endswith('/strategy-validation')) as submitted:
        panel.get_by_role('button', name='開始驗證').click()
    body = submitted.value.post_data_json
    assert body['cash_scope'] == 'both' and 'initial_cash' not in body
    expect(panel.get_by_text('樣本外證據不足', exact=False)).to_be_visible(timeout=25000)
    expect(panel.get_by_text('0 筆', exact=True)).to_be_visible()
    panel.get_by_role('button', name='檢視樣本內', exact=True).click()
    expect(panel.get_by_text('1 筆', exact=True)).to_be_visible()
    expect(panel.get_by_text('扣成本後報酬', exact=True)).to_be_visible()
    expect(panel.locator('.desk-metrics').get_by_text('最大回撤', exact=True)).to_be_visible()
    expect(panel.get_by_role('table', name='策略驗證成交')).to_be_hidden()
    panel.get_by_text('成交與退出原因', exact=True).click()
    expect(panel.get_by_role('table', name='策略驗證成交')).to_be_visible()
    snapshot(1)
    page.reload()
    expect(panel.locator('.budget-number')).to_contain_text('143 TWD')
    expect(panel.get_by_text('每段本金 100,142 元', exact=False)).to_be_visible()
    page.set_viewport_size({'width': 390, 'height': 850})
    assert panel.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
