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
    dialog = page.get_by_role('dialog')
    expect(dialog.get_by_role('link', name='基本面')).to_have_count(0)
    expect(dialog.get_by_role('link', name='美股研究')).to_have_attribute('href', '/research?view=us&symbol=QQQ&owner=YA')
    dialog.get_by_role('link', name='美股研究').click()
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


def test_holding_fundamentals_keep_symbol_and_selected_scope(local_workspace, browser_page, monkeypatch):
    from playwright.sync_api import expect

    monkeypatch.setattr('backend.api.routes.holding_research.public_material', lambda *args: ([], []))
    snapshot = assets.import_google(example())['snapshot']
    page, url = browser_page
    page.route('**/api/v1/personal-assets/checks', lambda route: route.fulfill(json={
        'imported_at': snapshot['imported_at'],
        'checks': {'CCC:TWD:0050': dict(instrument_type='ETF', source='', level='normal', items=[], gaps=[],
                                       event_scope='ETF 測試資料')},
    }))
    page.route('**/api/v1/market/revenue', lambda route: route.fulfill(json={
        'source': 'https://example.org/', 'published': '2026-01-05', 'period': '2025-12',
        'fetched_at': '2026-01-05T12:00:00+08:00', 'stale': False,
        'rows': [dict(symbol='2330', name='範例公司', industry='半導體', revenue=100, mom=None, yoy=None)],
    }))
    dialog = page.get_by_role('dialog')
    table = page.get_by_role('table', name='持股明細')
    for scope, label in [('YA', '2330 持股明細'), ('both', 'YA 2330 持股明細')]:
        page.goto(f'{url}/investments?owner={scope}')
        table.get_by_role('button', name=label, exact=True).click()
        for name, view in [('台股個股判讀', 'chart'), ('基本面', 'revenue'), ('重大訊息', 'disclosures')]:
            expect(dialog.get_by_role('link', name=name)).to_have_attribute(
                'href', f'/research?view={view}&symbol=2330&owner={scope}')
        dialog.get_by_role('link', name='基本面').click()
        expect(page.get_by_text('2330 範例公司', exact=True)).to_be_visible()
        page.go_back()
        expect(dialog).to_contain_text('2330')
        assert f'owner={scope}' in page.url
    page.goto(url + '/investments?owner=CCC&detail=TWD:0050')
    expect(dialog.get_by_text('ETF 測試資料')).to_be_visible()
    expect(dialog.get_by_role('link', name='台股個股判讀')).to_be_visible()
    expect(dialog.get_by_role('link', name='基本面')).to_have_count(0)
    expect(dialog.get_by_role('link', name='重大訊息')).to_have_count(0)


def test_filtered_attention_keeps_complete_map_and_tiny_positions_accessible(local_workspace, browser_page):
    from playwright.sync_api import expect

    page, url = browser_page
    data = example()
    data['valueRanges'][2]['values'][4:4] = [
        ['甲', 'USD', f'ABC{i}', 10, 0.0001, 0.001] for i in range(100)
    ]
    snapshot = assets.import_google(data)['snapshot']
    # Isolate the UI's status filter from the live exchange calendar.
    page.route('**/api/v1/personal-assets/checks', lambda route: route.fulfill(json={
        'imported_at': snapshot['imported_at'],
        'checks': {
            'CCC:USD:QQQ': {'status': '未見價格警訊', 'level': 'normal',
                            'items': [{'kind': 'plan', 'state': 'review', 'id': 'note'}], 'gaps': []},
            'CCC:TWD:0050': {'status': '接近支撐', 'level': 'warning', 'items': [], 'gaps': []},
        },
    }))
    page.set_viewport_size({'width': 360, 'height': 788})
    page.goto(url + '/investments')
    board = page.get_by_role('group', name='各部位占總資產比例')
    table = page.get_by_role('table', name='持股明細')
    expect(table.get_by_text('未見價格警訊')).to_be_visible()
    expect(table.locator('tbody tr')).to_have_count(102)
    page.get_by_role('button', name='需留意').click()
    expect(table.locator('tbody tr')).to_have_count(101)
    expect(table.get_by_text('接近支撐')).to_be_visible()
    expect(table.get_by_text('未見價格警訊')).to_have_count(0)
    expect(board.get_by_role('button')).to_have_count(103)
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
    table.get_by_role('button', name='ABC99 持股明細', exact=True).click()
    expect(page.get_by_role('dialog')).to_contain_text('ABC99')


def test_headlines_are_not_price_warnings_or_repeated_tasks(local_workspace, browser_page):
    from playwright.sync_api import expect

    snapshot = assets.import_google(example())['snapshot']
    page, url = browser_page
    event = dict(kind='event', state='new', id='news-1', title='基金消息')
    old = dict(kind='price', state='ongoing', id='prior', title='尚未回到 100',
               detail='2026-10-01 跌破當時的前 20 日低點 100，最近收盤 95。')
    page.route('**/api/v1/personal-assets/checks', lambda route: route.fulfill(json={
        'imported_at': snapshot['imported_at'],
        'checks': {
            'CCC:TWD:0050': dict(level='warning', items=[old, event], gaps=[]),
            'CCC:USD:QQQ': dict(level='warning', items=[dict(event, id='news-2', title='近期報導')], gaps=[]),
        },
    }))
    page.goto(url + '/investments?owner=CCC')
    panel = page.get_by_role('region', name='持股動態')
    table = page.get_by_role('table', name='持股明細')
    expect(panel.get_by_text('新消息')).to_have_count(2)
    expect(table.locator('.pa-alert')).to_have_text('尚未回到 100')
    expect(table.get_by_text('近期消息')).to_be_visible()
    page.evaluate("localStorage.setItem('mme.desk.read.v1', JSON.stringify(['news-1', 'news-2']))")
    page.reload()
    expect(table.locator('.pa-alert')).to_have_text('尚未回到 100')
    expect(panel.get_by_role('article')).to_have_count(0)
    panel.locator('summary').click()
    expect(panel).to_contain_text('2026-10-01 跌破當時的前 20 日低點 100，最近收盤 95。')
    expect(panel).to_contain_text('近期報導')


def test_account_specific_alerts_exit_confirmation_versions_and_sync_outage(local_workspace, browser_page, monkeypatch):
    from datetime import datetime, timezone
    import json
    from playwright.sync_api import expect
    from backend.services.market import daily_data_readiness
    from backend.services.market.us_daily import NY
    from backend.services.market.us_sessions import sessions_through

    now = datetime(2026, 12, 30, 18, tzinfo=NY)
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: now)
    assets.import_google(example())
    changed = example()
    for sheet in (2, 3):
        for row in changed['valueRanges'][sheet]['values'][2:]:
            if len(row) > 1 and row[1] == 'TWD':
                row[4:] = [0, 0]
    assets.import_google(changed)
    bars = [[day.isoformat(), 101, 103, 100, 102, 30000] for day in sessions_through(now.date(), 21)]
    bars[-12][3] = 90
    bars[-1][3:5] = [91, 95]
    quote = dict(name='ETF', kind='ETF', fetched_at=now.isoformat(), event_as_of=now.isoformat(),
                 bars=bars, as_of=now.date().isoformat(), events=[])
    assets.SNAPSHOT_PATH.with_name('us-monitor.json').write_text(
        json.dumps(dict(version=1, stocks={'QQQ': quote}, movers=[], checked_at=now.isoformat())), encoding='utf-8')
    page, url = browser_page
    requests = []
    page.on('request', lambda request: requests.append(request.url))
    page.goto(url + '/investments?owner=both')
    alerts = page.get_by_role('region', name='持股動態')
    expect(alerts.get_by_role('link', name='本次股數變動')).to_be_visible()
    expect(alerts).not_to_contain_text('待確認')
    expect(alerts).not_to_contain_text('核對股數')
    expect(alerts).to_contain_text('收盤 95 低於前 10 日低點 100')
    expect(alerts).not_to_contain_text('前 20 日低點 90')
    expect(alerts).not_to_contain_text('未設定退出規則')
    assert not any('/api/v1/market/coverage' in path for path in requests)
    ccc = alerts.get_by_role('article').filter(has_text='CCC')
    ya = alerts.get_by_role('article').filter(has_text='YA')
    ccc.get_by_role('button').click()
    dialog = page.get_by_role('dialog')
    expect(dialog).to_contain_text('前 20 日低點 90')
    expect(dialog).to_contain_text('單日 -6.86%')
    expect(dialog.get_by_role('textbox')).to_have_count(0)
    expect(dialog).not_to_contain_text('尚未填寫')
    edit = dialog.get_by_role('button', name='編輯計畫')
    edit.click()
    rule = dialog.get_by_label('個人退出條件')
    expand = dialog.locator('summary').filter(has_text='個人退出條件')
    expect(rule).to_be_hidden()
    expect(dialog.get_by_role('button', name='儲存計畫')).to_be_disabled()
    expand.click()
    rule.select_option('low10')
    dialog.get_by_role('textbox', name='持有理由', exact=True).fill('僅 CCC 的計畫')
    confirm = dialog.get_by_role('button', name='確認條件並儲存計畫')
    close = dialog.get_by_role('button', name='關閉持股檢視')
    confirm.click()
    expect(dialog).to_contain_text('已儲存至 CCC')
    dialog.get_by_text('查看計畫版本').click()
    expect(dialog.locator('.hd-versions')).to_contain_text('收盤低於前 10 日低點')
    expect(dialog.locator('.hd-versions')).not_to_contain_text('部分減碼')
    close.click()
    expect(ccc).to_contain_text('已觸發退出條件')
    expect(ya).not_to_contain_text('已觸發退出條件')
    ccc.get_by_role('button').click()
    edit.click()
    expect(rule).to_have_value('low10')
    rule.select_option('')
    expect(dialog.get_by_role('radio')).to_have_count(0)
    dialog.get_by_role('button', name='移除條件並儲存計畫').click()
    expect(dialog).to_contain_text('已儲存至 CCC')
    close.click()
    expect(ccc).to_contain_text('收盤 95 低於前 10 日低點 100')
    expect(ccc).not_to_contain_text('已觸發退出條件')
    ccc.get_by_role('button').click()
    edit.click()
    expect(dialog.get_by_role('textbox', name='持有理由')).to_have_value('僅 CCC 的計畫')
    expand.click()
    rule.select_option('low10')
    confirm.click()
    expect(dialog).to_contain_text('已儲存至 CCC')
    close.click()
    expect(ccc).to_contain_text('已觸發退出條件')
    failure = dict(status='error', checked_at=datetime.now(timezone.utc).isoformat())
    assets.SNAPSHOT_PATH.with_name('sheet-sync-status.json').write_text(json.dumps(failure), encoding='utf-8')
    page.reload()
    expect(page.get_by_role('alert')).to_contain_text('試算表同步失敗')
    expect(alerts).to_contain_text('資料缺口')
    expect(alerts).not_to_contain_text('已觸發退出條件')
    # An older change without a note stays in history, never in the new-sync summary.
    assets.import_google(changed)
    page.reload()
    expect(alerts).to_contain_text('已觸發退出條件')
    expect(alerts.get_by_role('link', name='本次股數變動')).to_have_count(0)
    page.get_by_role('navigation', name='主要功能').get_by_role('link', name='股數紀錄').click()
    expect(page.locator('.sh-event')).to_have_count(2)
    expect(page.locator('.sh-event select')).to_have_count(0)
