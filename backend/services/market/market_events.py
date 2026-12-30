"""Read the public TWSE daily report and recent local copies without writing to the archive."""
from datetime import date, datetime, timedelta
import re

from backend.schemas.market import MarketEvent, MarketEventsRead
from backend.services.evidence import listed_disclosures, research_archive
from backend.services.market import daily_data_readiness


DAYS = 7
CATEGORIES = (
    ('澄清與更正', ('澄清', '更正', '補充說明', '修正公告')),
    ('財報與股利', ('財務報告', '財報', '財務報表', '自結', '營收', '損益', '股利', '配息', '除權', '除息', '盈餘分配')),
    ('公司治理', ('股東會', '股東常會', '股東臨時會', '董事長', '獨立董事', '董事改選', '董事異動',
                 '發言人', '總經理', '財務主管', '公司治理', '稽核主管', '審計委員會')),
    ('營運', ('營運', '生產', '訂單', '合約', '簽約', '得標', '擴廠', '停工', '復工', '投資',
             '取得不動產', '處分資產', '併購', '法人說明會', '法說會')),
)


def _category(subject):
    title = ''.join(subject.split())
    return next((label for label, words in CATEGORIES if any(word in title for word in words)), '其他')


def _event(row, origin, start, now):
    # Recheck archived dates before displaying a local copy. The event date is not the announcement date.
    try:
        published = date.fromisoformat(row['published'])
        announced = datetime.fromisoformat(row['announced_at'])
        fetched = datetime.fromisoformat(row['fetched_at'])
        if not announced.tzinfo or not fetched.tzinfo:
            return None
        announced = announced.astimezone(listed_disclosures.TAIPEI)
        if (not start <= announced.date() <= published <= fetched.astimezone(listed_disclosures.TAIPEI).date()
                or not announced <= fetched <= now or row['source'] != listed_disclosures.SOURCE
                or not re.fullmatch('[0-9]{4}', row['symbol'])
                or not all(isinstance(row[key], str) and row[key].strip() for key in ('name', 'subject', 'description'))):
            return None
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    return MarketEvent(symbol=row['symbol'], name=row['name'], subject=row['subject'], description=row['description'],
                       announced_at=announced, published=published, fetched_at=fetched, source=listed_disclosures.SOURCE,
                       origin=origin, category=_category(row['subject']))


def market_events() -> MarketEventsRead:
    try:
        report = listed_disclosures.listed_disclosures()
    except listed_disclosures.DisclosureUnavailable:
        report = None
    # Take the cutoff after fetching so the new report's timestamp cannot fall just beyond it.
    now = daily_data_readiness.market_now().astimezone(listed_disclosures.TAIPEI)
    start = now.date() - timedelta(days=DAYS - 1)
    archived = research_archive.recent_disclosures(None, days=DAYS, now=now)
    live = [dict(row, published=report['published'], fetched_at=report['fetched_at'], source=report['source'])
            for row in report['rows']] if report else []
    days = {'live': set(), 'archive': set()}
    by_announcement = {}
    for origin, rows in (('archive', archived), ('live', live)):
        for row in rows:
            event = _event(row, origin, start, now)
            if not event:
                continue
            days[origin].add(event.published)
            key = event.symbol, event.announced_at, event.subject
            previous = by_announcement.get(key)
            # Newer corrections win. On an exact tie, prefer the current public report.
            if not previous or (event.published, event.fetched_at) >= (previous.published, previous.fetched_at):
                by_announcement[key] = event
    events = sorted(by_announcement.values(), key=lambda item: item.announced_at, reverse=True)
    latest = max(events, key=lambda item: (item.published, item.fetched_at), default=None)
    warning = None
    if not events:
        warning = '證交所與本機存檔均無可核對的近期公告，無法判斷這段期間是否有事件。'
    elif not days['live']:
        warning = '未取得可用的最新公告，目前只顯示本機存檔。'
    elif not days['archive']:
        warning = '本機尚無可用的近期存檔，目前只顯示證交所最新一批公告。'
    return MarketEventsRead(
        start_date=start, end_date=now.date(), source=listed_disclosures.SOURCE,
        published=latest.published if latest else None, fetched_at=latest.fetched_at if latest else None,
        live_available=bool(days['live']), archive_available=bool(days['archive']),
        archive_days=sorted(days['archive'], reverse=True), warning=warning, rows=events,
        notice=(f'依台北發言時間列出含今天在內近 {DAYS} 天已收錄的上市公司重大訊息。'
                '最新日報與本機存檔可能不完整，查無公告無法排除事件。分類僅依主旨關鍵字，請查閱原文。'),
    )
