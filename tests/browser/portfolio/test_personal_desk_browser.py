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
    nav.get_by_role('link', name='市場探索').click()
    expect(page).to_have_title('市場探索｜Make Money Easy')
    page.get_by_role('link', name='精選股票', exact=True).click()
    expect(page).to_have_title('精選股票｜Make Money Easy')
    page.go_back()
    expect(page).to_have_title('市場探索｜Make Money Easy')


def test_theme_holdings_plan_and_return_to_scope(local_workspace, browser_page):
    from playwright.sync_api import expect
    assets.import_google(example())
    page, url = browser_page
    page.goto(url + '/')
    nav = page.get_by_role('navigation', name='主要功能')
    expect(nav.get_by_role('link')).to_have_text(['資產總覽', '市場探索', '關注清單', '策略研究', '股數紀錄'])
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
    expect(dialog.get_by_role('radio', name='部分減碼，保留核心部位')).to_be_checked()
    dialog.get_by_role('button', name='動能', exact=True).click()
    dialog.locator('textarea').fill('只屬於 YA 的動能假設')
    dialog.get_by_role('button', name='儲存計畫').click()
    expect(dialog.get_by_role('status')).to_contain_text('已儲存')
    dialog.locator('textarea').fill('更新 YA 的動能假設')
    dialog.get_by_role('button', name='儲存計畫').click()
    expect(dialog.get_by_role('status')).to_contain_text('已儲存')
    dialog.get_by_role('button', name='返回研究').click()
    expect(dialog.get_by_text('更新 YA 的動能假設')).to_be_visible()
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
    page.goto(url + '/research?view=candidates&candidate_strategy=tw_base_breakout_long')
    nav.get_by_role('link', name='策略研究').click()
    expect(page.get_by_label('驗證策略')).to_have_value('tw_base_breakout_long')
    page.set_viewport_size({'width': 390, 'height': 844})
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')


def test_market_recovery_and_company_evidence(local_workspace, browser_page):
    from playwright.sync_api import expect

    page, url = browser_page
    market = '**/api/v1/market/breadth'
    message = '無法核對交易日，市場統計暫時不可用。'
    page.route(market, lambda route: route.fulfill(status=503, json={'detail': message}))
    page.goto(url + '/research?view=market')
    expect(page.get_by_role('alert')).to_contain_text(message)
    expect(page.get_by_role('button', name='更新統計')).to_have_count(0)
    page.route(market, lambda route: route.fulfill(json={
        'as_of': '2026-01-05', 'expected': '2026-01-05', 'compared': 0, 'total': 2,
    }))
    page.get_by_role('button', name='重試市場統計').click()
    expect(page.get_by_text('2026-01-05', exact=True)).to_be_visible()

    report = dict(source='https://example.org/', published='2026-01-05',
                  fetched_at='2026-01-05T12:00:00+08:00')
    company = dict(symbol='9001', name='測試公司')
    page.route('**/api/v1/market/revenue', lambda route: route.fulfill(json={
        **report, 'period': '2025-12', 'stale': False, 'rows': [
            dict(**company, industry='測試產業', revenue=120, mom=0.2, yoy=None),
        ],
    }))
    page.route('**/api/v1/market/disclosures', lambda route: route.fulfill(json={
        **report, 'rows': [dict(**company, subject='測試公告', description='原始說明',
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
