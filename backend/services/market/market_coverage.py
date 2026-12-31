"""Stock inventory, daily comparisons and current research eligibility, independent of saved batches."""
from collections import defaultdict
from statistics import median

import twstock
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.schemas.market import CoverageStock, MarketCoverageRead
from backend.services.market import daily_data_readiness, daily_panel
from backend.services.market.instrument_currency import FOREIGN_ETF_REASON, is_foreign_etf
from backend.services.market.trading_calendar_service import TradingCalendarServiceError
from backend.services.research.candidate_ranking import rank_candidates
from backend.services.research.research_qualification import (
    MINIMUM_TURNOVER, TURNOVER_DAYS, is_liquid_day, listed_stock,
)
from backend.strategies.classic import STRATEGIES, assessment


REQUIRED = {key: rule.minimum_required_history for key, rule in STRATEGIES.items()}
LOOKBACK = max(REQUIRED.values())
LIQUIDITY = f'最近 {TURNOVER_DAYS} 個交易日每天成交額至少 {MINIMUM_TURNOVER / 1e8:g} 億元'


def _history(db, today):
    # Inventory includes incomplete rows. Only the validated panel can supply prices and signals.
    rows = db.execute(select(DailyPrice.stock_id, func.count().label('days'),
                             func.min(DailyPrice.trade_date).label('first_date'),
                             func.max(DailyPrice.trade_date).label('latest_date'))
                      .where(DailyPrice.trade_date <= today).group_by(DailyPrice.stock_id))
    return {row.stock_id: row for row in rows}


def _signals(window):
    signals = {}
    for key, rule in STRATEGIES.items():
        if len(window) < REQUIRED[key]:
            continue
        signals[key] = assessment(rule.evaluate(window))
    return signals


def _selection_reason(stock, instrument, listed, signals, liquid_days, reason):
    if not stock.is_active:
        return '主檔已停用。'
    if not listed:
        if instrument == 'ETF':
            return 'ETF 不納入上市普通股選股。'
        if stock.market == 'OTC':
            return '上櫃股票不納入上市普通股選股。'
        return '無法確認為上市普通股。'
    if not signals:
        return reason
    if liquid_days < TURNOVER_DAYS:
        return f'選股要求{LIQUIDITY}，其中 {liquid_days} 天達標。'
    return f'上市普通股，{LIQUIDITY}。'


def _stock_row(stock, history, panel, rejections, as_of, previous, warning):
    code = stock.code
    listed = listed_stock(stock)
    instrument = getattr(twstock.codes.get(code), 'type', '未知')
    # Count back from the expected close. Never bridge a gap or use a stale close as today's signal.
    window = []
    gap = None
    for day in reversed(panel):
        bar = panel[day].get(code)
        if not bar:
            if history and day >= history.first_date:
                gap = f"{day} {rejections.get((day, code), '缺少日線')}。"
            break
        window.append(bar)
    window.reverse()
    signals = _signals(window) if stock.is_active else {}
    if not stock.is_active:
        reason = '主檔已停用。'
    elif is_foreign_etf(code):
        reason = FOREIGN_ETF_REASON
    elif not history:
        reason = '尚未收錄日線。'
    elif not panel:
        reason = warning
    elif len(window) < LOOKBACK:
        reason = f'連續 {len(window)} 天有效日線。' + (gap or '歷史資料不足。')
    else:
        reason = f'最近 {LOOKBACK} 個交易日資料完整。'

    liquid_days = sum(is_liquid_day(bar) for bar in window[-TURNOVER_DAYS:])
    selection = list(signals) if listed and liquid_days == TURNOVER_DAYS else []
    quote = panel.get(as_of, {}).get(code)
    prior = panel.get(previous, {}).get(code)
    change = quote.close_price / prior.close_price - 1 if quote and prior else None
    return CoverageStock(
        code=code, name=stock.name, industry=(stock.industry or '').strip() or '未分類',
        market=stock.market, is_active=stock.is_active, instrument_type=instrument, listed=listed,
        history_days=history.days if history else 0, first_date=history.first_date if history else None,
        latest_date=history.latest_date if history else None, current=bool(window),
        close=quote.close_price if quote else None, turnover=quote.turnover if quote else None,
        change_pct=change, valid_days=len(window), eligible=bool(signals), strategies=list(signals),
        reason=reason, liquid_days=liquid_days, selection_eligible=bool(selection),
        selection_strategies=selection, matched_strategies=[key for key in selection if signals[key]['signal'] == 'BUY'],
        selection_reason=_selection_reason(stock, instrument, listed, signals, liquid_days, reason),
        signals=signals, ranks={},
    )


def _rank(rows):
    # Rank the qualified universe once, before any shortlist limit or industry filter.
    by_code = {row.code: row for row in rows}
    for key in REQUIRED:
        candidates = [
            dict(stock_code=row.code, status='candidate', signal=row.signals[key]['signal'],
                 evidence={'conditions': row.signals[key]['conditions']})
            for row in rows if key in row.matched_strategies
        ]
        _, ranked = rank_candidates(key, candidates)
        for candidate in ranked:
            rank = candidate['ranking']['rank']
            if rank is not None:
                by_code[candidate['stock_code']].ranks[key] = rank


def _summary(rows):
    # Market breadth uses comparable ordinary shares only, whether or not they pass the selection gates.
    compared = [row for row in rows if row.listed and row.change_pct is not None]
    changes = [row.change_pct for row in compared]
    return dict(
        total=len(rows), collected=sum(row.history_days > 0 for row in rows), listed=sum(row.listed for row in rows),
        current=sum(row.current for row in rows), eligible=sum(row.eligible for row in rows),
        selection_eligible=sum(row.selection_eligible for row in rows),
        matched=sum(bool(row.matched_strategies) for row in rows),
        strategy_counts={key: sum(key in row.strategies for row in rows) for key in REQUIRED},
        selection_counts={key: sum(key in row.selection_strategies for row in rows) for key in REQUIRED},
        matched_counts={key: sum(key in row.matched_strategies for row in rows) for key in REQUIRED},
        compared=len(compared), up=sum(x > 0 for x in changes), down=sum(x < 0 for x in changes),
        flat=sum(x == 0 for x in changes), median_return=round(median(changes), 6) if changes else None,
        turnover=sum(row.turnover for row in compared) if compared else None,
    )


def market_coverage(db: Session) -> MarketCoverageRead:
    now = daily_data_readiness.market_now()
    # US symbols may have either a named venue or no market metadata at all.
    stocks = {s.id: s for s in db.scalars(select(Stock).order_by(Stock.code))
              if s.market in ('TSEC', 'OTC') or (s.market == 'UNKNOWN' and s.code[:1].isdigit())}
    history = {sid: row for sid, row in _history(db, now.date()).items() if sid in stocks}
    warning = None
    dates = []
    try:
        if history:
            dates = daily_panel.sessions(db, history, LOOKBACK, now)
    except TradingCalendarServiceError:
        warning = '無法核對證交所交易日，暫停漲跌比較和策略判讀，保留主檔及日線收錄紀錄。'
    except daily_panel.MarketUnavailable:
        warning = '尚無近期日線可判讀，請先同步收盤資料。'
    rejections = {}
    # Keep inventory and receipt counts, but never expose a foreign quote as a TWD close.
    twd_stocks = {sid: stock for sid, stock in stocks.items() if not is_foreign_etf(stock.code)}
    panel = daily_panel.bars(db, twd_stocks, dates, now, rejections=rejections) if dates else {}
    expected = dates[-1] if dates else None
    as_of = next((day for day in reversed(dates) if panel[day]), None)
    previous = dates[dates.index(as_of) - 1] if as_of and as_of != dates[0] else None
    if not warning and not as_of:
        warning = '尚無已確認且有效的收盤資料。'
    elif as_of and as_of != expected:
        warning = f'{expected} 的收盤資料尚未就緒，漲跌比較截至 {as_of}，暫停策略判讀。'
    rows = []
    groups = defaultdict(list)
    for stock_id, stock in stocks.items():
        row = _stock_row(stock, history.get(stock_id), panel, rejections, as_of, previous, warning)
        rows.append(row)
        groups[row.industry].append(row)
    _rank(rows)
    industries = [dict(industry=name, **_summary(items)) for name, items in groups.items()]
    industries.sort(key=lambda item: (item['median_return'] is None, -(item['median_return'] or 0), item['industry']))
    return MarketCoverageRead(
        **_summary(rows), expected=expected, as_of=as_of, previous=previous,
        strategy_requirements=REQUIRED, stocks=rows, industries=industries, warning=warning,
        source='本機股票主檔與日線，商品分類依 twstock.codes，交易日依證交所資料。',
        notice=(f'收錄含不完整日線。判讀採台北時間 18:00 後確認、價量完整且可交易的連續日線，最多計 {LOOKBACK} 天。'
                f'選股另限啟用的上市普通股，且{LIQUIDITY}。漲跌統計只計相鄰兩日可比較的上市普通股。'
                '回測須另檢查指定期間和暖機資料。'),
    )
