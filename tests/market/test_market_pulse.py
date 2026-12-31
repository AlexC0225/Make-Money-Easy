from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
import twstock

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from backend.services.market import daily_panel, market_pulse as pulse, us_monitor
from backend.services.market.trading_calendar_service import TradingCalendarServiceError
from backend.services.market.us_daily import Bar
from backend.services.market.us_sessions import expected_close, sessions_through
from tests.accounts.test_local_mode import connect, workspace


NOW = datetime(2026, 12, 30, 19, tzinfo=ZoneInfo('Asia/Taipei'))
DAYS = [d for i in reversed(range(35)) if (d := NOW.date() - timedelta(days=i)).weekday() < 5][-21:]


@pytest.fixture
def db(raw_client):
    with get_session_factory()() as session:
        yield session


def _seed(db, monkeypatch, code, close, volume=1000, *, kind='股票', venue='上市', market='TSEC',
          industry='半導體', days=DAYS, unconfirmed=False):
    monkeypatch.setitem(twstock.codes, code, SimpleNamespace(type=kind, market=venue))
    stock = Stock(code=code, name='股票 ' + code, industry=industry, market=market)
    db.add(stock)
    db.flush()
    for day in days:
        current = day == DAYS[-1]
        price = close if current else 100
        stamp = datetime.combine(day, NOW.timetz()).astimezone(timezone.utc)
        db.add(DailyPrice(stock_id=stock.id, trade_date=day, open_price=price,
                          high_price=max(101, price), low_price=min(99, price), close_price=price,
                          volume=volume if current else 1000, turnover=1_000_000,
                          source_fetched_at=None if current and unconfirmed else stamp))
    db.flush()


def test_comparable_taiwan_universe_volume_breakout_counts_and_industry_leaders(db, monkeypatch):
    _seed(db, monkeypatch, '1000', 102, 1500)
    _seed(db, monkeypatch, '1001', 108, 1400)
    _seed(db, monkeypatch, '1002', 101, 2000)
    _seed(db, monkeypatch, '1003', 100)
    _seed(db, monkeypatch, '1004', 97, venue='上櫃', market='OTC', industry='化工')
    _seed(db, monkeypatch, '0050', 110, 3000, kind='ETF')
    _seed(db, monkeypatch, '9999', 111, 3000, venue='上櫃')
    data = pulse.market_pulse(db, NOW)
    assert data['expected'] == data['as_of'] == DAYS[-1].isoformat()
    assert data['previous'] == DAYS[-2].isoformat()
    assert data['total'] == data['compared'] == data['history_count'] == 5
    assert data['coverage'] == 1 and data['turnover'] == 5_000_000
    assert [data[k] for k in ('up', 'flat', 'down')] == [3, 1, 1]
    assert [data[k] for k in ('volume_count', 'breakout_count', 'both_count')] == [2, 2, 1]
    assert not data['issue'] and data['us']['issue']
    assert len(data['sources']) == 2 and not data['missing_dates']
    sectors = data['industries']
    assert [s['industry'] for s in sectors] == ['半導體', '化工']
    assert sectors[0]['median_return'] == pytest.approx(.015)
    assert [s['code'] for s in sectors[0]['leaders']] == ['1001', '1000', '1002']
    assert sectors[0]['leaders'][1]['volume_ratio'] == 1.5
    assert sectors[0]['leaders'][2]['breakout'] is False
    early = pulse.market_pulse(db, NOW.replace(hour=17))
    assert early['as_of'] == DAYS[-2].isoformat()
    assert early['flat'] == 5 and early['volume_count'] is None


def test_partial_history_and_unconfirmed_close_are_explained_not_filled(db, monkeypatch):
    _seed(db, monkeypatch, '1000', 103, 2000, days=DAYS[:-5] + DAYS[-4:])
    _seed(db, monkeypatch, '1001', 112, 2000, unconfirmed=True)
    _seed(db, monkeypatch, '1002', 118, 2000, days=DAYS[:-2] + DAYS[-1:])
    data = pulse.market_pulse(db, NOW)
    assert data['total'] == 3 and data['compared'] == 1 and data['priced'] == 2
    assert data['up'] == 1 and data['coverage'] == pytest.approx(1 / 3)
    assert data['history_count'] == 0 and data['issue']
    assert all(data[k] is None for k in ('breakout_count', 'volume_count', 'both_count'))
    assert data['industries'][0]['leaders'][0]['volume_ratio'] is None
    assert data['missing_dates'] == []
    assert data['gaps'] == [dict(date=DAYS[i].isoformat(), missing=1) for i in (-5, -2, -1)]


def test_entire_session_missing_never_compares_to_two_days_ago(db, monkeypatch):
    _seed(db, monkeypatch, '1000', 105, 2000, days=DAYS[:-2] + DAYS[-1:])
    data = pulse.market_pulse(db, NOW)
    assert data['missing_dates'] == [DAYS[-2].isoformat()]
    assert data['compared'] == 0 and data['up'] is None and data['down'] is None
    assert data['issue'] and not data['industries']


def test_stale_market_returns_only_prior_date_and_missing_session(db, monkeypatch):
    _seed(db, monkeypatch, '1000', 105, 2000, days=DAYS[:-1])
    data = pulse.market_pulse(db, NOW)
    assert data['missing_dates'] == [DAYS[-1].isoformat()]
    assert data['expected'] == DAYS[-1].isoformat() and data['as_of'] == DAYS[-2].isoformat()
    assert data['compared'] == 0 and data['up'] is None and data['turnover'] is None
    assert data['issue'] and not data['industries']


def test_us_only_uses_public_movers_and_survives_unavailable_tw_calendar(db, monkeypatch):
    _seed(db, monkeypatch, '1000', 110)

    def unavailable(*args):
        raise TradingCalendarServiceError

    def stock(code, ratio, count=21):
        days = sessions_through(expected_close(NOW), count)
        bars = [Bar(day, 100, 110, 95, 103, int(1000 * ratio) if day == days[-1] else 1000)
                for day in days]
        return dict(name=code, bars=bars, as_of=days[-1].isoformat())

    data = dict(expected_date=expected_close(NOW).isoformat(), movers=['AA', 'BB', 'CC', 'DD'],
                movers_sources=['https://finance.yahoo.com/markets/stocks/gainers/'], movers_issue=None,
                stocks={'AA': stock('AA', 1.2), 'BB': stock('BB', 1.8), 'CC': stock('CC', 4, 2),
                        'SECRET': stock('SECRET', 5), 'DD': dict(name='DD', issue='缺日', bars=[])})
    monkeypatch.setattr(daily_panel, 'sessions', unavailable)
    monkeypatch.setattr(us_monitor, 'read_us_monitor', lambda **kwargs: data)
    report = pulse.market_pulse(db, NOW)
    assert report['issue'] and not report['industries']
    us = report['us']
    assert us['compared'] == 3 and us['total'] == 4 and us['issue']
    assert [s['code'] for s in us['leaders']] == ['BB', 'AA', 'CC']
    assert us['leaders'][-1]['volume_ratio'] is None
    assert 'SECRET' not in repr(report)
    assert us['sources'] == data['movers_sources'] and us['as_of'] == data['expected_date']


@pytest.mark.parametrize('failure', [OSError, ValueError])
def test_us_reader_failure_keeps_tw_summary_available(workspace, monkeypatch, failure):
    with get_session_factory()() as db:
        _seed(db, monkeypatch, '1000', 107, 1900)
        db.commit()

    def unavailable(*, now, movers_only):
        assert movers_only
        raise failure('sensitive storage path')

    monkeypatch.setattr(us_monitor, 'read_us_monitor', unavailable)
    monkeypatch.setattr(pulse.daily_data_readiness, 'market_now', lambda: NOW)
    with connect() as client:
        response = client.get('/api/v1/desk/pulse')
    assert response.status_code == 200
    report = response.json()
    assert report['up'] == 1 and report['both_count'] == 1 and not report['issue']
    assert report['us']['issue'] and report['us']['leaders'] == []
    assert report['us']['as_of'] is None and report['us']['fetched_at'] is None
    assert 'sensitive' not in repr(report)
