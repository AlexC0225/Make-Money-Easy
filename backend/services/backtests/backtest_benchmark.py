"""A precommitted equal allocation evaluated on the experiment's daily clock."""
from dataclasses import replace

from backend.services.backtests.daily_backtest_engine import run_daily_backtest
from backend.services.backtests.backtest_performance import build_performance_report
from backend.strategies.base import StrategySignal


def build_buy_and_hold_benchmark(spec, stocks, prices, start_indices, settings, data_version):
    first_date = min(prices[code][index].trade_date for code, index in start_indices.items())
    allocation = spec.initial_cash / len(spec.codes)
    policy = {
        'id': 'initial_equal_weight_buy_and_hold_v1', 'version': 1,
        'label': '同股票池期初等權買入持有', 'stock_codes': list(spec.codes),
        'entry_date': first_date.isoformat(), 'allocation_per_stock': allocation,
        'entry': 'precommitted_initial_session_open', 'quantity_unit': 'whole_share',
        'rebalancing': 'none', 'terminal_liquidation': False,
        'unused_allocation': 'retain_cash_without_redistribution',
        'notice': '這是本次固定股票池的持有基準，不代表整體市場；不排除選樣與存活者偏差。',
        'rules': [
            '期初將原始本金等額分配，每檔預算包含買入費用；依既有資金比例規則買入整數股，餘額保留現金。',
            '只在整體有效區間首日開盤嘗試一次；缺價、不可交易或尚未進入該股有效區間時保留其現金，不延後或分給其他股票。',
            '固定配置於開盤前決定，不使用當日收盤訊號；其後只估值，不再平衡、不在期末假設賣出。',
        ],
    }
    benchmark_spec = replace(spec, position_sizing_mode='cash_percent', cash_allocation_pct=100,
                             max_open_positions=len(spec.codes))
    orders = {code: StrategySignal(policy['id'], 'BUY', policy['label'], first_date) for code in spec.codes}
    result = run_daily_backtest(
        benchmark_spec, stocks, prices, start_indices, settings,
        lambda code, window, position: StrategySignal(policy['id'], 'HOLD', '持有至期末', window[-1].trade_date),
        initial_orders=orders, buy_budget_per_stock=allocation,
    )
    result['execution_policy'] = {**result['execution_policy'],
                                  'signal_cutoff': 'precommitted_initial_allocation',
                                  'execution_timing': 'initial_session_open',
                                  'label': '期初預先決定等額配置，首日開盤嘗試買入',
                                  'id': policy['id']}
    result.update(policy=policy, data_version=data_version, execution_timing='initial_session_open')
    result['performance'] = build_performance_report(result)
    return result
