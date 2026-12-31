"""Local Chromium → Vite → API. Only the market inputs and model are synthetic."""
import json
from urllib.parse import urlsplit

import pytest
import twstock

from backend.api.deps import get_twstock_client
from backend.api.routes import selection
from backend.db.session import get_session_factory
from backend.services.evidence import listed_disclosures, public_analysis
from tests.market.test_market_coverage import DAYS, NOW, seed
from tests.browser.accounts.test_local_mode_browser import local_workspace
from tests.selection.test_selection import BASE, setup
from tests.market.test_stocks import FakeTwStockClient


@pytest.fixture
def selection_page(local_workspace, setup, client, browser_page, monkeypatch):
    page, url = browser_page
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    materials, prompts = [], []
    # Match the synthetic replay panel's 15 symbols in the independent coverage query.
    with get_session_factory()() as db:
        for number in range(2330, 2345):
            code = str(number)
            monkeypatch.setitem(twstock.codes, code, twstock.codes['2330'])
            seed(db, code, DAYS[-21:], last=103, industry='第二產業' if number == 2344 else '示意產業')
        db.commit()
    monkeypatch.setattr(listed_disclosures, 'listed_disclosures', lambda: dict(
        published=NOW.date().isoformat(), fetched_at=NOW.isoformat(), source=listed_disclosures.SOURCE,
        rows=[dict(symbol='2330', name='測試公司', subject='測試股利公告', description='測試公告原文',
                   announced_at=NOW.replace(hour=16).isoformat())],
    ))

    def public_material(currency, code):
        materials.append((currency, code))
        return [dict(id='D1', kind='revenue', source='https://example.org/report', published='2026-12-30',
                     text='測試公司月營收高於去年同期。', announced_at=None, truncated=False)], []

    def ask(prompt, preferred):
        prompts.append(prompt)
        return json.dumps(dict(findings=[dict(ref='D1', topic='營收', nature='公告事實',
                                              quote='月營收高於去年同期', observation='測試公司營收成長。',
                                              follow_up='下次核對獲利。')])), 'synthetic'

    monkeypatch.setattr(selection, 'public_material', public_material)
    monkeypatch.setattr(public_analysis, 'connection_state', lambda: 'configured')
    monkeypatch.setattr(public_analysis, '_ask', ask)
    monkeypatch.setattr('requests.Session.request', lambda *a, **k: pytest.fail('Unexpected external request'))
    page.route('**/*', lambda route: route.continue_() if route.request.url.startswith(url + '/') else route.abort())
    page.goto(url + '/research?view=candidates')
    page.get_by_role('link', name='全部台股策略命中', exact=True).click()
    return page, materials, prompts


def post(page, control, path):
    with page.expect_response(lambda r: r.request.method == 'POST' and urlsplit(r.url).path == path) as result:
        control.click()
    assert result.value.ok, result.value.text()
    return result.value.json()


def test_selection_filters_replay_and_explicit_one_company_review(selection_page):
    from playwright.sync_api import expect

    page, materials, prompts = selection_page
    view = page.locator('.close-opportunities')
    rows = view.locator('.pick-list button')
    detail = view.locator('.pick-reading')

    def button(name):
        return page.get_by_role('button', name=name, exact=True)

    expect(rows).to_have_count(3)
    expect(button('查閱公開資料')).to_have_count(0)
    view.locator('summary').first.click()
    batch = post(page, button('更新盤後資料'), BASE + '/refresh')
    assert batch['owner'] == 'CCC' and batch['validation_current']
    assert batch['validation']['batch_id'] == batch['batch_id']
    assert set(batch['routes']) == {'sma200_trend', 'momentum_12_1', 'donchian_20_10'}
    assert batch['routes']['donchian_20_10']['ranked'] == 15
    button('YA').click()
    expect(rows.first).to_contain_text('2330')
    expect(rows.first).to_contain_text('持有')
    expect(detail).to_contain_text('前 20 日最高價')
    expect(detail).to_contain_text('前 10 日最低價')
    button('查看符合條件的全部 15 檔 ↓').click()
    expect(rows).to_have_count(15)
    rows.filter(has_text='2344').click()
    expect(detail).to_contain_text('2344')
    expect(button('查閱公開資料')).to_have_count(0)
    button('只看優先三檔 ↑').click()
    for rule in ('sma200_trend', 'momentum_12_1'):
        page.get_by_label('篩選規則').select_option(rule)
        expect(view.get_by_text('目前條件 0 檔', exact=False)).to_be_visible()
        expect(rows).to_have_count(0)
    page.get_by_label('篩選規則').select_option('donchian_20_10')
    page.get_by_label('篩選產業').select_option('第二產業')
    expect(rows).to_have_count(1)
    expect(detail).to_contain_text('2344')
    expect(detail).to_contain_text('第 15 ／ 15 檔')
    page.get_by_label('篩選產業').select_option('')
    rows.filter(has_text='2331').click()
    expect(detail).to_contain_text('2331')
    assert post(page, button('加入關注'), '/api/v1/watchlist')['code'] == '2331'
    expect(detail.get_by_role('link', name='已關注', exact=False)).to_be_visible()
    rows.filter(has_text='2330').click()
    expect(detail).to_contain_text('2330')
    generate = button('用 ChatGPT 整理')
    expect(generate).to_have_count(0)
    assert not materials and not prompts
    preview = post(page, button('查閱公開資料'), BASE + '/research')
    assert preview['analysis']['status'] == 'preview' and not prompts
    assert materials == [('TWD', '2330')]
    generated = post(page, generate, BASE + '/research')
    assert generated['revision'] == preview['revision'] and generated['analysis']['status'] == 'generated'
    expect(detail).to_contain_text('測試公司營收成長。')
    assert len(prompts) == 1 and '2330' in prompts[0]
    assert not any(word in prompts[0] for word in ('CCC', 'YA', '0050', 'QQQ', '2331'))

    page.set_viewport_size({'width': 390, 'height': 844})
    expect(detail).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
    button('CCC').click()
    expect(view).not_to_contain_text('測試公司營收成長。')
    button('YA').click()
    rows.filter(has_text='2330').click()
    detail.get_by_role('link', name='事件').click()
    expect(page.get_by_label('代碼、公司或公告主旨')).to_have_value('2330')
    page.get_by_text('測試股利公告').click()
    expect(page.get_by_text('測試公告原文')).to_be_visible()
    page.get_by_role('link', name='看個股').click()
    expect(page.get_by_role('heading', name='測試 2330 2330')).to_be_visible()
    expect(page.get_by_role('button', name='唐奇安通道突破', exact=False)).to_have_attribute('aria-pressed', 'true')
    page.get_by_role('link', name='帶入策略驗證', exact=False).click()
    expect(page.get_by_role('heading', name='策略驗證')).to_be_visible()
    expect(page.locator('.lab-rules a[aria-current=true]')).to_contain_text('唐奇安通道突破')
    assert 'owner=YA' in page.url and 'symbol=2330' in page.url
    assert len(prompts) == 1
