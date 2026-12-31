from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session
from backend.db.repositories.stock_repository import StockRepository
from backend.schemas.market import IntradayRead, MarketCoverageRead, MarketEventsRead, MarketOverviewRead
from backend.services.market import intraday
from backend.services.market.market_service import MarketService, MarketServiceError
from backend.services.market.market_breadth import market_breadth
from backend.services.market.market_coverage import market_coverage
from backend.services.market.market_events import market_events
from backend.services.evidence.listed_revenue import RevenueUnavailable, listed_revenues
from backend.services.evidence.listed_disclosures import DisclosureUnavailable, listed_disclosures
from backend.services.market.trading_calendar_service import TradingCalendarServiceError

router = APIRouter(prefix="/market", tags=["market"])


@router.get('/intraday', response_model=IntradayRead)
def get_intraday(market: Literal['TW', 'US'], symbol: str = Query(min_length=1, max_length=12),
                 db: Session = Depends(get_db_session)):
    try:
        symbol = intraday.normalize_code(market, symbol)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    stock = StockRepository(db).get_by_code(symbol) if market == 'TW' else None
    venue = stock.market if stock else None
    db.rollback()  # Release the read transaction before waiting for an external quote.
    try:
        return intraday.read_chart(market, symbol, venue)
    except intraday.SymbolNotFound as exc:
        raise HTTPException(404, 'Yahoo Finance 查無此代碼的分時行情，請核對市場與代碼。') from exc
    except intraday.ChartUnavailable as exc:
        raise HTTPException(502, 'Yahoo Finance 暫時無法提供可驗證的分時行情，請稍後重試。') from exc


@router.get('/revenue')
def revenue():
    try:
        return listed_revenues()
    except RevenueUnavailable as exc:
        raise HTTPException(503, '證交所月營收資料尚未齊全或來源無法連線。') from exc


@router.get('/disclosures')
def disclosures():
    try:
        return listed_disclosures()
    except DisclosureUnavailable as exc:
        raise HTTPException(503, '無法取得近期的上市公司重大訊息。') from exc


@router.get('/events', response_model=MarketEventsRead)
def events():
    return market_events()


@router.get('/coverage', response_model=MarketCoverageRead)
def coverage(db: Session = Depends(get_db_session)):
    # Authentication has already read from this session. Start one fresh read
    # snapshot so a backfill cannot change the panel after we count its rows.
    db.rollback()
    if db.get_bind().dialect.name == 'postgresql':
        db.connection(execution_options={'isolation_level': 'REPEATABLE READ'})
    elif db.get_bind().dialect.name == 'sqlite':
        connection = db.connection()
        # sqlite3 legacy transaction mode does not issue BEGIN for SELECT.
        if not connection.connection.driver_connection.in_transaction:
            connection.exec_driver_sql('BEGIN')
    return market_coverage(db)


@router.get('/breadth')
def breadth(db: Session = Depends(get_db_session)):
    try:
        return market_breadth(db)
    except TradingCalendarServiceError as exc:
        raise HTTPException(503, '無法核對交易日，市場統計暫時不可用。') from exc


@router.get("/overview", response_model=MarketOverviewRead)
def get_market_overview(
    limit: int = Query(default=10, ge=1, le=20),
    db: Session = Depends(get_db_session),
) -> MarketOverviewRead:
    service = MarketService(db)
    try:
        return service.get_market_overview(limit=limit)
    except MarketServiceError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
