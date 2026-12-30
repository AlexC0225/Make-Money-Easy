"""Local Chromium → Vite → API. Only the market inputs and model are synthetic."""
import json
from urllib.parse import urlsplit

import pytest

from backend.api.deps import get_twstock_client
from backend.api.routes import selection
from backend.services.evidence import public_analysis
from tests.browser.accounts.test_local_mode_browser import local_workspace
from tests.selection.test_selection import BASE, setup
from tests.market.test_stocks import FakeTwStockClient


@pytest.fixture
def selection_page(local_workspace, setup, client, browser_page, monkeypatch):
    page, url = browser_page
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    materials, prompts = [], []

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
    return page, materials, prompts


def post(page, control, path):
    with page.expect_response(lambda r: r.request.method == 'POST' and urlsplit(r.url).path == path) as result:
        control.click()
    assert result.value.ok, result.value.text()
    return result.value.json()


def test_selection_filters_replay_and_explicit_one_company_review(selection_page):
    from playwright.sync_api import expect

    page, materials, prompts = selection_page
    view = page.locator('.selection-view')
    rows = view.locator('.sel-row')
    detail = view.locator('.sel-detail')

    def button(name):
        return page.get_by_role('button', name=name, exact=True)

    expect(page.get_by_text('尚無選股紀錄')).to_be_visible()
    batch = post(page, button('更新選股'), BASE + '/refresh')
    assert batch['owner'] == 'CCC' and batch['validation_current']
    expect(rows).to_have_count(10)
    expect(rows.first).to_contain_text('0050')
    expect(detail).to_contain_text('跌破支撐')
    button('YA').click()
    expect(rows.first).to_contain_text('2330')
    expect(rows.filter(has_text='0050')).to_have_count(0)

    button('顯示其餘 5 檔').click()
    expect(rows).to_have_count(15)
    rows.filter(has_text='2344').click()
    expect(detail).to_contain_text('僅開放優先名單')
    expect(button('查閱公開資料')).to_have_count(0)
    button('只看優先名單').click()
    routes = view.get_by_role('group', name='選股路線')
    for label in ('產業趨勢', '事件驅動', '動能交易', '技術型態', '基本面成長'):
        choice = routes.get_by_role('button', name=label)
        choice.click()
        expect(choice).to_have_attribute('aria-pressed', 'true')
        expect(view.locator('.sel-rules')).to_contain_text(label + '門檻')
        expect(rows).to_have_count(15 if label == '基本面成長' else 0)

    button('查看驗證結果').click()
    results = view.get_by_role('region', name='五條路線績效')
    expect(results.locator('tbody tr')).to_have_count(5)
    for days in ('5 交易日', '20 交易日'):
        button(days).click()
        expect(button(days)).to_have_attribute('aria-pressed', 'true')
        sample = batch['validation']['out_of_sample']['routes']['growth'][days.split()[0]]
        expect(results.locator('tbody tr').first.locator('td').first).to_contain_text(str(sample['count']))
    button('樣本內').click()
    expect(results).to_contain_text(batch['validation']['in_sample']['start'])
    button('樣本外').click()
    expect(results).to_contain_text(batch['validation']['out_of_sample']['start'])
    updated = post(page, button('驗證五條路線'), BASE + '/validate')
    assert updated['owner'] == 'YA' and updated['batch_id'] != batch['batch_id']
    assert updated['validation']['batch_id'] == updated['batch_id']

    rows.filter(has_text='2331').click()
    expect(detail).to_contain_text('2331')
    assert post(page, button('加入關注'), '/api/v1/watchlist')['code'] == '2331'
    expect(button('已關注')).to_be_disabled()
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
    rows.filter(has_text='2331').click()
    expect(detail).to_be_focused()
    button('返回清單').click()
    expect(rows.filter(has_text='2331')).to_be_focused()
    button('CCC').click()
    expect(rows.first).to_contain_text('0050')
    expect(view).not_to_contain_text('測試公司營收成長。')
    button('YA').click()
    rows.filter(has_text='2330').click()
    detail.get_by_role('link', name='查行情').click()
    expect(page.get_by_role('combobox', name='股票代碼', exact=True)).to_have_value('2330')
    page.get_by_role('link', name='精選股票', exact=True).click()
    page.get_by_role('link', name='原有技術策略').click()
    expect(page.get_by_label('候選策略', exact=True)).to_be_visible()
    assert len(prompts) == 1
