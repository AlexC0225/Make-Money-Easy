"""Keep price evidence around actual positions, within their own simulation period."""
from collections import defaultdict
from datetime import date

from backend.services.research.validation_market import ValidationBar
from backend.strategies.classic import STRATEGIES


CONTEXT_SESSIONS = 10


def _visible_sessions(trades, dates):
    # Each symbol can have several positions in a study. Store overlapping candles once.
    index = {day.isoformat(): i for i, day in enumerate(dates)}
    opened = {}
    visible = defaultdict(set)
    for trade in trades:
        code, i = trade['stock_code'], index[trade['date']]
        if trade['side'] == 'BUY':
            opened[code] = max(0, i - CONTEXT_SESSIONS)
        elif code in opened:
            visible[code].update(dates[opened.pop(code):i + CONTEXT_SESSIONS + 1])
    for code, start in opened.items():
        visible[code].update(dates[start:])
    return visible


def _lines(strategy, minimum, series, i):
    if (not strategy or strategy.minimum_required_history != minimum
            or series[i].price_days < minimum or i + 1 < minimum):
        return []
    # Use the rule's exact, backward-looking inputs, including its own day offsets.
    snapshot = strategy.evaluate(series[i + 1 - minimum:i + 1]).snapshot
    if strategy.name == 'sma200_trend':
        return [snapshot['trigger']]
    if strategy.name == 'donchian_20_10':
        return [snapshot['trigger'], snapshot['structure_level']]
    if strategy.name == 'momentum_12_1':
        return [snapshot['exit_condition']['value'], snapshot['trigger']]
    return []


def build_replay(strategy_name: str, minimum_history: int, trades: list[dict], dates: list[date],
                 prices: dict[str, list[ValidationBar]]) -> dict[str, list[dict]]:
    strategy = STRATEGIES.get(strategy_name)
    replay = {}
    for code, visible in _visible_sessions(trades, dates).items():
        series = prices.get(code, [])
        replay[code] = [
            dict(date=bar.trade_date.isoformat(), open=bar.open_price, high=bar.high_price,
                 low=bar.low_price, close=bar.close_price, lines=_lines(strategy, minimum_history, series, i))
            for i, bar in enumerate(series) if bar.trade_date in visible and bar.price_days
        ]
    return replay
