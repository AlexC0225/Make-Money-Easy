"""Private entry allocation uses the same evidence scores as market research."""

from backend.services.market import daily_data_readiness
from backend.services.research.candidate_market import market_series
from backend.services.research.candidate_ranking import rank_candidates
from backend.services.market.daily_data_readiness import DailyDataReadiness
from backend.services.research.strategy_service import StrategyService, StrategyServiceError
from backend.services.research.research_qualification import TURNOVER_DAYS, qualification, shortlist


def paper_allocation_policy(strategy) -> dict:
    return {'id': 'holdings_then_entry_rank_v1', 'version': 1,
            'strategy_version': strategy.version, 'holding_order': 'stock_code_ascending',
            'entry_ranking': rank_candidates(strategy.name, [])[0],
            'shortlist_policy': 'listed_liquid_top20_v1',
            'notice': '先處理全部持倉，再按候選分數由高至低配置入場；同分依股票代碼。'}


def rank_paper_entries(session, strategy_name: str, codes: list[str]) -> tuple[dict, list[dict]]:
    strategies = StrategyService(session)
    now = daily_data_readiness.market_now()
    try:
        strategy = strategies.get_strategy(strategy_name)
    except StrategyServiceError:
        strategy = None
    if not strategy:
        return rank_candidates(strategy_name, [])
    # One extra bar accounts for an unconfirmed same-day observation before close.
    window = max(TURNOVER_DAYS, strategy.minimum_required_history) + 1
    results = []
    for code, stock, prices in market_series(session, sorted(set(codes)), now.date(), window=window):
        item = {'stock_code': code, 'status': 'excluded', 'signal': None, 'evidence': None,
                'strategy_version': strategy.version if strategy else None,
                'signal_data_date': None}
        if stock is not None and stock.is_active and strategy is not None:
            readiness = DailyDataReadiness().assess(prices, minimum_history=max(TURNOVER_DAYS, strategy.minimum_required_history),
                                                   for_execution=True, now=now)
            item['qualification'] = qualification(stock, prices, readiness, strategy.minimum_required_history)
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
    policy, ranked = rank_candidates(strategy_name, results)
    selected = set(shortlist(ranked)['codes'])
    entries = [row for row in ranked if row['stock_code'] in selected]
    for rank, row in enumerate(entries, 1):
        row['shortlist_rank'] = rank
    return policy, entries
