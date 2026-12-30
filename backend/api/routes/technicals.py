"""Read-only technical view of stored daily bars using the registered strategy."""
from datetime import date
from math import isfinite
from statistics import fmean

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session, require_member
from backend.core.execution_policy import execution_cost_policy
from backend.services.market import daily_data_readiness
from backend.services.market.daily_data_readiness import DailyDataReadiness
from backend.services.portfolio.holding_strategy import resolve_holding_strategy
from backend.services.research.strategy_service import StrategyService, StrategyServiceError
from backend.services.research.research_qualification import qualification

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
        if not start_date and i < len(prices) - 252:
            continue
        result.append({
            'trade_date': bar.trade_date,
            'open_price': available(bar.open_price), 'close_price': closes[i],
            'high_price': available(bar.high_price), 'low_price': available(bar.low_price),
            'volume': volumes[i], 'volume_ma20': average(volumes, i+1, 20),
            **{f'ma{period}': average(closes, i+1, period) for period in (5, 10, 20, 60, 120, 200)},
        })
    return result


def _interpret(signal, strategy):
    s = signal.snapshot
    evidence = s['research_evidence']
    fallback = {
        'hybrid_tw_strategy': '收盤守住 20 日線，且未出現四大賣點。',
        'connors_rsi2_long': '仍在等待短線反彈，且未到持有期限。沒有固定價格停損。',
        'tw_momentum_breakout_long': '守住 10 日線與移動停損，RSI(14) 不低於 50，尚未到期。',
        'tw_daily_open_momentum_long': '守住 20 日線與保護價，且短期動能未惡化、未到期。',
    }
    structure_label = '10 日線' if 'ma10' in s else '20 日線'
    structure = s.get('ma10', s.get('ma20'))
    return {
        'signal': signal.signal, 'reason': signal.reason,
        'conditions': evidence['conditions'],
        'trigger': s.get('trigger', s.get('breakout_level', s.get('sma200'))),
        'trigger_label': s.get('trigger_label', '200 日線' if 'sma200' in s else '突破門檻'),
        'structure_level': s.get('structure_level', structure),
        'structure_label': s.get('structure_label', structure_label),
        'protective_stop': s.get('protective_stop', s.get('trailing_stop')),
        'protection_atr': s.get('protection_atr'),
        'atr14': s.get('atr14'), 'rsi2': s.get('rsi2'), 'rsi14': s.get('rsi14'),
        'hold_reason': s.get('hold_reason', fallback.get(strategy.name)),
        'exit_rule': s.get('exit_rule', ' '.join(evidence['risks'])),
        'max_holding_days': getattr(strategy, 'max_holding_days', None),
        'holding_days': s.get('holding_days'),
    }


@router.get('/{code}')
def technicals(code: str, strategy_name: str, start_date: date | None = None, end_date: date | None = None,
               db: Session = Depends(get_db_session), member=Depends(require_member)):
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
        'version': strategy.version, 'historical': historical, 'readiness': readiness,
        'bars': _series(prices, start_date), 'entry': None, 'holding': None,
        'holding_strategy': None, 'analysis_error': None,
        'qualification': qualification(stock, prices, readiness, strategy.minimum_required_history),
        'costs': execution_cost_policy(service.settings),
    }
    if not readiness.ready or not result['bars']:
        return result
    try:
        result['entry'] = _interpret(service.evaluate_strategy(code, strategy_name, prices), strategy)
        # Never mix today's account with a historical chart.
        position = None if historical else service.get_position_context(member.id, stock.id)
        if position:
            origin = resolve_holding_strategy(db, member.id, stock.id, strategy, service.strategies)
            result['holding_strategy'] = origin.describe()
            status = service.holding_readiness(strategy, prices, position, readiness)
            if not status.ready or origin.source == 'blocked':
                reason = origin.note if origin.source == 'blocked' else status.reason
                result['holding'] = {**position, 'signal': 'BLOCKED', 'reason': reason,
                                     'protective_stop': None, 'structure_level': None}
                return result
            assessment = service.evaluate_strategy(code, strategy_name, prices, position)
            result['holding'] = {**_interpret(assessment, strategy), **position}
    except StrategyServiceError as exc:
        result['analysis_error'] = str(exc)
    return result
