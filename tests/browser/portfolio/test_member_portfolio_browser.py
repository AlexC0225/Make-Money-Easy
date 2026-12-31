import pytest

from backend.api.deps import get_twstock_client
from backend.db.models.user import User
from backend.db.session import get_session_factory
from tests.auth_helpers import TEST_PASSWORD
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.trading.test_automation_editing import update_payload
from tests.portfolio.test_member_portfolio import second_member
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_stocks import FakeTwStockClient


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_member_switch_clears_cash_settings_and_watchlist_in_every_open_tab(client, browser_page):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    with second_member(client)[0] as member:
        config = member.get('/api/v1/strategies/automation/2').json()
        assert member.put('/api/v1/strategies/automation/2', json=update_payload(config, buy_quantity=2000)).status_code == 200
        assert member.post('/api/v1/watchlist', json={'code': '0050'}).status_code == 201
    assert client.post('/api/v1/watchlist', json={'code': '2330'}).status_code == 201
    with get_session_factory()() as db:
        for owner, cash in ((1, 120_000), (2, 80_000)):
            account = db.get(User, owner).account
            account.initial_cash = account.available_cash = account.total_equity = cash
        db.commit()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/dashboard')
    expect(page.get_by_text('$120,000', exact=True).first).to_be_visible()
    other_tab = page.context.new_page()
    try:
        other_tab.goto(f'{url}/dashboard')
        expect(other_tab.get_by_text('$120,000', exact=True).first).to_be_visible()
        for endpoint in ('/portfolio?user_id=2', '/users/2'):
            response = page.context.request.get(url + '/api/v1' + endpoint, headers={'X-MME-Request': '1'})
            assert response.status == 404
        for login, cash, quantity, stock, previous_cash, previous_stock in (
            ('second', '$80,000', '2000', '0050', '$120,000', '2330'),
            ('researcher', '$120,000', '1000', '2330', '$80,000', '0050'),
        ):
            page.get_by_role('button', name='登出', exact=True).click()
            for tab in (page, other_tab):
                expect(tab.get_by_role('heading', name='登入', exact=True)).to_be_visible()
                expect(tab.get_by_text(previous_cash, exact=True)).to_have_count(0)
                expect(tab.get_by_text(previous_stock, exact=True)).to_have_count(0)
            page.get_by_label('帳號', exact=True).fill(login)
            page.get_by_label('密碼', exact=True).fill(TEST_PASSWORD)
            page.get_by_role('button', name='登入', exact=True).click()
            for tab in (page, other_tab):
                tab.get_by_role('link', name='我的投資', exact=True).click()
                expect(tab.get_by_text(cash, exact=True).first).to_be_visible()
                expect(tab.get_by_text(previous_cash, exact=True)).to_have_count(0)
                tab.get_by_text('策略與執行設定', exact=True).click()
                expect(tab.get_by_label('每次買進股數', exact=True)).to_have_value(quantity)
                tab.get_by_role('link', name='股票研究', exact=True).click()
                tab.get_by_role('link', name='我的關注', exact=True).click()
                own = tab.locator('section').filter(has=tab.get_by_role('heading', name='我的關注與排除', exact=True))
                expect(own.get_by_text(stock, exact=True)).to_be_visible()
                expect(own.get_by_text(previous_stock, exact=True)).to_have_count(0)
    finally:
        other_tab.close()


def test_disabled_member_plan_is_reported_as_not_executed(client, browser_page, market_clock):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    config = client.get('/api/v1/strategies/automation/1').json()
    assert client.put('/api/v1/strategies/automation/1', json=update_payload(config, enabled=False)).status_code == 200
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/dashboard')
    page.get_by_role('button', name='手動執行計畫', exact=True).click()
    expect(page.get_by_text('這次沒有執行策略計畫，請確認計畫已啟用。', exact=True)).to_be_visible()
    expect(page.get_by_text('你的策略計畫已檢查完成', exact=False)).to_have_count(0)


def test_failed_member_plan_displays_failure_summary(client, browser_page, market_clock):
    from playwright.sync_api import expect
    from backend.db.session import get_engine

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    assert client.get('/api/v1/strategies/automation/1').status_code == 200
    assert client.post('/api/v1/watchlist', json={'code': '2330'}).status_code == 201
    # A previously saved strategy can disappear after an upgrade.
    with get_engine().begin() as db:
        db.exec_driver_sql("UPDATE automation_configs SET strategy_name='retired_strategy' WHERE user_id=1")
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/dashboard')
    page.get_by_role('button', name='手動執行計畫', exact=True).click()
    expect(page.get_by_text('策略計畫檢查含失敗項目，請查看執行明細。', exact=True)).to_be_visible()
    expect(page.get_by_text('你的策略計畫已檢查完成', exact=False)).to_have_count(0)
