"""Independent Taiwan observations, using only disposable local market and archive data."""
from contextlib import closing
from datetime import datetime, time, timedelta
import json
import sqlite3

import pytest
from sqlalchemy import delete, update

from backend.config import get_settings
from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from backend.jobs.scheduler import build_scheduler
from backend.services.evidence import research_archive
from backend.services.selection import forward_tracking as forward
from tests.accounts.test_local_mode import connect, workspace  # noqa: F401
from tests.market.test_market_coverage import DAYS, seed

SIGNAL, BUY, EXIT, SELL = DAYS[-4:]


def at(day, hour=22):
    return datetime.combine(day, time(hour), forward.TAIPEI)


@pytest.fixture
def market(workspace, monkeypatch, tmp_path):
    monkeypatch.setattr(research_archive, 'ARCHIVE_DIR', tmp_path / 'archive')
    with get_session_factory()() as db:
        yield db


def prices(db, code='2330', opening=104):
    stock_id = seed(db, code, DAYS[-24:])
    db.execute(update(DailyPrice).where(DailyPrice.stock_id == stock_id)
               .values(open_price=100, close_price=100, high_price=101, low_price=99))
    for day, start, end, volume in [(SIGNAL, 100, 104, 2000), (BUY, opening, 105, 1000),
                                    (EXIT, 95, 91, 1000), (SELL, 92, 94, 1000)]:
        db.execute(update(DailyPrice).where(DailyPrice.stock_id == stock_id, DailyPrice.trade_date == day)
                   .values(open_price=start, close_price=end, high_price=max(start, end) + 1,
                           low_price=min(start, end) - 1, volume=volume))
    db.commit()
    return stock_id


def one(code='2330'):
    report = forward.forward_report(code)
    row, = report['rows']
    assert report['counts'] == {row['status']: 1}
    return row


def test_unwatched_entries_freeze_evidence_costs_and_universe(market, monkeypatch):
    assert forward.forward_report()['total'] == 0
    assert not research_archive.ARCHIVE_DIR.exists()
    stock_id = prices(market)
    prices(market, '2317', opening=107)
    seed(market, '2454', [])
    market.commit()
    forward.refresh(market, at(SIGNAL))
    assert forward.forward_report(limit=1)['total'] == 2
    first = one()
    assert first['status'] == 'pending' and first['planned_entry'] == BUY.isoformat()
    assert first['first_seen'] == at(SIGNAL).isoformat() and first['ratio'] == 2
    assert first['version'] == forward.breakout.VERSION
    old_rate = get_settings().default_fee_rate
    monkeypatch.setattr(get_settings(), 'default_fee_rate', .1)
    market.execute(update(DailyPrice).where(DailyPrice.trade_date == SIGNAL).values(volume=1))
    market.execute(update(Stock).where(Stock.id == stock_id).values(is_active=False))
    market.commit()
    forward.refresh(market, at(SIGNAL, 23))
    assert one() == first
    forward.refresh(market, at(BUY))
    assert one('2317')['reason_code'] == 'above_ceiling'
    bought = one()
    assert bought['status'] == 'open' and bought['quantity'] == 96
    assert bought['buy_fee'] == int(bought['quantity'] * bought['buy_price'] * old_rate)
    market.execute(update(DailyPrice).where(DailyPrice.trade_date == BUY).values(open_price=102))
    market.commit()
    forward.refresh(market, at(EXIT))
    assert one()['status'] == 'exit_pending' and one()['buy_price'] == 104
    forward.refresh(market, at(SELL))
    closed = one()
    assert closed['status'] == 'closed' and closed['sell_price'] == 92
    assert closed['pnl'] == (92 - 104) * 96 - closed['buy_fee'] - closed['sell_fee'] - closed['tax']
    market.execute(update(DailyPrice).where(DailyPrice.trade_date == SELL).values(open_price=94))
    market.commit()
    forward.refresh(market, at(SELL, 23))
    assert one() == closed
    with closing(sqlite3.connect(research_archive.ARCHIVE_DIR / 'forward.sqlite3')) as storage:
        rows = dict(storage.execute('SELECT code, bar FROM universe WHERE day=?', (SIGNAL.isoformat(),)))
        assert rows['2454'] is None and json.loads(rows['2330'])[4] == 2000
        assert len(rows) == 3


def test_missed_open_cannot_be_retroactively_bought(market):
    prices(market)
    forward.refresh(market, at(BUY, 9))
    assert one()['reason_code'] == 'late_signal'
    forward.refresh(market, at(BUY))
    assert one()['buy_date'] is None and one()['status'] == 'skipped'


def test_missing_amount_still_checks_price_exit_but_cannot_create_a_signal(market):
    prices(market)
    stock_id = prices(market, '2317')
    market.execute(update(DailyPrice).where(DailyPrice.stock_id == stock_id, DailyPrice.trade_date == SIGNAL)
                   .values(turnover=None))
    market.execute(update(DailyPrice).where(DailyPrice.trade_date >= BUY).values(turnover=None))
    market.commit()
    forward.refresh(market, at(SIGNAL))
    assert forward.forward_report()['total'] == 1
    forward.refresh(market, at(BUY))
    assert one()['status'] == 'open'
    forward.refresh(market, at(EXIT))
    assert one()['status'] == 'exit_pending'
    forward.refresh(market, at(SELL))
    assert one()['status'] == 'closed' and one()['unchecked_days'] == 0


def test_missing_day_is_not_a_delayed_order_and_revisions_do_not_fill_it(market):
    stock_id = prices(market)
    seed(market, '2317', DAYS[-24:])
    market.execute(delete(DailyPrice).where(DailyPrice.stock_id == stock_id, DailyPrice.trade_date == BUY))
    market.commit()
    forward.refresh(market, at(SIGNAL))
    forward.refresh(market, at(BUY, 18))
    assert one()['status'] == 'pending' and forward.forward_report()['issue']
    forward.refresh(market, at(BUY))
    assert one()['reason_code'] == 'missing_open'
    forward.refresh(market, at(EXIT))
    assert one()['status'] == 'skipped' and one()['entry_check_date'] == BUY.isoformat()


def test_resume_does_not_backdate_a_new_exit_after_the_next_open(market):
    prices(market)
    forward.refresh(market, at(SIGNAL))
    forward.refresh(market, at(SELL))
    row = one()
    assert row['buy_date'] == BUY.isoformat() and row['sell_date'] is None
    assert row['exit_misses'][0]['date'] == SELL.isoformat()


def test_outage_preserves_observations_and_shared_service_has_no_job(market, monkeypatch):
    prices(market)
    job = build_scheduler().get_job('track-taiwan-breakouts')
    assert job and job.trigger.interval == timedelta(minutes=30)
    forward.refresh(market, at(SIGNAL))
    previous = one()
    market.execute(delete(DailyPrice))
    market.commit()
    forward.refresh(market, at(BUY))
    assert forward.forward_report()['issue'] and one() == previous
    monkeypatch.setattr(get_settings(), 'shared_deployment', True)
    assert build_scheduler().get_job('track-taiwan-breakouts') is None


def test_performance_uses_all_qualified_matches_not_only_the_visible_page(market):
    day = SIGNAL.isoformat()
    stamp = at(SIGNAL).isoformat()
    evidence = dict(history=[[day, stamp, None]])
    rows = []
    for index in range(106):
        result = dict(signal_date=day, code=str(2000 + index), name='測試股份',
                      first_seen=stamp, version=forward.breakout.VERSION, status='closed',
                      unchecked_days=0, volume_conflicts=0, return_rate=.15)
        if index == 100:
            result.update(return_rate=-.25)
        if index == 101:
            result.update(unchecked_days=1, return_rate=-.99)
        if index == 102:
            result.update(volume_conflicts=1)
        if index == 103:
            result.update(version='other')
        if index == 104:
            result.update(name='別間公司', return_rate=-.5)
        if index == 105:
            result.update(name='另一家公司', exit_misses=[{'reason': '錯過退出開盤'}])
        rows.append((evidence, result))
    forward.forward_store.save(stamp, None, day=day, signals=rows)
    data = forward.forward_report(search=' 股份 ', limit=1, offset=103)
    assert data['total'] == data['counts']['closed'] == 104
    assert [r['code'] for r in data['rows']] == ['2103']
    assert data['performance'] == dict(closed_count=101, win_rate=pytest.approx(100 / 101),
                                       mean_return=pytest.approx(14.75 / 101), worst_return=-.25)
    with connect() as client:
        endpoint = '/api/v1/desk/breakout/forward'
        ledger = client.get('/api/v1/portfolio').json()
        first, second, full = [client.get(endpoint, params={
            'search': '股份', 'offset': offset, 'limit': size,
        }).json() for offset, size in ((0, 1), (1, 1), (0, 500))]
        assert first['rows'] + second['rows'] == full['rows'][:2]
        assert first['rows'] != second['rows']
        for page in (first, second, full):
            assert page['total'] == 104 and page['performance'] == data['performance']
        for limit in (0, 501):
            assert client.get(endpoint, params={'limit': limit}).status_code == 422
        assert client.get('/api/v1/portfolio').json() == ledger
    assert forward.forward_report()['performance']['closed_count'] == 102
    assert forward.forward_report(search='210')['total'] == 6
    assert forward.forward_report(code='2104', search='別間')['performance']['win_rate'] == 0
    for term in ("' OR 1=1 --", '%', '_'):
        empty = forward.forward_report(search=term)
        assert not empty['total'] and empty['performance']['mean_return'] is None


def test_pending_waits_for_confirmed_close_after_opening(market, monkeypatch):
    prices(market)
    forward.refresh(market, at(SIGNAL))
    monkeypatch.setattr(forward.daily_data_readiness, 'market_now', lambda: at(BUY, 10))
    row = one()
    assert row['status'] == 'pending' and '等待該日收盤' in row['reason']
