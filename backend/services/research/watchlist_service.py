from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from backend.db.models.watchlist import ResearchExclusion, USWatchItem, WatchlistItem
from backend.services.market.us_daily import normalize_symbol
from backend.db.models.stock import Stock
from backend.db.repositories.stock_repository import StockRepository
from backend.schemas.watchlist import WatchlistItemRead
from backend.services.market.twstock_client import TwStockClient


class WatchlistServiceError(Exception):
    pass


class WatchlistService:
    def __init__(self, session: Session, twstock_client: TwStockClient) -> None:
        self.session = session
        self.twstock_client = twstock_client
        self.stock_repository = StockRepository(session)

    def exclusions(self, user_id: int) -> list[str]:
        return list(self.session.scalars(select(Stock.code).join(ResearchExclusion)
                    .where(ResearchExclusion.user_id == user_id).order_by(Stock.code)))

    def exclude(self, user_id: int, code: str, excluded: bool) -> None:
        stock = self.stock_repository.get_by_code(code)
        if stock is None:
            raise WatchlistServiceError('找不到此股票，請先查詢或同步股票資料。')
        if not excluded:
            self.session.execute(delete(ResearchExclusion).where(
                ResearchExclusion.user_id == user_id, ResearchExclusion.stock_id == stock.id))
        elif self.session.get(ResearchExclusion, (user_id, stock.id)) is None:
            self.session.add(ResearchExclusion(user_id=user_id, stock_id=stock.id))
        self.session.flush()

    def list_items(self, user_id: int) -> list[WatchlistItemRead]:
        statement = (
            select(WatchlistItem)
            .where(WatchlistItem.user_id == user_id)
            .options(selectinload(WatchlistItem.stock))
            .order_by(WatchlistItem.created_at.desc(), WatchlistItem.id.desc())
        )
        rows = list(self.session.scalars(statement))
        items = [
            WatchlistItemRead(
                id=row.id,
                user_id=row.user_id,
                code=row.stock.code,
                name=row.stock.name,
                market=row.stock.market,
                industry=row.stock.industry,
                note=row.note,
                created_at=row.created_at,
            )
            for row in rows
        ]
        if self.session.info.get('local_personal_mode'):
            stocks = self.session.scalars(select(USWatchItem).where(
                USWatchItem.user_id == user_id).order_by(USWatchItem.id.desc()))
            items.extend(self._us_row(item) for item in stocks)
        return items

    @staticmethod
    def _us_row(row):
        return WatchlistItemRead(id=-row.id, user_id=row.user_id, code=row.symbol,
                                 name=row.symbol, market='US', note=row.note, created_at=row.created_at)

    def add_us_item(self, user_id, code, note=None):
        try:
            symbol = normalize_symbol(code)
        except ValueError as exc:
            raise WatchlistServiceError(str(exc)) from exc
        if self.session.scalar(select(USWatchItem.id).where(
                USWatchItem.user_id == user_id, USWatchItem.symbol == symbol)):
            raise WatchlistServiceError('這檔美股已在關注清單。')
        row = USWatchItem(user_id=user_id, symbol=symbol, note=note)
        self.session.add(row)
        self.session.flush()
        return self._us_row(row)

    def add_item(self, user_id: int, code: str, note: str | None = None) -> WatchlistItemRead:
        code = code.strip().upper()
        metadata = self.twstock_client.get_stock_metadata(code)
        if metadata.get('market') not in ('TSEC', 'OTC') or not code[:1].isdigit():
            raise WatchlistServiceError('無法確認台股代碼。請核對名稱、代碼或改選美股。')
        stock = self.stock_repository.upsert_stock(**metadata)

        existing = self.session.scalar(
            select(WatchlistItem).where(WatchlistItem.user_id == user_id, WatchlistItem.stock_id == stock.id)
        )
        if existing is not None:
            raise WatchlistServiceError("This stock is already in the watchlist.")

        item = WatchlistItem(user_id=user_id, stock_id=stock.id, note=note)
        self.session.add(item)
        self.session.flush()
        self.session.refresh(item)
        self.session.refresh(stock)
        return WatchlistItemRead(
            id=item.id,
            user_id=item.user_id,
            code=stock.code,
            name=stock.name,
            market=stock.market,
            industry=stock.industry,
            note=item.note,
            created_at=item.created_at,
        )

    def remove_item(self, user_id: int, code: str) -> None:
        if self.session.info.get('local_personal_mode') and code[:1].isalpha():
            result = self.session.execute(delete(USWatchItem).where(
                USWatchItem.user_id == user_id, USWatchItem.symbol == code.upper().replace('.', '-')))
            if result.rowcount:
                return
        stock = self.stock_repository.get_by_code(code)
        if stock is None:
            raise WatchlistServiceError("Stock not found.")

        result = self.session.execute(
            delete(WatchlistItem).where(WatchlistItem.user_id == user_id, WatchlistItem.stock_id == stock.id)
        )
        if result.rowcount == 0:
            raise WatchlistServiceError("Watchlist item not found.")
