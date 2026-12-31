from backend.services.portfolio import personal_assets
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.browser.accounts.test_local_mode_browser import local_workspace
from tests.portfolio.test_personal_assets import example


def test_local_stock_study_checks_history_then_uses_selected_cash_once(local_workspace, browser_page, monkeypatch):
    import requests
    from playwright.sync_api import expect

    start, end = seed_trend_entry_history(('2330', '0050'))
    original_get = requests.get

    def no_index(url, *args, **kwargs):
        if url.endswith('/MI_5MINS_HIST'):
            raise requests.Timeout('Index currently unavailable')
        return original_get(url, *args, **kwargs)

    monkeypatch.setattr(requests, 'get', no_index)
    sample = example()
    sample['valueRanges'][1]['values'][2][2:] = [200010, -10, 200000]
    personal_assets.import_google(sample)
    page, url = browser_page
    payloads = []
    page.on('request', lambda req: payloads.append(req.post_data_json)
            if req.method == 'POST' and req.url.endswith(('/backtests/preflight', '/backtest-jobs')) else None)
    page.goto(url + '/research?view=backtest&symbol=2330&candidate_strategy=sma200_trend&owner=YA&origin=event')
    expect(page.get_by_role('heading', name='策略驗證')).to_be_visible()
    expect(page.get_by_label('台股名稱或代碼')).to_have_value('2330')
    expect(page.locator('.budget-number')).to_contain_text('200,000')
    expect(page.get_by_text('回測價格圖', exact=True)).not_to_be_visible()
    page.get_by_role('button', name='一起', exact=True).click()
    expect(page.locator('.budget-number')).to_contain_text('200,100')
    page.get_by_label('回溯期間').select_option('custom')
    page.get_by_label('開始日期').fill(start.isoformat())
    page.get_by_label('結束日期').fill(end.isoformat())
    page.get_by_role('button', name='開始驗證', exact=True).click()
    summary = page.get_by_label('本次結果', exact=True)
    expect(summary).to_contain_text('一起 台幣現金', timeout=30000)
    expect(summary).to_contain_text('200,100')
    expect(page.get_by_text('這項線索沒有可直接驗證的進場規則', exact=False)).to_be_visible()
    expect(summary).to_contain_text('尚無完整買賣')
    expect(page.get_by_text('回測詳情已過期', exact=False)).to_have_count(0)
    assert len(payloads) == 2
    assert all(req['cash_scope'] == 'both' and 'initial_cash' not in req for req in payloads)
    assert all(req['expected_cash'] == 200_100 for req in payloads)
    assert all(req['code'] == '2330' and req['strategy_name'] == 'sma200_trend' for req in payloads)
    chart = page.get_by_role('region', name='資產走勢與市場比較')
    choice = chart.get_by_role('combobox', name='比較基準')
    expect(choice).to_have_value('0050')
    expect(chart).to_contain_text('本機 0050 日線')
    expect(chart).to_contain_text('落後')
    expect(chart.locator('path.recharts-line-curve')).to_have_count(2)
    chart.locator('[data-tw-trade=BUY] circle').hover()
    expect(chart.locator('.chart-tooltip')).to_contain_text('開盤買入')
    expect(chart.locator('.chart-tooltip')).to_contain_text(f'{start.isoformat()} 收盤訊號')
    expect(chart.locator('.chart-tooltip')).to_contain_text(end.isoformat())
    choice.select_option('TAIEX')
    expect(chart).to_contain_text('暫時無法確認證交所行情')
    expect(chart).not_to_contain_text('落後')
    choice.select_option('hold')
    expect(chart).to_contain_text('回測保存的持有基準')
    choice.select_option('off')
    expect(chart.locator('path.recharts-line-curve')).to_have_count(3)
    expect(chart).not_to_contain_text('全期策略')
    choice.select_option('0050')
    expect(chart).to_contain_text('本機 0050 日線')
    page.get_by_text('價格圖與交易明細', exact=False).click()
    expect(page.get_by_role('cell', name='BUY', exact=True)).to_be_visible()
    page.set_viewport_size({'width': 390, 'height': 850})
    page.wait_for_function('''() => {
        const svg = document.querySelector('.lab-summary .recharts-wrapper > svg')
        const curve = svg?.querySelector('path.recharts-line-curve')
        return document.documentElement.scrollWidth <= innerWidth &&
          svg?.clientWidth > 250 && svg.clientWidth <= innerWidth && curve?.getBoundingClientRect().width > 100
    }''', timeout=5000)
    sample['valueRanges'][1]['values'][2][2:] = [300010, -10, 300000]
    personal_assets.import_google(sample)
    page.reload()
    expect(summary).to_contain_text('200,100')
    original_url = page.url
    page.get_by_text('調整條件，建立新驗證', exact=True).click()
    expect(page.locator('.budget-number')).to_contain_text('300,100')
    page.get_by_label('回溯期間').select_option('custom')
    page.get_by_label('開始日期').fill(start.isoformat())
    page.get_by_label('結束日期').fill(end.isoformat())
    page.get_by_role('button', name='開始驗證', exact=True).click()
    expect(summary).to_contain_text('300,100', timeout=30000)
    assert original_url != page.url
    assert len(payloads) == 4
