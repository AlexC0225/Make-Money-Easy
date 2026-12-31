import pytest

from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.browser.qa_artifacts import capture
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source


def test_asset_loading_and_failure_are_unknown_until_real_zero_is_loaded(client, browser_page):
    from playwright.sync_api import expect

    page, url = browser_page
    enter_workspace(client, page, url)
    user_id = client.get('/api/v1/users/singleton').json()['active_user_id']
    assert client.post('/api/v1/portfolio/bootstrap', json={
        'user_id': user_id, 'username': 'researcher', 'email': 'researcher@example.com',
        'initial_cash': 1000, 'available_cash': 0, 'positions': [],
    }).status_code == 200
    pending = []
    page.route('**/api/v1/portfolio?*', lambda route: pending.append(route))
    page.goto(f'{url}/dashboard')
    cash = page.get_by_role('article').filter(has=page.get_by_text('可用現金', exact=True))
    expect(cash.get_by_text('讀取中…', exact=True)).to_be_visible()
    expect(cash.get_by_text('$0', exact=True)).to_have_count(0)
    capture(page, 'UI-01-loading')
    while pending:
        pending.pop().fulfill(status=503, json={'detail': 'temporary server failure'})
    expect(cash.get_by_text('未知', exact=True)).to_be_visible()
    expect(cash.get_by_text('$0', exact=True)).to_have_count(0)
    error = page.get_by_text('資產資料讀取失敗。服務暫時無法使用，請稍後重試。', exact=True)
    expect(error).to_be_visible()
    capture(page, 'UI-01-unknown')
    page.unroute('**/api/v1/portfolio?*')
    with page.expect_response('**/api/v1/portfolio?*') as retry:
        page.get_by_role('button', name='重試資產資料', exact=True).click()
    assert retry.value.status == 200 and retry.value.json()['available_cash'] == 0
    expect(cash.get_by_text('$0', exact=True)).to_be_visible()
    expect(error).to_have_count(0)
    expect(page.get_by_text('未知', exact=True)).to_have_count(0)
    assert client.get('/api/v1/portfolio/trades').json() == []
    capture(page, 'UI-01-zero')


@pytest.mark.parametrize('path,endpoint,label,empty', [
    ('dashboard', '**/api/v1/portfolio/positions?*', '持倉', '目前沒有持倉，先到初始化頁輸入部位，或在工作台直接買進。'),
    ('signals', '**/api/v1/strategies/candidate-batches?*', '候選批次', '目前沒有符合策略與情境的候選批次，請更新市場分析。'),
    ('backtests', '**/api/v1/backtests?*', '回測紀錄', '目前還沒有回測紀錄。'),
])
def test_list_loading_error_retry_and_true_empty_are_distinct(client, browser_page, path, endpoint, label, empty):
    from playwright.sync_api import expect

    page, url = browser_page
    enter_workspace(client, page, url)
    pending = []
    transport = {'failing': False}
    def handle_read(route):
        if transport['failing']:
            route.fulfill(status=503, json={'detail': 'service temporarily down'})
        else:
            pending.append(route)
    page.route(endpoint, handle_read)
    page.goto(f'{url}/{path}')
    try:
        expect(page.get_by_text(f'正在讀取{label}…', exact=True)).to_be_visible()
        expect(page.get_by_text(empty, exact=True)).to_have_count(0)
        transport['failing'] = True
        while pending:
            pending.pop().fulfill(status=503, json={'detail': 'service temporarily down'})
        expect(page.get_by_text(f'{label}讀取失敗。服務暫時無法使用，請稍後重試。', exact=True)).to_be_visible()
        expect(page.get_by_text(empty, exact=True)).to_have_count(0)
        page.unroute(endpoint)
        page.get_by_role('button', name=f'重試{label}', exact=True).click()
        expect(page.get_by_text(empty, exact=True)).to_be_visible()
    finally:
        for route in pending:
            route.abort()


def test_unknown_saved_signal_is_visible_as_unknown_and_never_hold(client, browser_page, market_clock, quote_source):
    from playwright.sync_api import expect
    from tests.trading.test_atomic_orders import prepare_buy
    from backend.db.session import get_engine

    page, url = browser_page
    enter_workspace(client, page, url)
    request = prepare_buy(client, market_clock, quote_source)
    request['execute_trade'] = False
    request['scope'] = 'market'
    created = client.post('/api/v1/strategies/run', json=request)
    assert created.status_code == 200
    # A future/legacy signal value in storage must not be reinterpreted as HOLD.
    with get_engine().begin() as connection:
        connection.exec_driver_sql("UPDATE strategy_runs SET signal='FUTURE_SIGNAL'")
    from backend.db.models.candidate_batch import CandidateBatch
    from backend.db.session import get_session_factory
    from copy import deepcopy
    with get_session_factory()() as db:
        batch = db.query(CandidateBatch).one()
        result = deepcopy(batch.result_json)
        result['results'][0]['signal'] = 'FUTURE_SIGNAL'
        batch.result_json = result
        db.commit()
    signal = client.get('/api/v1/strategies/signals?latest_only=true').json()[0]
    assert signal['signal'] == 'FUTURE_SIGNAL'
    assert signal['actionable'] is False
    page.goto(f'{url}/signals')
    detail = page.get_by_role('article', name='股票 2330 研究詳情')
    for stage in ('expanded', 'reloaded'):
        if stage == 'reloaded':
            page.reload()
        expect(detail.get_by_text('未知訊號（FUTURE_SIGNAL），不可作為交易建議。', exact=True)).to_be_visible()
        expect(detail.get_by_role('heading').first).to_contain_text('未知結果')
        expect(detail.get_by_text('HOLD', exact=True)).to_have_count(0)
        expect(page.get_by_text('資料與策略仍符合本批次分析條件；成交仍需另外檢查。', exact=True)).to_have_count(0)
        detail.get_by_text('檢視條件與風險', exact=True).click()
        expect(detail.get_by_text('失效條件：', exact=False)).to_be_visible()
        capture(page, 'UI-07-' + stage)
        evidence = detail.locator('details').first
        assert evidence.evaluate('el => el.clientWidth / el.parentElement.clientWidth') > .85
        assert detail.get_by_role('cell').first.evaluate('el => el.clientWidth') >= 160
    assert client.get('/api/v1/strategies/signals?latest_only=true').json() == [signal]
    with get_session_factory()() as db:
        assert db.query(CandidateBatch).one().result_json == result
    assert client.get('/api/v1/portfolio/orders').json() == []


@pytest.mark.parametrize('path,endpoint,label', [
    ('dashboard', '**/api/v1/portfolio?*', '資產資料'),
    ('dashboard', '**/api/v1/portfolio/positions?*', '持倉'),
    ('signals', '**/api/v1/strategies/candidate-batches/*', '候選詳情'),
    ('backtests', '**/api/v1/backtests?*', '回測紀錄'),
])
def test_failed_refresh_keeps_real_data_with_last_success_time_and_can_retry(client, browser_page, market_clock, quote_source, path, endpoint, label):
    import re
    from playwright.sync_api import expect
    from tests.trading.test_atomic_orders import prepare_buy
    from tests.backtests.test_backtest_funds import seed_legacy_backtest

    page, url = browser_page
    enter_workspace(client, page, url)
    request = prepare_buy(client, market_clock, quote_source)
    assert client.post('/api/v1/strategies/run', json=request).json()['execution']['applied'] is True
    if label == '候選詳情':
        assert client.post('/api/v1/strategies/run', json={**request, 'scope': 'market', 'execute_trade': False}).status_code == 200
    seed_legacy_backtest()
    page.goto(f'{url}/{path}')
    if label == '候選詳情':
        market = page.locator('section').filter(has=page.get_by_role('heading', name='市場股票候選', exact=True))
        evidence = market.get_by_text('策略理由：收盤價 100 高於200 日簡單移動平均線 90.215。', exact=True)
    elif label == '回測紀錄':
        evidence = page.get_by_role('button', name=re.compile('sma200_trend.*2330'))
    elif label == '持倉':
        evidence = page.get_by_role('cell', name='1,000', exact=True)
    else:
        evidence = page.get_by_text('$99,858', exact=True)
    expect(evidence).to_be_visible()
    page.route(endpoint, lambda route: route.fulfill(status=503, json={'detail': 'database unavailable'}))
    page.get_by_role('button', name=f'重新整理{label}', exact=True).click()
    notice = page.get_by_label(f'{label}讀取狀態', exact=True)
    expect(notice.get_by_text(f'{label}更新失敗，顯示上次成功資料。服務暫時無法使用，請稍後重試。', exact=True)).to_be_visible()
    expect(notice.get_by_text(re.compile('最後成功時間：.*（台灣時間）'))).to_be_visible()
    expect(evidence).to_be_visible()
    page.unroute(endpoint)
    page.get_by_role('button', name=f'重試{label}', exact=True).click()
    expect(notice.get_by_role('alert')).to_have_count(0)
    expect(evidence).to_be_visible()


def test_assets_expire_visibly_without_disappearing_or_resetting_success_time(client, browser_page):
    import re
    from playwright.sync_api import expect

    page, url = browser_page
    enter_workspace(client, page, url)
    page.clock.install()
    page.goto(f'{url}/dashboard')
    cash = page.get_by_role('article').filter(has=page.get_by_text('可用現金', exact=True))
    expect(cash.get_by_text('$1,000,000', exact=True)).to_be_visible()
    page.clock.fast_forward(61_000)
    notice = page.get_by_label('資產資料讀取狀態', exact=True)
    expect(notice.get_by_text('資產資料已過期，顯示上次成功資料。', exact=True)).to_be_visible()
    timestamp = notice.get_by_text(re.compile('最後成功時間：'))
    original_time = timestamp.inner_text()
    page.clock.fast_forward(10_000)
    expect(timestamp).to_have_text(original_time)
    expect(cash.get_by_text('$1,000,000', exact=True)).to_be_visible()
    capture(page, 'UI-02-expired')
    endpoint = '**/api/v1/portfolio?*'
    page.route(endpoint, lambda route: route.fulfill(status=503, json={'detail': 'unavailable'}))
    notice.get_by_role('button', name='重新整理資產資料', exact=True).click()
    expect(notice.get_by_role('alert')).to_contain_text('資產資料更新失敗，顯示上次成功資料。')
    expect(timestamp).to_have_text(original_time)
    expect(cash.get_by_text('$1,000,000', exact=True)).to_be_visible()
    capture(page, 'UI-02-failed')
    page.unroute(endpoint)
    with page.expect_response(endpoint) as retry:
        notice.get_by_role('button', name='重試資產資料', exact=True).click()
    assert retry.value.status == 200
    expect(notice.get_by_role('alert')).to_have_count(0)
    expect(notice.get_by_role('status')).to_have_count(0)
    expect(cash.get_by_text('$1,000,000', exact=True)).to_be_visible()
    capture(page, 'UI-02-recovered')
    # A fresh card intentionally hides its timestamp. Expire it once more to read the new one.
    page.clock.fast_forward(61_000)
    expect(timestamp).to_be_visible()
    expect(timestamp).not_to_have_text(original_time)
    capture(page, 'UI-02-new-success-time')
