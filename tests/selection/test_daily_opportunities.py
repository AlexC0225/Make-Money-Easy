from datetime import timedelta

import pytest
from sqlalchemy import select, update

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from backend.jobs.us_monitor import run_us_monitor
from backend.services.market import daily_data_readiness, us_monitor
from backend.services.market.us_daily import Bar
from backend.services.portfolio import personal_assets
from backend.services.selection import daily_opportunities as desk
from backend.services.selection.opportunity_signals import price_facts, prioritize, research_candidate
from tests.accounts.test_local_mode import connect, workspace  # noqa: F401
from tests.market.test_market_coverage import DAYS, NOW, seed


BASE = '/api/v1/desk'
BOTH_DATABASES = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def _series():
    return [Bar(day, 90, 98, 88, 96, 1000) for day in DAYS[-22:-1]] + [Bar(DAYS[-1], 95, 104, 94, 100, 2000)]


def candidate(bars, code='2330', events=None):
    return research_candidate(code, '測試', 'TSEC', bars, events or [], 'test', DAYS[-1])


def test_joint_observe_repeat_lapse_and_missing_day():
    series = _series()
    facts = price_facts(series)
    assert facts['ratio'] == 2 and facts['high'] == 98
    assert candidate(series)['scenario']['ceiling'] == 101
    exact = series[:-1] + [Bar(DAYS[-1], 95, 104, 94, 100, 1500)]
    assert price_facts(exact)['ratio'] == 1.5 and candidate(exact)['scenario']['ceiling'] == 101
    assert candidate(series[:-1] + [Bar(DAYS[-1], 95, 99, 94, 98, 1500)])['state'] == 'observe'
    assert candidate(series[:-1] + [Bar(DAYS[-1], 95, 99, 94, 98, 2000)])['state'] == 'observe'
    assert candidate(series[:-1] + [Bar(DAYS[-1], 95, 103, 94, 100, 1499)])['state'] == 'observe'
    assert candidate(series[:5] + [None] + series[6:]) is None
    assert candidate(series + [None]) is None
    joint = candidate(series)
    for i in range(1, 6):
        day = DAYS[-1] + timedelta(days=i)
        assert candidate(series + [Bar(day, 90, 95, 87, 91, 100)])['state'] == 'lapsed'
        series.append(Bar(day, 100, 104+i, 99, 104+i, 2000+i*500))
        repeat = candidate(series)
        assert repeat['state'] == 'ongoing' and repeat['id'] == joint['id']
        assert repeat['revision'] != joint['revision']


def test_event_can_qualify_independently_and_share_one_slot_with_momentum():
    event = dict(kind='營收', text='月增與年增均轉正', day=DAYS[-1].isoformat(), source='test')
    other = candidate([], '2317', [event, event])
    assert len(other['events']) == 1 and other['facts'] is None and not other['scenario']
    assert not candidate([], events=[dict(event, day=(DAYS[-1]+timedelta(days=1)).isoformat())])
    rows = [candidate(_series(), str(i)) for i in range(4)]
    top = prioritize(rows + [other, candidate(_series(), '2454', [event])])['picks']
    assert len(top) == 3 and top[0]['reasons'] == ['放量突破', '營收']
    assert other in prioritize([other, *rows])['picks']
    assert not prioritize([other], ['2317'])['picks']


def test_evening_release_remains_visible_in_morning_and_does_not_hide_a_lapsed_breakout():
    event = dict(kind='營收', text='雙增', day=DAYS[-1].isoformat(), source='test')
    tomorrow = DAYS[-1] + timedelta(days=1)
    series = _series()
    morning = research_candidate('2330', '測試', 'TSEC', series, [event], 'test', tomorrow)
    assert morning['state'] == 'new'
    next_close = Bar(tomorrow, 91, 92, 88, 90, 100)
    evening = research_candidate('2330', '測試', 'TSEC', series + [next_close], [event], 'test', tomorrow)
    assert evening['state'] == 'lapsed' and '量價條件失效' in evening['reasons']
    assert evening['scenario'] is None and evening['events']
    quiet = research_candidate('2317', '測試', 'TSEC', series[:-1] + [next_close], [event], 'test', tomorrow)
    assert quiet['state'] == 'ongoing'


def test_us_screen_reads_only_watch_and_movers_and_keeps_event_when_price_is_missing(monkeypatch):
    detail = dict(name='Example', bars=_series(), issue=None, source='example', event_issue=None, events=[])
    story = dict(published=DAYS[-1].isoformat(), source='example', kind='news', text='Earnings report')
    report = dict(expected_date=DAYS[-1].isoformat(), movers=['NEW'], stocks={
        'NEW': detail, 'WATCH': dict(detail, issue='缺日', bars=[], events=[story]), 'PRIVATE': detail,
    })
    monkeypatch.setattr(us_monitor, 'read_us_monitor', lambda **kwargs: report)
    entries, summary = desk._us({'WATCH'}, NOW)
    assert {r['code'] for r in entries} == {'WATCH', 'NEW'}
    assert summary['checked'] == 1 and summary['event_gaps'] == 0
    watched = next(row for row in entries if row['code'] == 'WATCH')
    assert watched['events'] and watched['facts'] is None and watched['scenario'] is None


def test_repeated_monthly_file_does_not_renew_event_and_correction_has_own_date():
    def release(days_ago, revenue):
        at = NOW - timedelta(days=days_ago)
        return desk.archive._Edition(at.date(), at, dict(period='2026-11', source='source', rows=[
            dict(symbol='1101', revenue=revenue, yoy=.05, mom=.01)]))
    close = NOW.date()
    editions = [release(0, 8), release(1, 8), release(9, 8)]
    old = list(desk._revenue_changes(editions, close))[0][1]
    assert not candidate([], events=[old])
    new = list(desk._revenue_changes([release(0, 10), *editions[1:]], close))[0][1]
    assert candidate([], events=[new])['state'] == 'new'


@BOTH_DATABASES
def test_local_daily_screen_decision_integrity_and_watch_scope(workspace, monkeypatch):
    from backend.db.models.order import Order
    from backend.services.evidence import public_analysis

    monkeypatch.setattr(public_analysis, '_ask', lambda *args: pytest.fail('unexpected model request'))
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    monkeypatch.setattr(desk.archive, '_archive', lambda *args: [])
    monkeypatch.setattr(desk, 'positions', lambda owner: {('TWD', '2330')} if owner != 'CCC' else set())
    monkeypatch.setattr(us_monitor, 'read_us_monitor', lambda **kwargs: (_ for _ in ()).throw(OSError()))
    with connect() as client:
        with get_session_factory()() as db:
            seed(db, '2330', DAYS[-22:], last=103)
            seed(db, '2317', DAYS[-19:], last=103)
            db.execute(update(DailyPrice).where(DailyPrice.trade_date == DAYS[-1]).values(volume=2000))
            db.commit()
        response = client.get(BASE + '/opportunities')
        assert response.status_code == 200
        data = response.json()
        assert data['tw']['checked'] == 1 and data['us']['issue']
        assert len(data['picks']) == 1 and data['picks'][0]['code'] == '2330'
        assert not client.get(BASE + '/opportunities?owner=YA').json()['picks']
        assert not client.get(BASE + '/opportunities?owner=both').json()['picks']
        with get_session_factory()() as db:
            assert db.scalar(select(Order)) is None
        body = dict(owner='CCC', revision=data['picks'][0]['revision'], action='track')
        post = lambda **kw: client.post(BASE + '/decisions', json={**body, **kw})
        assert post(evidence={'fake': True}).status_code == 422
        assert post(owner='YA').status_code == 409
        assert post(revision='a'*24).status_code == 409
        first = post()
        assert first.status_code == 200
        assert post().json() == first.json()
        assert post(action='skip').status_code == 200
        rows = client.get(BASE + '/decisions').json()['rows']
        assert len(rows) == 2 and rows[-1]['evidence'] == data['picks'][0]
        assert not client.get(BASE + '/decisions?owner=YA').json()['rows']
        assert [w['code'] for w in client.get('/api/v1/watchlist').json()] == ['2330']
        assert client.post('/api/v1/watchlist', json=dict(code='AAPL')).status_code == 400
        assert client.post('/api/v1/watchlist', json=dict(code='BRK.B', market='US')).status_code == 201
        assert client.post('/api/v1/watchlist', json=dict(code='BRK-B', market='US')).status_code == 400
        assert client.post('/api/v1/watchlist', json=dict(code='0050', market='US')).status_code == 400
        with get_session_factory()() as db:
            assert set(db.scalars(select(Stock.code))) == {'2330', '2317'}
        received = []
        monkeypatch.setattr(us_monitor, 'refresh_us_monitor', lambda symbols: received.extend(symbols))
        run_us_monitor()
        assert received == ['BRK-B']
        assert client.delete('/api/v1/watchlist/BRK-B').status_code == 204
    with connect(peer='192.0.2.1') as remote:
        for path in ('/pulse', '/opportunities', '/decisions'):
            assert remote.get(BASE + path).status_code in (401, 403)


@BOTH_DATABASES
def test_currency_ceiling_fees_and_snapshot_changes(workspace, monkeypatch):
    snapshot = dict(imported_at=NOW.isoformat(), sheet_modified_at=None,
                    summaries={'CCC': dict(cash=dict(TWD=100000, USD=80)),
                               'YA': dict(cash=dict(TWD=100, USD=30))})
    monkeypatch.setattr(personal_assets, 'read_assets', lambda: dict(snapshot=snapshot, stale=False))
    with connect() as client:
        ledger = client.get('/api/v1/portfolio').json()
        def size(**changes):
            payload = dict(owner='CCC', currency='TWD', price=100, budget=10000, expected_cash=100000)
            return client.post(BASE + '/scenario', json={**payload, **changes})
        data = size().json()
        assert (data['fee'], data['cost'], data['quantity'], data['remaining']) == (14, 9914, 99, 90086)
        assert size(owner='YA', expected_cash=100).json()['quantity'] == 0
        assert size(owner='both', currency='USD', expected_cash=110).json()['remaining'] == 10
        assert size(currency='USD', expected_cash=80).json()['quantity'] == 0
        assert size(expected_cash=99999).status_code == 409
        assert size(price=0).status_code == 422
        assert client.get('/api/v1/portfolio').json() == ledger
        monkeypatch.setattr(personal_assets, 'sync_attempt', lambda _: dict(status='error', failed=True))
        assert size().status_code == 422
