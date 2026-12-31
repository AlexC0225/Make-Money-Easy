"""Verify the research desk, identical historical entry gates and frozen market data."""
from datetime import datetime, time, timedelta
import sqlite3

import pytest
from sqlalchemy import delete, update

from backend.db.models.market_data import DailyPrice
from backend.db.session import get_session_factory
from backend.services.evidence import research_archive
from backend.services.market import daily_data_readiness
from backend.services.market.trading_calendar_service import TradingCalendarServiceError
from backend.services.portfolio import personal_assets
from backend.services.selection import daily_opportunities, scenario_inputs, scenario_timing
from tests.accounts.test_local_mode import connect, workspace  # noqa: F401
from tests.market.test_market_coverage import DAYS, NOW, seed

BASE = '/api/v1/desk/breakout'
PATH = BASE + '/history?code=2330'
pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


@pytest.fixture
def market(workspace, monkeypatch, tmp_path):
    monkeypatch.setattr(research_archive, 'ARCHIVE_DIR', tmp_path / 'research')
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    with get_session_factory()() as db:
        sid = seed(db, '2330', DAYS[-48:])
        seed(db, '0050', DAYS[-48:])
        seed(db, '6488', DAYS[-25:], market='OTC')
        seed(db, '2317', DAYS[-19:])

        def set_bar(i, **values):
            db.execute(update(DailyPrice).where(DailyPrice.stock_id == sid,
                                               DailyPrice.trade_date == DAYS[i]).values(**values))

        set_bar(-22, open_price=100, high_price=101, low_price=99, close_price=100)
        set_bar(-8, open_price=100, high_price=103, close_price=102, volume=1800)
        set_bar(-7, open_price=102, high_price=104, close_price=103)
        set_bar(-6, low_price=96, close_price=97)
        set_bar(-5, open_price=94, low_price=93)
        set_bar(-1, open_price=101, high_price=110, close_price=109, volume=3000)
        db.commit()
        yield sid


def test_scenario_prices_and_results_can_be_replayed_after_an_upstream_correction(market):
    with connect() as client:
        response = client.get(PATH)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data['capital_source'] == 'standard' and data['report']['capital'] == 100_000
        assert data['prior'] is None
        assert len(data['periods']) == 2
        assert data['periods'][0]['end'] < data['periods'][1]['start']
        assert [row['slippage_bps'] for row in data['costs']] == [0, 10, 30]
        assert data['costs'][0]['total_return'] == data['report']['total_return']
        assert data['report']['closed_count'] == 1
        closed, pending = data['report']['trades']
        assert closed['signal_date'] == str(DAYS[-8])
        assert closed['buy_date'] == str(DAYS[-7]) and closed['sell_date'] == str(DAYS[-5])
        assert closed['quantity'] == 97 and closed['pnl'] < 0
        assert data['report']['market_groups'] == [dict(label='0050 持平或下跌', closed_count=1,
                                                      mean_return=closed['return_rate'], worst_return=closed['return_rate'])]
        assert pending['status'] == 'pending' and pending['floor'] == 104
        assert pending['ceiling'] == 110.09
        assert client.get(PATH).json()['prior'] is None
        with get_session_factory()() as db:
            db.execute(update(DailyPrice).where(DailyPrice.stock_id == market,
                                                DailyPrice.trade_date == DAYS[-7])
                       .values(open_price=104))
            db.commit()
        changed = client.get(PATH).json()
        assert changed['report']['trades'][0]['reason_code'] == 'above_ceiling'
        assert changed['prior']['data_version'] == data['data_version'] != changed['data_version']
        frozen = '&data_version=' + data['data_version']
        assert client.get(PATH + frozen).json()['report'] == data['report']
        assert client.get(PATH + '&years=1' + frozen).status_code == 409
        assert client.get(BASE + '/history?code=6488' + frozen).status_code == 409
        with sqlite3.connect(scenario_inputs._path()) as store:
            store.execute('UPDATE tapes SET payload=?', (b'corrupt',))
        assert client.get(PATH + frozen).status_code == 409


def test_scenarios_share_public_prices_not_account_data_and_need_no_optional_setup(market, monkeypatch):
    snap = dict(imported_at=NOW.isoformat(), sheet_modified_at=None,
                summaries={'CCC': dict(cash=dict(TWD=147000)), 'YA': dict(cash=dict(TWD=20000))})
    monkeypatch.setattr(personal_assets, 'read_assets', lambda: dict(snapshot=snap, stale=False))
    with connect() as client:
        versions = set()
        for owner, expected in [('CCC', 147000), ('YA', 20000), ('both', 167000)]:
            data = client.get(PATH + '&owner=' + owner).json()
            assert data['owner'] == owner and data['capital_source'] == 'account'
            assert data['report']['capital'] == expected
            versions.add(data['data_version'])
        assert len(versions) == 1
        monkeypatch.setattr(personal_assets, 'read_assets', lambda: dict(snapshot=snap, stale=True))
        assert client.get(PATH).json()['capital_source'] == 'standard'
        assert client.get(PATH + '&years=2').status_code == 422
        assert client.get(BASE + '/history?code=2317').status_code == 409
        assert client.get(BASE + '/history?code=MSFT').status_code == 422
        assert client.get(BASE + '/history?code=6488').json()['market'] == 'OTC'
        assert client.get(BASE + '/forward').json()['total'] == 0
        assert client.get('/api/v1/desk/decisions').json()['rows'] == []
    with connect(peer='192.0.2.1') as remote:
        assert remote.get(PATH).status_code in (401, 403)
        assert remote.get(BASE + '/forward').status_code in (401, 403)


def test_missing_source_or_price_does_not_fabricate_a_delayed_trade(market, monkeypatch):
    with get_session_factory()() as db:
        db.execute(delete(DailyPrice).where(DailyPrice.stock_id == market, DailyPrice.trade_date == DAYS[-7]))
        db.commit()

    def outage(*args):
        raise TradingCalendarServiceError('offline')

    monkeypatch.setattr(scenario_timing.TradingCalendarService, 'is_trading_day', outage)
    with connect() as client:
        data = client.get(PATH).json()
        assert data['report']['trades'][0]['reason_code'] == 'missing_open'
        assert data['report']['missing_days'] == 1
        assert any('交易日曆' in warning for warning in data['warnings'])
        monkeypatch.setattr(scenario_inputs, '_store', lambda *args: (_ for _ in ()).throw(OSError()))
        assert any('無法保存' in w for w in client.get(PATH).json()['warnings'])


def test_next_open_expiry_and_decision_revision_are_enforced_on_the_desk(market, monkeypatch):
    monkeypatch.setattr(daily_opportunities, '_events', lambda now: ({}, {}))
    with get_session_factory()() as db:
        def get_idea(now):
            rows, _ = daily_opportunities._taiwan(db, now)
            return next(row for row in rows if row['code'] == '2330')

        first = get_idea(NOW)
        next_day = NOW.date() + timedelta(days=1)
        assert first['scenario']['entry_date'] == str(next_day)
        assert first['scenario']['entry_status'] == 'upcoming'
        opened = get_idea(datetime.combine(next_day, time(9), NOW.tzinfo))
        assert opened['scenario']['entry_status'] == 'elapsed'
        assert opened['revision'] != first['revision']
        monkeypatch.setattr(scenario_timing, 'next_session', lambda day: None)
        assert get_idea(NOW)['scenario']['entry_status'] == 'unknown'
