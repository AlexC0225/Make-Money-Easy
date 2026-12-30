"""Compare retained evidence without re-running strategies or ranking winners."""
from backend.services.backtests.backtest_service import BacktestService


CONDITION_LABELS = {
    'initial_cash': '初始資金', 'stock_codes': '股票池與配置順序',
    'effective_ranges': '各股有效區間', 'analysis_context': '分析情境',
    'data_version': '資料版本', 'engine_version': '引擎版本',
    'execution_policy': '成本與成交政策',
}
REQUIRED_POLICY_FIELDS = (
    'id', 'version', 'signal_cutoff', 'execution_timing', 'price_basis',
    'missing_open', 'missing_session', 'zero_or_unknown_volume', 'known_nontradable_session',
    'unknown_trading_status', 'order_priority', 'fee_rate', 'minimum_fee', 'tax_rate', 'slippage_bps',
)


def retained_conditions(result):
    experiment = result.get('experiment') or {}
    request = experiment.get('request') or {}
    strategy = experiment.get('strategy') or {}
    policy = result['result'].get('execution_policy')
    if not isinstance(policy, dict) or any(policy.get(key) is None for key in REQUIRED_POLICY_FIELDS):
        policy = None
    return {
        'initial_cash': request.get('initial_cash'), 'stock_codes': request.get('codes'),
        'effective_ranges': result['result'].get('effective_ranges'),
        'analysis_context': strategy.get('analysis_context'),
        'data_version': result.get('data_version'), 'engine_version': result.get('engine_version'),
        'execution_policy': policy,
    }


class BacktestComparisonService:
    def __init__(self, session):
        self.backtests = BacktestService(session)

    def compare(self, result_ids, owner_id):
        results = [self.backtests.get_backtest_result(result_id, owner_id=owner_id).model_dump(mode='json')
                   for result_id in result_ids]
        conditions = [retained_conditions(result) for result in results]
        differences = []
        for key, label in CONDITION_LABELS.items():
            values = [row[key] for row in conditions]
            reason = ('unknown' if any(value is None for value in values) else
                      'different' if any(value != values[0] for value in values[1:]) else None)
            if reason:
                differences.append({'field': key, 'label': label, 'reason': reason,
                                    'values': [{'result_id': result_id, 'value': value}
                                               for result_id, value in zip(result_ids, values)]})
        status = ('unknown' if any(row['reason'] == 'unknown' for row in differences) else
                  'different' if differences else 'compatible')
        return {'results': results, 'compatibility': {
            'status': status, 'differences': differences,
            'notice': '保留選取順序並呈現條件差異；不依報酬排出勝負。策略與參數可以不同，基準僅代表各次固定股票池。',
        }}
