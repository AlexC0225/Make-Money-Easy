"""Layout and interaction checks on the real app with a disposable, synthetic account."""
import pytest

from backend.db.session import get_session_factory
from backend.services.market import daily_data_readiness
from backend.services.portfolio import personal_assets
from tests.browser.accounts.test_local_mode_browser import local_workspace  # noqa: F401
from tests.browser.qa_artifacts import capture
from tests.market.test_market_coverage import DAYS, NOW, seed
from tests.portfolio.test_personal_assets import example


@pytest.fixture
def desk(local_workspace, browser_page, monkeypatch):
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    personal_assets.import_google(example())
    page, url = browser_page
    # Never use live public research, model calls or a real sync for layout tests.
    page.route('**/personal-assets/research', lambda route: route.fulfill(status=503, json={}))
    return page, url


def check_width(page):
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    nav = page.get_by_role('navigation', name='主要功能')
    assert nav.evaluate('e => e.scrollWidth <= e.clientWidth + 1')


def assert_theme_stable(page, selector):
    target = page.locator(selector).first
    target.wait_for()
    metrics = """e => {
      const box = e.getBoundingClientRect(), style = getComputedStyle(e)
      return [style.fontFamily, style.fontWeight, style.fontSize, box.x, box.width, box.height]
    }"""
    before = target.evaluate(metrics)
    page.get_by_role('button', name='切換至日間模式').click()
    assert target.evaluate(metrics) == before
    page.get_by_role('button', name='切換至夜間模式').click()


def test_asset_typography_and_exit_plan_controls(desk):
    from playwright.sync_api import expect

    page, url = desk
    page.goto(url + '/investments?owner=CCC')
    page.locator('.pa-total').wait_for()
    for width in (1440, 768, 390, 320):
        page.set_viewport_size(dict(width=width, height=850))
        assert_theme_stable(page, '.pa-total')
        check_width(page)
    page.goto(url + '/investments?owner=CCC&detail=TWD:0050&edit=plan')
    expect(page.get_by_role('textbox', name='持有理由')).to_be_visible()
    expect(page.get_by_role('textbox')).to_have_count(1)
    choices = page.get_by_role('radiogroup').get_by_role('radio')
    expect(choices).to_have_count(0)
    page.locator('summary').filter(has_text='個人退出條件').click()
    expect(page.get_by_label('個人退出條件')).to_have_value('')
    expect(choices).to_have_count(0)
    page.get_by_label('個人退出條件').select_option('low20')
    expect(choices).to_have_count(3)
    expect(page.locator('.hd-option input:checked')).to_have_count(0)
    for width in (320, 390, 768, 1440, 1920):
        page.set_viewport_size(dict(width=width, height=900))
        expect(choices.first).to_be_visible()
        check_width(page)
        assert choices.evaluate_all("""items => items.every(input => {
          const label = input.closest('label')
          const row = label.getBoundingClientRect()
          const box = input.getBoundingClientRect()
          const text = label.querySelector('span').getBoundingClientRect()
          return box.width >= 14 && box.width <= 20 && box.height === box.width &&
            box.left - row.left < 8 && text.left - box.right >= 6 &&
            text.left - box.right <= 14 && text.width >= row.width - 40 &&
            text.right <= innerWidth && Math.abs(box.y - text.y) <= 6
        })""")
    page.locator('.hd-option span').filter(has_text='全數退出').click()
    expect(choices.first).to_be_checked()
    page.keyboard.press('ArrowDown')
    expect(choices.nth(1)).to_be_checked()
    page.get_by_text('查看計畫版本', exact=True).click()
    expect(page.get_by_text('尚無已儲存的計畫。')).to_be_visible()
    page.keyboard.press('Escape')
    expect(choices).to_have_count(0)
    page.goto(url + '/investments?view=holding&owner=CCC&currency=TWD&symbol=0050')
    page.get_by_role('group', name='選擇持有計畫').get_by_role('button', name='YA').click()
    page.get_by_role('link', name='返回資產總覽').click()
    expect(page.get_by_role('group', name='資產範圍').get_by_role('button', name='CCC')).to_have_attribute('aria-pressed', 'true')
    page.goto(url + '/research?view=validation')
    assert_theme_stable(page, '.budget-number')


def test_market_and_company_research_are_separate_destinations(desk):
    from playwright.sync_api import expect

    page, url = desk
    as_of = dict(source='https://example.org/', published='2026-12-30', fetched_at='2026-12-30T12:00:00+08:00')
    page.route('**/market/revenue', lambda route: route.fulfill(json={
        **as_of, 'period': '2026-11', 'stale': False, 'rows': [
            dict(symbol='1201', name='甲公司', industry='食品', revenue=120, mom=None, yoy=None),
            dict(symbol='6589', name='乙公司', industry='測試 1201', revenue=999, mom=.2, yoy=.2),
        ],
    }))
    page.route('**/market/events', lambda route: route.fulfill(json={
        **as_of, 'start_date': '2026-12-24', 'end_date': '2026-12-30', 'live_available': True, 'notice': '',
        'rows': [dict(**as_of, symbol='6589', name='乙公司', subject='EG12014 測試公告',
                      origin='archive', announced_at=as_of['fetched_at'], category='其他', description='原文')],
    }))
    page.goto(url + '/investments?owner=YA')
    main = page.get_by_role('navigation', name='主要功能')
    company = page.get_by_role('navigation', name='個股研究')
    market = page.get_by_role('navigation', name='市場盤後')
    main.get_by_role('link', name='個股研究').click()
    expect(page).to_have_title('基本面｜Make Money Easy')
    expect(main.locator('[aria-current]')).to_have_text('個股研究')
    expect(company.locator('[aria-current]')).to_have_text('基本面')
    expect(market).to_have_count(0)
    search = page.get_by_role('searchbox')
    search.press_sequentially('1201')
    expect(search).to_have_value('1201')
    expect(page.get_by_text('6589 乙公司')).to_have_count(0)
    page.get_by_role('link', name='1201 甲公司').click()
    expect(page.get_by_role('heading', name='1201 甲公司')).to_be_visible()
    expect(page.get_by_text('6589 乙公司')).to_have_count(0)
    assert 'owner=YA' in page.url and 'symbol=1201' in page.url
    for width in (320, 390, 561, 621, 768, 801, 861, 981, 1021, 1121, 1281, 1440):
        page.set_viewport_size(dict(width=width, height=850))
        check_width(page)
        assert company.evaluate('e => e.scrollWidth <= e.clientWidth + 1')
    company.get_by_role('link', name='公司事件').click()
    expect(page.get_by_text('沒有 1201 的紀錄', exact=False)).to_be_visible()
    expect(page.get_by_text('EG12014 測試公告')).to_have_count(0)
    page.get_by_role('button', name='全部公告', exact=True).click()
    expect(page.get_by_text('EG12014 測試公告')).to_be_visible()
    search.press_sequentially('1201')
    expect(search).to_have_value('1201')
    expect(page.get_by_text('EG12014 測試公告')).to_have_count(0)
    assert 'symbol=1201' in company.get_by_role('link', name='基本面').get_attribute('href')
    main.get_by_role('link', name='市場盤後').click()
    expect(main.locator('[aria-current]')).to_have_text('市場盤後')
    expect(market.locator('[aria-current]')).to_have_text('盤後總覽')
    expect(company).to_have_count(0)
    market.get_by_role('link', name='基本面').click()
    expect(page.get_by_role('link', name='1201 甲公司')).to_be_visible()
    expect(main.locator('[aria-current]')).to_have_text('個股研究')
    page.go_back()
    expect(market.locator('[aria-current]')).to_have_text('盤後總覽')


def test_research_navigation_search_and_refresh(desk):
    from playwright.sync_api import expect

    page, url = desk
    with get_session_factory()() as db:
        for code in ('2330', '2331'):
            seed(db, code, DAYS[-22:])
        db.commit()
    page.set_viewport_size(dict(width=390, height=844))
    page.goto(url + '/research?view=compare')
    nav = page.get_by_role('navigation', name='主要功能')
    expect(nav.get_by_role('link', name='策略驗證')).to_have_attribute('aria-current', 'page')
    expect(page).to_have_title('回測比較｜Make Money Easy')
    page.keyboard.press('/')
    lookup = page.get_by_role('dialog', name='查詢股票')
    lookup.get_by_role('textbox').fill('233')
    expect(lookup.get_by_role('button', name='2331 測試 2331')).to_be_visible()
    page.keyboard.press('ArrowDown')
    page.keyboard.press('Enter')
    expect(lookup).to_be_hidden()
    expect(page.get_by_role('heading', name='測試 2331')).to_be_visible()
    check_width(page)
    page.route('**/market/revenue', lambda route: route.fulfill(json={
        'source': 'https://example.org/', 'published': '2026-12-30', 'period': '2026-11',
        'fetched_at': '2026-12-30T12:00:00+08:00', 'stale': False, 'rows': [],
    }))
    page.route('**/market/events', lambda route: route.fulfill(status=503, json={}))
    page.locator('.reading-rule').filter(has_text='唐奇安').click()
    tools = page.get_by_role('navigation', name='個股研究')
    for tab in ('基本面', '公司事件', '個股判讀'):
        tools.get_by_role('link', name=tab).click()
        expect(nav.locator('[aria-current=page]')).to_have_text('個股研究')
        expect(tools.locator('[aria-current=page]')).to_have_text(tab)
        assert 'symbol=2331' in page.url and 'candidate_strategy=donchian_20_10' in page.url
        if tab == '公司事件':
            expect(page.get_by_role('alert')).to_contain_text('公司事件讀取失敗')
    expect(page.get_by_role('heading', name='測試 2331')).to_be_visible()
    expect(page.locator('.reading-rule[aria-pressed=true]')).to_contain_text('唐奇安')
    tools.get_by_role('link', name='基本面', exact=True).click()
    page.get_by_placeholder('代碼、公司或產業').fill('2330')
    page.wait_for_url('**/research?view=revenue*&q=2330', timeout=5000)
    assert 'symbol=2331' not in page.url and 'candidate_strategy' not in page.url
    # The browser URL changes before React finishes rendering the new links.
    expect(nav.get_by_role('link', name='策略驗證')).to_have_attribute(
        'href', '/research?view=backtest&owner=CCC&symbol=2330')
    expect(tools.get_by_role('link', name='個股判讀')).to_have_attribute(
        'href', '/research?view=chart&symbol=2330&owner=CCC')
    expect(tools.get_by_role('link', name='公司事件')).to_have_attribute(
        'href', '/research?view=disclosures&symbol=2330&owner=CCC')
    page.get_by_role('button', name='搜尋台美股').click()
    lookup.get_by_role('textbox').fill('2330')
    lookup.get_by_role('button', name='2330 測試 2330').click()
    expect(page).to_have_title('基本面｜Make Money Easy')
    expect(page.get_by_text('本期月報沒有 2330', exact=False)).to_be_visible()
    assert 'symbol=2330' in page.url and 'candidate_strategy' not in page.url
    page.get_by_role('button', name='搜尋台美股').click()
    lookup.get_by_role('textbox').fill('aapl')
    expect(lookup.get_by_role('button', name='AAPL 美股研究')).to_be_visible()
    page.keyboard.press('Enter')
    expect(page).to_have_title('美股研究｜Make Money Easy')
    expect(nav.locator('[aria-current=page]')).to_have_text('個股研究')
    expect(tools.locator('[aria-current=page]')).to_have_text('美股研究')
    assert 'symbol' not in tools.get_by_role('link', name='基本面').get_attribute('href')
    assert 'symbol=AAPL' in page.url
    page.goto(url + '/settings')
    history = page.get_by_role('region', name='同步任務歷史')
    expect(history.get_by_text('尚無同步任務。')).to_be_visible()
    history.get_by_role('button', name='重新整理同步任務歷史').click()
    expect(history.locator('[aria-busy=false]')).to_be_visible()
    expect(history.get_by_text('已過期', exact=False)).to_have_count(0)
    page.get_by_role('link', name='持倉與模擬').click()
    page.get_by_text('資金與持倉設定', exact=True).click()
    check_width(page)
    page.get_by_role('link', name='交易日誌').click()
    page.locator('.empty-card').get_by_role('link', name='關注與決策').click()
    expect(page).to_have_title('關注與決策｜Make Money Easy')
    check_width(page)


def test_old_industry_bookmark_to_tw_fundamentals_us_csv_and_back(desk):
    from playwright.sync_api import expect
    from tests.browser.market.test_us_research_browser import upload

    page, url = desk
    with get_session_factory()() as db:
        seed(db, '2330', DAYS[-22:], industry='半導體業')
        db.commit()
    page.route('**/market/revenue', lambda route: route.fulfill(json={
        'source': 'https://example.org/monthly', 'published': '2026-12-30', 'period': '2026-11',
        'fetched_at': '2026-12-30T12:00:00+08:00', 'stale': False,
        'rows': [dict(symbol='2330', name='測試 2330', industry='半導體業', revenue=120, yoy=.2, mom=.1)],
    }))
    page.set_viewport_size(dict(width=390, height=844))
    main = page.get_by_role('navigation', name='主要功能')
    industry = page.get_by_role('navigation', name='市場盤後')
    company = page.get_by_role('navigation', name='個股研究')
    lookup = page.get_by_role('dialog', name='查詢股票')
    us = page.get_by_role('region', name='美股個股研究')
    source = page.get_by_role('link', name='證交所原始資料')

    page.goto(url + '/research?view=candidates&candidate_industry=半導體業')
    for stage in ('bookmark', 'bookmark-reload'):
        if stage.endswith('reload'):
            page.reload()
        expect(page).to_have_title('產業強弱｜Make Money Easy')
        expect(main.locator('[aria-current=page]')).to_have_text('市場盤後')
        expect(industry.locator('[aria-current=page]')).to_have_text('產業強弱')
        expect(page.locator('#mx-members h2')).to_have_text('半導體業')
        expect(page.locator('#mx-members')).to_contain_text('2330')
        capture(page, 'UI-03-' + stage)

    def check_fundamentals():
        expect(page).to_have_title('基本面｜Make Money Easy')
        expect(main.locator('[aria-current=page]')).to_have_text('個股研究')
        expect(company.locator('[aria-current=page]')).to_have_text('基本面')
        expect(page.get_by_role('heading', name='2330 測試 2330')).to_be_visible()
        expect(source).to_have_attribute('href', 'https://example.org/monthly')
        expect(us).to_have_count(0)
        assert 'symbol=2330' in page.url and 'AAPL' not in page.url

    with page.expect_response('**/market/revenue') as revenue:
        industry.get_by_role('link', name='基本面').click()
    assert revenue.value.status == 200
    page.get_by_role('button', name='搜尋台美股').click()
    lookup.get_by_role('textbox').fill('2330')
    lookup.get_by_role('button', name='2330 測試 2330').click()
    check_fundamentals()
    tw_url = page.url
    capture(page, 'UI-03-tw')
    page.get_by_role('button', name='搜尋台美股').click()
    lookup.get_by_role('textbox').fill('AAPL')
    lookup.get_by_role('button', name='AAPL 美股研究').click()
    expect(page).to_have_title('美股研究｜Make Money Easy')
    expect(main.locator('[aria-current=page]')).to_have_text('個股研究')
    expect(company.locator('[aria-current=page]')).to_have_text('美股研究')
    expect(us.get_by_label('美股代碼')).to_have_value('AAPL')
    expect(source).to_have_count(0)
    assert 'symbol=AAPL' in page.url and '2330' not in page.url
    us.get_by_label('行情來源').select_option('csv')
    upload(us)
    with page.expect_response('**/us-research/quote') as quote:
        us.get_by_role('button', name='查看日線與判讀').click()
    assert quote.value.status == 200
    data = quote.value.json()
    assert (data['symbol'], data['source'], data['currency']) == ('AAPL', 'csv', 'USD')
    expect(us.get_by_role('img', name='日 K 線與成交量')).to_be_visible()
    capture(page, 'UI-03-us')
    page.go_back()
    check_fundamentals()
    assert page.url == tw_url
    capture(page, 'UI-03-back')
    with page.expect_response('**/market/revenue') as fresh:
        page.reload()
    assert fresh.value.status == 200
    check_fundamentals()
    assert page.url == tw_url
    capture(page, 'UI-03-back-reload')


def test_switching_rule_preserves_inputs_in_submitted_requests(local_workspace, browser_page):
    from playwright.sync_api import expect
    from tests.backtests.test_personal_capital import snapshot
    from tests.market.test_us_research import us_csv

    snapshot()
    page, url = browser_page

    def submit(endpoint):
        path = '**/' + endpoint
        page.route(path, lambda route: route.fulfill(status=503, json={'detail': '測試中斷'}))
        rule = page.locator('.lab-rules a').filter(has_text='唐奇安')
        rule.click()
        expect(rule).to_have_attribute('aria-current', 'true')
        if endpoint == 'us-research/analyze':
            expect(page.get_by_label('回測起始日')).to_have_value('2024-03-01')
            expect(page.get_by_label('單邊手續費')).to_have_value('8')
            assert page.get_by_label('日線 CSV 檔案').evaluate('el => el.files[0]?.name') == 'test.csv'
            capture(page, 'UI-04-msft')
        with page.expect_request(path) as sent:
            page.get_by_role('button', name='開始驗證', exact=True).click()
        assert sent.value.method == 'POST'
        body = sent.value.post_data_json
        assert body['start_date'] == '2024-03-01'
        assert body['cash_scope'] == 'both'
        assert body.get('strategy_name', body.get('strategy')) == 'donchian_20_10'
        return body

    page.goto(url + '/research?view=backtest&symbol=2330&owner=both')
    page.get_by_text('調整日期與部位', exact=True).click()
    page.get_by_label('開始日期', exact=True).fill('2024-03-01')
    assert submit('backtests/preflight')['code'] == '2330'

    page.goto(url + '/research?view=validation&owner=both')
    page.get_by_text('調整期間、股票範圍與成本', exact=True).click()
    page.get_by_label('開始日', exact=True).fill('2024-03-01')
    page.locator('.sv-universe select').select_option('custom')
    page.get_by_label('股票代碼', exact=True).fill('2330,2317')
    assert submit('strategy-validation')['codes'] == ['2330', '2317']

    page.goto(url + '/research?view=us&symbol=MSFT&owner=both')
    page.get_by_label('行情來源').select_option('csv')
    page.get_by_label('判讀截止日').fill('2025-03-03')
    page.get_by_role('link', name='前往策略驗證').click()
    # Both screens have a CSV picker. Wait for the backtest form, not the
    # outgoing research form which may still be mounted during navigation.
    study = page.get_by_role('region', name='美股個股回測', exact=True)
    expect(study.get_by_label('回測截止日')).to_have_value('2025-03-03')
    csv = us_csv().replace('AAPL', 'MSFT')
    study.get_by_label('日線 CSV 檔案').set_input_files(
        {'name': 'test.csv', 'mimeType': 'text/csv', 'buffer': csv.encode()})
    page.get_by_text('調整期間與成本', exact=True).click()
    page.get_by_label('回測起始日').fill('2024-03-01')
    page.get_by_label('單邊手續費').fill('8')
    body = submit('us-research/analyze')
    assert body['symbol'] == 'MSFT' and body['end_date'] == '2025-03-03'
    assert body['source'] == 'csv' and body['csv_text'] == csv and body['fee_bps'] == 8
    expect(page.locator('.us-study [role=alert]')).to_contain_text('測試中斷')
    page.locator('.lab-rules a').filter(has_text='200 日均線').click()
    expect(page.locator('.us-study [role=alert]')).to_have_count(0)
    page.get_by_role('link', name='台股個股回測').click()
    assert all(item not in page.url for item in ('MSFT', 'source=', 'end_date='))
    expect(page.get_by_label('台股名稱或代碼')).not_to_have_value('MSFT')
    expect(page.get_by_label('日線 CSV 檔案')).to_have_count(0)
    capture(page, 'UI-04-return')


def test_paper_quote_finishing_late_preserves_manual_changes(desk):
    from playwright.sync_api import expect

    page, url = desk
    pending = []
    page.route('**/stocks/search?*', lambda route: route.fulfill(json=[
        {'code': '2330', 'name': '範例股份', 'latest_price': None},
    ]))
    page.route('**/stocks/2330/quote', lambda route: pending.append(route))
    page.goto(url + '/investments?view=paper')
    page.get_by_text('資金與持倉設定', exact=True).click()
    editor = page.locator('.position-editor')
    add = page.get_by_role('button', name='新增持倉', exact=True)
    expect(add).to_have_count(1)
    add.click()
    code = editor.get_by_label('股票代碼')
    with page.expect_request('**/stocks/2330/quote'):
        code.fill('範例股份')
    expect(code).to_have_value('2330')
    editor.get_by_label('股數', exact=True).fill('25')
    editor.get_by_label('目前市價').fill('118')
    add.click()
    with page.expect_response('**/stocks/2330/quote'):
        pending.pop().fulfill(json={'latest_trade_price': 95})
    expect(editor.get_by_label('股數', exact=True).first).to_have_value('25')
    expect(editor.get_by_label('目前市價').first).to_have_value('118')
    expect(code).to_have_count(2)
    capture(page, 'UI-05-first')
    with page.expect_request('**/stocks/2330/quote'):
        code.last.fill('2330')
    editor.get_by_role('button', name='刪除持倉').last.click()
    with page.expect_response('**/stocks/2330/quote'):
        pending.pop().fulfill(json={'latest_trade_price': 100})
    page.set_viewport_size(dict(width=320, height=800))
    expect(code).to_have_count(1)
    expect(editor.get_by_label('股數', exact=True)).to_have_value('25')
    expect(editor.get_by_label('目前市價')).to_have_value('118')
    check_width(page)
    capture(page, 'UI-05-after-delete')


def test_sync_scope_outage_and_details_return_to_list(desk):
    from playwright.sync_api import expect

    page, url = desk
    with get_session_factory()() as db:
        seed(db, '2330', DAYS[-22:])
        db.commit()
    headers = {'Origin': url, 'X-MME-Request': '1'}
    watched = page.context.request.post(url + '/api/v1/watchlist', headers=headers, data={'code': '2330'})
    assert watched.status == 201, watched.text()
    row = dict(run_id='example-job', job_name='sync-otc-history', status='completed', total_codes=3,
               completed_codes=3, synced_codes=3, failed_codes=[], skipped_codes=[], pending_codes=[],
               results=[dict(code='2026-11-02', status='applied', reason=None)],
               started_at='2026-11-02T18:00:00+08:00')
    page.route('**/jobs/sync/targets?*', lambda route: route.fulfill(status=503, json={}))
    page.route('**/jobs/sync/progress?*', lambda route: route.fulfill(json=[row]))
    page.route('**/jobs/sync/progress/example-job', lambda route: route.fulfill(json=row))
    page.set_viewport_size(dict(width=320, height=800))
    page.goto(url + '/settings')
    page.get_by_role('button', name='查看同步結果').press('Enter')
    detail = page.get_by_role('region', name='同步任務詳情')
    expect(detail.get_by_text('已寫入', exact=True)).to_be_visible()
    expect(detail).to_be_focused()
    expect(detail).to_have_css('outline-style', 'solid')
    expect(detail.get_by_text('已過期', exact=False)).to_have_count(0)
    page.get_by_role('button', name='返回任務清單').press('Enter')
    history = page.get_by_role('region', name='同步任務歷史')
    expect(history).to_be_focused()
    expect(history).to_have_css('outline-style', 'solid')
    expect(detail).to_have_count(0)
    capture(page, 'UI-08-return')
    page.get_by_text('同步範圍（資料維護用途）', exact=True).click()
    expect(page.get_by_text('暫時無法核對預設同步範圍。')).to_be_visible()
    expect(page.get_by_text('目前沒有可同步標的', exact=False)).to_have_count(0)
    capture(page, 'UI-08-unavailable')
    page.unroute('**/jobs/sync/targets?*')
    with page.expect_response('**/jobs/sync/targets?*') as response:
        page.get_by_role('button', name='重新讀取同步範圍').click()
    assert response.value.status == 200 and '2330' in response.value.json()['codes']
    expect(page.get_by_text('暫時無法核對預設同步範圍。')).to_have_count(0)
    expect(page.locator('.setup-chip').filter(has_text='2330').first).to_be_visible()
    capture(page, 'UI-08-recovered')
    check_width(page)
    assert page.locator('.setup-sync-card--feature').evaluate('e => e.scrollWidth <= e.clientWidth + 1')
