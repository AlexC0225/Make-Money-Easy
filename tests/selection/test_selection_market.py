"""One local panel with a separate information cutoff for every signal date."""
from datetime import date, datetime, time, timedelta, timezone

import pytest
from sqlalchemy import delete, event, update

from backend.db.models.market_data import DailyPrice
from backend.db.models.market_report import MarketReportDay, MarketReportMonth
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from backend.services.market import daily_data_readiness
from backend.services.evidence import listed_disclosures, listed_income, listed_revenue, research_archive
from backend.services.selection.selection_market import MarketUnavailable, TAIPEI, load_market
from backend.services.market.trading_calendar_service import TradingCalendarService, TradingCalendarServiceError


NOW = datetime(2026, 12, 30, 22, tzinfo=TAIPEI)
DAYS = sorted(d for i in range(300) if (d := NOW.date() - timedelta(days=i)).weekday() < 5)


@pytest.fixture
def db(raw_client, tmp_path, monkeypatch):
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    monkeypatch.setattr(research_archive, 'ARCHIVE_DIR', tmp_path / 'archive')
    with get_session_factory()() as session:
        yield session


def seed(db, code='2330', days=DAYS[-70:], active=True):
    stock = Stock(code=code, market='TSEC', name=f'測試 {code}', industry='測試業', is_active=active)
    db.add(stock)
    db.flush()
    db.execute(DailyPrice.__table__.insert(), [
        dict(stock_id=stock.id, trade_date=day, open_price=100, high_price=102,
             low_price=99, close_price=101, volume=1_000_000, turnover=100_000_000,
             source_fetched_at=datetime.combine(day, time(10), timezone.utc)) for day in days
    ])
    return stock.id


def test_120_sessions_with_local_receipts_and_fixed_query_budget(db, monkeypatch):
    # An exchange closure inside a month, with a spurious stock price on that date.
    days = [day for day in DAYS if day != DAYS[-13]]
    for month in sorted({d.replace(day=1) for d in days}):
        db.add(MarketReportMonth(month=month, fetched_at=NOW.astimezone(timezone.utc),
            sessions=[day.isoformat() for day in days if day.month == month.month]))
    seed(db, days=DAYS)
    second = seed(db, '2317', DAYS)
    seed(db, '0050', DAYS)  # ETF
    seed(db, '2308', DAYS, active=False)
    db.execute(update(DailyPrice).where(DailyPrice.stock_id == second, DailyPrice.trade_date == days[-21])
               .values(turnover=99_999_999))
    db.commit()
    monkeypatch.setattr('requests.get', lambda *a, **k: pytest.fail('Unexpected external request'))
    statements = []
    event.listen(db.connection(), 'before_cursor_execute', lambda *args: statements.append(args[2]))
    panel = load_market(db, sessions=120)
    assert panel.dates == days[-120:]
    assert panel.universe_size == 2
    assert DAYS[-13] not in panel.bars
    assert set(panel.bars[days[-21]]) == {'2330', '2317'}
    for day in panel.dates:
        eligible = panel.eligible(day)
        index = days.index(day)
        assert [bar.trade_date for bar in eligible['2330']['bars']] == days[max(0, index - 252):index + 1]
        assert ('2317' in eligible) == (days[-21] not in days[index - 19:index + 1])
        assert eligible['2330']['name'] == '測試 2330'
        assert eligible['2330']['industry'] == '測試業'
        assert panel.reports(day) == {'revenue': {}, 'income': {}, 'disclosures': {}}
    assert len(statements) == 4
    assert not research_archive.ARCHIVE_DIR.exists()


def test_partial_month_does_not_hide_new_days_or_treat_a_market_gap_as_holiday(db, monkeypatch):
    seed(db)
    db.add(MarketReportMonth(month=NOW.date().replace(day=1),
        fetched_at=(NOW - timedelta(days=2)).astimezone(timezone.utc),
        sessions=[day.isoformat() for day in DAYS[:-2] if day.month == 12]))
    db.execute(delete(DailyPrice).where(DailyPrice.trade_date == DAYS[-2]))
    db.commit()
    panel = load_market(db, 3)
    assert panel.dates == DAYS[-3:]
    assert panel.eligible(DAYS[-3]) and not panel.eligible(DAYS[-1])
    assert panel.bars[DAYS[-2]] == {}
    monkeypatch.setattr(TradingCalendarService, 'confirmed_closures', lambda self, days: {DAYS[-2]})
    panel = load_market(db, 3)
    assert panel.dates == DAYS[-4:-2] + DAYS[-1:] and panel.eligible(DAYS[-1])


def test_daily_exchange_receipts_can_confirm_days_before_monthly_refresh(db, monkeypatch):
    seed(db)
    for day in DAYS[-70:]:
        db.add(MarketReportDay(trade_date=day, fetched_at=NOW.astimezone(timezone.utc)))
    db.commit()
    monkeypatch.setattr('requests.get', lambda *a, **k: pytest.fail('Unexpected external request'))
    assert load_market(db).eligible(DAYS[-1])


def test_shallow_history_keeps_latest_but_excludes_warmup_from_replay(db):
    seed(db, days=DAYS[-20:])
    db.commit()
    panel = load_market(db, sessions=120)
    assert panel.dates == DAYS[-1:] and not panel.eligible(DAYS[-1])
    seed(db, code='2317', days=DAYS[-90:])
    db.commit()
    panel = load_market(db, sessions=120)
    assert panel.dates == DAYS[-70:] and set(panel.eligible(panel.dates[0])) == {'2317'}


def test_source_confirmation_calendar_outage_and_missing_latest_close(db, monkeypatch):
    with pytest.raises(MarketUnavailable):
        load_market(db)
    seed(db)
    other = seed(db, '2317')
    db.execute(update(DailyPrice).where(DailyPrice.stock_id == other, DailyPrice.trade_date == DAYS[-21])
               .values(source_fetched_at=datetime.combine(DAYS[-21], time(9, 59), timezone.utc)))
    db.commit()
    panel = load_market(db)
    assert set(panel.eligible(DAYS[-1])) == {'2330'}
    assert set(panel.bars[DAYS[-21]]) == {'2330'}
    with monkeypatch.context() as m:
        m.setattr(daily_data_readiness, 'market_now', lambda: NOW.replace(hour=17, minute=59))
        assert load_market(db).dates == [DAYS[-2]]

    def unavailable(self, day):
        raise TradingCalendarServiceError()

    with monkeypatch.context() as m:
        m.setattr(TradingCalendarService, 'is_trading_day', unavailable)
        with pytest.raises(MarketUnavailable, match='交易日'):
            load_market(db)
    db.execute(update(DailyPrice).where(DailyPrice.trade_date == DAYS[-1])
               .values(source_fetched_at=(NOW + timedelta(seconds=1)).astimezone(timezone.utc)))
    db.commit()
    with pytest.raises(MarketUnavailable, match='2026-12-30'):
        load_market(db, sessions=5)


@pytest.mark.parametrize('change', [
    {'close_price': 103}, {'turnover': None}, {'volume': 0},
    {'trading_status': 'suspended'}, {'source_fetched_at': None},
])
def test_invalid_price_breaks_history_without_removing_other_stocks(db, change):
    seed(db)
    other = seed(db, '2317')
    db.execute(update(DailyPrice).where(DailyPrice.stock_id == other, DailyPrice.trade_date == DAYS[-12])
               .values(**change))
    db.commit()
    panel = load_market(db)
    assert set(panel.bars[DAYS[-12]]) == {'2330'}
    assert set(panel.eligible(DAYS[-1])) == {'2330'}


def store(feed, fetched_at, rows, *, published='2026-12-28', **extra):
    source = {'income': listed_income, 'revenue': listed_revenue, 'disclosures': listed_disclosures}[feed]
    report = dict(source=source.SOURCE, published=published, fetched_at=fetched_at, rows=rows)
    research_archive._store(feed, {**report, **extra})


def test_fetched_at_controls_revisions_reversions_and_current_intraday_limit(db):
    seed(db)
    for stamp, value in [('2026-12-28T15:59:59+00:00', 100), ('2026-12-28T16:00:00+00:00', 200),
                         ('2026-12-30T10:00:00+00:00', 100), ('2026-12-30T14:00:01+00:00', 400)]:
        store('revenue', stamp, [dict(symbol='2330', revenue=value)], period='2026-11')
    item = dict(公司代號='2330', 公司名稱='公司', 營業收入='100', **{'營業利益（損失）': '20'})
    store('income', '2026-12-29T00:00:00+08:00', [listed_income._company(item, 2026, '3')])
    panel = load_market(db, 4)
    assert not panel.reports(DAYS[-4])['revenue']
    assert not panel.reports(DAYS[-3])['income']
    for day, value in zip(DAYS[-3:], (100, 200, 100), strict=True):
        row = panel.reports(day)['revenue']['2330']
        assert row['revenue'] == value
        assert row['period'] == '2026-11' and row['published'] == '2026-12-28'
        assert datetime.fromisoformat(row['fetched_at']).astimezone(TAIPEI).date() == day
    assert panel.reports(DAYS[-1])['income']['2330']['period'] == '2026-Q3'


def test_stale_financials_and_unknown_sources_are_not_carried_forward(db):
    seed(db, days=DAYS[-90:])
    store('revenue', '2026-12-01T22:00:00+08:00', [dict(symbol='2330', revenue=100)],
          published='2026-11-30', period='2026-10')
    store('revenue', '2026-12-28T22:00:00+08:00', [dict(symbol='2330', revenue=500)],
          source='https://example.org', period='2026-11')
    store('income', '2026-12-21T22:00:00+08:00', [dict(symbol='2330', text='（2026 年度，季別 3）')],
          published='2026-12-21')
    store('income', '2026-12-30T22:00:00+08:00', [dict(symbol='2330', text='（2026 年度，季別 1）')],
          published='2026-12-30')
    panel = load_market(db, 20)
    assert panel.reports(date(2026, 12, 18))['revenue']
    assert not panel.reports(date(2026, 12, 21))['revenue']
    assert panel.reports(date(2026, 12, 28))['income']
    assert not panel.reports(date(2026, 12, 29))['income']
    assert not any(panel.reports(DAYS[-1]).values())


def test_monthly_grace_includes_day_20_and_late_corrections_cannot_replace_newer_period(db):
    seed(db, days=DAYS[-135:])
    store('revenue', '2026-09-01T22:00:00+08:00', [dict(symbol='2330', revenue=100)],
          published='2026-09-01', period='2026-08')
    panel = load_market(db, 60)
    assert panel.reports(date(2026, 10, 20))['revenue']['2330']['revenue'] == 100
    assert not panel.reports(date(2026, 10, 21))['revenue']
    store('revenue', '2026-10-16T22:00:00+08:00', [dict(symbol='2330', revenue=200)],
          published='2026-10-16', period='2026-09')
    store('revenue', '2026-10-19T22:00:00+08:00', [dict(symbol='2330', revenue=300)],
          published='2026-10-19', period='2026-08')
    assert load_market(db, 60).reports(date(2026, 10, 20))['revenue']['2330']['revenue'] == 200


def test_disclosure_revisions_replace_the_entire_day_and_dedupe_across_days(db):
    seed(db)
    event = dict(symbol='2330', subject='得標', description='原文', announced_at='2026-12-24T01:00:00+08:00')
    store('disclosures', '2026-12-28T20:00:00+08:00', [event, dict(event, subject='已撤回')])
    store('disclosures', '2026-12-29T00:01:00+08:00', [dict(event, description='修訂')])
    store('disclosures', '2026-12-30T21:00:00+08:00', [
        dict(event, description='再修訂'),
        dict(event, subject='新公告', announced_at='2026-12-30T20:59:00+08:00'),
        dict(event, subject='過期', announced_at='2026-12-23T23:59:59+08:00'),
        dict(event, subject='尚未發布', announced_at='2026-12-30T21:00:01+08:00'),
    ], published='2026-12-30')
    panel = load_market(db, 3)
    assert len(panel.reports(DAYS[-3])['disclosures']['2330']) == 2
    assert [e['description'] for e in panel.reports(DAYS[-2])['disclosures']['2330']] == ['修訂']
    events = panel.reports(DAYS[-1])['disclosures']['2330']
    assert [(e['subject'], e['description']) for e in events] == [('新公告', '原文'), ('得標', '再修訂')]


def test_a_gap_only_blocks_rules_still_relying_on_it(db):
    from backend.services.selection.selection_rules import screen

    seed(db, days=DAYS)
    other = seed(db, '2317', DAYS)
    db.execute(delete(DailyPrice).where(DailyPrice.stock_id == other, DailyPrice.trade_date == DAYS[-42]))
    db.commit()
    today = DAYS[-1]
    stocks = load_market(db).eligible(today)
    assert len(stocks['2317']['bars']) == 41
    results = screen(stocks, today)
    assert results['donchian_20_10']['pool'] == {'2330', '2317'}
    assert results['sma200_trend']['pool'] == {'2330'}
    assert results['momentum_12_1']['pool'] == set()
