from fastapi import APIRouter, Depends
from app.api.deps import require_member, require_trusted_request

from app.api.routes import backtest_jobs, backtests, jobs, market, members, minute_data, portfolio, stocks, strategies, users, watchlist

api_router = APIRouter(dependencies=[Depends(require_trusted_request)])
api_router.include_router(users.router)
api_router.include_router(members.router)
for router in (stocks.router, portfolio.router, strategies.router, backtests.router, backtest_jobs.router,
               jobs.router, market.router, watchlist.router, minute_data.router):
    api_router.include_router(router, dependencies=[Depends(require_member)])
