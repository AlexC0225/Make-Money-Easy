"""Fill only missing daily inputs for a new experiment. Never write to an old snapshot."""
from collections import defaultdict
from datetime import date, datetime, timedelta
from math import isfinite

import twstock
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.exc import IntegrityError

from backend.db.repositories.stock_repository import StockRepository
from backend.services.market import daily_data_readiness
from backend.services.market.instrument_currency import FOREIGN_ETF_REASON, is_foreign_etf
from backend.services.backtests.backtest_preflight import complete_prices
from backend.services.market.daily_data_readiness import DailyDataReadiness, confirmed_daily_source
from backend.services.research.strategy_service import StrategyService
from backend.services.market.trading_calendar_service import TradingCalendarService
from backend.services.market.twstock_client import TwStockClientError


class HistoryRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    code: str = Field(pattern=r'^[0-9A-Z]{2,12}$')
    strategy_name: str = Field(max_length=64)
    start_date: date = Field(ge=date(1990, 1, 1))
    end_date: date

    @model_validator(mode='after')
    def check_range(self):
        if self.end_date < self.start_date:
            raise ValueError('結束日早於開始日。')
        return self


def _valid_bar(bar):
    return (complete_prices(bar) and all(value is not None and isfinite(value) and value >= 0
                                         for value in (bar.volume, bar.turnover)))


def _keep_existing(bar, now):
    return (bar.trading_status in ('suspended', 'not_tradable', 'delisted')
            or (_valid_bar(bar) and confirmed_daily_source(bar, now)))


def required_sessions(start, through, warmup, calendar, stored):
    # Walk backwards over exchange sessions, including the first requested day as one observation.
    cursor = through
    sessions = []
    remaining = warmup
    while True:
        block = []
        while cursor >= start or remaining > 0:
            if calendar.is_trading_day(cursor):
                block.append(cursor)
                if cursor < start:
                    remaining -= 1
            cursor -= timedelta(days=1)
        missing = [day for day in block if day not in stored]
        closed = calendar.confirmed_closures(missing) if missing else set()
        sessions.extend(day for day in block if day not in closed)
        remaining = sum(day < start for day in closed)
        if not remaining:
            return sorted(sessions)


def prepare_history(db, client, request: HistoryRequest):
    if is_foreign_etf(request.code):
        raise ValueError(FOREIGN_ETF_REASON)
    strategy = StrategyService(db).get_strategy(request.strategy_name)
    repository = StockRepository(db)
    code = request.code
    stock = repository.get_by_code(code)
    info = twstock.codes.get(code)
    if stock is None and (not info or info.type not in ('股票', 'ETF')):
        raise ValueError('商品目錄中沒有可確認的股票或 ETF，請檢查代碼。')
    now = daily_data_readiness.market_now()
    cutoff = now.date() - timedelta(days=now.time() < DailyDataReadiness.SOURCE_EXPECTED_TIME)
    through = DailyDataReadiness().expected_date(now, min(cutoff, request.end_date))
    if request.start_date > through:
        raise ValueError('目前尚無已完成的要求交易日。')
    prices = repository.get_daily_prices(stock.id, end_date=through) if stock else []
    stored = {bar.trade_date: bar for bar in prices}
    required = required_sessions(request.start_date, through, strategy.minimum_required_history - 1,
                                 TradingCalendarService(), stored)
    if not required:
        raise ValueError('要求區間沒有交易日。')
    try:
        listed = datetime.strptime(info.start, '%Y/%m/%d').date() if info else None
    except (TypeError, ValueError):
        listed = None
    months = defaultdict(set)
    before_listing = 0
    for day in required:
        bar = stored.get(day)
        if bar is not None and _keep_existing(bar, now):
            continue
        if bar is None and listed and day < listed:
            before_listing += 1
            continue
        months[day.replace(day=1)].add(day)
    added = 0
    failures = 0
    attempted = set()
    # The importer and a second researcher can fill the same month while the feed is in flight.
    # Release the read transaction before network I/O. Recheck the rows before writing.
    db.rollback()
    for month, missing in months.items():
        attempted.add(month)
        try:
            incoming = client.get_history_range(code, min(missing), max(missing))
            valid = {bar.trade_date: bar for bar in incoming if bar.trade_date in missing and _valid_bar(bar)}
            if not valid:
                continue
            stock = repository.get_by_code(code)
            if stock is None:
                stock = repository.upsert_stock(**client.get_stock_metadata(code))
            current = repository.get_daily_prices(stock.id, start_date=min(missing), end_date=max(missing))
            now = daily_data_readiness.market_now()
            for bar in current:
                if bar.trade_date in valid and _keep_existing(bar, now):
                    valid.pop(bar.trade_date)
            repository.upsert_daily_prices(stock.id, list(valid.values()), fetched_at=now)
            db.commit()
            added += len(valid)
        except (TwStockClientError, IntegrityError):
            db.rollback()
            failures += 1
            if failures >= 3:
                break
    # A monthly response may be partial or empty even though a concurrent
    # exchange report has just filled the gap. Report what is actually saved.
    remaining = set().union(*months.values())
    if remaining:
        db.expire_all()
        stock = repository.get_by_code(code)
        if stock is not None:
            saved = repository.get_daily_prices(stock.id, start_date=min(remaining), end_date=max(remaining))
            now = daily_data_readiness.market_now()
            remaining.difference_update(bar.trade_date for bar in saved if _keep_existing(bar, now))
    unavailable = [month.isoformat()[:7] for month in sorted(attempted) if months[month] & remaining]
    return dict(code=code, required_start=required[0], through=through, added=added,
                remaining=len(remaining), before_listing=before_listing, unavailable_months=unavailable)
