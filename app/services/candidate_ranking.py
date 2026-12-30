"""Explainable entry-condition scores within one immutable research batch."""
from math import isfinite


COMPONENT_KEYS = {
    'connors_rsi2_long': ['entry_rsi'],
    'tw_daily_open_momentum_long': ['return20', 'return60', 'return120', 'relative_volume', 'extension'],
    'tw_momentum_breakout_long': ['return60', 'relative_volume', 'entry_rsi'],
    'hybrid_tw_strategy': ['ma20_above_ma60', 'close_above_ma20', 'volume'],
    'tw_trend_strength_long': ['return20', 'relative_volume'],
    'tw_base_breakout_long': ['base_width', 'relative_volume', 'breakout'],
    'tw_trend_pullback_long': ['pullback_distance', 'pullback_volume', 'reclaim'],
}


def _score(result, keys):
    if result['status'] != 'candidate' or result['signal'] != 'BUY':
        return {'status': 'not_candidate', 'score': None, 'rank': None, 'components': [],
                'reason': '未入選候選，不參與評分排序。'}
    unavailable = {'status': 'unavailable', 'score': None, 'rank': None, 'components': [],
                   'reason': '排序條件證據不足或策略未支援，未提供分數。'}
    conditions = {item['key']: item for item in (result.get('evidence') or {}).get('conditions', [])}
    if not keys:
        return unavailable
    components = []
    for key in keys:
        condition = conditions.get(key)
        if condition is None or not condition.get('passed'):
            return unavailable
        value, threshold = condition['value'], condition['threshold']
        if (type(value) not in (int, float) or type(threshold) not in (int, float)
                or not isfinite(value) or not isfinite(threshold) or threshold <= 0):
            return unavailable
        if condition['comparison'] in ('>', '>='):
            margin = (value - threshold) / threshold
        elif condition['comparison'] in ('<', '<='):
            margin = (threshold - value) / threshold
        else:
            return unavailable
        points = 100 * min(1, max(0, margin))
        components.append({**condition, 'weight': 1 / len(keys), 'normalized_margin': margin,
                           'points': points, 'contribution': points / len(keys)})
    return {'status': 'ranked', 'score': round(sum(item['contribution'] for item in components), 6),
            'rank': None, 'components': components, 'reason': None}


def rank_candidates(strategy_name, results):
    keys = COMPONENT_KEYS.get(strategy_name, [])
    policy = {
        'version': 'entry_margin_v1', 'supported': bool(keys), 'component_keys': list(keys),
        'formula': '下限差距=(實際值−門檻)/門檻；上限差距=(門檻−實際值)/門檻；分項=100×min(1,max(0,差距))；總分=分項等權平均。',
        'score_decimals': 6, 'tie_breaker': 'stock_code_ascending',
        'notice': '條件符合分數，非獲利機率；僅限同策略、情境與批次內比較。',
    }
    for result in results:
        result['ranking'] = _score(result, keys)
    ordered = sorted(results, key=lambda item: (
        item['ranking']['score'] is None,
        -(item['ranking']['score'] or 0),
        item['stock_code'],
    ))
    for rank, result in enumerate(ordered, start=1):
        if result['ranking']['score'] is not None:
            result['ranking']['rank'] = rank
    return policy, ordered
