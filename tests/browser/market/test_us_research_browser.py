import requests

from tests.backtests.test_personal_capital import snapshot
from tests.browser.accounts.test_local_mode_browser import local_workspace
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.market.test_us_research import us_csv


def upload(panel):
    panel.get_by_label('日線 CSV 檔案').set_input_files(
        {'name': 'demo.csv', 'mimeType': 'text/csv', 'buffer': us_csv().encode()})


def test_us_csv_symbol_to_daily_chart_and_backtest(local_workspace, browser_page, monkeypatch):
    from playwright.sync_api import expect

    snapshot()
    page, url = browser_page
    original_get = requests.get

    def unavailable(url, **kwargs):
        if url.startswith('https://query1.finance.yahoo.com/'):
            raise requests.Timeout()
        return original_get(url, **kwargs)

    monkeypatch.setattr(requests, 'get', unavailable)
    studies = []
    page.on('request', lambda req: studies.append(req.post_data_json)
            if req.url.endswith('/us-research/analyze') else None)
    page.goto(f'{url}/research?view=us&symbol=AAPL&owner=both')
    panel = page.get_by_role('region', name='美股個股研究')
    expect(panel.get_by_label('美股代碼')).to_have_value('AAPL')
    expect(panel.get_by_text('模擬起始資金')).to_have_count(0)
    panel.get_by_role('button', name='查看日線與判讀').click()
    expect(panel.get_by_role('alert')).to_contain_text('改用 CSV')
    panel.get_by_label('行情來源').select_option('csv')
    upload(panel)
    panel.get_by_role('button', name='查看日線與判讀').click()
    expect(panel.get_by_role('img', name='日 K 線與成交量')).to_be_visible()
    expect(panel.get_by_role('heading', name='進場條件')).to_be_visible()
    expect(panel.get_by_text('最大回撤', exact=True)).to_have_count(0)
    assert not studies

    panel.get_by_role('link', name='前往策略驗證').click()
    lab = page.get_by_role('region', name='美股個股回測')
    expect(lab.get_by_label('美股代碼')).to_have_value('AAPL')
    assert 'view=us-backtest' in page.url and 'candidate_strategy=sma200_trend' in page.url
    expect(lab.get_by_label('研究策略')).to_have_count(0)
    expect(lab.locator('.budget-number')).to_contain_text('1,000 USD')
    upload(lab)
    lab.get_by_role('button', name='開始驗證').click()
    expect(lab.get_by_text('最大回撤', exact=True)).to_be_visible()
    expect(lab.get_by_text('1 筆', exact=True)).to_be_visible()
    assert studies[-1]['cash_scope'] == 'both' and 'capital' not in studies[-1]
    lab.get_by_text('交易明細與成本', exact=False).click()
    expect(lab.get_by_role('table', name='模擬成交紀錄')).to_be_visible()
    page.set_viewport_size({'width': 390, 'height': 850})
    assert lab.evaluate('(node) => node.scrollWidth <= node.clientWidth + 1')
    accounts = lab.get_by_role('group', name='帳戶範圍')
    accounts.get_by_role('button', name='YA', exact=True).click()
    expect(lab.locator('.budget-number')).to_contain_text('0.75 USD')
    expect(lab.get_by_text('最大回撤', exact=True)).to_have_count(0)
    lab.get_by_role('button', name='開始驗證').click()
    expect(lab.get_by_text('這段期間沒有模擬成交', exact=False)).to_be_visible()
    expect(lab.get_by_text('次資金不足以買入一股', exact=False)).to_be_visible()
    assert studies[-1]['cash_scope'] == 'YA'
    lab.get_by_role('button', name='手動調整本金').click()
    lab.get_by_label('自訂本金').fill('1000')
    lab.get_by_text('調整期間與成本', exact=True).click()
    lab.get_by_label('回測截止日').fill(us_csv().splitlines()[202].split(',')[0])
    lab.get_by_role('button', name='開始驗證').click()
    expect(lab.get_by_text('最後一日出現賣出訊號', exact=False)).to_be_visible()
    assert studies[-1]['capital'] == 1000 and 'cash_scope' not in studies[-1]
    lab.get_by_label('美股代碼').fill('MSFT')
    expect(lab.get_by_role('img', name='日 K 線與成交量')).to_have_count(0)
    lab.get_by_role('button', name='開始驗證').click()
    expect(lab.get_by_role('alert')).to_contain_text('代碼')


def test_shared_us_study_uses_manual_amount_and_rule(client, browser_page):
    from playwright.sync_api import expect

    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/research?view=us-backtest&source=csv&symbol=AAPL')
    lab = page.get_by_role('region', name='美股個股回測')
    lab.get_by_label('研究策略').select_option('sma200_trend')
    lab.get_by_label('自訂本金').fill('1')
    upload(lab)
    lab.get_by_role('button', name='開始驗證').click()
    expect(lab.get_by_text('這段期間沒有模擬成交', exact=False)).to_be_visible()
    expect(lab.get_by_text('本金 USD 1.00', exact=False)).to_be_visible()
