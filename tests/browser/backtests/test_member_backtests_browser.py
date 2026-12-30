import pytest

from backend.api.deps import get_twstock_client
from tests.auth_helpers import TEST_PASSWORD
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.backtests.test_backtest_funds import run_rsi_backtest, seed_legacy_backtest, seed_rsi_entry_history
from tests.portfolio.test_member_portfolio import second_member
from tests.market.test_stocks import FakeTwStockClient


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_backtest_history_and_unknown_versions_stay_with_verified_member(client, browser_page):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    start, end = seed_rsi_entry_history(('2330', '2317'))
    first_id = seed_legacy_backtest()
    with second_member(client)[0] as member:
        run_rsi_backtest(member, start, end, initial_cash=20_000, codes='2317')
    page, url = browser_page
    enter_workspace(client, page, url)
    first = page.get_by_role('button', name='connors_rsi2_long / 2330 Stock 2330')
    second = page.get_by_role('button', name='connors_rsi2_long / 2317 Stock 2317')
    first.click()
    expect(second).to_have_count(0)
    expect(page.get_by_text('引擎版本：未知；資料版本：未知', exact=True)).to_be_visible()
    page.get_by_label('初始資金', exact=True).fill('123456')
    expect(page.get_by_text('期末權益 $10,000', exact=True)).to_be_visible()
    page.get_by_role('button', name='登出', exact=True).click()
    page.get_by_label('帳號', exact=True).fill('second')
    page.get_by_label('密碼', exact=True).fill(TEST_PASSWORD)
    page.get_by_role('button', name='登入', exact=True).click()
    page.get_by_role('link', name='股票研究', exact=True).click()
    page.get_by_role('link', name='回測驗證', exact=True).click()
    expect(first).to_have_count(0)
    expect(second).to_be_visible()
    expect(page.get_by_text('期末權益 $10,000', exact=True)).to_have_count(0)
    assert page.context.request.get(f'{url}/api/v1/backtests/{first_id}').status == 404
    second.click()
    expect(page.get_by_text('$20,000', exact=True).first).to_be_visible()
