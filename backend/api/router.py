from fastapi import APIRouter, Depends
from backend.api.deps import require_member, require_trusted_request
from backend.api.routes import desk, selection

from backend.api.routes import backtest_jobs, backtests, jobs, market, members, minute_data, portfolio, stocks, strategies, users, watchlist
from backend.api.routes import holding_plans, holding_research, personal_assets, strategy_validation, technicals, trade_journal, us_research

api_router = APIRouter(dependencies=[Depends(require_trusted_request)])
api_router.include_router(users.router)
api_router.include_router(members.router)
for router in (stocks.router, portfolio.router, strategies.router, backtests.router, backtest_jobs.router,
               jobs.router, market.router, watchlist.router, minute_data.router, strategy_validation.router,
               technicals.router, trade_journal.router, us_research.router, personal_assets.router, holding_plans.router,
               holding_research.router, selection.router, desk.router):
    api_router.include_router(router, dependencies=[Depends(require_member)])
