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
def research(local_workspace, browser_page):
    page, url = browser_page
    stamp = assets.import_google(example())['snapshot']['imported_at']
    requests = []
    completed = set()

    def report(route):
        body = route.request.post_data_json
        requests.append(body)
        symbol, currency = body['symbol'], body['currency']
        company = (currency, symbol)
        us = currency == 'USD'
        analysis = dict(status='preview')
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
            revision=REVISION, limitations=[], analysis=analysis,
            documents=[dict(id='D1', kind='filing' if us else 'revenue', published='2026-12-17',
                            announced_at=None, truncated=False, source='https://example.org/report',
                            text='測試公司單季營收 1,200 USD。' if us else SOURCE_TEXT)],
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


def test_us_holding_does_not_request_filings_before_user_action(research):
    from playwright.sync_api import expect

    page, requests = research
    page.set_viewport_size({'width': 390, 'height': 844})
    page.get_by_role('table', name='持股明細').get_by_role('button', name='QQQ 持股明細').click()
    drawer = page.get_by_role('dialog')
    sec = drawer.get_by_role('button', name='查詢 SEC 申報')
    expect(sec).to_be_enabled()
    assert not requests
    sec.click()
    expect(drawer.get_by_role('button', name='用 ChatGPT 整理')).to_be_enabled()
    assert drawer.evaluate('dialog => dialog.scrollWidth <= dialog.clientWidth + 1')
    assert requests and all(body['owner'] == 'YA' and body['symbol'] == 'QQQ' and body['currency'] == 'USD'
                            and not body.get('generate') for body in requests)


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
    expect(drawer.get_by_role('button', name='查詢 SEC 申報')).to_be_visible()
    expect(drawer.get_by_text(SOURCE_TEXT, exact=False)).to_have_count(0)
    drawer.get_by_role('button', name='下一檔').click()
    expect(button).to_be_enabled()
    page.keyboard.press('Escape')
    expect(drawer).not_to_be_visible()
    assert len(generations) == 1
    assert len(requests) >= 2 and all(not body['generate'] and body['symbol'] == '2330' for body in requests)
