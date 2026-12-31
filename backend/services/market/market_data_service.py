from calendar import monthrange
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from typing import Callable
from uuid import uuid4

from sqlalchemy import select

from backend.db.models.stock import Stock
from backend.db.models.portfolio import Position
from backend.db.models.watchlist import WatchlistItem
from backend.db.repositories.stock_repository import StockRepository
from backend.services.operations.sync_progress_service import SyncProgressService
from backend.services.market.twstock_client import TwStockClient
from backend.services.market.daily_data_readiness import DailyDataReadiness
from backend.services.market import daily_data_readiness
from backend.services.market.instrument_currency import is_foreign_etf
from backend.services.research.research_qualification import listed_stock


class MarketDataServiceError(Exception):
    pass


@dataclass(slots=True)
class SyncTargetStockItem:
    code: str
    name: str
    industry: str | None


@dataclass(slots=True)
class SyncTargetSelection:
    codes: list[str]
    watchlist_codes: list[str]
    default_pool_codes: list[str]
    default_pool_industries: list[str]
    default_pool_items: list[SyncTargetStockItem]
    tradable_pool_codes: list[str]
    tradable_pool_items: list[SyncTargetStockItem]
    selection_mode: str
    holding_codes: list[str] = field(default_factory=list)
    entry_candidate_codes: list[str] = field(default_factory=list)


@dataclass(slots=True)
class HistorySyncResult:
    status: str
    synced_rows: int


class MarketDataService:
    def __init__(
        self,
        session,
        twstock_client: TwStockClient,
        *, executor_role: str = 'api',
    ) -> None:
        self.session = session
        self.history_readiness = {}
        self.twstock_client = twstock_client
        self.stock_repository = StockRepository(session)
        self.sync_progress_service = SyncProgressService(executor_role)
        self.progress_run_id: str | None = None

    @contextmanager
    def _track_sync(self, job_name: str, run_id: str | None):
        run_id = run_id or str(uuid4())
        self.sync_progress_service.start_run(run_id, job_name, 0)
        self.progress_run_id = run_id
        try:
            yield run_id
            self.sync_progress_service.complete_run(run_id)
        except Exception as exc:
            self.session.rollback()
            self.sync_progress_service.fail_run(run_id, str(exc))
            raise

    def sync_stock_universe(self, progress_run_id: str | None = None) -> int:
        with self._track_sync('sync-stock-universe', progress_run_id) as progress_run_id:
            stocks = self.twstock_client.list_stock_universe()
            self.sync_progress_service.set_total(progress_run_id, len(stocks))
            synced_count = 0
            current_code: str | None = None
            try:
                for item in stocks:
                    current_code = item.get("code")
                    if progress_run_id:
                        self.sync_progress_service.set_current_code(progress_run_id, current_code)
                    self.stock_repository.upsert_stock(**item)
                    self.session.commit()
                    synced_count += 1
                    if progress_run_id:
                        self.sync_progress_service.mark_code_success(progress_run_id, current_code)
            except Exception as exc:
                self.session.rollback()
                if progress_run_id:
                    self.sync_progress_service.mark_code_failure(progress_run_id, current_code, str(exc))
                    self.sync_progress_service.fail_run(progress_run_id, str(exc))
                raise

            return synced_count

    def sync_history(self, code: str, year: int, month: int) -> HistorySyncResult:
        start_date = date(year, month, 1)
        end_date = date(year, month, monthrange(year, month)[1])
        return self._sync_history_window(
            code=code,
            start_date=start_date,
            end_date=end_date,
            fetch_history=lambda: self.twstock_client.get_history(code=code, year=year, month=month),
        )

    def sync_history_batch(
        self,
        codes: list[str] | None,
        year: int,
        month: int,
        user_id: int | None = None,
        progress_run_id: str | None = None,
    ) -> tuple[SyncTargetSelection, int, int, list[str], list[str]]:
        with self._track_sync('sync-history', progress_run_id) as progress_run_id:
            selection = self.resolve_sync_targets(codes=codes, user_id=user_id)
            return self._sync_history_selection(
                selection, progress_run_id,
                lambda code: self.sync_history(code=code, year=year, month=month),
            )

    def sync_history_range(self, code: str, start_date: date, end_date: date) -> HistorySyncResult:
        return self._sync_history_window(
            code=code,
            start_date=start_date,
            end_date=end_date,
            fetch_history=lambda: self.twstock_client.get_history_range(
                code=code,
                start_date=start_date,
                end_date=end_date,
            ),
        )

    def sync_history_range_batch(
        self,
        codes: list[str] | None,
        start_date: date,
        end_date: date,
        user_id: int | None = None,
        progress_run_id: str | None = None,
    ) -> tuple[SyncTargetSelection, int, int, list[str], list[str]]:
        with self._track_sync('sync-history-range', progress_run_id) as progress_run_id:
            selection = self.resolve_sync_targets(codes=codes, user_id=user_id)
            return self._sync_history_selection(
                selection, progress_run_id,
                lambda code: self.sync_history_range(code=code, start_date=start_date, end_date=end_date),
            )

    def _sync_history_selection(
        self,
        selection: SyncTargetSelection,
        progress_run_id: str,
        sync_one: Callable[[str], HistorySyncResult],
    ) -> tuple[SyncTargetSelection, int, int, list[str], list[str]]:
        self.sync_progress_service.set_total(progress_run_id, len(selection.codes))
        synced_codes = 0
        synced_rows = 0
        skipped_codes: list[str] = []
        failed_codes: list[str] = []

        for code in selection.codes:
            try:
                self.sync_progress_service.set_current_code(progress_run_id, code)
                sync_result = sync_one(code)
                self.session.commit()
                if sync_result.status == "skipped":
                    skipped_codes.append(code)
                    self.sync_progress_service.mark_code_skipped(progress_run_id, code)
                    continue

                synced_rows += sync_result.synced_rows
                synced_codes += 1
                self.sync_progress_service.mark_code_success(
                    progress_run_id, code, sync_result.synced_rows,
                    pending_reason=self.history_readiness[code].reason if not self.history_readiness[code].ready else None,
                )
            except Exception as exc:
                self.session.rollback()
                failed_codes.append(code)
                self.sync_progress_service.mark_code_failure(progress_run_id, code, str(exc))

        return selection, synced_codes, synced_rows, skipped_codes, failed_codes

    def resolve_sync_targets(
        self,
        codes: list[str] | None,
        user_id: int | None = None,
        strategy_name: str | None = None,
    ) -> SyncTargetSelection:
        holding_codes = self.list_holding_codes(user_id)
        manual_codes = self._normalize_codes(codes)
        if manual_codes:
            return SyncTargetSelection(
                codes=self._normalize_codes([*holding_codes, *manual_codes]),
                holding_codes=holding_codes,
                watchlist_codes=[],
                default_pool_codes=[],
                default_pool_industries=[],
                default_pool_items=[],
                tradable_pool_codes=[],
                tradable_pool_items=[],
                selection_mode="custom",
            )

        watchlist_codes = self._list_watchlist_codes(user_id)
        default_pool_items = self.list_default_sync_pool_items()
        default_pool_codes = self.list_default_sync_pool_codes()
        entry_codes = self.resolve_trading_target_codes(user_id, strategy_name)
        tradable_pool_items = [item for item in default_pool_items if item.code in entry_codes]
        tradable_pool_codes = entry_codes
        target_codes = self._normalize_codes([*holding_codes, *watchlist_codes, *default_pool_codes])
        if not target_codes:
            raise MarketDataServiceError("No symbols available for synchronization.")

        return SyncTargetSelection(
            codes=target_codes,
            watchlist_codes=watchlist_codes,
            default_pool_codes=default_pool_codes,
            default_pool_industries=self.list_default_sync_pool_industries(),
            default_pool_items=default_pool_items,
            tradable_pool_codes=tradable_pool_codes,
            tradable_pool_items=tradable_pool_items,
            selection_mode="default",
            holding_codes=holding_codes,
            entry_candidate_codes=entry_codes,
        )

    def list_default_sync_pool_codes(self) -> list[str]:
        return [item.code for item in self.list_default_sync_pool_items()]

    def list_default_sync_pool_industries(self) -> list[str]:
        return sorted({item.industry for item in self.list_default_sync_pool_items() if item.industry})

    def list_default_sync_pool_items(self) -> list[SyncTargetStockItem]:
        stocks = self.stock_repository.list_active_stocks()
        return [
            SyncTargetStockItem(code=stock.code, name=stock.name, industry=stock.industry)
            for stock in stocks
            if isinstance(stock.code, str) and isinstance(stock.name, str) and listed_stock(stock)
        ]

    def list_default_tradable_pool_codes(self) -> list[str]:
        return [item.code for item in self.list_default_tradable_pool_items()]

    def list_default_tradable_pool_items(self) -> list[SyncTargetStockItem]:
        selected = set(self.resolve_trading_target_codes())
        stocks = self.stock_repository.list_active_stocks()
        return [
            SyncTargetStockItem(code=stock.code, name=stock.name, industry=stock.industry)
            for stock in stocks
            if (
                isinstance(stock.code, str)
                and isinstance(stock.name, str)
                and stock.code in selected
            )
        ]

    def resolve_trading_target_codes(self, user_id: int | None = None, strategy_name: str | None = None) -> list[str]:
        from backend.db.models.automation import AutomationConfig
        from backend.services.trading.paper_allocation import rank_paper_entries
        from backend.services.research.watchlist_service import WatchlistService
        if strategy_name is None:
            config = self.session.scalar(select(AutomationConfig).where(AutomationConfig.user_id == user_id))
            strategy_name = config.strategy_name if config else 'sma200_trend'
        _, entries = rank_paper_entries(self.session, strategy_name, self.list_default_sync_pool_codes())
        excluded = set(WatchlistService(self.session, self.twstock_client).exclusions(user_id)) if user_id else set()
        return [row['stock_code'] for row in entries if row['stock_code'] not in excluded]

    def list_holding_codes(self, user_id: int | None) -> list[str]:
        if user_id is None:
            return []
        # Delisted, inactive or illiquid holdings still require monitoring.
        return list(self.session.scalars(
            select(Stock.code).join(Position, Position.stock_id == Stock.id)
            .where(Position.user_id == user_id, Position.quantity > 0)
            .order_by(Stock.code)
        ))

    def _list_watchlist_codes(self, user_id: int | None) -> list[str]:
        if user_id is None:
            return []

        statement = (
            select(Stock.code)
            .join(WatchlistItem, WatchlistItem.stock_id == Stock.id)
            .where(WatchlistItem.user_id == user_id)
            .order_by(WatchlistItem.created_at.desc(), WatchlistItem.id.desc())
        )
        return [code for code in self.session.scalars(statement) if isinstance(code, str)]

    @staticmethod
    def _normalize_codes(codes: list[str] | None) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()

        for code in codes or []:
            value = code.strip()
            if not value or value in seen:
                continue
            seen.add(value)
            normalized.append(value)

        return normalized

    def _sync_history_window(
        self,
        code: str,
        start_date: date,
        end_date: date,
        fetch_history: Callable[[], list],
    ) -> HistorySyncResult:
        if is_foreign_etf(code):
            return HistorySyncResult(status='skipped', synced_rows=0)
        stock = self.stock_repository.get_by_code(code)
        prices = self.stock_repository.get_daily_prices(stock.id, start_date=start_date, end_date=end_date) if stock else []
        readiness = DailyDataReadiness().assess(prices, start_date=start_date, requested_end=end_date)
        if readiness.ready:
            self.history_readiness[code] = readiness
            return HistorySyncResult(status="skipped", synced_rows=0)

        metadata = self.twstock_client.get_stock_metadata(code)
        history = fetch_history()
        stock = self.stock_repository.upsert_stock(**metadata)
        synced_rows = self.stock_repository.upsert_daily_prices(stock_id=stock.id, prices=history, fetched_at=daily_data_readiness.market_now())
        prices = self.stock_repository.get_daily_prices(stock.id, start_date=start_date, end_date=end_date)
        readiness = DailyDataReadiness().assess(prices, start_date=start_date, requested_end=end_date)
        self.history_readiness[code] = readiness
        if not readiness.ready:
            return HistorySyncResult(status=readiness.status, synced_rows=synced_rows)
        if synced_rows == 0:
            return HistorySyncResult(status="skipped", synced_rows=0)
        return HistorySyncResult(status="synced", synced_rows=synced_rows)
