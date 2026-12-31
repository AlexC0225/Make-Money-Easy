"""Local owner's asset and market views with synthetic inputs and no live data."""
import pytest
from sqlalchemy import delete

from backend.db.models.market_data import DailyPrice
from backend.db.session import get_session_factory
from backend.services.market import daily_data_readiness
from tests.browser.accounts.test_local_mode_browser import local_workspace
from tests.browser.qa_artifacts import capture as _capture
from tests.market.test_market_coverage import DAYS, NOW, seed
from tests.portfolio.test_personal_assets import workbook
from tests.portfolio.test_workbook_contracts import five_sheets


@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844)])
def test_common_holdings_keep_account_denominators(local_workspace, browser_page, monkeypatch, width, height):
    from playwright.sync_api import expect

    monkeypatch.setattr('backend.api.routes.holding_research.public_material', lambda *args: ([], []))
    page, url = browser_page
    page.set_viewport_size({'width': width, 'height': height})
    page.goto(url + '/investments')
    page.get_by_text('手動更新試算表資產', exact=True).click()
    page.get_by_label('選擇試算表檔案').set_input_files({
        'name': 'example.xlsx', 'mimeType': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'buffer': workbook(five_sheets()),
    })
    page.get_by_role('button', name='匯入並更新兩人資產').click()
    expect(page.get_by_text('已從 Excel 檔更新兩人資產。')).to_be_visible()
    scope = page.get_by_role('group', name='資產範圍')
    table = page.get_by_role('table', name='持股明細')
    expect(scope.get_by_role('button', name='CCC')).to_have_attribute('aria-pressed', 'true')
    expect(table.locator('tbody tr')).to_have_count(2)
    _capture(page, f'asset-{width}-ccc')
    scope.get_by_role('button', name='一起').click()
    page.get_by_label('只看共同持股').check()
    expect(table.locator('tbody tr')).to_have_count(1)
    for label in ('100 股', '20 股', '23.58%', '14.29%'):
        expect(table.get_by_text(label, exact=True)).to_be_visible()
    expect(table.get_by_text('120 股', exact=True)).to_have_count(0)
    _capture(page, f'asset-{width}-common')
    table.get_by_role('button', name='YA 0050 持股明細').click()
    expect(page.get_by_role('dialog')).to_contain_text('YA')
    page.keyboard.press('Escape')
    scope.get_by_role('button', name='YA', exact=True).click()
    expect(scope.get_by_role('button', name='YA')).to_have_attribute('aria-pressed', 'true')
    page.reload()
    expect(scope.get_by_role('button', name='YA')).to_have_attribute('aria-pressed', 'true')
    expect(table.locator('tbody tr')).to_have_count(1)
    expect(table).to_contain_text('0050')
    _capture(page, f'asset-{width}-ya')


def test_tw_coverage_counts_only_contiguous_days_and_keeps_currency(local_workspace, browser_page, monkeypatch):
    from playwright.sync_api import expect

    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    with get_session_factory()() as db:
        seed(db, '1101', [])
        seed(db, '2317', DAYS[-1:])
        stock_id = seed(db, '2330', DAYS[-21:], last=103)
        seed(db, 'AAPL', DAYS[-21:], market='UNKNOWN')
        seed(db, 'GOOGL', DAYS[-21:], market='NASDAQ')
        seed(db, '00636K', DAYS[-21:])
        db.commit()
    page, url = browser_page
    page.goto(url + '/research?view=coverage')
    rows = page.locator('.mx-coverage tbody tr')
    expect(rows).to_have_count(4)
    for code, days, status in [('1101', 0, '尚無日線'), ('2317', 1, '暫無法判讀'), ('2330', 21, '唐奇安')]:
        row = rows.filter(has_text=code)
        expect(row.locator('td').nth(2)).to_have_text(str(days), use_inner_text=True)
        expect(row.locator('summary')).to_contain_text(status)
    _capture(page, 'market-coverage')
    search = page.get_by_label('股票代碼、名稱或產業')
    search.fill('2330')
    expect(rows).to_have_count(1)
    with get_session_factory()() as db:
        db.execute(delete(DailyPrice).where(DailyPrice.stock_id == stock_id, DailyPrice.trade_date == DAYS[-11]))
        db.commit()
    page.reload()
    search.fill('2330')
    expect(rows).to_have_count(1)
    expect(rows.locator('td').nth(2)).to_have_text('10', use_inner_text=True)
    expect(rows.locator('summary')).to_have_text('暫無法判讀')
    rows.locator('summary').click()
    _capture(page, 'market-gap')
    search.fill('00636K')
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text('共 21 筆')
    rows.locator('summary').click()
    expect(rows.get_by_text('外幣', exact=False).first).to_be_visible()
    _capture(page, 'market-fx')
    req = page.context.request
    headers = {'X-MME-Request': '1'}
    result = req.get(url + '/api/v1/stocks/search?q=00636K', headers=headers).json()[0]
    assert result['code'] == '00636K' and result['latest_price'] is None
    preflight = req.post(url + '/api/v1/backtests/preflight', headers=headers, data={
        'code': '00636K', 'initial_cash': 10000, 'strategy_name': 'donchian_20_10',
        'start_date': DAYS[-21].isoformat(), 'end_date': DAYS[-1].isoformat(),
    })
    assert preflight.status == 400 and '外幣' in preflight.json()['detail']
