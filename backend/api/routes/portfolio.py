from datetime import timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session, get_twstock_client, require_member, owned_user_id
from backend.schemas.portfolio import (
    PortfolioBootstrapRequest,
    PortfolioBootstrapResponse,
    PortfolioSummaryRead,
    PositionRead,
    TradeRead,
    OrderRead,
)
from backend.services.trading.portfolio_service import PortfolioService
from backend.services.trading.order_service import OrderService
from backend.services.market.twstock_client import TwStockClient

router = APIRouter(prefix="/portfolio", tags=["portfolio"])


@router.get('/orders', response_model=list[OrderRead])
def list_orders(user_id: int | None = Query(default=None, ge=1), limit: int = Query(default=30, ge=1, le=200),
                db: Session = Depends(get_db_session), client: TwStockClient = Depends(get_twstock_client),
                member=Depends(require_member)):
    rows = OrderService(db, client).list_orders(owned_user_id(member, user_id), limit=limit)
    return [OrderRead(id=row.id, stock_code=row.stock.code, stock_name=row.stock.name,
        side=row.side, quantity=row.quantity, status=row.status, filled_quantity=row.filled_quantity,
        avg_fill_price=row.avg_fill_price, rejection_code=row.rejection_code,
        rejection_reason=row.rejection_reason, quote_evidence=row.quote_evidence,
        created_at=row.created_at.replace(tzinfo=timezone.utc) if row.created_at.tzinfo is None else row.created_at)
        for row in rows]


@router.post("/bootstrap", response_model=PortfolioBootstrapResponse)
def bootstrap_portfolio(
    payload: PortfolioBootstrapRequest,
    db: Session = Depends(get_db_session),
    client: TwStockClient = Depends(get_twstock_client),
    member=Depends(require_member),
) -> PortfolioBootstrapResponse:
    service = PortfolioService(db)
    try:
        owner = owned_user_id(member, payload.user_id)
        result = service.bootstrap_portfolio(payload.model_copy(update={'user_id': owner}), client)
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return result


@router.get("", response_model=PortfolioSummaryRead)
def get_portfolio_summary(
    user_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db_session),
    member=Depends(require_member),
) -> PortfolioSummaryRead:
    service = PortfolioService(db)
    try:
        return service.get_summary(owned_user_id(member, user_id))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/positions", response_model=list[PositionRead])
def list_positions(
    user_id: int | None = Query(default=None, ge=1),
    include_closed: bool = Query(default=False),
    db: Session = Depends(get_db_session),
    member=Depends(require_member),
) -> list[PositionRead]:
    service = PortfolioService(db)
    try:
        return service.list_positions(user_id=owned_user_id(member, user_id), include_closed=include_closed)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/trades", response_model=list[TradeRead])
def list_trades(
    user_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db_session),
    client: TwStockClient = Depends(get_twstock_client),
    member=Depends(require_member),
) -> list[TradeRead]:
    trades = OrderService(db, client).list_trades(user_id=owned_user_id(member, user_id))
    return [
        TradeRead(
            id=trade.id,
            order_id=trade.order_id,
            stock_code=trade.stock.code,
            stock_name=trade.stock.name,
            side=trade.side,
            fill_price=trade.fill_price,
            fill_quantity=trade.fill_quantity,
            fee=trade.fee,
            tax=trade.tax,
            executed_at=trade.executed_at.replace(tzinfo=timezone.utc) if trade.executed_at.tzinfo is None else trade.executed_at,
            quote_evidence=trade.order.quote_evidence,
        )
        for trade in trades[:limit]
    ]
