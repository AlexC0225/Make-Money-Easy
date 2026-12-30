from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.market.test_minute_capabilities import configure_synthetic_fugle, serve_synthetic_minutes


def test_member_can_read_source_limits_without_mistaking_them_for_ready_minute_data(client, browser_page):
    from playwright.sync_api import expect

    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/signals?candidate_context=intraday')
    report = page.get_by_role('region', name='分鐘資料來源能力', exact=True)
    expect(report.get_by_text('未設定來源', exact=True)).to_be_visible()
    expect(report.get_by_text('官方文件能力盤點，不代表此工作區已有存取或保存授權。', exact=True)).to_be_visible()
    report.get_by_text('Fugle 歷史行情', exact=True).click()
    expect(report.get_by_text('分鐘文件列自 2023-05-23；首頁 FAQ 仍有近 30 日描述，實際帳戶覆蓋未驗證。', exact=True)).to_be_visible()
    expect(report.get_by_text('固定成員共用未確認；個人方案不等於團隊授權。', exact=True)).to_be_visible()
    expect(report.get_by_role('link', name='歷史範圍官方依據', exact=True)).to_have_attribute(
        'href', 'https://developer.fugle.tw/docs/data/http-api/historical/candles/')
    expect(page.get_by_role('button', name='盤中回測', exact=True)).to_be_disabled()


def test_admin_can_reopen_an_unconfigured_preflight_without_a_false_success_message(client, browser_page):
    from playwright.sync_api import expect

    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/signals?candidate_context=intraday')
    page.get_by_label('分鐘預檢股票', exact=True).fill('2330,6488')
    page.get_by_label('第一個樣本日期', exact=True).fill('2025-10-08')
    page.get_by_label('第二個樣本日期', exact=True).fill('2025-10-09')
    page.get_by_role('button', name='檢查來源與樣本', exact=True).click()
    report = page.get_by_role('article', name='分鐘預檢報告', exact=True)
    expect(report.get_by_text('未設定來源', exact=True)).to_be_visible()
    expect(report.get_by_text('外部行情檢查：未執行', exact=True)).to_be_visible()
    expect(report.get_by_text('真實資料保存：尚未就緒', exact=True)).to_be_visible()
    expect(report.get_by_text('股票：2330、6488', exact=True)).to_be_visible()
    page.reload()
    expect(report.get_by_text('日期：2025-10-08、2025-10-09', exact=True)).to_be_visible()
    assert len(client.get('/api/v1/minute-data/preflights').json()) == 1


def test_admin_can_inspect_sample_time_gaps_and_unknown_contract_in_a_retained_report(client, browser_page, monkeypatch):
    from playwright.sync_api import expect

    configure_synthetic_fugle(monkeypatch)
    serve_synthetic_minutes(monkeypatch, {'symbol': '2330', 'timeframe': '1', 'type': 'EQUITY', 'market': 'TSE', 'data': [
        {'date': '2025-10-09T09:01:00+08:00', 'open': 100, 'high': 102, 'low': 99, 'close': 101, 'volume': 10},
        {'date': '2025-10-09T09:03:00+08:00', 'open': 101, 'high': 102, 'low': 100, 'close': 101, 'volume': 0},
    ]})
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/signals?candidate_context=intraday')
    page.get_by_label('分鐘預檢股票', exact=True).fill('2330')
    page.get_by_label('第一個樣本日期', exact=True).fill('2025-10-09')
    page.get_by_role('button', name='檢查來源與樣本', exact=True).click()
    report = page.get_by_role('article', name='分鐘預檢報告', exact=True)
    expect(report.get_by_text('資料不足', exact=True)).to_be_visible()
    expect(report.get_by_text('原始樣本筆數：2；零成交量：1 筆。', exact=True)).to_be_visible()
    expect(report.get_by_text('時間標籤：未知；價格調整：未知。', exact=True)).to_be_visible()
    expect(report.get_by_text('缺少 1 個分鐘標籤；原因未知，不補值。', exact=False)).to_be_visible()
    expect(report.get_by_text('真實資料保存：尚未就緒', exact=True)).to_be_visible()
    page.reload()
    expect(report.get_by_text('原始樣本筆數：2；零成交量：1 筆。', exact=True)).to_be_visible()
    expect(report.get_by_text('授權依據：synthetic-test-contract（本次部署宣告）', exact=True)).to_be_visible()
    expect(report.get_by_text('保存：已確認；固定成員共用：已確認；成本：已確認。', exact=True)).to_be_visible()


def test_admin_can_correct_preflight_fields_without_losing_the_draft(client, browser_page):
    from playwright.sync_api import expect

    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/signals?candidate_context=intraday')
    codes = page.get_by_label('分鐘預檢股票', exact=True)
    first = page.get_by_label('第一個樣本日期', exact=True)
    second = page.get_by_label('第二個樣本日期', exact=True)
    submit = page.get_by_role('button', name='檢查來源與樣本', exact=True)
    codes.fill('2330,6488,2317')
    first.fill('2025-10-08')
    second.fill('2025-10-09')
    submit.click()
    expect(codes).to_have_attribute('aria-invalid', 'true')
    expect(codes).to_have_accessible_description('一次最多檢查 2 檔股票。')
    expect(codes).to_have_value('2330,6488,2317')
    expect(first).to_have_value('2025-10-08')
    expect(second).to_have_value('2025-10-09')
    codes.fill('2330,2330')
    submit.click()
    expect(codes).to_have_accessible_description('股票代碼不可重複。')
    codes.fill('23!')
    submit.click()
    expect(codes).to_have_accessible_description('股票代碼須為 2–10 碼英文字母或數字。')
    codes.fill('2330,6488')
    second.fill('2025-10-08')
    submit.click()
    expect(first).to_have_attribute('aria-invalid', 'true')
    expect(second).to_have_attribute('aria-invalid', 'true')
    expect(first).to_have_accessible_description('樣本日期不可重複。')
    expect(second).to_have_accessible_description('樣本日期不可重複。')
    assert client.get('/api/v1/minute-data/preflights').json() == []
    second.fill('2025-10-09')
    submit.click()
    report = page.get_by_role('article', name='分鐘預檢報告', exact=True)
    expect(report.get_by_text('股票：2330、6488', exact=True)).to_be_visible()
    expect(report.get_by_text('日期：2025-10-08、2025-10-09', exact=True)).to_be_visible()
    expect(codes).to_have_attribute('aria-invalid', 'false')
    expect(first).to_have_attribute('aria-invalid', 'false')
    expect(second).to_have_attribute('aria-invalid', 'false')
