"""Both holding views use synthetic public sources and a simulated model only."""
from urllib.parse import parse_qs, urlsplit

import pytest

from backend.services.portfolio import personal_assets as assets
from tests.browser.accounts.test_local_mode_browser import local_workspace
from tests.portfolio.test_personal_assets import example


REVISION = 'a' * 64
OBSERVATION = '本月營收高於去年同期。'
SOURCE_TEXT = '測試公司月營收 1,200 千元，去年同期 1,000 千元。'


@pytest.fixture
def us_material():
    return dict(documents=[], limitations=[])


@pytest.fixture
def research(local_workspace, browser_page, us_material):
    page, url = browser_page
    snapshot = example()
    sheet = next(sheet for sheet in snapshot['valueRanges'] if sheet['range'].startswith("'YA 證券'!"))
    sheet['values'].insert(2, ['甲', 'USD', 'DEMO', 1, 1, 1])
    stamp = assets.import_google(snapshot)['snapshot']['imported_at']
    requests = []
    completed = set()

    def report(route):
        body = route.request.post_data_json
        requests.append(body)
        symbol, currency = body['symbol'], body['currency']
        company = (currency, symbol)
        material = us_material if currency == 'USD' else dict(
            documents=[dict(id='D1', kind='revenue', published='2026-12-17', announced_at=None,
                            truncated=False, source='https://example.org/report', text=SOURCE_TEXT)],
            limitations=[],
        )
        analysis = dict(status='preview' if material['documents'] else 'no_evidence')
        if body.get('generate') or company in completed:
            analysis = dict(
                status='cached' if company in completed else 'generated',
                generated_at='2026-12-18T12:00:00Z', model='synthetic',
                findings=[dict(ref='D1', nature='公告事實', topic='營收', quote='月營收 1,200 千元',
                               observation=OBSERVATION, follow_up='下次核對毛利率。')],
            )
            completed.add(company)
        route.fulfill(json=dict(
            owner=body['owner'], currency=currency, symbol=symbol, imported_at=stamp,
            revision=REVISION, analysis=analysis, **material,
            review=dict(plan=None, checks=[], planned_response=None, thesis_status='尚未記錄持有理由',
                        technical=dict(level='unknown', status='資料待確認', explanation='缺少日線。')),
        ))

    page.route('**/api/v1/personal-assets/research/status', lambda route: route.fulfill(json={
        'connection': 'configured', 'automatic_generation': False, 'usage_url': 'https://chatgpt.com/settings/usage',
    }))
    page.route('**/api/v1/personal-assets/research', report)
    page.goto(url + '/')
    page.get_by_role('group', name='資產範圍').get_by_role('button', name='YA').click()
    page.get_by_role('table', name='持股明細').get_by_role('button', name='2330 持股明細').wait_for()
    assert not requests
    return page, requests


def test_drawer_to_company_page_generates_once_on_explicit_click(research):
    from playwright.sync_api import expect

    page, requests = research
    page.get_by_role('table', name='持股明細').get_by_role('button', name='2330 持股明細').click()
    drawer = page.get_by_role('dialog')
    generate = page.get_by_role('button', name='用 ChatGPT 整理')
    expect(drawer.get_by_role('button', name='用 ChatGPT 整理')).to_be_enabled()
    expect(drawer.get_by_role('heading', name='技術觀察')).to_be_visible()
    doc = page.locator('details.rr-doc').filter(has_text='月營收').first
    expect(doc).not_to_have_attribute('open', '')
    doc.locator('summary').click()
    expect(doc.get_by_text(SOURCE_TEXT, exact=False).last).to_be_visible()
    drawer.get_by_role('link', name='完整研究').click()
    expect(drawer).not_to_be_visible()
    expect(generate).to_be_enabled()
    target = dict(owner='YA', symbol='2330', currency='TWD')
    params = parse_qs(urlsplit(page.url).query)
    for key, value in dict(view='holding', **target).items():
        assert params[key] == [value]
    expect(page.get_by_role('heading', name='技術觀察')).to_be_visible()
    expect(doc.get_by_text(SOURCE_TEXT, exact=False).last).to_be_visible()
    assert requests and all(not body.get('generate') for body in requests)

    generate.click()
    expect(page.get_by_text(OBSERVATION).first).to_be_visible()
    page.set_viewport_size({'width': 390, 'height': 844})
    page.reload()
    expect(page.get_by_text(OBSERVATION).first).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
    assert [body for body in requests if body.get('generate')] == [
        dict(**target, generate=True, expected_revision=REVISION),
    ]
    for body in requests:
        assert {key: body[key] for key in target} == target
        assert set(body) <= {*target, 'generate', 'expected_revision'}


@pytest.mark.parametrize('symbol,kind,label,heading,summary,detail', [
    ('QQQ', 'etf', 'ETF 行情 2026-09-30 收盤', '行情摘要',
     'QQQ 收盤 102.50 USD。', '最近一次可核對的除息日為 2026-09-23，每股配息 0.32 USD。'),
    ('DEMO', 'quarterly', '季度財務 2026-09-30 財季', '財務摘要',
     'DEMO 單季營收 12,500,000 USD。', '同期營業利益 1,750,000 USD。'),
    ('DEMO', 'filing', 'SEC 申報 2026-09-30 申報', '報表摘錄',
     '10-Q 於 2026-09-30 申報。單季營收 1,200 USD', '。同期間營業利益 300 USD。'),
], ids=['etf', 'quarterly', 'filing'])
def test_us_holding_opens_source_only_on_explicit_click(
        research, us_material, symbol, kind, label, heading, summary, detail):
    from playwright.sync_api import expect

    page, requests = research
    source = 'https://example.org/' + kind
    us_material['documents'].append(dict(id='D1', kind=kind, published='2026-09-30', source=source,
                                         announced_at=None, truncated=False, text=summary + detail))
    if kind == 'etf':
        us_material['limitations'].append('ETF 顯示行情與可核對的配息紀錄。')
    page.set_viewport_size({'width': 390, 'height': 844})
    page.get_by_role('table', name='持股明細').get_by_role('button', name=f'{symbol} 持股明細').click()
    drawer = page.get_by_role('dialog')
    read = drawer.get_by_role('button', name='查詢公開資料')
    expect(read).to_be_enabled()
    expect(drawer.get_by_text('只傳送代碼，不會呼叫模型。')).to_be_visible()
    assert not requests
    read.click()
    doc = drawer.locator('details.rr-doc')
    expect(doc.locator('.rr-meta')).to_contain_text(label)
    expect(doc.locator('.rr-summary')).to_have_text(summary)
    expect(doc.get_by_text(heading, exact=True)).to_be_visible()
    expect(doc.locator('blockquote')).to_have_text(summary + detail)
    provider = 'SEC 申報文件' if kind == 'filing' else 'Yahoo Finance'
    link = doc.get_by_role('link', name=provider)
    expect(link).to_be_visible()
    expect(link).to_have_attribute('href', source)
    if kind == 'etf':
        expect(drawer.get_by_text('ETF 顯示行情與可核對的配息紀錄。')).to_be_visible()
    expect(drawer.get_by_role('button', name='用 ChatGPT 整理')).to_be_enabled()
    assert drawer.evaluate('dialog => dialog.scrollWidth <= dialog.clientWidth + 1')
    assert requests == [dict(owner='YA', symbol=symbol, currency='USD', generate=False)]


def test_us_source_outage_allows_retry_without_generation(research, us_material):
    from playwright.sync_api import expect

    page, requests = research
    retry = '請稍後重新讀取，或確認股票代碼。'
    us_material['limitations'].append(retry)
    page.get_by_role('table', name='持股明細').get_by_role('button', name='DEMO 持股明細').click()
    drawer = page.get_by_role('dialog')
    drawer.get_by_role('button', name='查詢公開資料').click()
    expect(drawer.get_by_role('heading', name='暫時無法取得公開資料')).to_be_visible()
    expect(drawer.get_by_text(retry)).to_be_visible()
    expect(drawer.get_by_role('button', name='用 ChatGPT 整理')).to_have_count(0)
    us_material['limitations'].clear()
    us_material['documents'].append(dict(id='D1', kind='market', published='2026-09-30',
                                         source='https://example.org/market', announced_at=None,
                                         truncated=False, text='DEMO 收盤 80.75 USD。'))
    drawer.get_by_role('button', name='重新讀取資料').click()
    expect(drawer.locator('.rr-meta')).to_contain_text('美股行情 2026-09-30 收盤')
    expect(drawer.get_by_role('link', name='Yahoo Finance')).to_be_visible()
    expect(drawer.get_by_text(retry)).to_have_count(0)
    assert requests == [dict(owner='YA', symbol='DEMO', currency='USD', generate=False)] * 2


def test_desktop_side_by_side_and_conflict_never_reissues_generation(research):
    from playwright.sync_api import expect

    page, requests = research
    page.set_viewport_size({'width': 1440, 'height': 960})
    generations = []

    def conflict(route):
        body = route.request.post_data_json
        if body.get('generate'):
            generations.append(body)
            route.fulfill(status=409, json={'detail': '公開資料已更新'})
        else:
            route.fallback()

    page.route('**/api/v1/personal-assets/research', conflict)
    table = page.get_by_role('table', name='持股明細')
    table.get_by_role('button', name='2330 持股明細').click()
    drawer = page.get_by_role('dialog')
    button = drawer.get_by_role('button', name='用 ChatGPT 整理')
    expect(button).to_be_enabled()
    assert page.evaluate("""() => document.querySelector('.pa-map').getBoundingClientRect().right <=
        document.querySelector('dialog[open]').getBoundingClientRect().left""")
    button.click()
    expect(drawer.get_by_role('alert')).to_contain_text('重新讀取')
    drawer.get_by_role('button', name='重新讀取資料').click()
    expect(button).to_be_enabled()
    table.get_by_role('button', name='QQQ 持股明細').click()
    expect(drawer.get_by_role('button', name='查詢公開資料')).to_be_visible()
    expect(drawer.get_by_text(SOURCE_TEXT, exact=False)).to_have_count(0)
    drawer.get_by_role('button', name='下一檔').click()
    expect(button).to_be_enabled()
    page.keyboard.press('Escape')
    expect(drawer).not_to_be_visible()
    assert len(generations) == 1
    assert len(requests) >= 2 and all(not body['generate'] and body['symbol'] == '2330' for body in requests)
