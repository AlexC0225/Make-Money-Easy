from backend.services.portfolio import personal_assets as assets
from tests.browser.accounts.test_local_mode_browser import local_workspace
from tests.portfolio.test_personal_assets import example


def test_browser_brand_follows_navigation_and_zero_shares_leave_only_the_selected_account(
        local_workspace, browser_page):
    from playwright.sync_api import expect

    source = example()
    ccc = source['valueRanges'][2]['values']
    ccc.insert(2, ['甲', 'TWD', '2330', 40, 50, 2000])
    assets.import_google(source)
    page, url = browser_page
    page.goto(url + '/investments')
    expect(page).to_have_title('資產總覽｜Make Money Easy')
    expect(page.locator('link[rel="icon"]')).to_have_attribute('href', '/mme.svg')
    expect(page.get_by_text('2330', exact=True).first).to_be_visible()
    ccc[2][4:] = [0, 0]
    assets.import_google(source)
    page.reload()
    expect(page.get_by_text('0050', exact=True).first).to_be_visible()
    expect(page.get_by_text('2330', exact=True)).to_have_count(0)
    page.get_by_role('button', name='YA', exact=True).first.click()
    expect(page.get_by_text('2330', exact=True).first).to_be_visible()
    nav = page.get_by_role('navigation', name='主要功能')
    nav.get_by_role('link', name='股數紀錄').click()
    expect(page).to_have_title('股數紀錄｜Make Money Easy')
    page.route('**/api/v1/market/events', lambda route: route.fulfill(status=503))
    nav.get_by_role('link', name='市場盤後').click()
    expect(page).to_have_title('市場盤後｜Make Money Easy')
    expect(page.get_by_text('事件來源暫時無法使用。')).to_be_visible()
    nav.get_by_role('link', name='今日機會', exact=True).click()
    expect(page).to_have_title('今日機會｜Make Money Easy')
    page.go_back()
    expect(page).to_have_title('市場盤後｜Make Money Easy')


def test_escape_from_holding_plan_restores_original_keyboard_target(local_workspace, browser_page, monkeypatch):
    from playwright.sync_api import expect

    monkeypatch.setattr('backend.api.routes.holding_research.public_material', lambda *args: ([], []))
    assets.import_google(example())
    page, url = browser_page
    page.goto(url + '/investments?owner=YA')
    opener = page.get_by_role('button', name='QQQ 持股明細', exact=True)
    for width, height in [(1440, 900), (390, 844), (320, 800)]:
        page.set_viewport_size(dict(width=width, height=height))
        opener.press('Enter')
        dialog = page.get_by_role('dialog')
        dialog.get_by_role('button', name='編輯計畫').press('Enter')
        dialog.get_by_role('textbox', name='持有理由').focus()
        page.keyboard.press('Escape')
        expect(dialog).to_have_count(0)
        expect(opener).to_be_focused()
        expect(opener).to_be_in_viewport(ratio=1)
        assert opener.evaluate("el => el.matches(':focus-visible')")


def test_theme_holdings_plan_and_return_to_scope(local_workspace, browser_page, monkeypatch):
    from playwright.sync_api import expect
    monkeypatch.setattr('backend.api.routes.holding_research.public_material', lambda *args: ([], []))
    assets.import_google(example())
    page, url = browser_page
    page.goto(url + '/')
    nav = page.get_by_role('navigation', name='主要功能')
    expect(nav.get_by_role('link')).to_have_text(['資產總覽', '盤中看盤', '市場盤後', '個股研究', '今日機會', '關注與決策', '策略驗證', '股數紀錄'])
    expect(page.locator('.desk')).to_have_attribute('data-theme', 'night')
    page.get_by_role('button', name='切換至日間模式').click()
    page.reload()
    expect(page.locator('.desk')).to_have_attribute('data-theme', 'day')
    scope = page.get_by_role('group', name='資產範圍')
    scope.get_by_role('button', name='YA').click()
    table = page.get_by_role('table', name='持股明細')
    qqq = table.get_by_role('button', name='QQQ 持股明細')
    qqq.click()
    dialog = page.get_by_role('dialog')
    dialog.get_by_role('button', name='編輯計畫').click()
    expect(dialog.get_by_role('radio')).to_have_count(0)
    expect(dialog.get_by_role('textbox')).to_have_count(1)
    dialog.get_by_text('分類與追蹤條件').click()
    dialog.get_by_role('button', name='動能', exact=True).click()
    dialog.locator('textarea').fill('只屬於 YA 的動能假設')
    dialog.get_by_role('button', name='儲存計畫').click()
    expect(dialog.get_by_role('status')).to_contain_text('已儲存')
    dialog.locator('textarea').fill('更新 YA 的動能假設')
    dialog.get_by_role('button', name='儲存計畫').click()
    expect(dialog.get_by_role('status')).to_contain_text('已儲存')
    dialog.get_by_role('button', name='返回研究').click()
    expect(dialog.get_by_text('更新 YA 的動能假設')).to_be_visible()
    expect(dialog).not_to_contain_text('部分減碼')
    expect(dialog).not_to_contain_text('持有理由待本人核對')
    dialog.get_by_role('link', name='美股研究').click()
    expect(page.get_by_label('美股代碼')).to_have_value('QQQ')
    nav.get_by_role('link', name='資產總覽').click()
    expect(scope.get_by_role('button', name='YA')).to_have_attribute('aria-pressed','true')
    qqq.click()
    expect(dialog.get_by_text('更新 YA 的動能假設')).to_be_visible()
    page.keyboard.press('Escape')
    scope.get_by_role('button', name='CCC').click()
    qqq.click()
    dialog.get_by_role('button', name='編輯計畫').click()
    expect(dialog.locator('textarea')).to_have_value('')
    page.keyboard.press('Escape')
    page.get_by_role('button', name='搜尋台美股').click()
    dialog.get_by_role('textbox').fill('AAPL')
    dialog.get_by_role('button', name='AAPL 美股研究').click()
    expect(page.get_by_label('美股代碼')).to_have_value('AAPL')
    assert not page.locator('.desk-shortcuts').count()
    page.goto(url + '/research?view=candidates&candidate_strategy=donchian_20_10')
    nav.get_by_role('link', name='策略驗證').click()
    expect(page.locator('.lab-rules a[aria-current=true]')).to_contain_text('唐奇安通道突破')
    page.set_viewport_size({'width': 390, 'height': 844})
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')


def test_market_recovery_and_company_evidence(local_workspace, browser_page):
    from playwright.sync_api import expect

    page, url = browser_page
    market = '**/api/v1/market/coverage'
    message = '無法核對交易日，市場統計暫時不可用。'
    page.route(market, lambda route: route.fulfill(status=503, json={'detail': message}))
    page.goto(url + '/research?view=coverage')
    expect(page.get_by_role('alert')).to_contain_text('資料範圍讀取失敗')
    expect(page.get_by_role('button', name='重新讀取')).to_have_count(0)
    page.route(market, lambda route: route.fulfill(json={
        'as_of': '2026-01-05', 'expected': '2026-01-05', 'compared': 0, 'total': 0,
        'collected': 0, 'eligible': 0, 'selection_eligible': 0, 'strategy_requirements': {},
        'industries': [], 'stocks': [],
    }))
    page.get_by_role('button', name='重試').click()
    expect(page.get_by_text('截至 2026-01-05')).to_be_visible()
    expect(page.get_by_role('alert')).to_have_count(0)

    report = dict(source='https://example.org/', published='2026-01-05',
                  fetched_at='2026-01-05T12:00:00+08:00')
    company = dict(symbol='9001', name='測試公司')
    page.route('**/api/v1/market/revenue', lambda route: route.fulfill(json={
        **report, 'period': '2025-12', 'stale': False, 'rows': [
            dict(**company, industry='測試產業', revenue=120, mom=0.2, yoy=None),
        ],
    }))
    page.route('**/api/v1/market/events', lambda route: route.fulfill(json={
        **report, 'start_date': '2025-12-30', 'end_date': '2026-01-05', 'live_available': True,
        'archive_available': False, 'archive_days': [], 'notice': '', 'warning': None,
        'rows': [dict(**company, **report, origin='live', category='其他', subject='測試公告', description='原始說明',
                                announced_at='2026-01-04T14:30:00+08:00')],
    }))
    page.get_by_role('link', name='基本面', exact=True).click()
    expect(page.get_by_text('無可比基期')).to_be_visible()
    positive = page.get_by_role('checkbox', name='年增、月增皆為正')
    positive.check()
    expect(page.get_by_text('這一期資料中沒有符合的紀錄。', exact=False)).to_be_visible()
    positive.uncheck()
    page.get_by_role('link', name='核對重大訊息').click()
    expect(page.get_by_role('searchbox')).to_have_value('9001')
    page.get_by_text('測試公告').click()
    expect(page.get_by_text('原始說明')).to_be_visible()
    expect(page.get_by_text('證交所最新日報 · 出表 2026-01-05')).to_be_visible()
