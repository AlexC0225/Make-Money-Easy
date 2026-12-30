"""Daily market-wide run. This module never reads portfolios or requests AI output."""
from datetime import date, datetime, timedelta, timezone
from threading import Lock
from uuid import uuid4

from backend.services.market import daily_data_readiness
from backend.services.evidence import research_archive
from backend.services.selection import selection_store
from backend.services.selection.selection_market import load_market, TAIPEI
from backend.services.selection.selection_rules import ROUTES, screen
from backend.services.market.trading_calendar_service import TradingCalendarServiceError

SESSIONS = 240
_running = Lock()


class SelectionBusy(Exception):
    pass


def _new_documents(reports, before, previous_day, day):
    """Keep the public reason for a recheck. Identical exports are not new information."""
    updates = {}
    cutoff = previous_day or day - timedelta(days=1)
    for code, items in reports['disclosures'].items():
        prior = before.get('disclosures', {})
        known = {(r['announced_at'], r['subject'], r['description']) for r in prior.get(code, [])}
        for row in items:
            stamp = datetime.fromisoformat(row['announced_at']).astimezone(TAIPEI)
            if (row['announced_at'], row['subject'], row['description']) in known:
                continue
            if prior or cutoff < stamp.date() <= day:
                updates[code] = f"{stamp:%m/%d} 新收錄或更新公告｜{row['subject'][:120]}"
                break
    for feed, title, fields in (('revenue', '月營收', ('revenue', 'yoy', 'mom')),
                                ('income', '損益表', ('text',))):
        for code, row in reports[feed].items():
            old = before.get(feed, {}).get(code)
            if old and any(old.get(f) != row.get(f) for f in ('period', *fields)):
                updates.setdefault(code, f"{row['period']} {title}已更新")
    return updates


def snapshot(market, started_at, feeds):
    day = market.dates[-1]
    stocks = market.eligible(day)
    reports = market.reports(day)
    results = screen(stocks, reports, day)
    previous_day = market.dates[-2] if len(market.dates) >= 2 else None
    before = market.reports(previous_day) if previous_day else {}
    previous = screen(market.eligible(previous_day), before, previous_day) if previous_day else {}
    changes = _new_documents(reports, before, previous_day, day)
    by_code, routes, dropped = {}, {}, {}
    for key, label in ROUTES.items():
        result = results[key]
        earlier = previous.get(key, {})
        old = {r['code'] for r in earlier.get('rows', [])}
        # A missing close or report cannot establish that a signal has faded.
        for code in sorted(old - {r['code'] for r in result['rows']}):
            if code not in stocks or not result['evaluated']:
                continue
            if key == 'growth' and (code not in reports['revenue'] or code not in reports['income']):
                continue
            if key == 'event' and code not in reports['disclosures']:
                continue
            dropped.setdefault(code, []).append(label)
        routes[key] = dict(label=label, evaluated=result['evaluated'], qualified=result['qualified'],
                           excluded=result['excluded'], ranked=len(result['rows']))
        for rank, row in enumerate(result['rows'], 1):
            code = row['code']
            item = stocks[code]
            company = by_code.setdefault(code, dict(code=code, name=item['name'], industry=item['industry'],
                                                     close=item['bars'][-1].close_price, hits=[]))
            # A missing previous report is not evidence of a new signal.
            comparable = bool(earlier.get('evaluated'))
            if key == 'growth':
                comparable = code in before['revenue'] and code in before['income'] if before else False
            company['hits'].append(dict(route=key, rank=rank, score=row['score'],
                                        new=comparable and code not in old,
                                        reasons=row['reasons'], risks=row['risks']))
    return dict(version=selection_store.VERSION, batch_id=uuid4().hex, started_at=started_at,
                as_of=day.isoformat(), previous_day=previous_day.isoformat() if previous_day else None,
                universe=market.universe_size, confirmed=len(market.bars[day]), eligible=len(stocks),
                shortlisted=len(by_code), routes=routes, companies=by_code, changes=changes, dropped=dropped,
                evidence=sorted(set().union(*(set(items) for items in reports.values()))),
                sources={k: len(v) for k, v in reports.items()}, feeds=feeds)


def refresh(db, *, fetch=False):
    if not _running.acquire(blocking=False):
        raise SelectionBusy('選股或驗證進行中，請稍後重新讀取。')
    try:
        started = datetime.now(timezone.utc).isoformat(timespec='microseconds')
        feeds = research_archive.archive_reports() if fetch else {}
        market = load_market(db, sessions=SESSIONS)
        if not fetch:
            prior, _ = selection_store.latest()
            if prior and prior['as_of'] == market.dates[-1].isoformat():
                feeds = prior['feeds']
        batch = snapshot(market, started, feeds)
        from backend.services.selection.selection_validation import replay
        validation = dict(replay(market), as_of=batch['as_of'], started_at=started,
                          version=selection_store.VERSION, batch_id=batch['batch_id'])
        selection_store.save(batch, validation)
    finally:
        _running.release()


def freshness(batch):
    now = daily_data_readiness.market_now()
    readiness = daily_data_readiness.DailyDataReadiness()
    cutoff = now.date() - timedelta(days=now.time() < readiness.SOURCE_EXPECTED_TIME)
    try:
        expected = readiness.expected_date(now, cutoff)
    except TradingCalendarServiceError:
        return '無法確認最近交易日，請稍後更新。'
    if date.fromisoformat(batch['as_of']) != expected:
        return f'目前顯示上次結果，預期最新收盤為 {expected}，請先同步行情並更新選股。'
    return None


def run_daily_selection():
    from backend.db.session import get_session_factory
    with get_session_factory()() as db:
        refresh(db, fetch=True)
