from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from backend.services.market import daily_data_readiness
from backend.services.portfolio.holding_technicals import holding_technicals
from backend.services.market.trading_calendar_service import TradingCalendarService, TradingCalendarServiceError

pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
END = date(2025, 6, 30)
NOW = datetime.combine(END, time(19), ZoneInfo('Asia/Taipei'))


@pytest.fixture
def db(raw_client, monkeypatch):
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    with get_session_factory()() as session:
        yield session


def _history(db, code, close=100):
    stock = Stock(code=code, name='本機 ' + code, market='TSEC')
    db.add(stock)
    db.flush()
    bars = []
    for i in range(31, -1, -1):
        day = END - timedelta(days=i)
        if day.weekday() >= 5:
            continue
        stamp = datetime.combine(day, time(18), NOW.tzinfo).astimezone(timezone.utc)
        low = 1 if i == 31 else 90 if i == 28 else 99
        bars.append(DailyPrice(stock_id=stock.id, trade_date=day, source_fetched_at=stamp,
                               open_price=100, close_price=close if not i else 100,
                               low_price=low if i else 80, high_price=101, volume=1000))
    db.add_all(bars)
    db.flush()
    return bars


def test_support_excludes_current_day_and_older_prices_and_compares_confirmed_close(db):
    _history(db, '0050', 90)
    _history(db, '2330', 89.5)
    result = holding_technicals(db, ['0050', '2330', 'missing', '0050'])
    assert result.keys() == {'0050', '2330', 'missing'}
    assert result['0050']['level'] == 'normal'
    assert result['2330']['level'] == 'warning'
    assert result['missing']['level'] == 'unknown'
    assert result['2330']['name'] == '本機 2330'
    assert result['2330']['as_of'] == END.isoformat()
    assert result['2330']['support'] == result['0050']['support'] == 90
    assert result['2330']['close'] == 89.5
    assert result['2330']['prices'] == [100] * 20 + [89.5]
    assert '20' in result['2330']['explanation']


def test_incomplete_stale_suspended_and_unconfirmed_holdings_do_not_inherit_a_signal(db):
    db.delete(_history(db, 'stale')[-1])
    db.delete(_history(db, 'gap')[-3])
    _history(db, 'early')[-1].source_fetched_at = (NOW - timedelta(hours=2)).astimezone(timezone.utc)
    _history(db, 'future')[-2].source_fetched_at = (NOW + timedelta(minutes=1)).astimezone(timezone.utc)
    _history(db, 'suspended')[-1].trading_status = 'suspended'
    _history(db, 'invalid')[-2].low_price = 101
    _history(db, 'empty')[-3].volume = 0
    _history(db, 'valid')
    db.flush()
    codes = ['stale', 'gap', 'early', 'future', 'suspended', 'invalid', 'empty', 'valid']
    result = holding_technicals(db, codes)
    assert result.pop('valid')['level'] == 'normal'
    assert len(result) == len(codes) - 1
    for item in result.values():
        assert item['level'] == 'unknown' and item['explanation']
        assert item['as_of'] is item['close'] is item['support'] is None
        assert item['prices'] == []


def test_prior_session_used_before_confirmation_cutoff(db, monkeypatch):
    _history(db, '2330', 89)
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW.replace(hour=17))
    result = holding_technicals(db, ['2330'])['2330']
    assert result['as_of'] == '2025-06-27'
    assert result['close'] == 100 and result['level'] == 'normal'


def test_calendar_outage_fails_closed_and_missing_codes_do_not_require_calendar(db, monkeypatch):
    def offline(*args):
        raise TradingCalendarServiceError('offline')

    _history(db, '2330')
    monkeypatch.setattr(TradingCalendarService, 'is_trading_day', offline)
    assert holding_technicals(db, []) == {}
    result = holding_technicals(db, ['2330', 'none'])
    assert result['2330']['level'] == 'unknown'
    assert '日曆' in result['2330']['explanation']
    assert result['none']['level'] == 'unknown'
    assert '日曆' not in result['none']['explanation']
