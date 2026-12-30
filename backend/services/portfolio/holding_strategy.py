"""Resolve a paper position's exit rules without changing historical rows."""
from dataclasses import dataclass

from sqlalchemy import select

from backend.core.enums import OrderSide, OrderStatus
from backend.db.models.order import Order, Trade
from backend.db.models.portfolio import Position
from backend.db.models.strategy import StrategyRun
from backend.services.backtests.backtest_experiment import content_version, strategy_manifest


def implementation_id(strategy):
    manifest = strategy_manifest(strategy)
    return content_version([manifest['implementation_version'], manifest['parameters']])


@dataclass(frozen=True)
class HoldingStrategy:
    source: str
    strategy_name: str
    version: str
    note: str
    opening_run: StrategyRun | None = None

    def describe(self):
        return {'source': self.source, 'strategy_name': self.strategy_name,
                'version': self.version, 'note': self.note}

    def same_opening_request(self, identity):
        """Changing the entry selector cannot reinterpret its own BUY as an exit."""
        if not self.opening_run or not self.opening_run.execution_key:
            return False
        original = self.opening_run.snapshot_json.get('execution_context')
        return original == {**identity, 'strategy': self.strategy_name, 'version': self.version}


def resolve_holding_strategy(session, user_id, stock_id, requested, strategies):
    """Use only the exact fill and its owner's matching executed BUY.

    Imported, mixed and pre-link positions have no provable entry strategy.
    Never guess it from the last BUY for the ticker or the last assessment.
    """
    fallback = HoldingStrategy(
        'plan', requested.name, requested.version,
        f'無法確認進場策略，依目前指定策略評估 · {requested.title} v{requested.version}')
    invalid = HoldingStrategy(
        'blocked', requested.name, requested.version, '進場成交來源不完整或有衝突，暫停自動退出，請人工評估。')
    trade_id = session.scalar(select(Position.entry_trade_id).where(
        Position.user_id == user_id, Position.stock_id == stock_id, Position.quantity > 0))
    if trade_id is None:
        return fallback
    fill = session.scalar(select(Trade).join(Order, Trade.order_id == Order.id).where(
        Trade.id == trade_id, Trade.user_id == user_id, Trade.stock_id == stock_id,
        Trade.side == OrderSide.buy.value, Order.user_id == user_id, Order.stock_id == stock_id,
        Order.side == OrderSide.buy.value, Order.status == OrderStatus.filled.value,
        Order.filled_quantity == Trade.fill_quantity))
    if not fill:
        return invalid
    # Filter by owner/stock first. Discard malformed links instead of coercing
    # untrusted legacy JSON to SQL integers differently on SQLite and Postgres.
    matching = []
    for run in session.scalars(select(StrategyRun).where(
            StrategyRun.owner_id == user_id, StrategyRun.stock_id == stock_id,
            StrategyRun.scope == 'personal', StrategyRun.signal == 'BUY')):
        receipt = (run.snapshot_json or {}).get('execution_result')
        if not isinstance(receipt, dict) or receipt.get('order_id') != fill.order_id:
            continue
        if (type(receipt['order_id']) is not int or receipt.get('status') != 'APPLIED'
                or receipt.get('applied') is not True or receipt.get('action') != 'BUY'
                or receipt.get('quantity') != fill.fill_quantity):
            return invalid
        matching.append(run)
    if not matching:
        return fallback
    if len(matching) != 1:
        return invalid
    origin = matching[0]
    strategy = strategies.get(origin.strategy_name)
    saved = origin.snapshot_json
    if (not strategy or origin.strategy_version != strategy.version
            or origin.analysis_context != strategy.analysis_context
            or ('entry_implementation' in saved and saved['entry_implementation'] != implementation_id(strategy))):
        return HoldingStrategy('blocked', origin.strategy_name, origin.strategy_version or 'unknown',
                               '原進場策略、版本或實作已不相容，暫停自動退出，請人工評估。')
    return HoldingStrategy('entry', strategy.name, strategy.version,
                           f'沿用進場策略 · {strategy.title} v{strategy.version}', origin)
