from backend.api.deps import get_twstock_client
from tests.trading.test_atomic_orders import prepare_buy
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source
from tests.market.test_stocks import FakeTwStockClient
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace


def test_member_sees_saved_policy_and_rank_that_decided_entry(client, browser_page, market_clock, quote_source):
    from playwright.sync_api import expect

    prepare_buy(client, market_clock, quote_source)
    seed_trend_entry_history(('2317',))
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    for code in ('2317', '2330'):
        assert client.post('/api/v1/watchlist', json={'code': code}).status_code == 201
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/dashboard')
    config = page.get_by_label('生效設定', exact=True)
    expect(config.get_by_text('成交政策：paper_current_quote_v3 / 3', exact=True)).to_be_visible()
    expect(config.get_by_text('排序版本：entry_margin_v2', exact=True)).to_be_visible()
    page.get_by_role('button', name='手動執行計畫', exact=True).click()
    detail = page.get_by_role('region', name='策略任務詳情', exact=True)
    first = detail.get_by_role('row').filter(has=page.get_by_role('cell', name='2317', exact=True))
    expect(first.get_by_text('入場名次 1 · 條件分數 10.846312', exact=True)).to_be_visible()
    expect(first.get_by_text('成交政策：paper_current_quote_v3 / 3', exact=True)).to_be_visible()
    page.reload()
    expect(first.get_by_text('入場名次 1 · 條件分數 10.846312', exact=True)).to_be_visible()
    assert [trade['stock_code'] for trade in client.get('/api/v1/portfolio/trades').json()] == ['2317']


def test_member_can_review_and_save_legacy_policy_without_changing_sizing(client, browser_page):
    from playwright.sync_api import expect
    from sqlalchemy import update
    from backend.db.models.automation import AutomationConfig
    from backend.db.session import get_session_factory

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    original = client.get('/api/v1/strategies/automation/1').json()
    with get_session_factory()() as db:
        db.execute(update(AutomationConfig).values(execution_policy=None, allocation_policy=None))
        db.commit()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/dashboard')
    config = page.get_by_label('生效設定', exact=True)
    expect(config.get_by_text('成交政策未保存，不以目前設定補造歷史。', exact=True)).to_be_visible()
    save = page.get_by_role('button', name='儲存策略設定', exact=True)
    expect(save).to_be_enabled()
    proposal = page.get_by_role('region', name='待儲存政策', exact=True)
    expect(proposal.get_by_text('成交政策：paper_current_quote_v3 / 3', exact=True)).to_be_visible()
    save.click()
    expect(page.get_by_text('設定已儲存並生效。', exact=True)).to_be_visible()
    expect(config.get_by_text('成交政策：paper_current_quote_v3 / 3', exact=True)).to_be_visible()
    current = client.get('/api/v1/strategies/automation/1').json()
    assert current['buy_quantity'] == original['buy_quantity']
    assert current['version'] == original['version'] + 1
