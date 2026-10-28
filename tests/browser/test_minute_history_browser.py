from tests.browser.test_backtest_funds_browser import enter_workspace
from tests.test_minute_history import configured_sample, ready_preflight
from tests.test_minute_capabilities import serve_synthetic_minutes


def test_admin_can_save_and_reopen_minute_coverage_without_hiding_a_gap(client, browser_page, monkeypatch):
    from playwright.sync_api import expect

    sample = configured_sample(monkeypatch)
    ready_preflight(client)

    def gapped_sample(code, day):
        payload = sample(code, day)
        del payload['data'][1]
        return payload

    serve_synthetic_minutes(monkeypatch, gapped_sample)
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/signals?candidate_context=intraday')
    page.get_by_role('button', name='保存此範圍分鐘快照', exact=True).click()
    history = page.get_by_role('region', name='分鐘資料保存', exact=True)
    expect(history.get_by_text('部分完成，請檢查缺口或來源錯誤', exact=True)).to_be_visible()
    history.get_by_role('button', name='查看分鐘快照', exact=True).click()
    snapshot = page.get_by_role('region', name='分鐘快照內容', exact=True)
    expect(snapshot.get_by_text('粒度：1 分鐘；來源：fugle', exact=True)).to_be_visible()
    expect(snapshot.get_by_text('授權依據：synthetic-test-contract', exact=True)).to_be_visible()
    coverage = snapshot.get_by_role('region', name='2330 · 2025-10-08', exact=True)
    expect(coverage.get_by_text('原始樣本筆數：269；零成交量：0 筆。', exact=True)).to_be_visible()
    expect(coverage.get_by_text('缺少 1 個分鐘標籤；原因未知，不補值。', exact=False)).to_be_visible()
    expect(page.get_by_role('button', name='盤中回測', exact=True)).to_be_disabled()
    page.reload()
    history.get_by_role('button', name='查看分鐘快照', exact=True).click()
    expect(coverage.get_by_text('原始樣本筆數：269；零成交量：0 筆。', exact=True)).to_be_visible()
