from tests.backtests.test_personal_capital import snapshot
from tests.browser.accounts.test_local_mode_browser import local_workspace
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.research.test_strategy_validation import seed_validation


def configure(page, request):
    page.get_by_text('調整期間、股票範圍與成本', exact=True).click()
    page.get_by_label('分成前後兩段驗證', exact=True).check()
    for label, key in [('開始日', 'start_date'), ('後段起日', 'split_date'), ('結束日', 'end_date'),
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
    comparison = page.get_by_role('group', name='前後段比較')
    expect(comparison).to_be_visible(timeout=25000)
    expect(page.get_by_text('這段期間沒有模擬成交。', exact=True)).to_be_visible()
    page.get_by_role('button', name='前段測試', exact=True).click()
    page.get_by_text('逐日選股紀錄', exact=True).click()
    expect(page.get_by_role('table', name='當日入選名次').get_by_role('row').nth(1)).to_contain_text('2330')
    page.get_by_text('略過的機會', exact=False).click()
    expect(page.get_by_text('沒有其他未成交。', exact=False)).to_be_visible()
    expect(page.get_by_text('首次因達上限略過時', exact=False)).to_be_visible()
    rejected = page.get_by_role('table', name='驗證未成交委託')
    expect(rejected.get_by_text('已達最多持倉數量。', exact=True)).to_be_visible()
    assert 'validation_id=' in page.url
    page.reload()
    expect(comparison).to_be_visible()
    expect(page.get_by_label('驗證策略', exact=True)).to_have_value('sma200_trend')
    page.get_by_role('link', name='精選股票', exact=True).click()
    expect(page.get_by_text('我的最近一次後段驗證', exact=True)).to_be_visible()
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
    expect(panel).to_contain_text('超出均線百分比最大的優先買入')
    expect(panel.locator('.budget-number')).to_contain_text('100,142 TWD')
    expect(panel.get_by_label('開始日', exact=True)).to_be_hidden()
    configure(panel, request)
    with page.expect_request(lambda r: r.method == 'POST' and r.url.endswith('/strategy-validation')) as submitted:
        panel.get_by_role('button', name='開始驗證').click()
    body = submitted.value.post_data_json
    assert body['cash_scope'] == 'both' and 'initial_cash' not in body
    assert body['expected_cash'] == 100_142
    expect(panel.get_by_text('這段期間沒有模擬成交。', exact=True)).to_be_visible(timeout=25000)
    expect(panel.get_by_text('0 筆', exact=True)).to_be_visible()
    panel.get_by_role('button', name='前段測試', exact=True).click()
    expect(panel.get_by_text('1 筆', exact=True)).to_be_visible()
    expect(panel.get_by_text('扣成本後報酬', exact=True)).to_be_visible()
    expect(panel.locator('.tl-metrics').get_by_text('最大回撤', exact=True)).to_be_visible()
    expect(panel.get_by_role('table', name='策略驗證成交')).to_be_hidden()
    panel.get_by_text('成交與退出原因', exact=True).click()
    expect(panel.get_by_role('table', name='策略驗證成交')).to_be_visible()
    snapshot(1)
    page.reload()
    panel.get_by_text('調整條件，重新驗證').click()
    expect(panel.locator('.budget-number')).to_contain_text('143 TWD')
    expect(panel.get_by_text('每段本金 100,142 元', exact=False)).to_be_visible()
    page.set_viewport_size({'width': 390, 'height': 850})
    assert panel.evaluate('el => el.scrollWidth <= el.clientWidth + 1')


def test_continuous_study_replay_comparisons_and_mobile_sheet(local_workspace, browser_page):
    from playwright.sync_api import expect

    request, days = seed_validation()
    snapshot()
    page, url = browser_page
    page.goto(f'{url}/research?view=validation&candidate_strategy=sma200_trend')
    panel = page.locator('.strategy-validation')
    panel.get_by_text('調整期間、股票範圍與成本', exact=True).click()
    expect(panel.get_by_label('分成前後兩段驗證')).not_to_be_checked()
    for label, key in [('開始日', 'start_date'), ('結束日', 'end_date'), ('持倉上限', 'max_open_positions')]:
        panel.get_by_label(label, exact=True).fill(str(request[key]))
    with page.expect_request(lambda r: r.method == 'POST' and r.url.endswith('/strategy-validation')) as post:
        panel.get_by_role('button', name='開始驗證').click()
    assert post.value.post_data_json['split_date'] is None
    expect(panel.locator('.tl-graph')).to_be_visible(timeout=25000)
    expect(panel.get_by_role('group', name='前後段比較')).to_have_count(0)
    expect(panel.locator('.tl-metrics')).not_to_contain_text('等額持有')
    expect(panel.locator('.tl-metrics')).to_contain_text('1 筆')
    expect(panel.locator('.tl-legend')).to_contain_text('0050')
    replay = panel.locator('.tl-replay')
    expect(replay.locator('.tl-candles svg')).to_be_visible()
    expect(replay).to_contain_text(str(days[199]) + ' 收盤判斷')
    expect(replay).to_contain_text(str(days[200]) + ' 開盤')
    expect(replay).to_contain_text(str(days[201]) + ' 開盤')
    expect(replay).not_to_contain_text('舊報告')
    panel.get_by_role('button', name='交易清單').click()
    expect(panel.get_by_role('table', name='逐筆交易清單')).to_contain_text('2330')
    panel.get_by_role('button', name='持有時間軸').click()
    panel.get_by_role('button', name='模擬條件').click()
    modal = panel.get_by_role('dialog', name='模擬條件')
    modal.get_by_text('股票範圍 ·', exact=False).click()
    modal.get_by_role('searchbox').fill('2330')
    expect(modal.get_by_role('listitem')).to_have_count(1)
    modal.get_by_role('button', name='關閉').click()
    choice = panel.get_by_label('比較基準', exact=True)
    choice.select_option('equal')
    expect(panel.locator('.tl-legend')).to_contain_text('等額持有')
    expect(panel.locator('.tl-source')).to_contain_text('% 留作現金')
    panel.get_by_text('成本、基準與持倉損益', exact=True).click()
    expect(panel.get_by_text('買入後保留現金', exact=False)).to_be_visible()
    page.route('**/reference?*', lambda route: route.fulfill(status=503, body='unavailable'))
    choice.select_option('TAIEX')
    expect(panel.locator('.tl-legend')).to_contain_text('無法載入同期資料')
    choice.select_option('none')
    expect(panel.locator('.tl-legend')).not_to_contain_text('個百分點')
    for width in (390, 320):
        page.set_viewport_size({'width': width, 'height': 800})
        expect(replay).to_be_hidden()
        panel.locator('.tl-mark').first.click()
        expect(panel.get_by_role('dialog', name='交易詳情')).to_be_visible()
        expect(replay).to_contain_text('2330')
        panel.get_by_role('button', name='關閉交易回放').click()
        assert panel.evaluate('el => el.scrollWidth <= el.clientWidth + 1')


def test_impossible_fills_are_visible_across_periods_and_in_trade_details(local_workspace, browser_page):
    from playwright.sync_api import expect
    from sqlalchemy import update

    from backend.db.models.market_data import DailyPrice
    from backend.db.session import get_session_factory

    request, days = seed_validation()
    with get_session_factory()() as db:
        db.execute(update(DailyPrice).where(DailyPrice.trade_date == days[200]).values(volume=1))
        db.commit()
    snapshot()
    page, url = browser_page
    page.goto(f'{url}/research?view=validation&candidate_strategy=sma200_trend')
    panel = page.locator('.strategy-validation')
    configure(panel, request)
    panel.get_by_role('button', name='開始驗證').click()
    expect(panel.get_by_text('整份報告不列入', exact=False)).to_be_visible(timeout=25000)
    panel.get_by_role('button', name='前段測試', exact=True).click()
    panel.get_by_text('成交與退出原因', exact=True).click()
    expect(panel.get_by_role('table', name='策略驗證成交')).to_contain_text('全日成交量 1 股')
