"""Market-wide close summary independent of account selections and holdings."""
from collections import defaultdict
from statistics import median
from zoneinfo import ZoneInfo

from sqlalchemy import select
import twstock

from backend.db.models.stock import Stock
from backend.services.market import daily_data_readiness, daily_panel, us_monitor
from backend.services.market.trading_calendar_service import TradingCalendarServiceError
from backend.services.market.us_monitor_sources import ACTIVE_SOURCE, MOVERS_SOURCE
from backend.services.selection.opportunity_signals import LOOKBACK, TPEX, TWSE, price_facts


def _observation(code, name, bars):
    latest = bars[-1]
    facts = price_facts(bars)
    return dict(code=code, name=name, close=latest.close_price,
                change=latest.close_price / bars[-2].close_price - 1,
                turnover=getattr(latest, 'turnover', None),
                volume_ratio=facts['ratio'] if facts else None,
                breakout=facts['breakout'] if facts else None,
                surge=facts['surge'] if facts else None)


def _us(now):
    # Only the provider's public shortlist belongs on the market page, even
    # when the private cache contains fresher observations for other stocks.
    try:
        report = us_monitor.read_us_monitor(now=now, movers_only=True)
    except (OSError, ValueError):
        report = dict(expected_date=None, movers=[], movers_sources=[MOVERS_SOURCE, ACTIVE_SOURCE],
                      movers_issue='無法讀取美股異動資料，本次僅核對台股。')
    expected = report['expected_date']
    movers = report['movers']
    issues = [report['movers_issue']] if report.get('movers_issue') else []
    rows = []
    for code in movers:
        stock = report['stocks'].get(code, {})
        bars = stock.get('bars', [])
        if (not stock.get('issue') and len(bars) >= 2 and expected == stock.get('as_of')
                and bars[-1].trade_date.isoformat() == expected):
            rows.append(_observation(code, stock['name'], bars))
    rows.sort(key=lambda row: (row['volume_ratio'] is None, -(row['volume_ratio'] or 0),
                               -row['change'], row['code']))
    if len(movers) > len(rows):
        issues.append(f'有 {len(movers) - len(rows)} 檔異動股缺少可比較的收盤資料。')
    if any(row['volume_ratio'] is None for row in rows):
        issues.append('部分異動股未滿 21 個連續交易日，未計量比或突破。')
    return dict(expected=expected, as_of=expected if rows else None, total=len(movers),
                compared=len(rows), leaders=rows, issue=''.join(issues) or None,
                sources=report['movers_sources'], fetched_at=report.get('movers_at'),
                scope='Yahoo Finance 漲幅與成交活躍榜抽選的上漲標的，僅涵蓋異動名單。')


def _ordinary(db):
    venues = {'TSEC': '上市', 'OTC': '上櫃'}
    query = select(Stock.id, Stock.code, Stock.name, Stock.market, Stock.industry).where(
        Stock.is_active.is_(True), Stock.market.in_(venues))
    stocks = {}
    for stock in db.execute(query):
        metadata = twstock.codes.get(stock.code)
        if (getattr(metadata, 'type', None) == '股票'
                and getattr(metadata, 'market', None) == venues[stock.market]):
            stocks[stock.id] = stock
    return stocks


def _industries(groups):
    sectors = []
    for industry, members in groups.items():
        members.sort(key=lambda row: (-row['change'], row['code']))
        sectors.append(dict(industry=industry, count=len(members),
                            median_return=median(row['change'] for row in members),
                            up=sum(row['change'] > 0 for row in members),
                            turnover=sum(row['turnover'] for row in members),
                            leaders=members[:3]))
    return sorted(sectors, key=lambda row: (-row['median_return'], row['industry']))


def _dates(db, stocks, now, issues):
    try:
        try:
            return daily_panel.sessions(db, stocks, LOOKBACK + 1, now)
        except TradingCalendarServiceError:
            # A missing old monthly calendar need not hide two confirmed closes.
            days = daily_panel.sessions(db, stocks, 2, now)
            issues.append('較早的台股交易日曆未確認，僅核對最近兩日。')
            return days
    except TradingCalendarServiceError:
        issues.append('無法確認台股交易日曆。')
    except daily_panel.MarketUnavailable:
        issues.append('尚未取得近期台股收盤資料。')
    return []


def market_pulse(db, now=None) -> dict:
    """Count changes on adjacent sessions. All ratios are fractions or multiples."""
    now = (now or daily_data_readiness.market_now()).astimezone(ZoneInfo('Asia/Taipei'))
    stocks = _ordinary(db)
    total = len(stocks)
    issues = []
    days = _dates(db, stocks, now, issues) if stocks else []
    panel = daily_panel.bars(db, stocks, days, now) if days else {}
    result = dict(expected=days[-1].isoformat() if days else None,
                  as_of=next((day.isoformat() for day in reversed(days) if panel[day]), None),
                  previous=days[-2].isoformat() if len(days) >= 2 else None,
                  total=total, priced=len(panel[days[-1]]) if days else 0, compared=0, coverage=None,
                  up=None, flat=None, down=None, turnover=None, history_count=0,
                  volume_count=None, breakout_count=None, both_count=None,
                  industries=[], sources=[TWSE, TPEX], us=_us(now),
                  gaps=[dict(date=d.isoformat(), missing=total - len(panel[d]))
                        for d in days if len(panel[d]) < total],
                  missing_dates=[d.isoformat() for d in days if not panel[d]])
    if not days:
        result['issue'] = ''.join(issues) or '沒有可確認的上市、上櫃普通股或近期交易日。'
        return result

    # Only count stocks with two consecutive confirmed and tradable bars.
    # A partial universe's turnover uses the same denominator as its breadth.
    groups = defaultdict(list)
    rows = []
    if len(days) >= 2:
        for stock in stocks.values():
            code = stock.code
            if code not in panel[days[-1]] or code not in panel[days[-2]]:
                continue
            row = _observation(code, stock.name, [panel[day].get(code) for day in days])
            groups[(stock.industry or '').strip() or '未分類'].append(row)
            rows.append(row)
    history = [row for row in rows if row['volume_ratio'] is not None]
    result.update(compared=len(rows), coverage=len(rows) / total, history_count=len(history),
                  industries=_industries(groups))
    if rows:
        result.update(up=sum(r['change'] > 0 for r in rows), flat=sum(r['change'] == 0 for r in rows),
                      down=sum(r['change'] < 0 for r in rows), turnover=sum(r['turnover'] for r in rows))
    if history:
        result.update(volume_count=sum(r['surge'] for r in history),
                      breakout_count=sum(r['breakout'] for r in history),
                      both_count=sum(r['surge'] and r['breakout'] for r in history))
    if result['missing_dates']:
        issues.append('缺少已確認的台股收盤資料，未跨日補價。')
    if len(rows) < total:
        issues.append(f'{total - len(rows)} 檔未能比較相鄰收盤，漲跌和成交額只計可比較股票。')
    if len(history) < len(rows):
        issues.append(f'{len(rows) - len(history)} 檔可比較股票缺少連續 21 日日線，未計量比或突破。')
    result['issue'] = ''.join(issues) or None
    return result
