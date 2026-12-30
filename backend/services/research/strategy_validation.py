"""Replay a daily selection rule with funds, positions and a chronological holdout."""
from collections import Counter
from dataclasses import replace

from backend.config import get_settings
from backend.schemas.strategy_validation import ValidationPlan
from backend.services.backtests.backtest_experiment import strategy_manifest
from backend.services.backtests.backtest_performance import build_performance_report
from backend.services.backtests.backtest_service import BacktestSpec
from backend.services.research.candidate_ranking import rank_candidates
from backend.services.backtests.daily_backtest_engine import run_daily_backtest
from backend.services.research.research_qualification import MINIMUM_TURNOVER, SHORTLIST_LIMIT, TURNOVER_DAYS, shortlist
from backend.services.research.validation_market import read_market
from backend.services.research.validation_universe import ValidationError, resolve_universe, supported_strategies
from backend.strategies.base import StrategySignal


class DailySelection:
    """Evaluate a day, retain only decision evidence and queue exits before ranked entries."""
    def __init__(self, strategy, exclusions, progress):
        self.strategy = strategy
        self.exclusions = exclusions
        self.entries = {}
        self.progress = progress
        self.days = []
        self.coverage = Counter()
        self.observed = self.ready = self.liquid = 0

    def evaluate(self, code, window, position):
        self.observed += 1
        bar = window[-1]
        minimum = self.strategy.minimum_required_history
        if bar.valid_days < minimum:
            return None
        self.coverage[code] += 1
        self.ready += 1
        liquid = bar.liquid_days >= TURNOVER_DAYS
        self.liquid += int(liquid)
        # Rank the whole market independently of positions and personal exclusions.
        if liquid:
            signal = self.strategy.evaluate(window[-minimum:])
            if signal.signal == 'BUY':
                self.entries[code] = signal
        if not position:
            return None
        # Losing liquidity must not disable exits. Keep the signal that anchored the stop.
        entry = next(i for i, b in enumerate(window) if b.trade_date == position['entry_date'])
        signal_history = getattr(self.strategy, 'signal_history_days', 0)
        if bar.valid_days < len(window) - entry + signal_history:
            return None
        history = window[max(0, min(len(window) - minimum, entry - minimum)):]
        return self.strategy.evaluate(history, position_context=position)

    def select(self, day, signals, holdings):
        exiting = {code: s for code, s in signals.items() if code in holdings and s.signal == 'SELL'}
        candidates = [
            dict(stock_code=code, signal='BUY', status='candidate', qualification={'eligible': True},
                 evidence=s.snapshot.get('research_evidence'))
            for code, s in self.entries.items()
        ]
        _, ranked = rank_candidates(self.strategy.name, candidates)
        selected = shortlist(ranked)['codes']
        blocked = {code: 'holding' if code in holdings else 'excluded'
                   for code in selected if code in holdings or code in self.exclusions}
        entries = {code: self.entries[code] for code in selected if code not in blocked}
        self.entries.clear()
        scores = {row['stock_code']: row['ranking'] for row in ranked}
        self.days.append(dict(
            date=day.isoformat(), observed=self.observed, ready=self.ready, liquid=self.liquid,
            candidates=len(candidates), holdings=len(holdings), exits=list(exiting),
            unchecked_holdings=sorted(holdings.difference(signals)),
            selected=[dict(code=code, rank=i, score=scores[code]['score'], blocked=blocked.get(code),
                           components=[dict(label=c['label'], value=c['value'], comparison=c['comparison'],
                                            threshold=c['threshold'], points=c['points'])
                                       for c in scores[code]['components']])
                      for i, code in enumerate(selected, 1)],
        ))
        self.observed = self.ready = self.liquid = 0
        if len(self.days) % 20 == 0:
            self.progress(len(self.days))
        return {**exiting, **entries}


def _slippage(result):
    return round(sum(t.get('slippage', 0) for t in result['trades']), 2)


def _sample(name, dates, strategy, plan, spec, stocks, prices, settings, exclusions, progress):
    selector = DailySelection(strategy, exclusions, lambda n: progress(f'{name}逐日驗證 {n} / {len(dates)}'))
    start_indices = dict.fromkeys(spec.codes, 0)
    arguments = dict(stocks=stocks, prices=prices, start_indices=start_indices, settings=settings,
                     sessions=dates, slippage_bps=plan.slippage_bps)
    result = run_daily_backtest(spec, **arguments, evaluate=selector.evaluate, select_at_close=selector.select,
                                entry_window=strategy.minimum_required_history)
    # Buy-and-hold commits equal cash before the first open. Unfilled allocations remain in cash.
    benchmark_spec = replace(spec, cash_allocation_pct=100, max_open_positions=len(stocks))
    benchmark = run_daily_backtest(
        benchmark_spec, **arguments, evaluate=None, buy_budget_per_stock=spec.initial_cash / len(stocks),
        initial_orders={code: StrategySignal('hold', 'BUY', '期初等額配置', dates[0]) for code in stocks},
    )
    available = [day for day in selector.days if day['ready']]
    signal_days = sum(bool(d['ready']) for d in selector.days[:-1])
    baseline = build_performance_report(benchmark)
    performance = build_performance_report(result)
    closed = [t for t in result['trades'] if t['side'] == 'SELL']
    exits = {}
    for trade in closed:
        row = exits.setdefault(trade['reason'], {'count': 0, 'pnl': 0})
        row['count'] += 1
        row['pnl'] = round(row['pnl'] + trade['pnl'], 2)
    coverage = [{'code': code, 'days': selector.coverage[code]} for code in stocks
                if selector.coverage[code] < len(dates)]
    benchmark_return = baseline['metrics']['total_return']['value'] if benchmark['trades'] else None
    return dict(
        label=name, start=dates[0].isoformat(), end=dates[-1].isoformat(), days=selector.days,
        first_ready=available[0]['date'] if available else None, ready_days=len(available),
        signal_days=signal_days, coverage_gaps=coverage, missing_codes=len(stocks) - len(selector.coverage),
        performance=performance if signal_days else None,
        benchmark=dict(total_return=benchmark_return, invested_count=len(benchmark['trades']),
                       max_drawdown=baseline['metrics']['max_drawdown']['value'] if benchmark['trades'] else None,
                       fees_and_tax=baseline['costs']['total'], slippage=_slippage(benchmark)),
        slippage=_slippage(result), exit_reasons=exits,
        average_pnl=round(sum(t['pnl'] for t in closed) / len(closed), 2) if closed else None,
        curve=[dict(date=s['date'], phase=s['phase'], equity=s['equity'], benchmark=b['equity'])
               for s, b in zip(result['equity_curve'], benchmark['equity_curve'], strict=True)],
        trades=result['trades'], skipped_orders=result['skipped_orders'],
    ), result['execution_policy']


def run_validation(db, owner_id, request, progress):
    plan = ValidationPlan.model_validate({k: request[k] for k in ValidationPlan.model_fields})
    strategy = supported_strategies(db).get(plan.strategy_name)
    if not strategy or strategy.version != request['strategy_version']:
        raise ValidationError('送出後策略版本已改變，請重新確認並提交。')
    manifest = strategy_manifest(strategy)
    if any(manifest[k] != request[k] for k in ('implementation_version', 'parameters')):
        raise ValidationError('送出後策略實作或參數已改變，請重新確認並提交。')
    stocks = resolve_universe(db, request['universe'])
    settings = get_settings()
    minimum = strategy.minimum_required_history
    prices, segments, captured = read_market(db, stocks, plan, minimum)
    # Release the market reader before the CPU-intensive replay and progress updates.
    db.commit()
    spec = BacktestSpec(
        user_id=owner_id, codes=list(stocks), strategy_name=plan.strategy_name,
        start_date=plan.start_date, end_date=plan.end_date, initial_cash=plan.initial_cash,
        position_sizing_mode='cash_percent', lot_size=settings.default_lot_size,
        cash_allocation_pct=plan.cash_allocation_pct, max_open_positions=plan.max_open_positions,
        portfolio_mode=True,
    )
    samples = []
    for label, dates in zip(['樣本內', '樣本外'], segments, strict=True):
        progress(f'{label}逐日驗證 0 / {len(dates)}')
        sample, policy = _sample(label, dates, strategy, plan, spec, stocks, prices, settings,
                                 set(request['exclusions']), progress)
        samples.append(sample)
    if not any(sample['signal_days'] for sample in samples):
        raise ValidationError(f'兩段都沒有可銜接次日開盤的訊號日。請確認至少 {minimum} 筆連續完整日線及後續行情。')
    return dict(
        captured_at=captured.isoformat(), samples=samples, execution_policy=policy,
        strategy={key: manifest[key] for key in ('name', 'version', 'title', 'parameters', 'implementation_version')},
        ranking=rank_candidates(strategy.name, [])[0], minimum_history=minimum, shortlist_limit=SHORTLIST_LIMIT,
        turnover_days=TURNOVER_DAYS, minimum_turnover=MINIMUM_TURNOVER,
        universe=dict(count=len(stocks), notice='母體採提交時主檔中的啟用上市普通股，無歷史下市名單，仍有存活者與選樣偏差。'
                      '行情採執行時儲存版本，未確認還原權息及歷史修訂。'),
    )
