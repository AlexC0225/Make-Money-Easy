"""Sequential checks use the same isolated workspace for every step of a journey."""
import pytest
from sqlalchemy import select, update

from backend.db.models.market_data import DailyPrice
from backend.db.models.order import Order, Trade
from backend.db.session import get_session_factory
from backend.services.evidence import public_analysis as ai
from backend.services.market import daily_data_readiness
from backend.services.portfolio import personal_assets as assets
from backend.services.selection import daily_opportunities as desk
from tests.browser.accounts.test_local_mode_browser import local_workspace
from tests.browser.qa_artifacts import capture as _capture
from tests.market.test_market_coverage import DAYS, NOW, seed
from tests.portfolio.test_holding_contracts import _plan
from tests.portfolio.test_holding_research import configured, fake_sources, response
from tests.portfolio.test_personal_assets import example, workbook
from tests.portfolio.test_workbook_contracts import five_sheets

HEADERS = {'X-MME-Request': '1'}


def _no_simulated_activity():
    with get_session_factory()() as db:
        assert db.scalar(select(Order)) is db.scalar(select(Trade)) is None


def test_reopen_after_labeled_zero_preserves_other_owner(local_workspace, browser_page, monkeypatch):
    from playwright.sync_api import expect

    monkeypatch.setattr('backend.api.routes.holding_research.public_material', lambda *args: ([], []))
    page, url = browser_page
    req = page.context.request
    base = url + '/api/v1/personal-assets'
    data = five_sheets()

    def upload():
        result = req.post(base + '/import', data=workbook(data), headers=HEADERS)
        assert result.ok
        return req.get(base, headers=HEADERS).json()['snapshot']

    initial = upload()
    page.goto(url + '/investments?owner=both')
    page.get_by_label('只看共同持股').check()
    table = page.get_by_role('table', name='持股明細')
    for label in ('100 股', '20 股'):
        expect(table.get_by_text(label, exact=True)).to_be_visible()
    assert req.put(base + '/plan', data=_plan(initial['imported_at'], exit_rule='low10'), headers=HEADERS).ok
    ccc = data['valueRanges'][2]['values']
    ccc[2][4:] = ccc[3][4:] = [0, 0]
    assert upload()['summaries']['YA'] == initial['summaries']['YA']
    page.goto(url + '/investments?view=history&owner=CCC')
    history = page.get_by_role('region', name='股數異動')
    expect(history.get_by_text('100 股 → 0 股', exact=True)).to_be_visible()
    history.get_by_role('button', name='編輯註記（選填）').click()
    history.get_by_role('combobox', name='CCC 0050 異動註記').select_option('移轉')
    expect(history.get_by_text('已儲存註記。', exact=True)).to_be_visible()
    ccc[3][4:] = [40, 2000]
    assert upload()['summaries']['YA'] == initial['summaries']['YA']
    page.reload()
    expect(history.get_by_text('註記 · 移轉', exact=True)).to_be_visible()
    expect(history.get_by_text('0 股 → 40 股', exact=True)).to_be_visible()
    _capture(page, 'journey-1-reopen')
    assert 'plan' not in req.get(base + '/insights', headers=HEADERS).json()['insights']['CCC:TWD:0050']
    past = req.post(base + '/plans/history', headers=HEADERS, data=dict(owner='CCC', currency='TWD', symbol='0050'))
    assert [v['plan']['exit_rule'] for v in past.json()['versions']] == ['low10']
    _no_simulated_activity()


def test_breakout_sizing_track_skip_and_reopen(local_workspace, browser_page, monkeypatch):
    from playwright.sync_api import expect

    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    monkeypatch.setattr(desk, '_events', lambda now: ({}, dict(revenue=None, disclosures=None)))
    with get_session_factory()() as db:
        sid = seed(db, '2330', DAYS[-22:], last=103)
        db.execute(update(DailyPrice).where(DailyPrice.stock_id == sid,
                                            DailyPrice.trade_date == DAYS[-1]).values(volume=2000))
        db.commit()
    source = example()
    source['valueRanges'][0]['values'][2] = ['測試', 'TWD', 100000, 0, 100000]
    assets.import_google(source)
    page, url = browser_page
    req = page.context.request
    api = url + '/api/v1'
    original = req.get(api + '/desk/opportunities?owner=CCC', headers=HEADERS).json()['picks'][0]
    assert original['code'] == '2330'
    page.goto(url + '/research?view=candidates&owner=CCC')
    article = page.get_by_role('article', name='研究依據')
    expect(article).to_contain_text('96 股')
    _capture(page, 'journey-2-scenario')
    article.get_by_text('補充決定理由', exact=False).click()
    article.get_by_label('決定理由', exact=True).fill('核對成交量')
    article.get_by_role('button', name='追蹤', exact=True).click()
    expect(article).to_contain_text('已記下追蹤')
    article.get_by_role('button', name='略過', exact=True).click()
    expect(article).to_contain_text('略過這次線索')
    page.reload()
    expect(article).to_contain_text('略過這次線索')
    article.get_by_role('link', name='查看決策').click()
    archive = page.locator('.idea-archive')
    expect(archive.locator('summary').filter(has_text='2330')).to_have_count(2)
    expect(page.get_by_role('table', name='台股關注清單')).to_contain_text('2330')
    _capture(page, 'journey-2-history')
    rows = req.get(api + '/desk/decisions?owner=CCC', headers=HEADERS).json()['rows']
    assert [row['action'] for row in rows] == ['skip', 'track']
    assert all(row['evidence'] == original for row in rows)
    assert req.get(api + '/desk/decisions?owner=YA', headers=HEADERS).json()['rows'] == []
    assert [row['code'] for row in req.get(api + '/watchlist', headers=HEADERS).json()] == ['2330']
    quote = req.get(api + '/watchlist/quotes', headers=HEADERS).json()[0]
    assert quote['code'] == '2330' and quote['change_pct'] == pytest.approx(.03)
    _no_simulated_activity()


@pytest.mark.parametrize('limited', [True, False], ids=['rate_limit', 'success'])
def test_preview_then_explicit_research_is_never_retried(local_workspace, browser_page, fake_sources,
                                                        monkeypatch, limited):
    from playwright.sync_api import expect

    configured(monkeypatch)
    calls = []

    def ask(prompt, model):
        calls.append(prompt)
        if limited:
            # Linux transport tests separately exercise the HTTP status mapping.
            raise ai.ResearchUnavailable('已達用量或速率限制。（HTTP 429）')
        return response()

    monkeypatch.setattr(ai, '_ask', ask)
    page, url = browser_page
    stamp = assets.import_google(example())['snapshot']['imported_at']
    plan = _plan(stamp, owner='YA')
    plan['symbol'] = '2330'
    plan['plan']['thesis'] = '私人假設僅限測試'
    assert page.context.request.put(url + '/api/v1/personal-assets/plan', data=plan, headers=HEADERS).ok
    page.goto(url + '/investments?owner=YA')
    page.get_by_role('table', name='持股明細').get_by_role('button', name='2330 持股明細').click()
    drawer = page.get_by_role('dialog')
    expect(drawer.get_by_role('button', name='用 ChatGPT 整理')).to_be_enabled()
    drawer.get_by_role('link', name='完整研究').click()
    generate = page.get_by_role('button', name='用 ChatGPT 整理')
    expect(generate).to_be_enabled()
    endpoint = url + '/api/v1/personal-assets/research'
    with page.expect_response(endpoint) as preview:
        page.get_by_role('button', name='重新讀取資料').click()
    report = preview.value.json()
    assert report['analysis']['status'] == 'preview' and not calls
    with page.expect_response(endpoint) as result:
        generate.click()
    assert result.value.json()['analysis']['status'] == ('unavailable' if limited else 'generated')
    text = 'HTTP 429' if limited else '本月營收較去年同期成長。'
    expect(page.get_by_text(text, exact=False).first).to_be_visible()
    _capture(page, 'journey-6-limited' if limited else 'ai-01-generated')
    with page.expect_response(endpoint) as reread:
        page.reload()
    second = reread.value.json()
    assert second['revision'] == report['revision']
    assert second['analysis']['status'] == ('preview' if limited else 'cached')
    if limited:
        expect(generate).to_be_enabled()
        assert not list((assets.SNAPSHOT_PATH.parent / 'research').glob('*.json'))
    else:
        expect(page.get_by_text(text, exact=False).first).to_be_visible()
    assert len(calls) == 1
    assert all(key not in calls[0] for key in ('私人假設僅限測試', 'CCC', 'YA', 'QQQ', 'shares', 'weight'))
