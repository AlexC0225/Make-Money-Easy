"""Selection universe and strategy eligibility shared by submission and execution."""
from sqlalchemy import select

from backend.db.models.stock import Stock
from backend.services.research.candidate_ranking import rank_candidates
from backend.services.research.research_qualification import listed_stock
from backend.services.research.strategy_service import StrategyService


class ValidationError(Exception):
    pass


def supported_strategies(session):
    return {name: strategy for name, strategy in StrategyService(session).strategies.items()
            if strategy.analysis_context == 'after_close' and rank_candidates(name, [])[0]['supported']}


def resolve_universe(session, codes):
    query = select(Stock).where(Stock.is_active.is_(True), Stock.market == 'TSEC')
    if codes:
        query = query.where(Stock.code.in_(codes))
    stocks = {row.code: row for row in session.scalars(query.order_by(Stock.code)) if listed_stock(row)}
    missing = sorted(set(codes) - set(stocks))
    if missing:
        raise ValidationError(f'無法確認為啟用的上市普通股，請檢查代碼與主檔。{"、".join(missing)}')
    if not stocks:
        raise ValidationError('尚無可用的上市普通股，請先同步股票主檔。')
    return stocks
