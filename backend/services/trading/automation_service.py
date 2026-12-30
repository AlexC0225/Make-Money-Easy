from dataclasses import dataclass
from uuid import uuid4
from typing import Callable

from sqlalchemy import select

from backend.db.models.portfolio import Position
from backend.db.models.stock import Stock

from backend.db.repositories.user_repository import UserRepository
from backend.config import get_settings
from backend.core.execution_policy import paper_execution_policy
from backend.schemas.strategy import AutomationConfigRead, AutomationConfigUpdateRequest
from backend.schemas.portfolio import PositionAssessmentRead
from backend.services.market import daily_data_readiness
from backend.services.trading.execution_summary import execution_counts
from backend.services.market.market_data_service import MarketDataService
from backend.services.trading.position_sizing_service import POSITION_SIZING_FIXED_SHARES
from backend.services.trading.paper_allocation import paper_allocation_policy, rank_paper_entries
from backend.services.research.strategy_service import StrategyService, StrategyServiceError
from backend.services.market.twstock_client import TwStockClient


class AutomationServiceError(Exception):
    pass


class AutomationConfigConflict(AutomationServiceError):
    def __init__(self, current: AutomationConfigRead):
        super().__init__('Configuration changed. Review the current values before saving again.')
        self.current = current


class AutomationConfigValidationError(AutomationServiceError):
    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


@dataclass
class AutomationRunSummary:
    processed_users: int
    applied_users: int
    failed_users: list[int]
    execution_details: list[dict[str, object]]


class AutomationService:
    def __init__(self, session, twstock_client: TwStockClient) -> None:
        self.session = session
        self.twstock_client = twstock_client
        self.user_repository = UserRepository(session)

    def _policies(self, strategy_name):
        strategy = StrategyService(self.session).get_strategy(strategy_name)
        return {'execution_policy': paper_execution_policy(get_settings()),
                'allocation_policy': paper_allocation_policy(strategy)}

    def _read_config(self, config):
        try:
            current = self._policies(config.strategy_name)
        except StrategyServiceError:
            current = None
        return AutomationConfigRead.model_validate(config).model_copy(update={
            'current_policies': current,
            'policy_compatible': current is not None and all(getattr(config, key) == value for key, value in current.items()),
        })

    def get_or_create_config(self, user_id: int) -> AutomationConfigRead:
        user = self.user_repository.get_user(user_id)
        if user is None:
            raise AutomationServiceError("User not found.")

        config = self.user_repository.get_automation_config_by_user_id(user_id)
        if config is None:
            settings = get_settings()
            config = self.user_repository.create_automation_config(
                **self._policies('connors_rsi2_long'),
                user_id=user_id,
                strategy_name="connors_rsi2_long",
                position_sizing_mode=POSITION_SIZING_FIXED_SHARES,
                buy_quantity=1000,
                cash_allocation_pct=settings.default_cash_allocation_pct,
                max_open_positions=settings.max_open_positions,
                enabled=True,
            )

        return self._read_config(config)

    def update_config(self, user_id: int, payload: AutomationConfigUpdateRequest) -> AutomationConfigRead:
        self.get_or_create_config(user_id)
        if payload.strategy_name not in StrategyService(self.session).strategies:
            raise AutomationConfigValidationError('strategy_name', 'Unknown strategy.')
        config = self.user_repository.update_automation_config(
            user_id=user_id,
            expected_version=payload.expected_version,
            values={**payload.model_dump(exclude={'expected_version'}), **self._policies(payload.strategy_name)},
        )
        if config is None:
            raise AutomationConfigConflict(self.get_or_create_config(user_id))
        return self._read_config(config)

    def resolve_daily_sync_codes(self) -> list[str]:
        market_data_service = MarketDataService(self.session, self.twstock_client)
        all_codes: list[str] = []
        for user in self.user_repository.list_users():
            try:
                selection = market_data_service.resolve_sync_targets(codes=None, user_id=user.id)
            except Exception:
                continue
            all_codes.extend(selection.codes)

        if not all_codes:
            all_codes.extend(market_data_service.list_default_sync_pool_codes())

        return market_data_service._normalize_codes(all_codes)

    def run_daily_automation(self, user_id: int | None = None, on_result: Callable[[dict], None] | None = None) -> AutomationRunSummary:
        strategy_service = StrategyService(self.session)
        market_data_service = MarketDataService(self.session, self.twstock_client)
        processed_users = 0
        applied_users = 0
        failed_users: list[int] = []
        execution_details: list[dict[str, object]] = []

        for config in self.user_repository.list_enabled_automation_configs(user_id=user_id):
            # A later rollback must not reload different settings mid-attempt.
            config = AutomationConfigRead.model_validate(config).model_copy(deep=True)
            analysis_batch_id = str(uuid4())
            processed_users += 1
            try:
                policy_error = None
                try:
                    policies = self._policies(config.strategy_name)
                    if any(getattr(config, key) != value for key, value in policies.items()):
                        policy_error = '計畫未保存相容的成交或排序政策，請檢視並重新儲存設定後執行。'
                except StrategyServiceError as exc:
                    policy_error = str(exc)
                holding_codes = market_data_service.list_holding_codes(config.user_id)
                entry_codes = market_data_service.resolve_trading_target_codes(user_id=config.user_id, strategy_name=config.strategy_name)
                entry_codes = [code for code in entry_codes if code not in holding_codes]
                if policy_error:
                    ranking_policy = (config.allocation_policy or {}).get('entry_ranking')
                    ranked_entries = [{'stock_code': code} for code in sorted(set(entry_codes))]
                else:
                    ranking_policy, ranked_entries = rank_paper_entries(self.session, config.strategy_name, entry_codes)
                entry_by_code = {item['stock_code']: item for item in ranked_entries}
                target_codes = [*sorted(holding_codes), *entry_by_code]
                if policy_error and not target_codes:
                    raise AutomationServiceError(policy_error)
                for code in target_codes:
                    scope = 'holding' if code in holding_codes else 'entry'
                    detail = {
                        'execution_policy': config.execution_policy,
                        'allocation': {'phase': scope, 'policy': config.allocation_policy, 'ranking_policy': ranking_policy,
                                       **entry_by_code.get(code, {})},
                        'evaluation_scope': scope,
                        'user_id': config.user_id,
                        'code': code,
                        'strategy_name': config.strategy_name,
                        'position_sizing_mode': config.position_sizing_mode,
                        'cash_allocation_pct': config.cash_allocation_pct,
                        'max_open_positions': config.max_open_positions,
                    }
                    try:
                        if policy_error:
                            raise AutomationServiceError(policy_error)
                        result = strategy_service.run_strategy(
                            entry_allocation=detail['allocation'] if scope == 'entry' else None,
                            analysis_batch_id=analysis_batch_id,
                            code=code,
                            strategy_name=config.strategy_name,
                            user_id=config.user_id,
                            execute_trade=True,
                            position_sizing_mode=config.position_sizing_mode,
                            buy_quantity=config.buy_quantity,
                            cash_allocation_pct=config.cash_allocation_pct,
                            max_open_positions=config.max_open_positions,
                            twstock_client=self.twstock_client,
                        )
                        detail.update({
                            'strategy_name': result.strategy_name,
                            'requested_strategy_name': config.strategy_name,
                            'holding_strategy': result.snapshot.get('holding_strategy'),
                            'execution_policy': result.snapshot.get('execution_policy', config.execution_policy),
                            'execution_identity': result.execution_identity.model_dump(mode='json') if result.execution_identity else None,
                            'signal': result.signal,
                            'signal_reason': result.signal_reason,
                            'execution': {
                                'applied': result.execution.applied if result.execution else False,
                                'action': result.execution.action if result.execution else 'NONE',
                                'quantity': result.execution.quantity if result.execution else 0,
                                'status': result.execution.status if result.execution else 'UNKNOWN',
                                'message': result.execution.message if result.execution else 'Execution result unavailable.',
                            },
                        })
                        if result.execution_identity and result.execution_identity.disposition == 'replayed':
                            detail['allocation'] = result.snapshot.get('entry_allocation') or {'phase': scope, 'policy': None}
                    except Exception as exc:
                        self.session.rollback()
                        detail.update({
                            'signal': 'ERROR', 'signal_reason': None,
                            'execution': {
                                'applied': False, 'action': 'NONE', 'quantity': 0,
                                'status': 'FAILED', 'message': str(exc),
                            },
                        })
                    if scope == 'holding' and (detail.get('execution_identity') or {}).get('disposition') != 'replayed':
                        self._record_holding_assessment(detail)
                    if on_result:
                        on_result(detail)
                    execution_details.append(detail)
            except Exception as exc:
                self.session.rollback()
                detail = (
                    {
                        'evaluation_scope': 'plan',
                        'execution_policy': config.execution_policy,
                        'allocation': {'phase': 'plan', 'policy': config.allocation_policy},
                        "user_id": config.user_id,
                        "code": None,
                        "strategy_name": config.strategy_name,
                        "position_sizing_mode": config.position_sizing_mode,
                        "cash_allocation_pct": config.cash_allocation_pct,
                        "max_open_positions": config.max_open_positions,
                        "signal": "ERROR",
                        "signal_reason": None,
                        "execution": {
                            "applied": False,
                            "action": "NONE",
                            "quantity": 0,
                            "status": "FAILED",
                            "message": str(exc),
                        },
                    }
                )
                if on_result:
                    on_result(detail)
                execution_details.append(detail)

        applied_users = len({detail['user_id'] for detail in execution_details if execution_counts([detail])['applied']})
        failed_users = sorted({detail['user_id'] for detail in execution_details if execution_counts([detail])['failed']})
        return AutomationRunSummary(
            processed_users=processed_users,
            applied_users=applied_users,
            failed_users=failed_users,
            execution_details=execution_details,
        )

    def _record_holding_assessment(self, detail: dict) -> None:
        execution = detail['execution']
        assessed = detail['signal'] not in ('ERROR', 'BLOCKED')
        assessment = PositionAssessmentRead(
            checked_at=daily_data_readiness.market_now(),
            strategy_name=detail['strategy_name'],
            strategy_note=(detail.get('holding_strategy') or {}).get('note'),
            status='evaluated' if assessed else 'unevaluated',
            signal=detail['signal'] if assessed else None,
            reason=detail['signal_reason'] or execution['message'],
            execution_status=execution['status'],
            execution_message=execution['message'],
        ).model_dump(mode='json')
        position = self.session.scalar(
            select(Position).join(Stock, Position.stock_id == Stock.id)
            .where(Position.user_id == detail['user_id'], Stock.code == detail['code'])
        )
        if position is not None:
            position.last_assessment = assessment
        detail['assessment'] = assessment
