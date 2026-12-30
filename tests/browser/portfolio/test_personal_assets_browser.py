"""Single-person UI, using a synthetic workbook only."""
from backend.db.session import get_session_factory
from backend.services.portfolio import personal_assets as assets
from tests.browser.accounts.test_local_mode_browser import local_workspace
from tests.market.test_market_coverage import seed
from tests.portfolio.test_personal_assets import example, workbook


def test_import_and_compare_personal_assets_then_open_separate_market_research(local_workspace, browser_page, monkeypatch):
    from playwright.sync_api import expect

    monkeypatch.setattr('backend.api.routes.holding_research.public_material', lambda *args: ([], []))
    with get_session_factory()() as db:
        seed(db, '0050', [])
        db.commit()
    page, url = browser_page
    page.goto(url + '/investments')
    expect(page.get_by_text('尚未匯入本機快照', exact=True)).to_be_visible()
    page.get_by_text('手動更新試算表資產', exact=True).click()
    page.get_by_label('選擇試算表檔案').set_input_files({
        'name': 'assets.xlsx', 'mimeType': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'buffer': workbook(example()),
    })
    page.get_by_role('button', name='匯入並更新兩人資產').click()
    expect(page.get_by_text('已從 Excel 檔更新兩人資產。')).to_be_visible()
    table = page.get_by_role('table', name='持股明細')
    scope = page.get_by_role('group', name='資產範圍')
    expect(scope.get_by_role('button')).to_have_text(['CCC', 'YA', '一起'])
    assert scope.locator('button').evaluate_all(
        'buttons => buttons.every(button => button.scrollWidth <= button.clientWidth + 1 && getComputedStyle(button).whiteSpace === "nowrap")')
    expect(scope.get_by_role('button', name='CCC')).to_have_attribute('aria-pressed', 'true')
    positions = table.locator('tbody tr')
    expect(positions).to_have_count(2)
    expect(table.get_by_text('0.12543', exact=True)).to_be_visible()
    board = page.get_by_role('group', name='各部位占總資產比例')
    expect(board.get_by_role('button')).to_have_count(3)
    board.get_by_role('button', name='QQQ').hover()
    expect(table.locator('.pa-lit')).to_have_count(1)
    board.get_by_role('button', name='現金').click()
    expect(page.get_by_role('dialog')).to_contain_text('美元現金')
    page.keyboard.press('Escape')
    table.get_by_role('button', name='股數').click()
    expect(positions.first).to_contain_text('0050')
    filters = page.get_by_role('group', name='市場篩選')
    filters.get_by_role('button', name='美股').click()
    expect(positions).to_have_count(1)
    expect(positions.first).to_contain_text('QQQ')
    expect(board.get_by_role('button')).to_have_count(3)
    filters.get_by_role('button', name='全部').click()
    scope.get_by_role('button', name='一起').click()
    expect(positions).to_have_count(3)
    expect(table.get_by_text('0.12543 股', exact=True)).to_be_visible()
    expect(table.get_by_text('0.2 股', exact=True)).to_be_visible()
    expect(table.get_by_text('0.32543 股', exact=True)).to_have_count(0)
    expect(page.get_by_role('region', name='YA 資產配置').get_by_text('19.49%', exact=True)).to_be_visible()
    expect(page.get_by_role('region', name='CCC 資產配置').get_by_text('43.63%', exact=True)).to_be_visible()
    page.set_viewport_size({'width': 390, 'height': 844})
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
    page.get_by_label('只看共同持股').check()
    expect(positions).to_have_count(1)
    table.get_by_role('button', name='YA QQQ 持股明細').click()
    expect(page.get_by_role('dialog')).to_contain_text('YA')
    page.keyboard.press('Escape')
    page.get_by_label('只看共同持股').uncheck()
    scope.get_by_role('button', name='YA', exact=True).click()
    expect(positions).to_have_count(2)
    expect(page.locator('.pa-allocation').get_by_text('19.49%', exact=True)).to_be_visible()
    page.get_by_role('button', name='收合配置圖').click()
    expect(board).not_to_be_visible()
    page.get_by_role('button', name='展開配置圖').click()
    expect(board).to_be_visible()
    filters.get_by_role('button', name='美股').click()
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
    table.get_by_role('button', name='QQQ 持股明細', exact=True).click()
    page.get_by_role('dialog').get_by_role('link', name='美股研究').click()
    expect(page.get_by_label('美股代碼')).to_have_value('QQQ')
    page.go_back()
    expect(scope.get_by_role('button', name='YA')).to_have_attribute('aria-pressed', 'true')
    expect(filters.get_by_role('button', name='美股')).to_have_attribute('aria-pressed', 'true')
    expect(page.get_by_role('dialog')).to_contain_text('QQQ')
    page.keyboard.press('Escape')
    board.get_by_role('button', name='QQQ').click()
    page.get_by_role('dialog').get_by_role('link', name='美股研究').click()
    page.get_by_role('link', name='今日機會', exact=True).click()
    assert 'QQQ' not in page.url
    page.goto(url + '/investments')
    scope.get_by_role('button', name='CCC', exact=True).click()
    filters.get_by_role('button', name='全部').click()
    table.get_by_role('button', name='0050 持股明細', exact=True).click()
    page.get_by_role('dialog').get_by_role('link', name='台股個股判讀').click()
    expect(page.get_by_role('heading', name='測試 0050 0050', exact=True)).to_be_visible()
    expect(page.get_by_role('combobox', name='查詢台股')).to_be_visible()
    page.get_by_role('link', name='美股研究', exact=True).click()
    expect(page.get_by_label('美股代碼')).to_have_value('AAPL')


def test_filtered_attention_keeps_complete_map_and_tiny_positions_accessible(local_workspace, browser_page):
    from playwright.sync_api import expect

    page, url = browser_page
    data = example()
    data['valueRanges'][2]['values'][4:4] = [
        ['甲', 'USD', f'ABC{i}', 10, 0.0001, 0.001] for i in range(100)
    ]
    snapshot = assets.import_google(data)['snapshot']
    # Isolate the UI's status filter from the live exchange calendar.
    page.route('**/api/v1/personal-assets/insights', lambda route: route.fulfill(json={
        'imported_at': snapshot['imported_at'],
        'insights': {
            'CCC:USD:QQQ': {'status': '趨勢正常', 'level': 'normal'},
            'CCC:TWD:0050': {'status': '接近支撐', 'level': 'warning'},
        },
    }))
    page.set_viewport_size({'width': 360, 'height': 788})
    page.goto(url + '/investments')
    board = page.get_by_role('group', name='各部位占總資產比例')
    table = page.get_by_role('table', name='持股明細')
    expect(table.get_by_text('趨勢正常')).to_be_visible()
    expect(table.locator('tbody tr')).to_have_count(102)
    page.get_by_role('button', name='需留意').click()
    expect(table.locator('tbody tr')).to_have_count(101)
    expect(table.get_by_text('接近支撐')).to_be_visible()
    expect(table.get_by_text('趨勢正常')).to_have_count(0)
    expect(board.get_by_role('button')).to_have_count(103)
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
    table.get_by_role('button', name='ABC99 持股明細', exact=True).click()
    expect(page.get_by_role('dialog')).to_contain_text('ABC99')
