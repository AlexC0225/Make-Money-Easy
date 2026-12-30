from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.market.test_us_research import us_csv


def test_us_csv_symbol_to_daily_chart_and_backtest(client, browser_page, monkeypatch):
    import requests
    from playwright.sync_api import expect

    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/research?view=us&symbol=AAPL')
    panel = page.get_by_role('region', name='美股個股研究')
    expect(panel.get_by_label('美股代碼')).to_have_value('AAPL')
    original_get = requests.get

    def unavailable(url, **kwargs):
        if url.startswith('https://query1.finance.yahoo.com/'):
            raise requests.Timeout()
        return original_get(url, **kwargs)

    monkeypatch.setattr(requests, 'get', unavailable)
    panel.get_by_role('button', name='分析與回測').click()
    expect(panel.get_by_role('alert')).to_contain_text('改用 CSV')
    panel.get_by_label('行情來源').select_option('csv')
    panel.get_by_label('日線 CSV 檔案').set_input_files(
        {'name': 'demo.csv', 'mimeType': 'text/csv', 'buffer': us_csv().encode()})
    panel.get_by_role('button', name='分析與回測').click()
    expect(panel.get_by_role('img', name='日 K 線與成交量')).to_be_visible()
    expect(panel.get_by_text('20 日報酬', exact=True)).to_be_visible()
    expect(panel.get_by_text('最大回撤', exact=True)).to_be_visible()
    expect(panel.get_by_role('table', name='模擬成交紀錄')).to_be_visible()
    page.set_viewport_size({'width': 390, 'height': 850})
    assert panel.evaluate('(node) => node.scrollWidth <= node.clientWidth + 1')
    panel.get_by_label('回測截止日').fill(us_csv().splitlines()[67].split(',')[0])
    panel.get_by_role('button', name='分析與回測').click()
    expect(panel.get_by_text('最後一日出現賣出訊號', exact=False)).to_be_visible()
    panel.get_by_label('美股代碼').fill('MSFT')
    expect(panel.get_by_role('img', name='日 K 線與成交量')).to_have_count(0)
    panel.get_by_role('button', name='分析與回測').click()
    expect(panel.get_by_role('alert')).to_contain_text('代碼')
