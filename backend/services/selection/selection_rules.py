"""Screen the same qualified, point-in-time universe used by daily replay."""
from collections import Counter
from datetime import date

from backend.services.research.candidate_ranking import rank_entries
from backend.strategies.classic import STRATEGIES, assessment


ROUTES = {name: strategy.title for name, strategy in STRATEGIES.items()}


def screen(stocks: dict[str, dict], as_of: date) -> dict:
    """SelectionMarket supplies liquid, contiguous bars ending at this close."""
    results = {}
    for key, strategy in STRATEGIES.items():
        minimum = strategy.minimum_required_history
        pool, entries, excluded = set(), {}, Counter()
        for code, stock in stocks.items():
            bars = stock['bars']
            if len(bars) < minimum or bars[-1].trade_date != as_of:
                excluded[f'缺截至評估日的 {minimum} 筆連續日線'] += 1
                continue
            try:
                signal = strategy.evaluate(bars)
            except ValueError as exc:
                excluded[str(exc)] += 1
                continue
            pool.add(code)
            if signal.signal == 'BUY':
                entries[code] = signal
            else:
                label = signal.snapshot['research_evidence']['conditions'][0]['label']
                excluded[f'未符合「{label}」'] += 1
        selected, scores = rank_entries(key, entries)
        rows = [
            dict(code=code, score=scores[code]['score'], assessment=assessment(entries[code]),
                 reasons=[entries[code].reason], risks=entries[code].snapshot['research_evidence']['risks'])
            for code in selected
        ]
        results[key] = dict(pool=pool, evaluated=len(pool), qualified=len(entries),
                            excluded=dict(excluded), rows=rows)
    return results
