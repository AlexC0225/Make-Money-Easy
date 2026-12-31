"""Only local, confirmed session closes for the requesting member's watchlist."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db.models.stock import Stock
from backend.db.models.watchlist import USWatchItem, WatchlistItem
from backend.schemas.watchlist import WatchlistQuote
from backend.services.market import daily_data_readiness
from backend.services.market.instrument_currency import FOREIGN_ETF_REASON, is_foreign_etf
from backend.services.portfolio.holding_markets import Evidence, load_tw_prices, us_evidence


WINDOW = 20


def _quote(market, code, row):
    bars = (row.bars or row.previous)[-WINDOW:]
    closes = [bar.close_price for bar in bars]
    issue = row.issue
    if not issue and len(closes) < WINDOW:
        issue = f'僅有 {len(closes)} 筆連續收盤。'
    # Older observations remain dated, but cannot stand in for today's move.
    change = closes[-1] / closes[-2] - 1 if row.bars and len(closes) >= 2 else None
    return WatchlistQuote(
        market=market, code=code, as_of=bars[-1].trade_date.isoformat() if bars else None,
        close=closes[-1] if closes else None, change_pct=change, closes=closes,
        source='Yahoo Finance · 本機快取' if market == 'US' else row.source, issue=issue,
    )


def watchlist_quotes(db: Session, user_id: int) -> list[WatchlistQuote]:
    now = daily_data_readiness.market_now()
    stocks = db.scalars(select(Stock).join(WatchlistItem).where(WatchlistItem.user_id == user_id)
                        .order_by(WatchlistItem.created_at.desc(), WatchlistItem.id.desc()))
    rows, active = {}, {}
    for stock in stocks:
        row = rows[stock.code] = Evidence('本機台股日線', issue='尚無近期收盤資料。')
        if is_foreign_etf(stock.code):
            row.issue = FOREIGN_ETF_REASON
        elif stock.is_active:
            active[stock.id] = stock
    load_tw_prices(db, active, rows, now, WINDOW, local_only=True)
    quotes = [_quote('TW', code, row) for code, row in rows.items()]
    if db.info.get('local_personal_mode'):
        symbols = list(db.scalars(select(USWatchItem.symbol).where(USWatchItem.user_id == user_id)
                                   .order_by(USWatchItem.id.desc())))
        quotes.extend(_quote('US', code, row) for code, row in us_evidence(symbols, now).items())
    return quotes
