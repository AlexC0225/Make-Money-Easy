"""Prospective Taiwan breakout observations. One independent, fixed cash trial per signal."""
from datetime import date, datetime, time
from types import SimpleNamespace

from sqlalchemy import select

from backend.config import get_settings
from backend.db.models.stock import Stock
from backend.services.market import daily_data_readiness, daily_panel
from backend.services.market.trading_calendar_service import TradingCalendarServiceError
from backend.services.research.validation_market import ValidationBar
from backend.services.selection import breakout, forward_store
from backend.services.selection.daily_opportunities import taiwan_stocks
from backend.services.selection.opportunity_signals import LOOKBACK, TWSE, TPEX
from backend.services.selection.scenario_timing import OPEN, TAIPEI, next_session as _next_session


CAPITAL = 100_000
# A partial evening import should not immediately disqualify a scheduled opening.
MISSING_CUTOFF = time(22)


def forward_report(code=None, limit=100, offset=0, search=None):
    report = forward_store.report(code, limit, offset, search, breakout.VERSION)
    now = daily_data_readiness.market_now()
    for row in report['rows']:
        if row['status'] in ('closed', 'skipped'):
            continue
        if row['version'] != breakout.VERSION:
            row['reason'] = '此筆記錄使用舊版規則，保留最後一次觀察，未套用新版條件。'
        elif row['status'] == 'pending' and row['planned_entry']:
            opening = datetime.combine(date.fromisoformat(row['planned_entry']), OPEN, TAIPEI)
            if now >= opening:
                row['reason'] = '已過指定開盤，等待該日收盤資料核對開盤價。'
    return report


def _prices(bar):
    if not bar:
        return None
    return [bar.open_price, bar.high_price, bar.low_price, bar.close_price, bar.volume, bar.turnover, bar.trading_status]


def _simulate(evidence):
    days, bars, seen = [], [], []
    for day, stamp, prices in evidence['history']:
        days.append(date.fromisoformat(day))
        seen.append(datetime.fromisoformat(stamp))
        bars.append(ValidationBar(days[-1], *prices) if prices else None)
    # Catch-up can check earlier commitments. A newly discovered signal cannot
    # use an opening that had already occurred when its close was first seen.
    late = {days[i] for i in range(LOOKBACK + 1, len(days))
            if seen[i - 1] >= datetime.combine(days[i], OPEN, TAIPEI)}
    row = evidence['identity']
    actual = days[LOOKBACK + 1] if len(days) > LOOKBACK + 1 else None
    intended = date.fromisoformat(row['planned_entry']) if row['planned_entry'] else None
    opening = actual or intended
    missed = opening and seen[LOOKBACK] >= datetime.combine(opening, OPEN, TAIPEI)
    if missed:
        days, bars = days[:LOOKBACK + 1], bars[:LOOKBACK + 1]
    run = breakout.simulate(row['code'], days, bars, evidence['capital'], SimpleNamespace(**evidence['rates']),
                            first_only=True, late_exits=late)
    trade, = run['trades']
    if missed:
        trade.update(status='skipped', reason_code='late_signal', entry_check_date=opening.isoformat(),
                     reason='首次記錄訊號時已過指定開盤，未回補成交。')
    return dict(row, **trade, missing_days=run['missing_days'],
                capital=evidence['capital'])


def _read_market(db, active, now):
    universe = taiwan_stocks(db)
    stocks = universe.copy()
    # Preserve observations and look for a final quote even after a delisting.
    outstanding = {item['identity']['code'] for item in active}
    if outstanding:
        stocks.update({s.id: s for s in db.scalars(select(Stock).where(Stock.code.in_(outstanding)))})
    oldest = min((date.fromisoformat(item['history'][-1][0]) for item in active), default=now.date())
    count = max(LOOKBACK + 1, (now.date() - oldest).days + 1)
    days = daily_panel.sessions(db, stocks, count, now)
    if not days or (active and days[0] > oldest):
        raise daily_panel.MarketUnavailable('缺少已追蹤期間的交易日曆。')
    recent = days[-(LOOKBACK + 1):]
    panel = daily_panel.bars(db, stocks, recent, now, price_only=True)
    if days[0] < recent[0]:
        tracked = {key: s for key, s in stocks.items() if s.code in outstanding}
        panel.update(daily_panel.bars(db, tracked, days[:-(LOOKBACK + 1)], now, price_only=True))
    return universe, days, panel


def refresh(db, now=None):
    """Store today's universe and all joint signals, independent of accounts and desk filters."""
    clock = (now or daily_data_readiness.market_now()).astimezone(TAIPEI)
    active = forward_store.active(breakout.VERSION)
    try:
        universe, days, panel = _read_market(db, active, clock)
    except (daily_panel.MarketUnavailable, TradingCalendarServiceError):
        forward_store.save(clock.isoformat(), '無法核對台股交易日或近期日線，暫停更新追蹤。')
        return
    latest = days[-1]
    planned = _next_session(latest)
    seen = (now or daily_data_readiness.market_now()).astimezone(TAIPEI)
    stamp = seen.isoformat()
    rates = get_settings()
    changes = []
    delayed = 0
    for evidence in active:
        last = date.fromisoformat(evidence['history'][-1][0])
        if last >= latest:
            continue
        for day in days:
            if day <= last:
                continue
            bar = panel[day].get(evidence['identity']['code'])
            if not bar and seen < datetime.combine(day, MISSING_CUTOFF, TAIPEI):
                delayed += 1
                continue
            evidence['history'].append([day.isoformat(), stamp, _prices(bar)])
        if evidence['history'][-1][0] != last.isoformat():
            changes.append((evidence, _simulate(evidence)))

    # Never manufacture missed signals for prior dates when the scheduler resumes.
    warmup = days[-(LOOKBACK + 1):]
    for stock in universe.values():
        window = [panel[day].get(stock.code) for day in warmup]
        if not breakout.signal(window):
            continue
        identity = dict(code=stock.code, market=stock.market, name=stock.name, first_seen=stamp,
                        planned_entry=planned.isoformat() if planned else None,
                        source=TWSE if stock.market == 'TSEC' else TPEX, version=breakout.VERSION)
        evidence = dict(identity=identity, capital=CAPITAL, rates={
            'default_fee_rate': rates.default_fee_rate, 'default_tax_rate': rates.default_tax_rate},
            history=[[day.isoformat(), stamp, _prices(bar)] for day, bar in zip(warmup, window, strict=True)])
        changes.append((evidence, _simulate(evidence)))
    issue = None
    if not panel[latest]:
        issue = '最新交易日尚無已確認日線，無法檢查新訊號。'
    elif len(warmup) <= LOOKBACK:
        issue = '台股連續資料不足 21 個交易日，暫無法檢查新訊號。'
    elif delayed:
        issue = f'{delayed} 筆追蹤尚待最新日線，22 點後仍缺漏會標記缺價。'
    elif planned is None:
        issue = '下一交易日尚待日曆確認。'
    forward_store.save(stamp, issue, day=latest.isoformat(), signals=changes,
                       universe=((s, _prices(panel[latest].get(s.code))) for s in universe.values()))


def run_forward_tracking():
    if not get_settings().personal_access_enabled:
        return
    from backend.db.session import get_session_factory
    with get_session_factory()() as db:
        refresh(db)
