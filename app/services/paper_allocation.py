"""Private entry allocation uses the same evidence scores as market research."""

from app.services import daily_data_readiness
from app.services.candidate_ranking import rank_candidates
from app.services.daily_data_readiness import DailyDataReadiness
from app.services.strategy_service import StrategyService, StrategyServiceError


def paper_allocation_policy(strategy) -> dict:
    return {'id': 'holdings_then_entry_rank_v1', 'version': 1,
            'strategy_version': strategy.version, 'holding_order': 'stock_code_ascending',
            'entry_ranking': rank_candidates(strategy.name, [])[0],
            'notice': '先處理全部持倉，再按候選分數由高至低配置入場；同分依股票代碼。'}


def rank_paper_entries(session, strategy_name: str, codes: list[str]) -> tuple[dict, list[dict]]:
    strategies = StrategyService(session)
    now = daily_data_readiness.market_now()
    try:
        strategy = strategies.get_strategy(strategy_name)
    except StrategyServiceError:
        strategy = None
    results = []
    for code in sorted(set(codes)):
        item = {'stock_code': code, 'status': 'excluded', 'signal': None, 'evidence': None,
                'strategy_version': strategy.version if strategy else None,
                'signal_data_date': None}
        stock = strategies.stock_repository.get_by_code(code)
        if stock is not None and stock.is_active and strategy is not None:
            prices = strategies.stock_repository.get_daily_prices(stock.id)
            readiness = DailyDataReadiness().assess(prices, minimum_history=strategy.minimum_required_history,
                                                   for_execution=True, now=now)
            item['signal_data_date'] = readiness.expected_data_date.isoformat() if readiness.expected_data_date else None
            if readiness.ready:
                try:
                    signal = strategies.evaluate_strategy(code, strategy_name,
                        [bar for bar in prices if bar.trade_date <= readiness.expected_data_date])
                    item.update(status='candidate' if signal.signal == 'BUY' else 'excluded',
                                signal=signal.signal, evidence=signal.snapshot.get('research_evidence'))
                except StrategyServiceError:
                    # The execution attempt records the failure for this code.
                    pass
        results.append(item)
    return rank_candidates(strategy_name, results)
