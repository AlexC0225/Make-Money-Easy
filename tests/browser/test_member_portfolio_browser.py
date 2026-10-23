import pytest

from app.api.deps import get_twstock_client
from tests.auth_helpers import TEST_PASSWORD
from tests.browser.test_backtest_funds_browser import enter_workspace
from tests.test_automation_editing import update_payload
from tests.test_member_portfolio import second_member
from tests.test_stocks import FakeTwStockClient


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_member_switch_clears_cash_settings_and_watchlist_in_every_open_tab(client, browser_page):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    with second_member(client)[0] as member:
        config = member.get('/api/v1/strategies/automation/2').json()
        assert member.put('/api/v1/strategies/automation/2', json=update_payload(config, buy_quantity=2000)).status_code == 200
        assert member.post('/api/v1/watchlist', json={'code': '2317'}).status_code == 201
    assert client.post('/api/v1/watchlist', json={'code': '2330'}).status_code == 201
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/dashboard')
    expect(page.get_by_text('$1,000,000', exact=True).first).to_be_visible()
    other_tab = page.context.new_page()
    try:
        other_tab.goto(f'{url}/dashboard')
        expect(other_tab.get_by_text('$1,000,000', exact=True).first).to_be_visible()
        page.get_by_role('button', name='登出', exact=True).click()
        expect(page.get_by_role('heading', name='登入', exact=True)).to_be_visible()
        expect(other_tab.get_by_role('heading', name='登入', exact=True)).to_be_visible()
        page.get_by_label('帳號', exact=True).fill('second')
        page.get_by_label('密碼', exact=True).fill(TEST_PASSWORD)
        page.get_by_role('button', name='登入', exact=True).click()
        for tab in (page, other_tab):
            expect(tab.get_by_text('$777,000', exact=True).first).to_be_visible()
            expect(tab.get_by_text('$1,000,000', exact=True)).to_have_count(0)
            expect(tab.get_by_label('每次買進股數', exact=True)).to_have_value('2000')
        page.get_by_role('link', name='市場總覽', exact=True).click()
        own = page.locator('.universe-column').filter(has=page.get_by_role('heading', name='你的自選', exact=True))
        expect(own.get_by_text('2317', exact=True)).to_be_visible()
        expect(own.get_by_text('2330', exact=True)).to_have_count(0)
        page.get_by_role('button', name='登出', exact=True).click()
        page.get_by_label('帳號', exact=True).fill('researcher')
        page.get_by_label('密碼', exact=True).fill(TEST_PASSWORD)
        page.get_by_role('button', name='登入', exact=True).click()
        expect(page.get_by_text('$1,000,000', exact=True).first).to_be_visible()
        expect(page.get_by_label('每次買進股數', exact=True)).to_have_value('1000')
        page.get_by_role('link', name='市場總覽', exact=True).click()
        expect(own.get_by_text('2330', exact=True)).to_be_visible()
        expect(own.get_by_text('2317', exact=True)).to_have_count(0)
    finally:
        other_tab.close()
