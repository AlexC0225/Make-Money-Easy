"""Import boundaries and read-only market views using deterministic offline sources."""
from datetime import date, timedelta

import pytest
from sqlalchemy import delete, select, update
import twstock

from backend.config import get_settings
from backend.db.models.market_data import DailyPrice
from backend.db.models.market_report import MarketReportDay
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from backend.services.market import daily_data_readiness, market_transfers, us_monitor
from backend.services.market.listed_history import ListedHistoryService
from backend.services.market.tpex_daily import parse_tpex_daily
from backend.services.market.twstock_client import TwStockClient
from tests.accounts.test_local_mode import connect, workspace
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_listed_history import market
from tests.market.test_market_coverage import DAYS, CHANNEL, db, read, seed
from tests.market.test_market_pulse import DAYS as PULSE_DAYS, NOW, _seed
from tests.market.test_minute_capabilities import serve_synthetic_minutes
from tests.market.test_minute_history import configured_sample
from tests.market.test_quote_freshness import quote_source
from tests.market.test_tpex_daily import CODES, DAY, payload
from tests.portfolio.test_member_portfolio import second_member


def test_report_accepts_ninety_of_one_hundred_and_retries_only_failed_day(market, monkeypatch):
    first, last = date(2025, 10, 9), date(2025, 10, 10)
    codes = [str(i) for i in range(1000, 1100)]
    template = twstock.codes['2330']
    monkeypatch.setattr(twstock, 'codes', {code: template._replace(code=code) for code in codes})

    def truncate(count):
        def partial(report):
            del report['tables'][0]['data'][count:]
        return partial

    market['fail']['20251009'] = truncate(89)
    market['fail']['20251010'] = truncate(90)
    with get_session_factory()() as session:
        service = ListedHistoryService(session, TwStockClient())
        run = service.sync_batch(first, last, limit=2)
        assert run.status == 'partial' and run.synced_rows == 90
        assert run.failed_codes == ['2025-10-09']
        assert session.query(DailyPrice).filter_by(trade_date=first).count() == 0
        assert session.query(DailyPrice).filter_by(trade_date=last).count() == 90
        assert session.get(MarketReportDay, last).unavailable_codes == codes[-10:]
        market['now'] += timedelta(minutes=16)
        market['fail'].clear()
        retry = service.sync_batch(first, last, limit=2)
        assert retry.synced_rows == 100
        assert market['reports'] == ['20251010', '20251009', '20251009']
        assert session.query(DailyPrice).filter_by(trade_date=first).count() == 100
        assert session.query(DailyPrice).filter_by(trade_date=last).count() == 90


def test_otc_report_retains_units_and_previous_close_on_incomplete_or_wrong_day(client, payload, monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), 'job_log_dir', str(tmp_path / 'logs'))
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    monkeypatch.setattr(market_transfers, 'listing_dates', lambda *args: {})
    provider = TwStockClient()
    monkeypatch.setattr(provider, 'list_stock_universe', lambda: [
        dict(code=code, name=code, market='OTC') for code in CODES])
    monkeypatch.setattr(provider, 'get_otc_market_report', lambda day, codes: parse_tpex_daily(payload, day, codes))
    actual, missing = payload['tables'][0]['data'][:2]
    actual[8:10] = ['12,345', '1,234,500']
    missing[2:11] = ['---'] * 5 + ['26.95', '0', '0', '0']
    with get_session_factory()() as session:
        stock = Stock(code='1240', name='1240', market='OTC')
        session.add(stock)
        session.flush()
        session.add(DailyPrice(stock_id=stock.id, trade_date=DAY, close_price=99))
        session.commit()
        service = ListedHistoryService(session, provider, market='OTC')
        run = service.sync_close(DAY)
        assert run.synced_rows == 1
        bars = {code: bar for code, bar in session.execute(select(Stock.code, DailyPrice).join(DailyPrice))}
        assert (bars['00679B'].volume, bars['00679B'].turnover) == (12345, 1234500)
        assert bars['1240'].close_price == 99
        earlier = DAY - timedelta(days=1)
        invalid = service.sync_close(earlier)
        assert invalid.failed_codes == [earlier.isoformat()]
        assert session.query(DailyPrice).filter_by(trade_date=earlier).count() == 0


def test_minute_preflight_unconfigured_then_third_sample_has_one_gap(client, monkeypatch):
    endpoint = '/api/v1/minute-data/preflights'
    body = dict(codes=['2330', '6488'], dates=['2025-10-08', '2025-10-09'])
    calls = []

    def fetch(code, day):
        calls.append((code, day))
        data = sample(code, day)
        if len(calls) == 3:
            data['data'].pop(1)
        return data

    serve_synthetic_minutes(monkeypatch, fetch)
    assert client.post(endpoint, json=body).json()['status'] == 'not_configured'
    assert not calls
    sample = configured_sample(monkeypatch)
    serve_synthetic_minutes(monkeypatch, fetch)
    report = client.post(endpoint, json=body).json()
    assert len(calls) == 4 and report['status'] == 'insufficient_data'
    assert 'synthetic-minute-key' not in str(report)
    quality = [item['quality'] for item in report['observations']]
    assert [q['bar_count'] for q in quality] == [270, 270, 269, 270]
    assert quality[2]['gaps'][0]['missing_labels'] == 1
    with second_member(client)[0] as member:
        assert member.get(endpoint + '/' + str(report['id'])).json() == report
        assert member.post(endpoint, json=body).status_code == 403
    assert len(calls) == 4


def test_tw_pulse_ignores_account_filters_and_recovers_despite_us_outage(workspace, monkeypatch):
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)

    def unavailable(**kwargs):
        raise OSError('simulated outage')

    monkeypatch.setattr(us_monitor, 'read_us_monitor', unavailable)
    with get_session_factory()() as session:
        for code, close in zip(['1000', '1001', '1002', '1003'], [102, 108, 101, 100]):
            _seed(session, monkeypatch, code, close)
        _seed(session, monkeypatch, '1004', 97, venue='上櫃', market='OTC', industry='化工')
        _seed(session, monkeypatch, '0050', 110, kind='ETF')
        day = PULSE_DAYS[-2]
        saved = [dict(row) for row in session.execute(select(DailyPrice.__table__).where(
            DailyPrice.trade_date == day)).mappings()]
        session.execute(delete(DailyPrice).where(DailyPrice.trade_date == day))
        session.commit()
        with connect() as client:
            endpoint = '/api/v1/desk/pulse'
            gap = client.get(endpoint).json()
            assert gap['missing_dates'] == [day.isoformat()] and not gap['compared']
            assert gap['up'] is gap['down'] is None
            session.execute(DailyPrice.__table__.insert(), saved)
            session.commit()
            data = client.get(endpoint + '?owner=CCC').json()
            assert client.get(endpoint + '?owner=YA').json() == data
            assert data['us']['issue'] and not data['missing_dates']
            assert (data['total'], data['compared'], data['turnover']) == (5, 5, 5_000_000)
            assert [data[k] for k in ('up', 'flat', 'down')] == [3, 1, 1]
            assert data['industries'][0]['median_return'] == pytest.approx(.015)


def test_listing_and_turnover_do_not_limit_individual_research(db, client):
    seed(db, '2330', DAYS[-21:], last=103)
    sid = seed(db, '2317', DAYS[-21:], last=103)
    seed(db, '0050', DAYS[-21:], last=103)
    seed(db, '6488', DAYS[-21:], last=103, market='OTC')
    for turnover, expected in [(99_999_999, {'2330'}), (100_000_000, {'2330', '2317'})]:
        db.execute(update(DailyPrice).where(DailyPrice.stock_id == sid,
                                           DailyPrice.trade_date == DAYS[-20]).values(turnover=turnover))
        db.commit()
        data, stocks = read(client)
        assert data['strategy_counts'][CHANNEL] == 4
        assert set(code for code, row in stocks.items() if row['selection_eligible']) == expected
        assert set(code for code, row in stocks.items() if CHANNEL in row['ranks']) == expected
        assert CHANNEL in stocks['2317']['strategies']


@pytest.mark.parametrize('timestamp', ['normal', 'unknown', 'future'])
def test_cached_quote_exact_freshness_boundary(client, market_clock, quote_source, monkeypatch, timestamp):
    stamp = market_clock['now'].replace(hour=9)
    market_clock['now'] = stamp
    monkeypatch.setattr('backend.services.market.twstock_client.monotonic', lambda: 1000)
    source = quote_source['payload']
    if timestamp == 'unknown':
        del source['timestamp']
    else:
        source['timestamp'] = (stamp + timedelta(seconds=122 if timestamp == 'future' else 0)).timestamp()
    endpoint = '/api/v1/stocks/2330/quote'
    first = client.get(endpoint).json()
    for age in (120, 121):
        market_clock['now'] = stamp + timedelta(seconds=age)
        cached = client.get(endpoint).json()
        assert cached['observed_at'] == first['observed_at'] and cached['price_as_of'] == first['price_as_of']
        assert cached['executable'] is (timestamp == 'normal' and age == 120)
