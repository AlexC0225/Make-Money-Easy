from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import event, update

from backend.db.models.market_data import DailyPrice
from backend.db.models.market_report import MarketReportMonth
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from backend.services.market import daily_data_readiness
from backend.services.market.market_coverage import market_coverage
from backend.services.market.trading_calendar_service import TradingCalendarService, TradingCalendarServiceError


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
NOW = datetime(2026, 12, 30, 22, tzinfo=ZoneInfo('Asia/Taipei'))
DAYS = sorted(d for n in range(400) if (d := NOW.date() - timedelta(days=n)).weekday() < 5
              and (d.month, d.day) != (1, 1))
SMA, CHANNEL, MOMENTUM = 'sma200_trend', 'donchian_20_10', 'momentum_12_1'


@pytest.fixture
def db(client, monkeypatch):
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    with get_session_factory()() as session:
        yield session


def seed(db, code, days, *, last=100, industry='電子業', market='TSEC', active=True):
    stock = Stock(code=code, name=f'測試 {code}', market=market, industry=industry, is_active=active)
    db.add(stock)
    db.flush()
    rows = []
    for day in days:
        close = last if day == DAYS[-1] else 105 if day == DAYS[-22] else 100
        rows.append(dict(stock_id=stock.id, trade_date=day, open_price=close, high_price=close + 1,
                         low_price=close - 1, close_price=close, volume=1000, turnover=100_000_000,
                         source_fetched_at=datetime.combine(day, time(10), timezone.utc)))
    if rows:
        db.execute(DailyPrice.__table__.insert(), rows)
    return stock.id


def read(client):
    response = client.get('/api/v1/market/coverage')
    assert response.status_code == 200, response.text
    data = response.json()
    return data, {row['code']: row for row in data['stocks']}


def test_inventory_research_selection_and_industry_counts_are_distinct(db, client):
    seed(db, '2330', DAYS[-254:], last=103)
    seed(db, '2317', DAYS[-21:], last=97, industry='通訊業')
    illiquid = seed(db, '2454', DAYS[-200:])
    db.execute(update(DailyPrice).where(DailyPrice.stock_id == illiquid, DailyPrice.trade_date == DAYS[-20])
               .values(turnover=99_999_999))
    seed(db, '0050', DAYS[-253:], last=108, industry=None)
    seed(db, '6488', [], market='OTC')
    seed(db, '1101', DAYS[-21:], active=False)
    seed(db, '2308', DAYS[-20:], industry='通訊業')
    db.commit()
    data, stocks = read(client)
    assert (data['total'], data['collected'], data['listed'], data['current']) == (7, 6, 4, 6)
    assert (data['eligible'], data['selection_eligible'], data['matched']) == (4, 2, 1)
    assert data['strategy_requirements'] == {SMA: 200, CHANNEL: 21, MOMENTUM: 253}
    assert data['strategy_counts'] == {SMA: 3, CHANNEL: 4, MOMENTUM: 2}
    assert data['selection_counts'] == {SMA: 1, CHANNEL: 2, MOMENTUM: 1}
    assert data['matched_counts'] == {SMA: 1, CHANNEL: 1, MOMENTUM: 1}
    assert data['warning'] is None and 'twstock.codes' in data['source'] and '1 億元' in data['notice']
    assert data['as_of'] == data['expected'] == DAYS[-1].isoformat()
    assert data['previous'] == DAYS[-2].isoformat()
    assert (data['compared'], data['up'], data['down'], data['flat']) == (4, 1, 1, 2)
    assert data['turnover'] == 400_000_000
    groups = {group['industry']: group for group in data['industries']}
    assert (groups['電子業']['matched'], groups['電子業']['compared'], groups['電子業']['total']) == (1, 2, 4)
    assert groups['電子業']['median_return'] == .015
    assert groups['通訊業']['matched'] == 0 and groups['通訊業']['total'] == 2
    assert groups['未分類']['median_return'] is None and groups['未分類']['turnover'] is None
    stock = stocks['2330']
    assert stock['history_days'] == 254 and stock['valid_days'] == 253
    assert stock['first_date'] == DAYS[-254].isoformat() and stock['latest_date'] == DAYS[-1].isoformat()
    assert stock['change_pct'] == pytest.approx(.03)
    assert stock['signals'][CHANNEL]['trigger'] == 101 and stock['signals'][CHANNEL]['structure_level'] == 99
    assert stock['signals'][MOMENTUM]['conditions'][0]['value'] == 105
    assert stock['signals'][MOMENTUM]['trigger'] == 100
    assert stocks['2317']['signals'][CHANNEL]['holding_signal'] == 'SELL'
    assert stocks['2317']['strategies'] == [CHANNEL]
    assert stocks['2454']['liquid_days'] == 19 and '19 天' in stocks['2454']['selection_reason']
    assert stocks['0050']['eligible'] and not stocks['0050']['selection_eligible']
    assert stocks['0050']['ranks'] == {} and stock['ranks'] == {SMA: 1, CHANNEL: 1, MOMENTUM: 1}
    assert 'ETF' in stocks['0050']['selection_reason']
    assert '上櫃' in stocks['6488']['selection_reason'] and stocks['6488']['latest_date'] is None
    assert '停用' in stocks['1101']['reason'] and not stocks['1101']['eligible']
    assert not stocks['2308']['eligible'] and stocks['2308']['valid_days'] == 20


def test_ranks_are_market_wide_before_the_shortlist_cutoff(db, client):
    codes = ['1101', '1102', '1103', '1104', '1108', '1109', '1110', '1201', '1203', '1210', '1213',
             '1215', '1216', '1217', '1218', '1219', '1220', '1225', '1227', '1229', '1231']
    for code in codes:
        seed(db, code, DAYS[-21:], last=102)
    seed(db, '2330', DAYS[-21:], last=108, industry='半導體業')
    db.commit()
    data, stocks = read(client)
    assert data['matched'] == 22
    assert stocks['2330']['ranks'] == {CHANNEL: 1}
    assert stocks[codes[0]]['ranks'] == {CHANNEL: 2}
    assert stocks[codes[-1]]['ranks'] == {CHANNEL: 22}


def test_only_contiguous_confirmed_days_count_and_gaps_do_not_change_other_stocks(db, client):
    seed(db, '2330', [d for d in DAYS[-254:] if d != DAYS[-21]])
    seed(db, '2317', [d for d in DAYS[-254:] if d != DAYS[-253]])
    seed(db, '2308', DAYS[-253:])
    for code, fields in (
        ('2454', dict(source_fetched_at=(NOW + timedelta(seconds=1)).astimezone(timezone.utc))),
        ('2603', dict(source_fetched_at=datetime.combine(DAYS[-1], time(9, 59), timezone.utc))),
        ('1101', dict(close_price=None)), ('2881', dict(trading_status='suspended')),
        ('2412', dict(turnover=None)),
    ):
        sid = seed(db, code, DAYS[-21:])
        db.execute(update(DailyPrice).where(DailyPrice.stock_id == sid, DailyPrice.trade_date == DAYS[-1])
                   .values(**fields))
    db.commit()
    data, stocks = read(client)
    assert (data['current'], data['eligible'], data['compared']) == (3, 2, 3)
    assert stocks['2330']['valid_days'] == 20 and DAYS[-21].isoformat() in stocks['2330']['reason']
    assert stocks['2317']['valid_days'] == 252 and MOMENTUM not in stocks['2317']['strategies']
    assert stocks['2308']['valid_days'] == 253
    for code in ('2454', '2603', '1101', '2881', '2412'):
        row = stocks[code]
        assert not row['current'] and not row['signals'] and row['change_pct'] is None
        assert row['close'] is None and DAYS[-1].isoformat() in row['reason']
    assert '來源確認' in stocks['2454']['reason'] and '來源確認' in stocks['2603']['reason']
    assert '不可交易' in stocks['2881']['reason'] and '成交額' in stocks['2412']['reason']


def test_delayed_market_shows_prior_comparison_but_never_an_old_signal(db, client, monkeypatch):
    seed(db, '2330', DAYS[-22:-1])
    db.commit()
    data, stocks = read(client)
    assert data['expected'] == DAYS[-1].isoformat() and data['as_of'] == DAYS[-2].isoformat()
    assert data['previous'] == DAYS[-3].isoformat() and data['compared'] == 1
    assert data['warning'] and not data['eligible'] and not stocks['2330']['signals']
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW.replace(hour=17, minute=59))
    data, stocks = read(client)
    assert data['expected'] == data['as_of'] == DAYS[-2].isoformat()
    assert data['warning'] is None and stocks['2330']['strategies'] == [CHANNEL]


def test_empty_data_and_calendar_outage_keep_inventory_available(db, client, monkeypatch):
    seed(db, '2330', [])
    db.commit()
    data, stocks = read(client)
    assert data['warning'] and data['total'] == 1 and not data['collected']
    assert '尚未收錄' in stocks['2330']['reason']

    def unavailable(*args):
        raise TradingCalendarServiceError()

    seed(db, '2317', DAYS[-21:])
    db.commit()
    monkeypatch.setattr(TradingCalendarService, 'is_trading_day', unavailable)
    data, stocks = read(client)
    assert '交易日' in data['warning'] and data['expected'] is None
    assert (data['total'], data['collected'], data['eligible']) == (2, 1, 0)
    assert stocks['2317']['history_days'] == 21 and stocks['2317']['close'] is None
    assert '交易日' in stocks['2317']['reason']


def test_cached_sessions_allow_offline_read_with_bounded_queries(db, monkeypatch):
    days = DAYS[-23:]
    for month in {day.replace(day=1) for day in days}:
        db.add(MarketReportMonth(month=month, fetched_at=NOW.astimezone(timezone.utc),
            sessions=[d.isoformat() for d in days if d.replace(day=1) == month and d != DAYS[-2]]))
    for code in ('2330', '2317', '2454', '0050'):
        seed(db, code, days)
    db.commit()
    monkeypatch.setattr('requests.get', lambda *args, **kwargs: pytest.fail('Unexpected external request'))
    statements = []
    event.listen(db.connection(), 'before_cursor_execute', lambda *args: statements.append(args[2]))
    result = market_coverage(db)
    assert result.previous == DAYS[-3] and result.eligible == 4
    assert len(statements) <= 6 and all(sql.startswith('SELECT') for sql in statements)


def test_coverage_during_backfill_uses_one_snapshot(client, db, monkeypatch):
    from backend.services.market import market_coverage as coverage

    seed(db, '2330', DAYS[-22:])
    stock_id = seed(db, '6488', DAYS[-20:], market='OTC')
    db.commit()
    read_inventory = coverage._history

    def concurrent_import(session, today):
        inventory = read_inventory(session, today)
        day = DAYS[-21]
        with get_session_factory()() as writer:
            writer.add(DailyPrice(stock_id=stock_id, trade_date=day, open_price=100, low_price=99,
                                  high_price=101, close_price=100, volume=500, turnover=50000,
                                  source_fetched_at=datetime.combine(day, time(10), timezone.utc)))
            writer.commit()
        return inventory

    monkeypatch.setattr(coverage, '_history', concurrent_import)
    _, rows = read(client)
    assert rows['6488']['history_days'] == rows['6488']['valid_days'] == 20
    assert not rows['6488']['eligible']
    monkeypatch.setattr(coverage, '_history', read_inventory)
    _, rows = read(client)
    assert rows['6488']['history_days'] == rows['6488']['valid_days'] == 21
    assert rows['6488']['eligible']
