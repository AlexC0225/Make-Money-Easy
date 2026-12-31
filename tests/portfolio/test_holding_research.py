import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from backend.services.evidence import holding_evidence as sources, public_analysis as ai
from backend.services.portfolio import personal_assets as assets
from backend.services.evidence import research_archive, sec_evidence, us_evidence
from backend.services.evidence.listed_revenue import RevenueUnavailable
from backend.services.evidence.listed_disclosures import DisclosureUnavailable
from tests.accounts.test_local_mode import workspace, connect
from tests.portfolio.test_personal_assets import example

URL = '/api/v1/personal-assets/research'
TICKER = dict(owner='YA', currency='TWD', symbol='2330')
US = dict(owner='CCC', currency='USD', symbol='QQQ')
REPORT = dict(period='2026-11', source='https://example.org/revenue', stale=False,
              published='2026-12-12', rows=[
                  dict(symbol='2330', name='測試公司', industry='測試業', revenue=1250, yoy=0.25, mom=None,
                       prior_year_revenue=1000, prior_month_revenue=None),
              ])
NOTICE = dict(symbol='2330', name='測試公司', subject='說明出貨狀況',
              announced_at='2026-12-12T13:00:00+08:00', description='新客戶訂單將於下季開始出貨。')
DAILY = dict(source='https://example.org/disclosures', published='2026-12-13', rows=[NOTICE])
FINDING = dict(ref='D1', quote='月營收 1,250 千元', topic='營收', nature='公告事實',
               observation='本月營收較去年同期成長。', follow_up='下次核對毛利率。')


@pytest.fixture(autouse=True)
def fake_sources(tmp_path, monkeypatch):
    monkeypatch.setattr(sources, 'listed_revenues', lambda: REPORT)
    monkeypatch.setattr(sources, 'listed_disclosures', lambda: DAILY)
    monkeypatch.setattr(sources, 'listed_income', lambda: {'rows': []})
    monkeypatch.setattr(research_archive, 'ARCHIVE_DIR', tmp_path / 'archive')
    monkeypatch.setattr(ai, '_SESSION', tmp_path / 'session.json')
    monkeypatch.delenv('MME_CHATGPT_MODEL', raising=False)
    monkeypatch.setattr(ai, '_ask', lambda *a: pytest.fail('unexpected model request'))
    monkeypatch.delenv('MME_SEC_USER_AGENT', raising=False)
    monkeypatch.setattr(us_evidence, '_cache', {})
    monkeypatch.setattr(us_evidence, '_get', lambda *a: pytest.fail('unexpected public lookup'))


def configured(monkeypatch):
    monkeypatch.setattr(ai, 'connection_state', lambda: 'configured')


def response(**changes):
    return json.dumps({'findings': [{**FINDING, **changes}]}), 'demo'


def save_plan(c, owner, currency, symbol, stamp):
    plan = dict(reasons=['基本面'], thesis='這是私人假設', invalidation='祕密撤銷條件',
                review='下季毛利率和營收', response='trim')
    assert c.put('/api/v1/personal-assets/plan', json=dict(owner=owner, currency=currency,
                 symbol=symbol, version=None, imported_at=stamp, plan=plan)).status_code == 200


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_local_preview_cited_report_and_private_boundary(workspace, monkeypatch):
    captured = []
    snap = assets.import_google(example())['snapshot']
    before = assets.SNAPSHOT_PATH.read_bytes()
    with connect() as c:
        save_plan(c, **TICKER, stamp=snap['imported_at'])
        assert c.get(URL + '/status').json()['connection'] == 'not_connected'
        res = c.post(URL, json=TICKER)
        assert res.status_code == 200 and res.headers['cache-control'] == 'no-store'
        report = res.json()
        assert report['analysis']['status'] == 'preview'
        assert report['review']['checks'] == [
            dict(term='毛利率', references=[], status='資料不足'),
            dict(term='營收', references=['D1'], status='有相關原文，待核對'),
        ]
        assert report['review']['technical']['level'] == 'unknown'
        assert '+25.00%' in report['documents'][0]['text']
        assert '無可比基期' in report['documents'][0]['text']
        params = dict(**TICKER, generate=True)
        assert c.post(URL, json=params).json()['analysis']['status'] == 'not_connected'
        configured(monkeypatch)
        assert c.post(URL, json=dict(**params, expected_revision='a'*64)).status_code == 409
        monkeypatch.setattr(ai, '_ask', lambda text, model: captured.append(text) or response())
        sent = c.post(URL, json=dict(**params, expected_revision=report['revision'])).json()
        assert sent['analysis']['status'] == 'generated'
        assert sent['analysis']['findings'] == [FINDING]
        assert c.post(URL, json=params).json()['analysis']['status'] == 'cached'
        assert len(captured) == 1
        assert '測試公司' in captured[0] and '出貨狀況' in captured[0]
        saved = next((assets.SNAPSHOT_PATH.parent / 'research').glob('*.json')).read_text(encoding='utf-8')
        for private in ['私人假設', '下季毛利率', '祕密撤銷條件', 'YA', 'CCC', 'QQQ', 'weight', 'shares']:
            assert private not in captured[0] and private not in saved
        assert assets.SNAPSHOT_PATH.read_bytes() == before


def test_us_preview_works_without_configuration_then_generates_only_on_request(workspace, monkeypatch):
    assets.import_google(example())
    doc = dict(kind='etf', published='2026-05-05', source='https://finance.yahoo.com/quote/QQQ/history/',
               text='QQQ 收盤 31.25 USD。Yahoo Finance 美東 2026-05-05 日線。')
    monkeypatch.setattr(us_evidence, '_yahoo', lambda symbol, now: doc)
    monkeypatch.setattr(sec_evidence, 'sec_evidence', lambda *_: pytest.fail('unexpected SEC request'))
    sent = []
    with connect() as c:
        report = c.post(URL, json=US).json()
        assert report['analysis']['status'] == 'preview' and report['documents'][0]['kind'] == 'etf'
        assert 'MME_SEC_USER_AGENT' not in str(report)
        configured(monkeypatch)
        monkeypatch.setattr(ai, '_ask', lambda prompt, model: sent.append(prompt) or response(
            topic='行情', nature='公開數據', quote='收盤 31.25 USD', observation='此處是單日收盤。',
            follow_up='下一個收盤日有何變化？'))
        payload = dict(**US, generate=True, expected_revision=report['revision'])
        assert c.post(URL, json=payload).json()['analysis']['status'] == 'generated'
        assert c.post(URL, json=payload).json()['analysis']['status'] == 'cached'
        assert len(sent) == 1 and 'QQQ' in sent[0] and 'CCC' not in sent[0] and 'shares' not in sent[0]


def test_quarterly_operating_revenue_is_relevant_to_revenue_review(workspace, monkeypatch):
    snap = assets.import_google(example())['snapshot']
    data = dict(kind='quarterly', published='2026-09-30', source='https://example.org/financials/',
                text='TEST 單季營業收入 100 USD。同期毛利 10 USD。')
    monkeypatch.setattr(us_evidence, '_yahoo', lambda symbol, now: data)
    with connect() as c:
        save_plan(c, **US, stamp=snap['imported_at'])
        checks = c.post(URL, json=US).json()['review']['checks']
        assert {row['term']: row['references'] for row in checks} == {'營收': ['D1'], '毛利率': []}


@pytest.mark.parametrize('topic,nature', [('營收', '公開數據'), ('行情', '公告事實')])
def test_market_evidence_cannot_become_a_filing_or_revenue_claim(topic, nature):
    doc = dict(id='D1', kind='market', text='TEST 收盤 10 USD。')
    with pytest.raises(ValueError):
        ai._validated(json.loads(response(topic=topic, nature=nature, quote='收盤 10 USD')[0]), [doc])


def test_two_accounts_share_only_company_evidence(workspace, monkeypatch):
    snap = assets.import_google(example())['snapshot']
    configured(monkeypatch)
    docs = [dict(kind='filing', published='2026-12-02', source='https://example.org/a', text='本季合約收入增加。')]
    monkeypatch.setenv('MME_SEC_USER_AGENT', 'UnitTest team@example.org')
    monkeypatch.setattr(sec_evidence, 'sec_evidence', lambda symbol: docs)
    sent = []
    monkeypatch.setattr(ai, '_ask', lambda text, model: sent.append(text) or response(quote='合約收入增加'))
    with connect() as c:
        save_plan(c, **US, stamp=snap['imported_at'])
        request = dict(**US, generate=True)
        first = c.post(URL, json=request).json()
        second = c.post(URL, json={**request, 'owner': 'YA'}).json()
        assert first['review']['plan'] and second['review']['plan'] is None
        assert first['analysis']['status'] == 'generated' and second['analysis']['status'] == 'cached'
        assert first['analysis']['generated_at'] == second['analysis']['generated_at']
        assert len(sent) == 1
        saved = next((assets.SNAPSHOT_PATH.parent / 'research').glob('*.json')).read_text(encoding='utf-8')
        for token in ('CCC', 'YA', 'shares', 'weight', '這是私人假設', '祕密撤銷條件'):
            assert token not in sent[0] and token not in saved
        docs[0]['text'] += '更正申報。'
        assert c.post(URL, json=US).json()['analysis']['status'] == 'preview'
        assert c.post(URL, json=request).json()['analysis']['status'] == 'generated'
        assert len(sent) == 2


def test_private_route_refuses_member_cookie(client):
    assert client.get(URL + '/status').status_code == 403
    assert client.post(URL, json=TICKER).status_code == 403


def test_validate_position_before_fetch(workspace, monkeypatch):
    assets.import_google(example())
    monkeypatch.setattr(sources, 'listed_revenues', lambda: pytest.fail('unauthorized fetch'))
    with connect() as c:
        for patch in [{'prompt': 'send my holdings'}, {'generate': 'true'}, {'symbol': '../x'}, {'owner': 'both'}]:
            assert c.post(URL, json={**TICKER, **patch}).status_code == 422
        assert c.post(URL, json={**TICKER, 'owner': 'CCC'}).status_code == 404
        assert c.post(URL, json=TICKER, headers={'origin': 'https://example.org'}).status_code == 403
    with connect(peer='192.0.2.1') as c:
        assert c.post(URL, json=TICKER).status_code == 401


def test_no_evidence_no_request_and_no_invented_news(workspace, monkeypatch):
    configured(monkeypatch)
    assets.import_google(example())

    def no_revenue():
        raise RevenueUnavailable

    def no_news():
        raise DisclosureUnavailable

    monkeypatch.setattr(sources, 'listed_revenues', no_revenue)
    monkeypatch.setattr(sources, 'listed_disclosures', no_news)
    monkeypatch.setattr(us_evidence, '_get', lambda *a: None)
    with connect() as c:
        for data in (TICKER, US):
            report = c.post(URL, json=dict(**data, generate=True)).json()
            assert not report['documents'] and report['limitations']
            assert report['analysis']['status'] == 'no_evidence'


def test_unheld_stock_and_custom_fields_never_reach_public_lookup(workspace, monkeypatch):
    configured(monkeypatch)
    assets.import_google(example())
    calls = []
    monkeypatch.setattr('backend.api.routes.holding_research.public_material',
                        lambda *args: calls.append(args) or ([], ['沒有文件']))
    with connect() as client:
        query = dict(owner='CCC', currency='TWD', symbol='0050', generate=True)
        assert client.post(URL, json=dict(query, symbol='2330')).status_code == 404
        assert not calls
        row = client.post(URL, json=query).json()
        assert row['analysis']['status'] == 'no_evidence' and row['limitations'] and not row['documents']
        assert client.post(URL, json=dict(query, custom='other')).status_code == 422
        assert calls == [('TWD', '0050')]


@pytest.mark.parametrize('reply', [
    response(quote='引用不在原文'),
    response(ref='D2'),
    response(observation='營收成長 400%'),
    response(follow_up='建議賣出'),
    response(order={'size': 999}),
    ('{"findings":[]}', 'demo'),
    ('bad-json', 'demo'),
])
def test_bad_claim_never_cached(tmp_path, monkeypatch, reply):
    configured(monkeypatch)
    monkeypatch.setattr(ai, '_ask', lambda *a: reply)
    refs, _ = sources.public_material('TWD', '2330')
    result = ai.analyze(tmp_path / 'research', 'TWD', '2330', refs, True)
    assert result['status'] == 'unverified'
    assert not (tmp_path / 'research').exists()


def test_versioned_notice_deduplication(monkeypatch):
    old = dict(NOTICE, **{k: DAILY[k] for k in ['source', 'published']})
    other = dict(old, subject='舊公告', description='x'*5000, announced_at='2026-12-11T13:00:00+08:00')
    monkeypatch.setattr(research_archive, 'recent_disclosures', lambda symbol: [old, other])
    refs, _ = sources.public_material('TWD', '2330')
    assert len(refs) == 3 and refs[2]['truncated'] and not refs[1]['truncated']
    assert refs[1]['announced_at'] > refs[2]['announced_at']


def test_income_reissue_only_reanalysed_when_values_change(tmp_path, monkeypatch):
    data = dict(published='2026-12-10', source='https://example.org/income',
                rows=[dict(symbol='2330', text='第三季報表毛利率 30%')])
    monkeypatch.setattr(sources, 'listed_income', lambda: data)
    configured(monkeypatch)
    monkeypatch.setattr(ai, '_ask', lambda *args: response())
    docs, _ = sources.public_material('TWD', '2330')
    assert docs[1]['kind'] == 'income'
    assert ai.analyze(tmp_path, 'TWD', '2330', docs, True)['status'] == 'generated'
    data['published'] = '2026-12-11'
    fresh, _ = sources.public_material('TWD', '2330')
    assert ai.analyze(tmp_path, 'TWD', '2330', fresh, False)['status'] == 'cached'
    data['rows'][0]['text'] = '第三季報表毛利率 29%'
    corrected, _ = sources.public_material('TWD', '2330')
    assert ai.analyze(tmp_path, 'TWD', '2330', corrected, False)['status'] == 'preview'


def test_reject_concurrent_inference_and_no_retries(tmp_path, monkeypatch):
    configured(monkeypatch)
    entered, done = Event(), Event()

    def slow(*args):
        entered.set()
        assert done.wait(4)
        raise ai.ResearchUnavailable('暫停使用。')

    monkeypatch.setattr(ai, '_ask', slow)
    refs, _ = sources.public_material('TWD', '2330')
    args = (tmp_path, 'TWD', '2330', refs, True)
    with ThreadPoolExecutor(max_workers=1) as pool:
        running = pool.submit(ai.analyze, *args)
        assert entered.wait(2)
        try:
            assert ai.analyze(*args)['status'] == 'busy'
        finally:
            done.set()
        assert running.result()['status'] == 'unavailable'
    assert ai.analyze(tmp_path, 'TWD', '2330', refs, False)['status'] == 'preview'
