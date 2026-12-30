from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from uuid import uuid4
from hashlib import sha256
import json

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, selectinload

from backend.config import get_settings
from backend.core.execution_policy import paper_execution_policy
from backend.core.enums import OrderSide
from backend.db.models.order import Trade
from backend.db.models.portfolio import Position
from backend.db.models.stock import Stock
from backend.db.models.strategy import StrategyRun
from backend.db.models.user import Account
from backend.db.repositories.stock_repository import StockRepository
from backend.schemas.strategy import StrategyDefinitionRead, StrategyExecutionRead, StrategySignalRead
from backend.services.trading.order_service import OrderService, TradingServiceError
from backend.services.accounts.account_lock import lock_account
from backend.services.market.daily_data_readiness import DailyDataReadiness
from backend.services.portfolio.holding_strategy import implementation_id, resolve_holding_strategy
from backend.services.market import daily_data_readiness
from backend.services.trading.position_sizing_service import (
    POSITION_SIZING_FIXED_SHARES,
    PositionSizingServiceError,
)
from backend.services.market.twstock_client import TwStockClient, TwStockClientError
from backend.strategies.base import StrategySignal
from backend.strategies.hybrid_tw_strategy import HybridTwStrategy
from backend.strategies.larry_connors_rsi2_strategy import LarryConnorsRsi2LongStrategy
from backend.strategies.tw_daily_open_momentum_strategy import TaiwanDailyOpenMomentumLongStrategy
from backend.strategies.tw_momentum_breakout_strategy import TaiwanMomentumBreakoutLongStrategy
from backend.strategies.structure_strategy import StructureStrategy


class StrategyServiceError(Exception):
    pass


class StrategyService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.settings = get_settings()
        self.stock_repository = StockRepository(session)
        self.strategies = {
            HybridTwStrategy.name: HybridTwStrategy(),
            LarryConnorsRsi2LongStrategy.name: LarryConnorsRsi2LongStrategy(),
            TaiwanDailyOpenMomentumLongStrategy.name: TaiwanDailyOpenMomentumLongStrategy(),
            TaiwanMomentumBreakoutLongStrategy.name: TaiwanMomentumBreakoutLongStrategy(),
            **StructureStrategy.catalog(),
        }

    def list_strategy_definitions(self) -> list[StrategyDefinitionRead]:
        return [
            StrategyDefinitionRead(
                version=strategy.version,
                analysis_context=strategy.analysis_context,
                paper_execution_policy=paper_execution_policy(self.settings),
                name=strategy.name,
                title=strategy.title,
                description=strategy.description,
                trade_frequency=strategy.trade_frequency,
                execution_timing=strategy.execution_timing,
                is_long_only=strategy.is_long_only,
            )
            for strategy in self.strategies.values()
        ]

    def get_strategy(self, strategy_name: str):
        strategy = self.strategies.get(strategy_name)
        if strategy is None:
            raise StrategyServiceError(f"Unknown strategy: {strategy_name}")
        return strategy

    @staticmethod
    def holding_readiness(strategy, prices, position, readiness):
        """A long-running position can need more than the entry lookback."""
        if not isinstance(strategy, StructureStrategy) or not readiness.ready or not position:
            return readiness
        date = position.get('entry_date')
        eligible = [bar for bar in prices if bar.trade_date <= readiness.expected_data_date]
        index = next((i for i, bar in enumerate(eligible) if bar.trade_date == date), None)
        if index is None or index < strategy.signal_history_days or not position.get('entry_price'):
            return readiness.model_copy(update={
                'ready': False, 'status': 'incomplete', 'retryable': True,
                'reason': '缺少進場日期、成本或對應的收盤行情，無法還原進場結構，請人工評估。',
            })
        needed = len(eligible) - index + strategy.signal_history_days
        if needed <= strategy.minimum_required_history:
            return readiness
        extended = DailyDataReadiness().assess(
            eligible, minimum_history=needed, for_execution=True, now=readiness.checked_at)
        if not extended.ready:
            return extended.model_copy(update={'reason': '持倉期間資料不足。' + extended.reason + ' 請人工評估。'})
        return extended

    def run_strategy(
        self,
        code: str,
        strategy_name: str,
        user_id: int | None = None,
        execute_trade: bool = False,
        position_sizing_mode: str = POSITION_SIZING_FIXED_SHARES,
        buy_quantity: int = 1000,
        cash_allocation_pct: float = 10.0,
        max_open_positions: int | None = None,
        twstock_client: TwStockClient | None = None,
        analysis_batch_id: str | None = None,
        entry_allocation: dict | None = None,
    ) -> StrategySignalRead:
        strategy = self.get_strategy(strategy_name)
        analysis_batch_id = analysis_batch_id or str(uuid4())

        stock = self.stock_repository.get_by_code(code)
        if stock is None:
            raise StrategyServiceError("Stock not found. Please sync the stock first.")
        if user_id is None:
            if execute_trade:
                raise StrategyServiceError('Executing a strategy requires user_id.')
            from backend.services.research.candidate_research_service import CandidateResearchService
            batch = CandidateResearchService(self.session).generate(strategy_name, [code])
            result = batch['results'][0]
            if result['signal_id'] is None:
                raise StrategyServiceError(result['reason'])
            return self._serialize_signal_run(self.session.get(StrategyRun, result['signal_id']))
        if execute_trade and lock_account(self.session, user_id) is None:
            raise StrategyServiceError('找不到交易帳戶。')
        # Execution identity follows the caller's request even after a sale
        # clears entry_trade_id. StrategyRun records the rule actually used.
        requested = strategy
        position_context = self.get_position_context(user_id=user_id, stock_id=stock.id)
        origin = None
        if execute_trade and position_context:
            origin = resolve_holding_strategy(self.session, user_id, stock.id, requested, self.strategies)
            if origin.source == 'entry':
                strategy_name = origin.strategy_name
                strategy = self.get_strategy(strategy_name)
        prices = self.stock_repository.get_daily_prices(stock.id)
        readiness = DailyDataReadiness().assess(prices, minimum_history=strategy.minimum_required_history, for_execution=True)

        identity = None
        execution_key = None
        execution_attempt = None
        retry_of_id = None
        if execute_trade and user_id is not None:
            identity = {
                'policy': 'daily_paper_execution_v1', 'owner_id': user_id, 'code': code,
                'strategy': requested.name, 'version': requested.version,
                'analysis_context': requested.analysis_context,
                'signal_data_date': readiness.expected_data_date.isoformat() if readiness.expected_data_date else None,
                'session_date': daily_data_readiness.market_now().astimezone(ZoneInfo('Asia/Taipei')).date().isoformat(),
                'position_sizing_mode': position_sizing_mode, 'buy_quantity': buy_quantity,
                'cash_allocation_pct': float(cash_allocation_pct),
                'max_open_positions': max_open_positions or self.settings.max_open_positions,
            }
            execution_key = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
            execution_attempt = 1
            previous = self.session.scalar(select(StrategyRun).where(
                StrategyRun.owner_id == user_id, StrategyRun.execution_key == execution_key,
            ).order_by(StrategyRun.execution_attempt.desc()).limit(1))
            if previous is None and origin and origin.same_opening_request(identity):
                previous = origin.opening_run
            if previous is not None and (previous.snapshot_json.get('execution_result') or {}).get('status') in ('APPLIED', 'SKIPPED'):
                previous.replay_count += 1
                self.session.flush()
                result = self._serialize_signal_run(previous)
                result.execution_identity.disposition = 'replayed'
                return result
            if previous is not None:
                execution_attempt = previous.execution_attempt + 1
                retry_of_id = previous.id

        scope = 'personal' if user_id is not None else 'market'
        readiness = self.holding_readiness(strategy, prices, position_context, readiness)
        if origin and origin.source == 'blocked':
            readiness = readiness.model_copy(update={
                'ready': False, 'status': 'unknown', 'retryable': False, 'reason': origin.note})
        portfolio_context = None
        if user_id is not None:
            account = self.session.scalar(select(Account).where(Account.user_id == user_id))
            portfolio_context = {
                'user_id': user_id,
                'position': {**position_context, 'entry_date': position_context['entry_date'].isoformat() if position_context.get('entry_date') else None} if position_context else None,
                'available_cash': account.available_cash if account else None,
                'open_positions': self._count_open_positions(user_id),
                'position_sizing_mode': position_sizing_mode, 'buy_quantity': buy_quantity,
                'cash_allocation_pct': cash_allocation_pct,
                'max_open_positions': max_open_positions or self.settings.max_open_positions,
            }
        if not readiness.ready:
            blocked_execution = StrategyExecutionRead(
                applied=False, action='NONE', quantity=0, status='BLOCKED', message=readiness.reason,
            ) if execute_trade else None
            row = StrategyRun(
                execution_key=execution_key, execution_attempt=execution_attempt, retry_of_id=retry_of_id,
                strategy_version=origin.version if origin else strategy.version,
                analysis_context=strategy.analysis_context, analysis_batch_id=analysis_batch_id,
                scope=scope, owner_id=user_id, portfolio_context=portfolio_context,
                strategy_name=origin.strategy_name if origin else strategy_name,
                stock_id=stock.id, signal='BLOCKED', signal_reason=readiness.reason,
                signal_time=daily_data_readiness.market_now().astimezone(timezone.utc),
                snapshot_json={
                    'execution_context': identity,
                    'holding_strategy': origin.describe() if origin else None,
                    'data_readiness': readiness.model_dump(mode='json'), 'signal_time_storage': 'utc_v1',
                    'execution_result': blocked_execution.model_dump(mode='json') if blocked_execution else None,
                },
            )
            self.session.add(row)
            self.session.flush()
            return self._serialize_signal_run(row, execution=blocked_execution)
        prices = [bar for bar in prices if bar.trade_date <= readiness.expected_data_date]

        signal = self.evaluate_strategy(
            code=code,
            strategy_name=strategy_name,
            prices=prices,
            position_context=position_context,
        )

        snapshot = {
            'execution_context': identity,
            'holding_strategy': origin.describe() if origin else None,
            'entry_allocation': entry_allocation,
            'signal_time_storage': 'utc_v1',
            'data_readiness': readiness.model_dump(mode='json'),
            **signal.snapshot,
            "trade_frequency": strategy.trade_frequency,
            "execution_timing": strategy.execution_timing,
        }
        strategy_run = StrategyRun(
            execution_key=execution_key, execution_attempt=execution_attempt, retry_of_id=retry_of_id,
            strategy_version=strategy.version, analysis_context=strategy.analysis_context, analysis_batch_id=analysis_batch_id,
            scope=scope, owner_id=user_id, portfolio_context=portfolio_context,
            strategy_name=strategy_name,
            stock_id=stock.id,
            signal=signal.signal,
            signal_reason=signal.reason,
            signal_time=datetime.combine(signal.trade_date, datetime.min.time(), ZoneInfo('Asia/Taipei')).astimezone(timezone.utc),
            snapshot_json=snapshot,
        )
        self.session.add(strategy_run)
        self.session.flush()

        execution: StrategyExecutionRead | None = None
        if execute_trade:
            if user_id is None:
                raise StrategyServiceError("Executing a strategy requires user_id.")
            if twstock_client is None:
                raise StrategyServiceError("Executing a strategy requires a market data client.")
            entry_blocked = False
            if signal.signal == 'BUY' and position_context is None:
                from backend.services.market.market_data_service import MarketDataService
                from backend.services.research.research_qualification import SHORTLIST_LIMIT, qualification
                from backend.services.research.watchlist_service import WatchlistService
                eligible = qualification(stock, prices, readiness, strategy.minimum_required_history)['eligible']
                excluded = code in WatchlistService(self.session, twstock_client).exclusions(user_id)
                if entry_allocation is None:
                    selected = MarketDataService(self.session, twstock_client).resolve_trading_target_codes(user_id, strategy_name)
                    entry_blocked = code not in selected
                else:
                    entry_blocked = not eligible or excluded or not 1 <= entry_allocation.get('shortlist_rank', 0) <= SHORTLIST_LIMIT
            if entry_blocked:
                execution = StrategyExecutionRead(applied=False, action='BUY', quantity=0, status='BLOCKED',
                    message='此股票未通過目前精選資格、已被本人排除，或不在本策略前 20 檔，不建立新部位。')
            elif signal.signal == 'BUY' and entry_allocation is not None and (
                entry_allocation['ranking']['status'] != 'ranked'
                or entry_allocation['signal_data_date'] != readiness.expected_data_date.isoformat()
                or entry_allocation['strategy_version'] != strategy.version
            ):
                execution = StrategyExecutionRead(applied=False, action='BUY', quantity=0, status='BLOCKED',
                    message='未取得此訊號期間可驗證的候選排序，不配置入場資金。')
            else:
                execution = self._apply_signal_to_portfolio(
                    user_id=user_id,
                    code=stock.code,
                    signal=signal,
                    position_sizing_mode=position_sizing_mode,
                    buy_quantity=buy_quantity,
                    cash_allocation_pct=cash_allocation_pct,
                    max_open_positions=max_open_positions,
                    twstock_client=twstock_client,
                )
            strategy_run.snapshot_json = {
                **strategy_run.snapshot_json,
                **({'entry_implementation': implementation_id(strategy)}
                   if execution.applied and execution.action == 'BUY' else {}),
                "execution_status": execution.status,
                "execution_action": execution.action,
                "execution_quantity": execution.quantity,
                "execution_message": execution.message,
                "execution_policy": paper_execution_policy(self.settings),
                "quote_evidence": execution.quote_evidence,
                # Preserve the execution diagnostic separately from strategy reasons.
                "execution_result": execution.model_dump(mode='json', include={
                    'applied', 'action', 'quantity', 'status', 'message',
                    'order_id', 'rejection_code', 'quote_evidence',
                }),
            }
            self.session.flush()

        self.session.refresh(strategy_run)
        return self._serialize_signal_run(strategy_run, execution=execution)

    def list_signals(
        self,
        scope: str = 'market',
        owner_id: int | None = None,
        analysis_context: str = 'after_close',
        strategy_version: str | None = None,
        strategy_name: str | None = None,
        limit: int | None = None,
        latest_only: bool = False,
        industry: str | None = None,
    ) -> list[StrategySignalRead]:
        statement = select(StrategyRun).join(Stock, StrategyRun.stock_id == Stock.id).options(selectinload(StrategyRun.stock)).order_by(StrategyRun.id.desc())
        if scope == 'personal' and owner_id is None:
            raise StrategyServiceError('Personal actions require a verified owner.')
        statement = statement.where(StrategyRun.scope == scope, StrategyRun.owner_id == owner_id)
        statement = statement.where(StrategyRun.analysis_context == analysis_context,
                                    StrategyRun.analysis_batch_id.is_not(None), StrategyRun.strategy_version.is_not(None))
        if strategy_version is not None:
            statement = statement.where(StrategyRun.strategy_version == strategy_version)
        elif latest_only:
            statement = statement.where(or_(*[
                and_(StrategyRun.strategy_name == name, StrategyRun.strategy_version == strategy.version)
                for name, strategy in self.strategies.items()
            ]))
        if strategy_name:
            statement = statement.where(StrategyRun.strategy_name == strategy_name)
        rows = list(self.session.scalars(statement))
        # Latest means the newest analysis attempt, including a successful retry
        # before market open whose data date is still the previous session.
        if latest_only:
            latest_rows: list[StrategyRun] = []
            latest_batches = {}
            seen_keys = set()
            for row in rows:
                group = (row.analysis_context, row.strategy_name, row.strategy_version)
                batch = latest_batches.setdefault(group, row.analysis_batch_id)
                if row.analysis_batch_id != batch:
                    continue
                key = (*group, row.stock_id)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                latest_rows.append(row)
            rows = latest_rows

        # Filter inside the selected batch, never resurrect an older industry result.
        normalized_industry = industry.strip() if industry else None
        if normalized_industry:
            rows = [row for row in rows if (row.stock.industry or '').strip() == normalized_industry]

        effective_limit = limit
        if effective_limit is None and not latest_only:
            effective_limit = 200
        if effective_limit is not None:
            rows = rows[:effective_limit]

        results = []
        readiness_by_key = {}
        for row in rows:
            key = (row.stock_id, row.strategy_name)
            if key not in readiness_by_key:
                strategy = self.strategies.get(row.strategy_name)
                readiness_by_key[key] = DailyDataReadiness().assess(
                    self.stock_repository.get_daily_prices(row.stock_id),
                    minimum_history=strategy.minimum_required_history if strategy else 1,
                    for_execution=True,
                )
            readiness = readiness_by_key[key]
            strategy = self.strategies.get(row.strategy_name)
            if strategy is None or row.strategy_version != strategy.version or row.analysis_context != strategy.analysis_context:
                readiness = readiness.model_copy(update={
                    'status': 'unknown', 'ready': False, 'retryable': False,
                    'reason': '此策略版本或分析情境目前不可執行，僅保留歷史結果。',
                })
            elif readiness.ready and (self._signal_time(row).date() != readiness.expected_data_date or row.signal == 'BLOCKED'):
                readiness = readiness.model_copy(update={
                    'status': 'signal_stale', 'ready': False, 'retryable': False,
                    'reason': '此訊號不屬於目前預期資料日，請重新執行策略分析。',
                })
            elif readiness.ready and not (row.snapshot_json or {}).get('data_readiness'):
                readiness = readiness.model_copy(update={
                    'status': 'unknown', 'ready': False, 'retryable': False,
                    'reason': '舊訊號未保存資料就緒檢查，請重新分析。',
                })
            results.append(self._serialize_signal_run(row, readiness=readiness.model_dump(mode='json')))
        return results

    def evaluate_strategy(
        self,
        code: str,
        strategy_name: str,
        prices,
        position_context: dict | None = None,
    ) -> StrategySignal:
        strategy = self.get_strategy(strategy_name)
        try:
            return strategy.evaluate(prices, position_context=position_context)
        except ValueError as exc:
            raise StrategyServiceError(str(exc)) from exc

    def run_strategy_batch(
        self,
        strategy_name: str,
        codes: list[str] | None = None,
        limit: int | None = None,
    ) -> tuple[int, int, list[str]]:
        if codes:
            stock_codes = codes
        else:
            stock_codes = [stock.code for stock in self.stock_repository.list_active_stocks(limit=limit)]

        if not stock_codes:
            return 0, 0, []
        from backend.services.research.candidate_research_service import CandidateResearchService
        batch = CandidateResearchService(self.session).generate(
            strategy_name, stock_codes, selection='explicit' if codes else 'stored_active',
        )
        failed_codes = [item['stock_code'] for item in batch['results'] if item['signal_id'] is None]
        saved_signals = len(batch['results']) - len(failed_codes)
        return saved_signals, saved_signals, failed_codes

    def _apply_signal_to_portfolio(
        self,
        user_id: int,
        code: str,
        signal: StrategySignal,
        position_sizing_mode: str,
        buy_quantity: int,
        cash_allocation_pct: float,
        max_open_positions: int | None,
        twstock_client: TwStockClient,
    ) -> StrategyExecutionRead:
        position = self._get_position(user_id=user_id, code=code)
        effective_max_open_positions = max_open_positions or self.settings.max_open_positions

        if signal.signal == "HOLD":
            return StrategyExecutionRead(
                applied=False,
                action="NONE",
                quantity=0,
                status="SKIPPED",
                message="Signal is HOLD, no trade applied.",
            )

        if signal.signal == "BUY" and position is not None and position.quantity > 0:
            return StrategyExecutionRead(
                applied=False,
                action="BUY",
                quantity=0,
                status="SKIPPED",
                message="Position already exists, skipping duplicate buy.",
            )

        if signal.signal == "BUY" and self._count_open_positions(user_id) >= effective_max_open_positions:
            return StrategyExecutionRead(
                applied=False,
                action="BUY",
                quantity=0,
                status="SKIPPED",
                message=f"Max open positions reached ({effective_max_open_positions}).",
            )

        if signal.signal == "SELL" and (position is None or position.quantity <= 0):
            return StrategyExecutionRead(
                applied=False,
                action="SELL",
                quantity=0,
                status="SKIPPED",
                message="No position exists, skipping sell.",
            )

        quantity = position.quantity if signal.signal == "SELL" else buy_quantity
        order_service = OrderService(self.session, twstock_client)

        try:
            result = order_service.place_market_order(
                user_id=user_id,
                code=code,
                quantity=quantity,
                side=OrderSide.buy if signal.signal == "BUY" else OrderSide.sell,
                enforce_round_lot=signal.signal == "BUY" and position_sizing_mode == POSITION_SIZING_FIXED_SHARES,
                position_sizing_mode=position_sizing_mode if signal.signal == 'BUY' else None,
                cash_allocation_pct=cash_allocation_pct,
            )
            return StrategyExecutionRead(
                applied=True,
                action=signal.signal,
                quantity=result.trade.fill_quantity,
                status="APPLIED",
                order_id=result.order.id,
                message="Strategy signal applied to portfolio.",
                quote_evidence=result.order.quote_evidence,
                available_cash=result.account.available_cash,
                market_value=result.account.market_value,
                total_equity=result.account.total_equity,
            )
        except (PositionSizingServiceError, TradingServiceError, TwStockClientError) as exc:
            return StrategyExecutionRead(
                applied=False,
                action=signal.signal,
                quantity=0,
                status="REJECTED" if isinstance(exc, TradingServiceError) else "FAILED",
                order_id=getattr(exc, 'order_id', None),
                rejection_code=getattr(exc, 'reason_code', None),
                message=str(exc),
                quote_evidence=getattr(exc, 'quote_evidence', None),
            )

    def get_position_context(self, user_id: int, stock_id: int) -> dict | None:
        position = self.session.scalar(
            select(Position).where(Position.user_id == user_id, Position.stock_id == stock_id)
        )
        if position is None or position.quantity <= 0:
            return None

        entry_trade = self.session.scalar(
            select(Trade)
            .where(
                Trade.id == position.entry_trade_id,
                Trade.user_id == user_id,
                Trade.stock_id == stock_id,
                Trade.side == OrderSide.buy.value,
            )
        ) if position.entry_trade_id is not None else None
        entry_date = None
        if entry_trade is not None:
            executed_at = entry_trade.executed_at
            if executed_at.tzinfo is None:
                executed_at = executed_at.replace(tzinfo=timezone.utc)
            entry_date = executed_at.astimezone(ZoneInfo('Asia/Taipei')).date()

        return {
            "quantity": position.quantity,
            "entry_price": entry_trade.fill_price if entry_trade is not None else position.avg_cost,
            "entry_date": entry_date,
        }

    @staticmethod
    def _signal_time(row: StrategyRun) -> datetime:
        # Historical signals used Taiwan-local midnight (BLOCKED used the local check time).
        # New records persist UTC; SQLite strips the timezone, so record its encoding.
        value = row.signal_time
        if value.tzinfo is None:
            storage_zone = timezone.utc if (row.snapshot_json or {}).get('signal_time_storage') == 'utc_v1' else ZoneInfo('Asia/Taipei')
            value = value.replace(tzinfo=storage_zone)
        return value.astimezone(ZoneInfo('Asia/Taipei'))

    @staticmethod
    def _serialize_signal_run(
        row: StrategyRun,
        execution: StrategyExecutionRead | None = None,
        readiness: dict | None = None,
    ) -> StrategySignalRead:
        readiness = readiness or (row.snapshot_json or {}).get('data_readiness')
        if execution is None and (row.snapshot_json or {}).get('execution_result'):
            execution = StrategyExecutionRead.model_validate(row.snapshot_json['execution_result'])
        return StrategySignalRead(
            execution_identity={
                'key': row.execution_key, 'attempt': row.execution_attempt,
                'disposition': 'retry' if row.retry_of_id else 'new',
                'original_signal_id': row.id, 'retry_of_id': row.retry_of_id,
                'replay_count': row.replay_count,
            } if row.execution_key else None,
            strategy_version=row.strategy_version,
            analysis_context=row.analysis_context,
            analysis_batch_id=row.analysis_batch_id,
            scope=row.scope,
            portfolio_context=row.portfolio_context,
            data_readiness=readiness,
            actionable=bool((readiness or {}).get('ready')) and row.signal in ('BUY', 'SELL', 'HOLD'),
            id=row.id,
            strategy_name=row.strategy_name,
            stock_code=row.stock.code,
            stock_name=row.stock.name,
            industry=row.stock.industry,
            signal=row.signal,
            signal_reason=row.signal_reason,
            signal_time=StrategyService._signal_time(row),
            created_at=(row.created_at.replace(tzinfo=timezone.utc) if row.created_at.tzinfo is None else row.created_at) if row.created_at else None,
            snapshot=row.snapshot_json,
            execution=execution,
        )

    def _get_position(self, user_id: int, code: str) -> Position | None:
        stock = self.stock_repository.get_by_code(code)
        if stock is None:
            return None
        statement = select(Position).where(Position.user_id == user_id, Position.stock_id == stock.id)
        return self.session.scalar(statement)

    def _count_open_positions(self, user_id: int) -> int:
        statement = select(Position).where(Position.user_id == user_id, Position.quantity > 0)
        return len(list(self.session.scalars(statement)))
