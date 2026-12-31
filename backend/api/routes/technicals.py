"""Read-only technical view of stored daily bars using the registered strategy."""
from datetime import date
from math import isfinite
from statistics import fmean

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session, require_member
from backend.core.execution_policy import execution_cost_policy
from backend.services.market import daily_data_readiness
from backend.services.market.instrument_currency import FOREIGN_ETF_REASON, is_foreign_etf
from backend.services.market.daily_data_readiness import DailyDataReadiness
from backend.services.portfolio.holding_strategy import resolve_holding_strategy
from backend.services.research.strategy_service import StrategyService, StrategyServiceError
from backend.services.research.research_qualification import qualification
from backend.strategies.classic import assessment

router = APIRouter(prefix='/technicals', tags=['technicals'])


def _series(prices, start_date):
    # Keep the warm-up history outside the viewport. Missing values stay missing.
    def available(value):
        return value if value is not None and isfinite(value) else None

    def average(values, end, period):
        window = values[end-period:end]
        if end < period or None in window:
            return None
        return fmean(window)

    closes = [available(bar.close_price) for bar in prices]
    volumes = [available(bar.volume) for bar in prices]
    result = []
    for i, bar in enumerate(prices):
        if start_date and bar.trade_date < start_date:
            continue
        if not start_date and i < len(prices) - 253:
            continue
        result.append({
            'trade_date': bar.trade_date,
            'open_price': available(bar.open_price), 'close_price': closes[i],
            'high_price': available(bar.high_price), 'low_price': available(bar.low_price),
            'volume': volumes[i], 'volume_ma20': average(volumes, i+1, 20),
            **{f'ma{period}': average(closes, i+1, period) for period in (5, 10, 20, 60, 120, 200)},
        })
    return result


@router.get('/{code}')
def technicals(code: str, strategy_name: str, start_date: date | None = None, end_date: date | None = None,
               db: Session = Depends(get_db_session), member=Depends(require_member)):
    if is_foreign_etf(code):
        raise HTTPException(400, FOREIGN_ETF_REASON)
    if start_date and end_date and start_date > end_date:
        raise HTTPException(400, '起始日期不能晚於截止日期。')
    service = StrategyService(db)
    stock = service.stock_repository.get_by_code(code)
    if stock is None:
        raise HTTPException(404, '尚未同步這檔股票，請先更新行情。')
    try:
        strategy = service.get_strategy(strategy_name)
    except StrategyServiceError as exc:
        raise HTTPException(400, '查無指定的研究策略。') from exc
    now = daily_data_readiness.market_now()
    series = service.stock_repository.get_daily_prices(stock.id, end_date=min(now.date(), end_date or now.date()))
    readiness = DailyDataReadiness().assess(
        series, minimum_history=strategy.minimum_required_history, requested_end=end_date, for_execution=True, now=now)
    prices = [bar for bar in series if not readiness.expected_data_date or bar.trade_date <= readiness.expected_data_date]
    historical = end_date is not None and end_date < now.date()
    result = {
        'code': code, 'name': stock.name, 'strategy': strategy.name, 'title': strategy.title,
        'version': strategy.version, 'minimum_history': strategy.minimum_required_history,
        'historical': historical, 'readiness': readiness,
        'bars': _series(prices, start_date), 'entry': None, 'holding': None,
        'holding_strategy': None, 'analysis_error': None,
        'qualification': qualification(stock, prices, readiness, strategy.minimum_required_history),
        'costs': execution_cost_policy(service.settings),
    }
    if not result['bars']:
        return result
    if readiness.ready:
        try:
            result['entry'] = assessment(service.evaluate_strategy(code, strategy_name, prices))
        except StrategyServiceError as exc:
            result['analysis_error'] = str(exc)
    # A different entry selector may need more warm-up than the opening rule.
    # Always assess the original holding independently on current charts.
    position = None if historical else service.get_position_context(member.id, stock.id)
    if not position:
        return result
    origin = resolve_holding_strategy(db, member.id, stock.id, strategy, service.strategies)
    result['holding_strategy'] = origin.describe()
    blocked = {**position, 'signal': 'BLOCKED', 'structure_level': None}
    if origin.source == 'blocked':
        result['holding'] = dict(blocked, reason=origin.note)
        return result
    status = readiness
    if origin.strategy_name != strategy_name:
        holding_strategy = service.get_strategy(origin.strategy_name)
        status = DailyDataReadiness().assess(
            series, minimum_history=holding_strategy.minimum_required_history, for_execution=True, now=now)
    if not status.ready:
        result['holding'] = dict(blocked, reason=status.reason)
        return result
    try:
        signal = service.evaluate_strategy(code, origin.strategy_name, prices, position)
        result['holding'] = {**assessment(signal), **position}
    except StrategyServiceError as exc:
        result['holding'] = dict(blocked, reason=str(exc))
    return result
