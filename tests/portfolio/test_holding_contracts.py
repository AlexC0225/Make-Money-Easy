"""Account-specific checks on the five-sheet workbook and exact threshold boundaries."""
from datetime import datetime, timedelta, timezone
import json

import pytest
from sqlalchemy import select

from backend.db.models.market_data import DailyPrice
from backend.db.models.order import Order
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from backend.services.market.us_daily import Bar
from backend.services.portfolio import personal_assets as assets
from backend.services.portfolio.holding_checks import _check
from backend.services.portfolio.holding_markets import Evidence
from tests.accounts.test_local_mode import connect, workspace
from tests.market.test_market_coverage import DAYS, NOW
from tests.portfolio.test_holding_checks import BASE, HISTORY, facts
from tests.portfolio.test_holding_plans import PLAN, INSIGHTS, payload
from tests.portfolio.test_workbook_contracts import five_sheets


@pytest.mark.parametrize('weight', [0.20, 0.1999])
@pytest.mark.parametrize('close,impact,alert', [(95, -6.25, True), (105, 6.25, True), (95.01, -6.2375, False)])
def test_daily_change_allocation_and_native_impact(weight, close, impact, alert):
    bars = [Bar(day, 100, 106, 94, 100, 1000) for day in DAYS[-21:-1]]
    bars.append(Bar(DAYS[-1], 100, 106, 94, close, 1000))
    row = _check('CCC', {'total_twd': 20000}, dict(symbol='AAPL', currency='USD', shares=1.25, weight=weight),
                 {}, Evidence('fixture', bars=bars), NOW.isoformat(), None, NOW.date().isoformat())
    kinds = [item['kind'] for item in row['items']]
    assert row['impact_estimate'] == impact and row['currency'] == 'USD'
    assert row['change_pct'] == pytest.approx((close - 100) / 100)
    assert ('price' in kinds) is alert
    assert ('allocation' in kinds) is (weight == 0.2)


def test_sma_requires_all_closes_and_support_does_not_bridge_a_missing_day():
    bars = [Bar(day, 100, 101, 99, 100, 1000) for day in DAYS[-200:-1]]
    bars.append(Bar(DAYS[-1], 100, 101, 89, 90, 1000))

    def check(count, rule):
        return _check('CCC', {'total_twd': 21200}, dict(symbol='0050', currency='TWD', shares=100, weight=.2358),
                      {'plan': {'exit_rule': rule}}, Evidence('fixture', bars=bars[-count:]),
                      NOW.isoformat(), None, NOW.date().isoformat())

    row = check(200, 'sma200')
    assert row['exit_status'] == 'triggered' and row['sma200'] == 99.95
    row = check(199, 'sma200')
    assert row['exit_status'] == 'unknown' and row['sma200'] is None
    row = check(1, 'low10')
    assert row['exit_status'] == 'unknown' and row['support10'] is row['change_pct'] is None


def test_plan_conflicts_and_reopened_holding_keep_independent_history(workspace):
    data = five_sheets()
    holding = dict(owner='CCC', currency='USD', symbol='AAPL')
    request = dict(payload(assets.import_google(data)['snapshot']['imported_at']), **holding)
    with connect() as client:
        first = client.put(PLAN, json=request)
        assert first.status_code == 200
        other = dict(request, plan={**request['plan'], 'thesis': 'other tab'})
        assert client.put(PLAN, json=other).status_code == 409
        data['modified_time'] = datetime.now(timezone.utc).isoformat()
        stamp = assets.import_google(data)['snapshot']['imported_at']
        assert stamp != request['imported_at']
        assert client.put(PLAN, json=dict(other, version=first.json()['version'])).status_code == 409
        assert client.get(INSIGHTS).json()['insights']['CCC:USD:AAPL']['plan']['thesis'] == request['plan']['thesis']
        request.update(imported_at=stamp, version=first.json()['version'])
        request['plan']['exit_rule'] = 'low10'
        second = client.put(PLAN, json=request)
        assert second.status_code == 200
        for quantity in (0, 1.25):
            data['valueRanges'][2]['values'][4][4:] = [quantity, quantity * 100]
            assets.import_google(data)
        assert 'plan' not in client.get(INSIGHTS).json()['insights']['CCC:USD:AAPL']
        response = client.post(HISTORY, json=holding)
        assert not response.request.url.query
        assert response.json()['versions'] == [second.json(), first.json()]
        assert client.post(HISTORY, json=dict(holding, owner='YA')).json()['versions'] == []


def _update_close(close):
    with get_session_factory()() as db:
        rows = list(db.scalars(select(DailyPrice).join(Stock).where(Stock.code == '0050')
                               .order_by(DailyPrice.trade_date)))
        for bar in rows[-21:-1]:
            bar.low_price = 100
        rows[-21].low_price = 90
        rows[-1].low_price, rows[-1].close_price = 94, close
        db.commit()


def _plan(stamp, owner='CCC', **kwargs):
    return dict(payload(stamp), currency='TWD', owner=owner, symbol='0050',
                plan=dict(reasons=[], thesis='note', review='', invalidation='', response=None, **kwargs))


def test_omission_cancellation_and_per_owner_low_threshold(facts):
    stamp = assets.import_google(five_sheets())['snapshot']['imported_at']
    _update_close(95)
    with connect() as client:
        request = _plan(stamp)
        with get_session_factory()() as db:
            assert db.scalar(select(Order)) is None
        for patch, expected in [({}, None), ({'exit_rule': 'low10'}, 'low10'), ({}, 'low10'), ({'exit_rule': None}, None)]:
            request['plan'] = _plan(stamp, **patch)['plan']
            saved = client.put(PLAN, json=request)
            assert saved.status_code == 200
            request['version'] = saved.json()['version']
            assert saved.json()['plan'].get('exit_rule') == expected
            checks = client.get(BASE + '/checks').json()['checks']
            assert checks['CCC:TWD:0050']['exit_status'] == ('triggered' if expected else 'unconfirmed')
            assert checks['YA:TWD:0050']['exit_status'] == 'unconfirmed'
        request['plan']['exit_rule'] = 'low10'
        assert client.put(PLAN, json=request).status_code == 200
        assert client.put(PLAN, json=_plan(stamp, 'YA', exit_rule='low20')).status_code == 200
        for close, expected in [(95, 'triggered'), (100, 'clear')]:
            _update_close(close)
            checks = client.get(BASE + '/checks').json()['checks']
            for owner, status in [('CCC', expected), ('YA', 'clear')]:
                row = checks[f'{owner}:TWD:0050']
                assert (row['support10'], row['support20'], row['exit_status']) == (100, 90, status)
        with get_session_factory()() as db:
            assert db.scalar(select(Order)) is None


def test_stale_cutoff_and_unreliable_sync_disable_exit_and_impact(facts, monkeypatch):
    now = datetime.fromisoformat(facts[0]) + timedelta(days=3)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    monkeypatch.setattr(assets, 'datetime', Clock)
    data = five_sheets()
    data['modified_time'] = (now - timedelta(hours=48)).isoformat()
    stamp = assets.import_google(data)['snapshot']['imported_at']
    _update_close(95)
    path = assets.SNAPSHOT_PATH.with_name('sheet-sync-status.json')
    with connect() as client:
        def check():
            return client.get(BASE + '/checks').json()['checks']['CCC:TWD:0050']

        def paused():
            row = check()
            assert row['exit_status'] == 'unknown' and row['impact_estimate'] is None
            assert row['gaps'] and all(item['kind'] != 'exit' for item in row['items'])

        assert client.put(PLAN, json=_plan(stamp, exit_rule='low10')).status_code == 200
        assert check()['exit_status'] == 'triggered'
        now += timedelta(seconds=1)
        paused()
        data['modified_time'] = now.isoformat()
        assets.import_google(data)
        assert check()['exit_status'] == 'triggered'
        baseline = assets.SNAPSHOT_PATH.read_bytes()
        now += timedelta(seconds=1)
        for body in [json.dumps(dict(status='error', checked_at=now.isoformat())), 'invalid-json']:
            path.write_text(body, encoding='utf-8')
            paused()
            assert assets.SNAPSHOT_PATH.read_bytes() == baseline
