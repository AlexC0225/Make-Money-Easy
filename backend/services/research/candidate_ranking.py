"""Explainable entry-condition scores within one immutable research batch."""
from math import isfinite

from backend.services.research.research_qualification import shortlist
from backend.strategies.classic import STRATEGIES


def _score(result, key):
    if result['status'] != 'candidate' or result['signal'] != 'BUY':
        return {'status': 'not_candidate', 'score': None, 'rank': None, 'components': [],
                'reason': '未入選候選，不參與評分排序。'}
    unavailable = {'status': 'unavailable', 'score': None, 'rank': None, 'components': [],
                   'reason': '排序條件證據不足或策略未支援，未提供分數。'}
    conditions = (result.get('evidence') or {}).get('conditions', [])
    entry = next((item for item in conditions if item.get('key') == key), None)
    if not key or not entry or not entry.get('passed') or entry.get('comparison') != '>':
        return unavailable
    value, threshold = entry.get('value'), entry.get('threshold')
    if (type(value) not in (int, float) or type(threshold) not in (int, float)
            or not isfinite(value) or not isfinite(threshold) or not value > threshold > 0):
        return unavailable
    # For 12−1 this is the actual historical return. Capping it at 100%
    # would order the strongest performers alphabetically.
    margin = (value - threshold) / threshold
    points = 100 * margin
    if not isfinite(points):
        return unavailable
    component = {**entry, 'weight': 1, 'normalized_margin': margin, 'points': points, 'contribution': points}
    return {'status': 'ranked', 'score': round(points, 6), 'rank': None,
            'components': [component], 'reason': None}


def rank_candidates(strategy_name, results):
    key = strategy_name if strategy_name in STRATEGIES else None
    policy = {
        'version': 'entry_margin_v2', 'supported': bool(key), 'component_keys': [key] if key else [],
        'formula': '分數 = 100 ×（實際值 − 進場門檻）÷ 進場門檻。只排列符合條件的股票，分數可超過 100。',
        'score_decimals': 6, 'tie_breaker': 'stock_code_ascending',
        'notice': '條件符合分數，非獲利機率；僅限同策略、情境與批次內比較。',
    }
    for result in results:
        result['ranking'] = _score(result, key)
    ordered = sorted(results, key=lambda item: (
        item['ranking']['score'] is None,
        -(item['ranking']['score'] or 0),
        item['stock_code'],
    ))
    for rank, result in enumerate(ordered, start=1):
        if result['ranking']['score'] is not None:
            result['ranking']['rank'] = rank
    return policy, ordered


def rank_entries(strategy_name, entries):
    """Rank BUY signals from the already qualified pool, before owner exclusions."""
    candidates = [
        dict(stock_code=code, signal=signal.signal, status='candidate', qualification={'eligible': True},
             evidence=signal.snapshot['research_evidence'])
        for code, signal in entries.items()
    ]
    _, ranked = rank_candidates(strategy_name, candidates)
    return shortlist(ranked)['codes'], {row['stock_code']: row['ranking'] for row in ranked}
