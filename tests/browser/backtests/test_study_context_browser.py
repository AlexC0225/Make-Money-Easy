from urllib.parse import parse_qs, urlsplit

from tests.backtests.test_personal_capital import snapshot
from tests.browser.accounts.test_local_mode_browser import local_workspace
from tests.browser.market.test_us_research_browser import upload


def test_research_selection_and_header_carry_same_symbol_rule_and_account(local_workspace, browser_page):
    from playwright.sync_api import expect

    snapshot()
    page, url = browser_page
    page.goto(url + '/research?view=us&symbol=AAPL&owner=YA')
    panel = page.get_by_role('region', name='美股個股研究')
    header = page.get_by_role('navigation', name='主要功能').get_by_role('link', name='策略驗證')
    field = panel.get_by_label('美股代碼')
    field.clear()
    expect(field).to_have_value('')
    field.press_sequentially('msft')
    expect(field).to_have_value('MSFT')
    panel.get_by_label('研究策略').select_option('donchian_20_10')
    panel.get_by_label('行情來源').select_option('csv')
    upload(panel)
    expected = {'view': ['us-backtest'], 'symbol': ['MSFT'], 'owner': ['YA'],
                'candidate_strategy': ['donchian_20_10'], 'source': ['csv']}
    for link in (header, panel.get_by_role('link', name='前往策略驗證')):
        assert parse_qs(urlsplit(link.get_attribute('href')).query) == expected
    page.get_by_role('button', name='搜尋台美股').click()
    search = page.get_by_role('dialog', name='查詢股票')
    search.locator('input').fill('GOOG')
    search.get_by_role('button', name='GOOG 美股研究').click()
    expect(field).to_have_value('GOOG')
    expect(panel.get_by_label('日線 CSV 檔案')).to_have_count(0)
    header.click()
    expect(page.get_by_label('美股代碼')).to_have_value('GOOG')
    expect(page.locator('.budget-number')).to_contain_text('0.75 USD')


def test_conflict_reloads_selected_cash_without_resubmission(local_workspace, browser_page):
    from playwright.sync_api import expect

    snapshot()
    page, url = browser_page
    requests = []
    page.on('request', lambda req: requests.append(req.post_data_json) if req.method == 'POST' and
            req.url.endswith(('/backtests/preflight', '/backtest-jobs', '/us-research/analyze',
                              '/strategy-validation')) else None)
    for view, currency, before, after in [('backtest', 'TWD', 100_000, 100_001),
                                           ('validation', 'TWD', 100_001, 100_002),
                                           ('us-backtest', 'USD', 999.25, 998.25)]:
        context = '&symbol=AAPL&source=csv' if view == 'us-backtest' else '&symbol=2330'
        page.goto(f'{url}/research?view={view}&owner=CCC&candidate_strategy=donchian_20_10&origin=opportunity{context}')
        expect(page.get_by_text('的量價情境尚未驗證', exact=False)).to_be_visible()
        expect(page.locator('.budget-number')).to_contain_text(f'{before:,} {currency}')
        if currency == 'USD':
            upload(page.get_by_role('region', name='美股個股回測'))
            snapshot(usd=after)
        else:
            snapshot(twd=after)
        count = len(requests)
        page.get_by_role('button', name='開始驗證', exact=True).click()
        expect(page.get_by_text('重新確認模擬本金', exact=False)).to_be_visible()
        expect(page.locator('.budget-number')).to_contain_text(f'{after:,} {currency}')
        assert len(requests) == count + 1
        assert requests[-1]['expected_cash'] == before
    page.goto(url + '/research?view=backtest&symbol=2330&origin=event&owner=YA')
    expect(page.get_by_text('這項線索沒有可直接驗證的進場規則', exact=False)).to_be_visible()
    expect(page.get_by_text('的量價情境尚未驗證', exact=False)).to_have_count(0)
