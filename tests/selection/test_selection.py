from copy import deepcopy
from datetime import date, datetime, timedelta
import json

import pytest

from backend.api.routes import selection
from backend.db.models.stock import Stock
from backend.db.models.watchlist import ResearchExclusion, WatchlistItem
from backend.db.session import get_session_factory
from backend.jobs.scheduler import build_scheduler
from backend.services.market import daily_data_readiness
from backend.services.portfolio import personal_assets
from backend.services.evidence import public_analysis, research_archive
from backend.services.selection import selection_engine as engine, selection_queue as queue, selection_store as store
from backend.services.selection.selection_market import MarketUnavailable, TAIPEI
from backend.services.research.validation_market import ValidationBar
from tests.accounts.test_local_mode import connect, workspace
from tests.portfolio.test_personal_assets import example


BASE = '/api/v1/selection'
DAY = date(2026, 12, 30)


class Panel:
    def __init__(self):
        self.dates = [DAY - timedelta(days=i) for i in range(100, -1, -1)]
        self.universe_size = 15
        self.bars = {}
        for i, day in enumerate(self.dates):
            self.bars[day] = {
                str(code): ValidationBar(day, 100 + i, 100 + i, 98 + i, 100 + i, 200, 120_000_000, 'tradable')
                for code in range(2330, 2345)
            }

    def eligible(self, day):
        index = self.dates.index(day)
        return {code: dict(name='公司' + code, industry='示意產業',
                           bars=[self.bars[d][code] for d in self.dates[max(index - 64, 0):index + 1]])
                for code in self.bars[day]}

    def reports(self, day):
        today = day.isoformat()
        info = dict(published=today, fetched_at=today + 'T21:00:00+08:00')
        return dict(
            revenue={code: dict(period='2026-11', yoy=.6, mom=.3, **info) for code in self.bars[day]},
            income={code: dict(period='2026-Q3', operating_income=60, revenue=200, **info)
                    for code in self.bars[day]},
            disclosures={'2330': [dict(announced_at=today + 'T15:00:00+08:00', subject='公司說明',
                                       description='公告內容', **info)]} if day == DAY else {},
        )


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(research_archive, 'ARCHIVE_DIR', tmp_path / 'archive')
    monkeypatch.setattr(research_archive, 'archive_reports',
                        lambda: {'revenue': 'unchanged', 'disclosures': 'saved', 'income': 'failed'})
    monkeypatch.setattr(engine, 'load_market', lambda db, sessions: Panel())
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: datetime(2026, 12, 30, 22, tzinfo=TAIPEI))
    monkeypatch.setattr(queue, 'holding_technicals', lambda db, codes: {
        '0050': dict(name='ETF', as_of=DAY.isoformat(), level='warning', close=100, explanation='跌破支撐'),
    })
    monkeypatch.setattr(public_analysis, '_ask', lambda *args: pytest.fail('Unexpected model call'))
    personal_assets.import_google(example())


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_account_priority_public_replay_and_owner_isolation(workspace, setup):
    with connect() as client:
        assert client.get(BASE).status_code == 422
        assert client.get(BASE + '?owner=all').status_code == 422
        assert client.get(BASE + '?owner=CCC').json()['batch_id'] is None
        user = client.get('/api/v1/users/me').json()['active_user_id']
        with get_session_factory()() as db:
            for code in ('2331', '2332', '0050'):
                stock = Stock(code=code, name=code)
                db.add(stock)
                db.flush()
                if code == '2331':
                    db.add(WatchlistItem(user_id=user, stock_id=stock.id, note='private user note'))
                else:
                    db.add(ResearchExclusion(user_id=user, stock_id=stock.id))
            db.commit()
        response = client.post(BASE + '/refresh?owner=CCC')
        assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
        ccc = response.json()
        ya = client.get(BASE + '?owner=YA').json()
        assert ccc['queue'][0] == '0050' and ya['queue'][0] == '2330'
        assert ccc['candidates'][0]['warning'] and ccc['candidates'][0]['priority'] == 'P0'
        assert len(ya['queue']) == len(set(ya['queue'])) == 10 and ya['focus'] == ['2330']
        assert ya['shortlisted'] == ccc['shortlisted'] == 15
        assert ya['validation'] == ccc['validation'] and ya['validation_current']
        assert ya['routes']['donchian_20_10']['ranked'] == 15
        assert set(ya['routes']) == {'donchian_20_10', 'sma200_trend', 'momentum_12_1'}
        assert any('損益表最近抓取失敗' in issue for issue in ya['notices'])
        assert '2332' not in {item['code'] for item in ya['candidates']}
        assert '0050' not in {item['code'] for item in ya['candidates']}
        assert next(c for c in ya['candidates'] if c['code'] == '2331')['watching']
        assert not any(k in response.text for k in ('private user note', 'cash_twd', 'shares', 'QQQ'))
        serialized = json.dumps(store.latest())
        assert not any(k in serialized for k in ('CCC', 'YA', 'shares', 'private user note', '0050', 'watching'))
        new = client.post(BASE + '/validate?owner=YA').json()
        assert new['batch_id'] != ya['batch_id'] and new['feeds'] == ya['feeds']
        assert new['validation']['batch_id'] == new['batch_id']


def test_manual_one_company_requires_published_queue_and_exact_documents(workspace, setup, monkeypatch):
    docs = [dict(id='D1', published='2026-12-30', source='https://example.org', kind='revenue', text='月營收')]
    calls = []
    monkeypatch.setattr(selection, 'public_material', lambda currency, code: (docs, []))
    def capture(path, currency, symbol, materials, generate):
        calls.append((currency, symbol, materials, generate))
        return dict(status='preview')
    monkeypatch.setattr(public_analysis, 'analyze', capture)
    with connect() as client:
        url = BASE + '/research'
        view = client.post(BASE + '/validate?owner=YA').json()
        assert calls == []
        query = dict(owner='YA', code='2330', batch_id=view['batch_id'])
        for changes in (dict(batch_id='0'*32), dict(code='2344'), dict(generate=True)):
            assert client.post(url, json={**query, **changes}).status_code == 409
        assert client.post(url, json={**query, 'generate': 'true'}).status_code == 422
        assert client.post(url, json={**query, 'prompt': 'user-controlled'}).status_code == 422
        assert not calls
        preview = client.post(url, json=query).json()
        assert calls == [('TWD', '2330', docs, False)]
        request = dict(query, generate=True, expected_revision=preview['revision'])
        assert client.post(url, json=request).status_code == 200
        assert calls[-1] == ('TWD', '2330', docs, True)
        docs[0]['text'] = '修正後'
        assert client.post(url, json=request).status_code == 409
        assert len(calls) == 2


@pytest.mark.parametrize('held', [True, False], ids=['holding', 'shortlist'])
def test_changed_public_revision_and_generation_without_revision(workspace, setup, monkeypatch, held):
    from backend.api.routes import holding_research
    from tests.portfolio.test_holding_research import TICKER, URL, configured, response
    from tests.portfolio.test_workbook_contracts import five_sheets

    configured(monkeypatch)
    monkeypatch.delenv('MME_CHATGPT_MODEL', raising=False)
    docs = [dict(id='D1', published='2026-12-30', source='https://example.org', kind='revenue',
                 text='月營收 1,250 千元', announced_at=None, truncated=False)]
    calls = []
    monkeypatch.setattr(public_analysis, '_ask', lambda prompt, model: calls.append(prompt) or response())
    with connect() as client:
        if held:
            endpoint, body, route = URL, TICKER, holding_research
        else:
            personal_assets.import_google(five_sheets())
            assert client.post(URL, json=TICKER).status_code == 404
            batch = client.post(BASE + '/validate?owner=YA').json()
            assert '2330' in batch['queue']
            endpoint, route = BASE + '/research', selection
            body = dict(owner='YA', batch_id=batch['batch_id'], code='2330')
        monkeypatch.setattr(route, 'public_material', lambda *args: (docs, []))
        old = client.post(endpoint, json=body).json()
        assert old['analysis']['status'] == 'preview'
        docs[0]['text'] += '（更正）'
        stale = client.post(endpoint, json=dict(body, generate=True, expected_revision=old['revision']))
        assert stale.status_code == 409 and not calls
        current = client.post(endpoint, json=body).json()
        assert current['revision'] != old['revision'] and not calls
        missing = client.post(endpoint, json=dict(body, generate=True))
        if held:
            assert missing.status_code == 200 and missing.json()['analysis']['status'] == 'generated'
            assert len(calls) == 1 and '更正' in calls[0]
        else:
            assert missing.status_code == 409 and not calls


def test_failed_or_stale_refresh_keeps_last_good_run_and_disables_generation(workspace, setup, monkeypatch):
    with connect() as client:
        body = client.post(BASE + '/refresh?owner=YA').json()
        def fail(db, sessions):
            raise MarketUnavailable('資料未確認')
        monkeypatch.setattr(engine, 'load_market', fail)
        assert client.post(BASE + '/refresh?owner=YA').status_code == 503
        monkeypatch.setattr(engine, 'freshness', lambda batch: '請先更新日線。')
        old = client.get(BASE + '?owner=YA').json()
        assert old['batch_id'] == body['batch_id'] and old['stale'] and not old['focus']
        query = dict(owner='YA', batch_id=old['batch_id'], code='2330')
        assert client.post(BASE + '/research', json=query).status_code == 409
        with engine._running:
            assert client.post(BASE + '/validate?owner=YA').status_code == 409


def test_late_correction_announcements_and_no_forced_picks(setup):
    market = Panel()
    now = market.reports(DAY)
    assert engine._new_documents(now, now, DAY, DAY) == {}
    before = market.reports(DAY)
    before['disclosures']['2330'][0]['description'] = '更正前'
    assert '2330' in engine._new_documents(now, before, DAY, DAY + timedelta(days=1))
    batch = engine.snapshot(market, '2026-12-30', {})
    batch['companies'] = {}
    assert queue.prioritize(batch, None, set(), set(), set(), {}) == ([], [], [])
    candidates, codes, focus = queue.prioritize(batch, None, set(), {'2330'}, set(), {})
    assert candidates[0]['priority'] == 'P1' and codes == focus == ['2330']


def test_documents_remain_optional_and_do_not_change_the_daily_signals(setup):
    market = Panel()
    regular = engine.snapshot(market, '2026-12-30', {})
    market.reports = lambda day: dict(revenue={}, income={}, disclosures={})
    missing = engine.snapshot(market, '2026-12-30', {'revenue': 'failed', 'income': 'failed', 'disclosures': 'failed'})
    assert regular['companies'] == missing['companies']
    assert regular['routes'] == missing['routes']
    assert missing['changes'] == {} and missing['evidence'] == []
    assert missing['companies']['2330']['hits'][0]['assessment']['conditions'][0]['threshold'] == 199


def test_new_or_dropped_requires_two_comparable_signal_dates(setup):
    market = Panel()
    previous = market.dates[-2]
    original = market.eligible

    def eligible(day):
        stocks = original(day)
        code = '2330' if day == previous else '2331'
        stocks[code]['bars'] = stocks[code]['bars'][-20:]
        return stocks

    market.eligible = eligible
    result = engine.snapshot(market, '2026-12-30', {})
    assert not result['companies']['2330']['hits'][0]['new']
    assert '2331' not in result['dropped']


def test_previous_rule_cache_is_preserved_without_showing_it_as_current(setup, monkeypatch):
    with monkeypatch.context() as old:
        old.setattr(store, 'VERSION', 'retired')
        engine.refresh(None)
        prior, _ = store.latest()
    assert store.latest() == (None, None)
    engine.refresh(None)
    current, _ = store.latest()
    assert current['batch_id'] != prior['batch_id']
    monkeypatch.setattr(store, 'VERSION', 'retired')
    assert store.latest()[0] == prior


def test_stale_write_cannot_replace_newer_batch_or_mix_cost_settings(setup, workspace, monkeypatch):
    engine.refresh(None)
    batch, stats = store.latest()
    old_batch, old_stats = deepcopy((batch, stats))
    for item in (old_batch, old_stats):
        item.update(batch_id='older', started_at='2000-01-01')
    first, second = (old_batch['companies'][code]['hits'][0] for code in ('2330', '2331'))
    assert first['rank'] != second['rank']
    first['rank'], second['rank'] = second['rank'], first['rank']
    old_stats['costs']['tax_rate'] += .01
    store.save(old_batch, old_stats)
    assert store.latest() == (batch, stats)
    assert batch['batch_id'] == stats['batch_id']
    stats['costs']['tax_rate'] += .01
    with get_session_factory()() as db:
        assert not queue.view(db, 1, 'CCC', batch, stats)['validation_current']
    assert build_scheduler().get_job('daily-listed-selection') is not None
    monkeypatch.setattr(queue.get_settings(), 'shared_deployment', True)
    assert build_scheduler().get_job('daily-listed-selection') is None


def test_private_endpoint_unavailable_in_shared_mode(client):
    assert client.get(BASE + '?owner=CCC').status_code == 403
    assert client.post(BASE + '/refresh?owner=CCC').status_code == 403


def test_focus_requires_matching_route_positive_returns_and_independent_windows(setup):
    batch = engine.snapshot(Panel(), '2026-12-30', {})
    batch['changes'] = {}
    for stock in batch['companies'].values():
        stock['hits'][0]['new'] = True
    result = dict(mean=-.01, benchmark=-.02, excess=.01, sufficient=True, non_overlapping_windows=3)
    validation = dict(out_of_sample=dict(routes={'donchian_20_10': {'20': result}}))

    def focus():
        return queue.prioritize(batch, validation, set(), set(), set(), {})[-1]

    assert not focus()  # Outperforming a falling market alone is not enough.
    result.update(mean=.02, benchmark=.01, non_overlapping_windows=1)
    assert not focus()
    result['non_overlapping_windows'] = 3
    assert focus() == ['2330', '2331', '2332']
    validation['out_of_sample']['routes']['sma200_trend'] = {'20': dict(result, sufficient=False)}
    stock = batch['companies']['2330']
    stock['hits'][0]['new'] = False
    stock['hits'].append(dict(route='sma200_trend', new=True, rank=1))
    assert '2330' not in focus()


def test_cli_reads_cached_results_and_requires_a_single_company_for_generation(setup, workspace, monkeypatch, capsys):
    from scripts import selection as cli
    engine.refresh(None)
    with get_session_factory()() as db:
        state = queue.view(db, 1, 'YA', *store.latest())
    assert '唐奇安通道突破' in cli.render(state)
    assert '樣本外' in cli.render(state, 'donchian_20_10')
    assert '12−1 個月動能　可評估' not in cli.render(state, 'donchian_20_10')
    monkeypatch.setattr('sys.argv', ['selection', 'YA', '--ai'])
    with pytest.raises(SystemExit):
        cli.main()
    calls = []
    def fake(path, payload=None):
        calls.append((path, payload))
        if payload is None:
            return state
        return dict(symbol='2330', revision='a' * 64, documents=[], limitations=[],
                    analysis=dict(status='preview'))
    monkeypatch.setattr(cli, 'request', fake)
    monkeypatch.setattr('sys.argv', ['selection', 'YA', '--code', '2330'])
    assert cli.main() == 0 and '2330' in capsys.readouterr().out
    assert len(calls) == 2 and not calls[-1][1].get('generate')
    monkeypatch.setattr('sys.argv', ['selection', 'YA', '--code', '2330', '--ai'])
    assert cli.main() == 0 and len(calls) == 5
    assert calls[-1][1]['generate'] and calls[-1][1]['expected_revision'] == 'a' * 64
