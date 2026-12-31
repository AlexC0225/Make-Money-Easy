from dataclasses import dataclass
from datetime import timezone

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from backend.config import get_settings
from backend.core.enums import OrderSide, OrderStatus, OrderType
from backend.db.models.order import Order, Trade
from backend.db.models.portfolio import Position
from backend.db.models.user import Account
from backend.db.repositories.stock_repository import StockRepository
from backend.db.repositories.user_repository import UserRepository
from backend.schemas.stock import RealtimeQuoteRead
from backend.services.market.twstock_client import TwStockClient, TwStockClientError
from backend.services.market.quote_freshness import assess_quote
from backend.services.accounts.account_lock import lock_account
from backend.services.market import daily_data_readiness
from backend.services.market.instrument_currency import FOREIGN_ETF_REASON, is_foreign_etf
from backend.services.trading.position_sizing_service import PositionSizingServiceError, resolve_buy_quantity
from backend.utils.fees import calculate_fee, calculate_tax


class TradingServiceError(Exception):
    def __init__(self, message: str, quote_evidence: dict | None = None, reason_code: str = 'invalid_order', order_id: int | None = None):
        super().__init__(message)
        self.quote_evidence = quote_evidence
        self.reason_code = reason_code
        self.order_id = order_id


@dataclass
class OrderExecutionResult:
    order: Order
    trade: Trade
    account: Account


class OrderService:
    def __init__(self, session: Session, twstock_client: TwStockClient) -> None:
        self.session = session
        self.twstock_client = twstock_client
        self.settings = get_settings()
        self.user_repository = UserRepository(session)
        self.stock_repository = StockRepository(session)

    def place_market_order(
        self,
        user_id: int,
        code: str,
        quantity: int,
        side: OrderSide,
        enforce_round_lot: bool = True,
        position_sizing_mode: str | None = None,
        cash_allocation_pct: float = 10,
    ) -> OrderExecutionResult:
        evidence = None
        try:
            account = lock_account(self.session, user_id)
            with self.session.begin_nested():
                if account is None:
                    raise TradingServiceError('找不到交易帳戶。', reason_code='account_missing')
                if quantity <= 0:
                    raise TradingServiceError('委託股數必須大於零。', reason_code='invalid_quantity')
                if is_foreign_etf(code):
                    raise TradingServiceError(FOREIGN_ETF_REASON, reason_code='unsupported_currency')
                quote = self.validate_quote(self.twstock_client.get_realtime_quote(code))
                evidence = quote.model_dump(mode='json')
                if side is OrderSide.buy and position_sizing_mode is not None:
                    quantity = resolve_buy_quantity(
                        available_cash=account.available_cash, fill_price=quote.latest_trade_price,
                        lot_size=self.settings.default_lot_size, fee_rate=self.settings.default_fee_rate,
                        position_sizing_mode=position_sizing_mode, buy_quantity=quantity,
                        cash_allocation_pct=cash_allocation_pct,
                    )
                if enforce_round_lot and quantity % self.settings.default_lot_size != 0:
                    raise TradingServiceError('委託股數不符合整張交易單位。', reason_code='invalid_quantity')
                stock = self.stock_repository.upsert_stock(**self.twstock_client.get_stock_metadata(code))
                return self._fill_market_order(user_id, stock.id, quantity, side, account, quote)
        except (TradingServiceError, PositionSizingServiceError, TwStockClientError, SQLAlchemyError) as exc:
            evidence = getattr(exc, 'quote_evidence', None) or evidence
            code_value = getattr(exc, 'reason_code', 'source_unavailable')
            if isinstance(exc, SQLAlchemyError):
                code_value = 'storage_error'
            reasons = {
                'insufficient_cash': '可用資金不足以支付買入金額與費用。',
                'insufficient_position': '可賣持股不足。',
                'storage_error': '交易資料寫入失敗，本次成交與帳本變更已回復。',
                'source_unavailable': '無法取得可用報價，未執行成交。',
            }
            reason = reasons.get(code_value, str(exc))
            stock = self.stock_repository.get_by_code(code)
            account = self.user_repository.get_account_by_user_id(user_id)
            order_id = None
            if stock is not None and account is not None:
                with self.session.begin_nested():
                    rejected = Order(user_id=user_id, stock_id=stock.id, side=side.value,
                        order_type=OrderType.market.value, quantity=quantity, status=OrderStatus.rejected.value,
                        filled_quantity=0, avg_fill_price=None, quote_evidence=evidence,
                        rejection_code=code_value, rejection_reason=reason[:255])
                    self.session.add(rejected)
                    self.session.flush()
                    order_id = rejected.id
            raise TradingServiceError(reason, quote_evidence=evidence, reason_code=code_value, order_id=order_id) from exc

    def _fill_market_order(self, user_id: int, stock_id: int, quantity: int, side: OrderSide,
                           account: Account, quote: RealtimeQuoteRead) -> OrderExecutionResult:
        fill_price = quote.latest_trade_price
        self.stock_repository.save_realtime_quote(stock_id=stock_id, quote=quote)

        order = Order(
            user_id=user_id,
            stock_id=stock_id,
            side=side.value,
            order_type=OrderType.market.value,
            price=fill_price,
            quantity=quantity,
            status=OrderStatus.pending.value,
            filled_quantity=0,
            quote_evidence=quote.model_dump(mode='json'),
        )
        self.session.add(order)
        self.session.flush()

        trade_amount = fill_price * quantity
        fee = calculate_fee(trade_amount, self.settings.default_fee_rate)
        tax = calculate_tax(trade_amount, self.settings.default_tax_rate) if side is OrderSide.sell else 0
        self.session.refresh(account)

        if side is OrderSide.buy:
            bought_position = self._execute_buy(account=account, stock_id=stock_id, quantity=quantity, fill_price=fill_price, fee=fee)
        else:
            self._execute_sell(
                account=account,
                stock_id=stock_id,
                quantity=quantity,
                fill_price=fill_price,
                fee=fee,
                tax=tax,
            )

        trade = Trade(
            executed_at=daily_data_readiness.market_now().astimezone(timezone.utc),
            order_id=order.id,
            user_id=user_id,
            stock_id=stock_id,
            side=side.value,
            fill_price=fill_price,
            fill_quantity=quantity,
            fee=fee,
            tax=tax,
        )
        self.session.add(trade)
        self.session.flush()
        if side is OrderSide.buy:
            # A single opening fill describes this position. A combined position
            # cannot claim one fill as its entire entry-price/date evidence.
            bought_position.entry_trade_id = trade.id if bought_position.quantity == quantity else None
        self.session.refresh(order)

        refreshed_account = self._refresh_account_metrics(user_id)
        order.status = OrderStatus.filled.value
        order.filled_quantity = quantity
        order.avg_fill_price = fill_price
        self.session.flush()
        return OrderExecutionResult(order=order, trade=trade, account=refreshed_account)

    def list_orders(self, user_id: int, limit: int = 30) -> list[Order]:
        statement = (
            select(Order)
            .where(Order.user_id == user_id)
            .options(selectinload(Order.stock))
            .order_by(Order.created_at.desc(), Order.id.desc())
            .limit(limit)
        )
        return list(self.session.scalars(statement))

    def list_trades(self, user_id: int) -> list[Trade]:
        statement = (
            select(Trade)
            .where(Trade.user_id == user_id)
            .options(selectinload(Trade.stock), selectinload(Trade.order))
            .order_by(Trade.executed_at.desc(), Trade.id.desc())
        )
        return list(self.session.scalars(statement))

    def _execute_buy(self, account: Account, stock_id: int, quantity: int, fill_price: float, fee: int) -> Position:
        total_cost = fill_price * quantity + fee
        if account.available_cash < total_cost:
            raise TradingServiceError('可用資金不足。', reason_code='insufficient_cash')

        position = self._get_or_create_position(account.user_id, stock_id)
        existing_cost = position.avg_cost * position.quantity
        new_quantity = position.quantity + quantity
        new_total_cost = existing_cost + (fill_price * quantity) + fee

        position.quantity = new_quantity
        position.avg_cost = new_total_cost / new_quantity
        position.market_price = fill_price
        position.unrealized_pnl = (position.market_price - position.avg_cost) * position.quantity
        account.available_cash -= total_cost
        return position

    def _execute_sell(
        self,
        account: Account,
        stock_id: int,
        quantity: int,
        fill_price: float,
        fee: int,
        tax: int,
    ) -> None:
        position = self._get_position(account.user_id, stock_id)
        if position is not None:
            self.session.refresh(position)
        if position is None or position.quantity < quantity:
            raise TradingServiceError('可賣持股不足。', reason_code='insufficient_position')

        net_proceeds = (fill_price * quantity) - fee - tax
        realized_delta = net_proceeds - (position.avg_cost * quantity)
        remaining_quantity = position.quantity - quantity

        position.quantity = remaining_quantity
        position.market_price = fill_price
        position.realized_pnl += realized_delta
        position.unrealized_pnl = (position.market_price - position.avg_cost) * remaining_quantity
        if remaining_quantity == 0:
            position.entry_trade_id = None
            position.avg_cost = 0
            position.unrealized_pnl = 0

        account.available_cash += net_proceeds

    def _get_or_create_position(self, user_id: int, stock_id: int) -> Position:
        position = self._get_position(user_id, stock_id)
        if position is None:
            position = Position(user_id=user_id, stock_id=stock_id, quantity=0, avg_cost=0, market_price=0)
            self.session.add(position)
            self.session.flush()
        else:
            self.session.refresh(position)
        return position

    def _get_position(self, user_id: int, stock_id: int) -> Position | None:
        statement = select(Position).where(Position.user_id == user_id, Position.stock_id == stock_id)
        return self.session.scalar(statement)

    def validate_quote(self, quote: RealtimeQuoteRead) -> RealtimeQuoteRead:
        checked = assess_quote(quote)
        if not checked.executable:
            raise TradingServiceError(checked.freshness_reason, quote_evidence=checked.model_dump(mode='json'), reason_code=f'quote_{checked.freshness_status}')
        return checked

    def _refresh_account_metrics(self, user_id: int) -> Account:
        account = self.user_repository.get_account_by_user_id(user_id)
        if account is None:
            raise TradingServiceError("Account not found.")

        positions = list(self.session.scalars(select(Position).where(Position.user_id == user_id)))
        account.market_value = sum(position.quantity * position.market_price for position in positions)
        account.total_equity = account.available_cash + account.frozen_cash + account.market_value
        self.session.flush()
        return account
