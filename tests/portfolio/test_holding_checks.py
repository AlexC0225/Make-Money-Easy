"""Local, isolated account checks. No personal spreadsheets or providers are used."""
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import pytest

from backend.db.session import get_session_factory
from backend.services.market import daily_data_readiness
from backend.services.market.us_daily import Bar
from backend.services.portfolio import personal_assets as assets
from tests.accounts.test_local_mode import connect, workspace
from tests.portfolio.test_holding_plans import payload
from tests.portfolio.test_holding_technicals import _history, NOW
from tests.portfolio.test_personal_assets import example

BASE = '/api/v1/personal-assets'
USD = 'CCC:USD:QQQ'
TW = 'YA:TWD:2330'
HISTORY = BASE + '/plans/history'
HOLDING = dict(owner='CCC', currency='USD', symbol='QQQ')


def test_failed_attempt_does_not_change_snapshot_or_expose_connector_details(workspace):
    old = assets.import_google(example())
    path = assets.SNAPSHOT_PATH.with_name('sheet-sync-status.json')
    checked = datetime.now(timezone.utc).isoformat()
    path.write_text(json.dumps(dict(status='error', reason='sensitive', checked_at=checked)), encoding='utf-8')
    with connect() as client:
        r = client.get(BASE)
        assert r.json()['snapshot'] == old['snapshot'] and not r.json()['stale']
        assert r.json()['sync'] == {'status': 'error', 'checked_at': checked, 'failed': True}
        assert 'sensitive' not in r.text
        assets.import_google(example())
        assert not client.get(BASE).json()['sync']['failed']
        path.write_text('{"status":"ok","checked_at":"not a date"}', encoding='utf-8')
        assert client.get(BASE).json()['sync']['status'] == 'unknown'
        path.write_text(json.dumps(dict(status='ok', checked_at=checked)), encoding='utf-8')
        assert client.get(BASE).json()['sync']['status'] == 'ok'


def test_old_plan_is_archived_and_does_not_follow_reopened_position(workspace):
    old = payload(assets.import_google(example())['snapshot']['imported_at'])
    with connect() as client:
        first = client.put(BASE + '/plan', json=old).json()
        updated = dict(old, version=first['version'], plan={**old['plan'], 'exit_rule': 'low10'})
        second = client.put(BASE + '/plan', json=updated)
        assert second.status_code == 200
        assert second.json()['plan']['exit_rule'] == 'low10'
        assert client.post(HISTORY, json=HOLDING).json()['versions'] == [second.json(), first]
        assert 'versions' not in client.get(BASE + '/insights').json()['insights'][USD]
        assert not client.post(HISTORY, json=dict(HOLDING, owner='YA')).json()['versions']
        zero = example()
        zero['valueRanges'][2]['values'][3][4:] = [0, 0]
        assets.import_google(zero)
        assets.import_google(example())
        assert 'plan' not in client.get(BASE + '/insights').json()['insights'][USD]
        assert len(client.post(HISTORY, json=HOLDING).json()['versions']) == 2
        invalid = dict(updated, plan={**old['plan'], 'exit_rule': 'autotrade'})
        assert client.put(BASE + '/plan', json=invalid).status_code == 422
        assert client.post(HISTORY, json=HOLDING).headers['cache-control'] == 'no-store'
        assert client.get(HISTORY).status_code == 405


def test_checks_and_versions_are_never_served_to_members(client):
    assert client.post(HISTORY, json=HOLDING).status_code == 403
    assert client.get(BASE + '/checks').status_code == 403


@pytest.fixture
def facts(workspace, monkeypatch):
    from backend.services.portfolio import holding_markets

    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    stamp = assets.import_google(example())['snapshot']['imported_at']
    with get_session_factory()() as db:
        _history(db, '2330', close=95)
        _history(db, '0050', close=100)
        db.commit()
    weekday = NOW.date() - timedelta(days=3)
    days = [weekday - timedelta(days=i) for i in range(310, -1, -1)
            if (weekday - timedelta(days=i)).weekday() < 5]
    bars = [Bar(day, 101, 102, 100, 101, 20000) for day in days[:-1]]
    bars[-11] = Bar(days[-12], 100, 105, 90, 102, 20000)
    bars.append(Bar(weekday, 100, 101, 94, 95, 10000))
    us = dict(expected_date=weekday.isoformat(), stocks={'QQQ': dict(
        source='https://example.org/qqq', as_of=weekday.isoformat(), issue=None, bars=bars, last_bars=bars,
        events=[], event_scope='ETF 除息及拆併股', event_issue=None, kind='ETF')})
    event = SimpleNamespace(symbol='2330', announced_at=NOW.replace(hour=14), subject='召開法說會',
                            source='https://example.org/disclosures')
    report = SimpleNamespace(live_available=True, published=NOW.date(), rows=[event], end_date=NOW.date())
    calls = []

    def us_report(symbols, now):
        calls.append(sorted(symbols))
        return us

    monkeypatch.setattr(holding_markets.us_monitor, 'read_us_monitor', us_report)
    monkeypatch.setattr(holding_markets, 'market_events', lambda: report)
    return stamp, us['stocks']['QQQ'], report, calls


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_checks_are_market_aware_with_separate_explicit_rules(facts):
    stamp, us, report, calls = facts
    with connect() as client:
        plan = payload(stamp)
        plan['plan']['exit_rule'] = 'low10'
        assert client.put(BASE + '/plan', json=plan).status_code == 200
        response = client.get(BASE + '/checks')
        assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
        data = response.json()
        assert data['imported_at'] == stamp and calls == [['QQQ']]
        checks = data['checks']
        a, b = checks[USD], checks['YA:USD:QQQ']
        assert a['exit_threshold'] == 100 and a['exit_status'] == 'triggered'
        assert b['exit_rule'] is None and b['exit_status'] == 'unconfirmed'
        assert a['change_pct'] == pytest.approx(95/101-1)
        assert {item['kind'] for item in a['items']} >= {'price', 'exit', 'plan'}
        assert all(item['kind'] != 'exit' for item in b['items'])
        assert 'test hypothesis' not in str(b)
        assert checks[TW]['exit_status'] == 'unconfirmed' and checks[TW]['as_of'] == NOW.date().isoformat()
        assert any('法說會' in item['title'] for item in checks[TW]['items'])
        assert any('ETF' in text for text in checks['CCC:TWD:0050']['gaps'])
        assert any(item['kind'] == 'allocation' for item in b['items'])
        assert client.get(BASE + '/checks').json() == data
        report.live_available = False
        us.update(issue='報價尚未確認', bars=[], event_issue='事件來源中斷')
        after = client.get(BASE + '/checks').json()['checks']
        assert after[USD]['exit_status'] == 'unknown' and after[USD]['close'] is None
        assert any(i['state'] == 'ongoing' for i in after[USD]['items'])
        assert after[USD]['gaps'] and after[TW]['gaps']
        assert after[TW]['close'] == 95


def test_changed_rule_rechecked_only_when_long_enough(facts):
    stamp, us, report, calls = facts
    with connect() as client:
        plan = payload(stamp)
        plan['plan']['exit_rule'] = 'sma200'
        assert client.put(BASE + '/plan', json=plan).status_code == 200
        assert client.get(BASE + '/checks').json()['checks'][USD]['exit_status'] == 'triggered'
        us['bars'] = us['bars'][-199:]
        row = client.get(BASE + '/checks').json()['checks'][USD]
        assert row['exit_status'] == 'unknown' and row['gaps']
        us['bars'] = us['bars'][:-1]
        assert client.get(BASE + '/checks').json()['checks'][USD]['exit_status'] == 'unknown'


def test_observation_uses_current_shares_only_and_never_writes_private_history(facts):
    _, us, report, _ = facts
    before = assets.SNAPSHOT_PATH.read_bytes()
    report.rows.append(report.rows[0])
    us.update(events=[dict(kind='news', text='舊聞', source='https://example.org/original',
                           published=(NOW.date() - timedelta(days=1)).isoformat())] * 2)
    with connect() as client:
        checks = client.get(BASE + '/checks').json()['checks']
    a, b = checks[USD], checks['YA:USD:QQQ']
    assert a['impact_estimate'] == pytest.approx(-6 * .12543)
    assert b['impact_estimate'] == pytest.approx(-6 * .2)
    assert (a['support10'], a['support20'], a['sma200']) == (100, 90, None)
    assert len([i for i in checks[TW]['items'] if i['kind'] == 'event']) == 1
    assert [i['state'] for i in a['items'] if i['kind'] == 'event'] == ['review']
    assert {i['id'] for i in a['items']}.isdisjoint(i['id'] for i in b['items'])
    assert assets.SNAPSHOT_PATH.read_bytes() == before


def test_unknown_account_never_triggers_and_legacy_editor_does_not_erase_rule(facts):
    stamp, *_ = facts
    with connect() as client:
        data = payload(stamp)
        data['plan']['exit_rule'] = 'low10'
        saved = client.put(BASE + '/plan', json=data).json()
        legacy = dict(payload(stamp), version=saved['version'])
        saved = client.put(BASE + '/plan', json=legacy).json()
        assert saved['plan']['exit_rule'] == 'low10'
        path = assets.SNAPSHOT_PATH.with_name('sheet-sync-status.json')
        checked = datetime.now(timezone.utc).isoformat()
        for status in ('not-json', json.dumps(dict(status='error', checked_at=checked))):
            path.write_text(status, encoding='utf-8')
            row = client.get(BASE + '/checks').json()['checks'][USD]
            assert (row['exit_status'], row['impact_estimate']) == ('unknown', None)
            assert row['level'] == 'unknown' and row['gaps']
            assert all(i['kind'] != 'exit' for i in row['items'])
        legacy['plan']['exit_rule'] = None
        assert client.put(BASE + '/plan', json=dict(legacy, version=saved['version'])).status_code == 200
        assert client.get(BASE + '/checks').json()['checks'][USD]['exit_status'] == 'unconfirmed'


@pytest.mark.parametrize('rebound', [95, 96])
def test_old_support_warning_persists_until_recovery_without_retriggering_exit(facts, rebound):
    stamp, us, *_ = facts
    with connect() as client:
        data = payload(stamp)
        data['plan']['exit_rule'] = 'low10'
        assert client.put(BASE + '/plan', json=data).status_code == 200
        # Yesterday broke 100. Today closed above yesterday's low but has not recovered 100.
        previous, current = us['bars'][-2:]
        us['bars'][-12] = Bar(us['bars'][-12].trade_date, 101, 102, 100, 101, 20000)
        us['bars'][-2] = Bar(previous.trade_date, 100, 101, 94, 95, 20000)
        us['bars'][-1] = Bar(current.trade_date, 95, 97, 94, rebound, 10000)
        row = client.get(BASE + '/checks').json()['checks'][USD]
        assert row['exit_status'] == 'clear'
        assert row['support10'] == 94
        assert any(i['state'] == 'ongoing' and i['title'] == '尚未回到 100'
                   and f'{previous.trade_date} 跌破當時的前 10 日低點 100' in i['detail'] for i in row['items'])
        us['bars'][-1] = Bar(current.trade_date, 98, 100, 97, 100, 20000)
        row = client.get(BASE + '/checks').json()['checks'][USD]
        assert row['support10'] == 94
        assert row['exit_status'] == 'clear'
        assert all(i['state'] != 'ongoing' for i in row['items'])


def test_exit_alert_is_new_again_after_the_rule_cleared_even_if_old_support_not_recovered(facts):
    stamp, us, *_ = facts
    with connect() as client:
        data = payload(stamp)
        data['plan']['exit_rule'] = 'low10'
        assert client.put(BASE + '/plan', json=data).status_code == 200
        dates = [bar.trade_date for bar in us['bars']]
        us['bars'][-12] = Bar(dates[-12], 101, 102, 100, 101, 20000)
        us['bars'][-3] = Bar(dates[-3], 101, 102, 94, 95, 20000)
        us['bars'][-2] = Bar(dates[-2], 95, 96, 95, 96, 20000)
        us['bars'][-1] = Bar(dates[-1], 96, 96, 90, 93, 20000)
        row = client.get(BASE + '/checks').json()['checks'][USD]
        assert row['exit_threshold'] == 94
        assert [i['state'] for i in row['items'] if i['kind'] == 'exit'] == ['new']


def test_corrupt_private_plan_cannot_suppress_price_checks_or_activate_an_exit(facts):
    path = assets.SNAPSHOT_PATH.with_name('holding-plans.json')
    path.write_text('not a plan', encoding='utf-8')
    with connect() as client:
        row = client.get(BASE + '/checks').json()['checks'][USD]
        assert row['exit_status'] == 'unknown'
        assert any('計畫' in gap for gap in row['gaps'])
        assert row['close'] == 95 and any(i['kind'] == 'price' for i in row['items'])
        assert client.post(HISTORY, json=HOLDING).status_code == 503
    assert path.read_text(encoding='utf-8') == 'not a plan'


def test_taiwan_exit_rule_does_not_span_gaps_and_works_when_us_feed_is_down(facts, monkeypatch):
    from backend.services.portfolio import holding_markets
    from backend.db.models.market_data import DailyPrice
    from backend.db.models.stock import Stock
    from sqlalchemy import select

    def unavailable(*args, **kwargs):
        raise OSError('private connector detail')

    stamp, *_ = facts
    monkeypatch.setattr(holding_markets.us_monitor, 'read_us_monitor', unavailable)
    monkeypatch.setattr(holding_markets, 'market_events', unavailable)
    with connect() as client:
        data = dict(payload(stamp), currency='TWD', symbol='2330', owner='YA')
        data['plan']['exit_rule'] = 'low10'
        assert client.put(BASE + '/plan', json=data).status_code == 200
        response = client.get(BASE + '/checks')
        rows = response.json()['checks']
        assert 'private connector detail' not in response.text
        assert rows[TW]['exit_status'] == 'triggered' and rows[TW]['gaps']
        assert rows[USD]['level'] == 'unknown' and rows[USD]['close'] is None
        with get_session_factory()() as db:
            bar = db.scalar(select(DailyPrice).join(Stock).where(
                Stock.code == '2330', DailyPrice.trade_date == NOW.date() - timedelta(days=3)))
            bar.trading_status = 'suspended'
            db.commit()
        row = client.get(BASE + '/checks').json()['checks'][TW]
        assert row['exit_status'] == 'unknown' and row['change_pct'] is None and row['support10'] is None
        assert row['close'] == 95


def test_checked_us_cache_is_read_only_and_expires_at_the_next_expected_close(workspace, monkeypatch):
    from backend.services.market.us_daily import NY
    from backend.services.market.us_sessions import sessions_through

    now = datetime(2026, 12, 30, 18, tzinfo=NY)
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: now.astimezone(NOW.tzinfo))
    only_us = example()
    for sheet in (2, 3):
        for row in only_us['valueRanges'][sheet]['values'][2:]:
            if len(row) > 1 and row[1] == 'TWD':
                row[4:] = [0, 0]
    stamp = assets.import_google(only_us)['snapshot']['imported_at']
    bars = [[day.isoformat(), 101, 103, 100, 102, 30000] for day in sessions_through(now.date(), 21)]
    bars[-1][3:5] = [90, 94]
    row = dict(name='ETF', kind='ETF', fetched_at=now.isoformat(), event_as_of=now.isoformat(),
               bars=bars, as_of=now.date().isoformat(), events=[])
    path = assets.SNAPSHOT_PATH.with_name('us-monitor.json')
    path.write_text(json.dumps(dict(version=1, stocks={'QQQ': row}, movers=[], checked_at=now.isoformat())),
                    encoding='utf-8')
    before = path.read_bytes()
    with connect() as client:
        plan = payload(stamp)
        plan['plan']['exit_rule'] = 'low20'
        assert client.put(BASE + '/plan', json=plan).status_code == 200
        check = client.get(BASE + '/checks').json()['checks'][USD]
        assert check['exit_status'] == 'triggered' and check['instrument_type'] == 'ETF'
        assert '成分股' in check['event_scope']
        now += timedelta(days=1)
        check = client.get(BASE + '/checks').json()['checks'][USD]
        assert check['exit_status'] == 'unknown' and check['close'] is None
        assert any(i['state'] == 'ongoing' for i in check['items'])
    assert path.read_bytes() == before
