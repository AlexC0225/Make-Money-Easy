from datetime import timedelta

from backend.db.session import get_session_factory
from backend.services.market import daily_data_readiness
from backend.services.market.listed_history import ListedHistoryService
from backend.services.market.twstock_client import TwStockClient


def run_listed_history_job() -> dict:
    return _run_history_job('TSEC')


def run_otc_history_job() -> dict:
    return _run_history_job('OTC')


def _run_history_job(market: str) -> dict:
    """A bounded sweep covering five calendar years plus a warm-up buffer."""
    today = daily_data_readiness.market_now().date()
    # More than five calendar years including leap days, plus ~13 months
    # for the 253-session momentum window. No synthetic warm-up.
    start = today - timedelta(days=5 * 366 + 400)
    with get_session_factory()() as db:
        service = ListedHistoryService(db, TwStockClient(), market=market)
        state = service.sync_batch(start, today, background=True)
    return {
        'run_id': state.run_id if state else None,
        'status': state.status if state else 'idle',
        'start_date': start.isoformat(), 'end_date': today.isoformat(),
        'synced_rows': state.synced_rows if state else 0,
        'failed_dates': state.failed_codes if state else [],
    }
