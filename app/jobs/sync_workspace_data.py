from app.services import daily_data_readiness

from app.db.session import get_session_factory
from app.services.automation_service import AutomationService
from app.services.job_logging_service import JobLoggingService
from app.services.market_data_service import MarketDataService
from app.services.trading_calendar_service import TradingCalendarService
from app.services.twstock_client import TwStockClient


def run_close_sync_workspace_data_job() -> dict[str, object]:
    logger = JobLoggingService()
    job_name = "sync-workspace-close-data"
    logger.log_event(job_name=job_name, status="RUNNING", event="started")

    now = daily_data_readiness.market_now()
    if not TradingCalendarService().is_trading_day(now.date()):
        result = {
            "skipped": True,
            "reason": "non_trading_day",
            "year": now.year,
            "month": now.month,
            "codes": [],
            "synced_codes": 0,
            "synced_rows": 0,
            "skipped_codes": [],
            "failed_codes": [],
        }
        logger.log_event(job_name=job_name, status="SKIPPED", payload=result)
        return result

    session = get_session_factory()()
    try:
        twstock_client = TwStockClient()
        automation_service = AutomationService(session, twstock_client)
        codes = automation_service.resolve_daily_sync_codes()
        market_data_service = MarketDataService(session, twstock_client)
        target_date = daily_data_readiness.DailyDataReadiness().expected_date(now)
        _, synced_codes, synced_rows, skipped_codes, failed_codes = market_data_service.sync_history_batch(
            codes=codes,
            year=target_date.year,
            month=target_date.month,
        )
        result = {
            "skipped": False,
            'readiness': {code: state.model_dump(mode='json') for code, state in market_data_service.history_readiness.items()},
            'retry_codes': [code for code, state in market_data_service.history_readiness.items() if state.retryable],
            "year": target_date.year,
            "month": target_date.month,
            "codes": codes,
            "synced_codes": synced_codes,
            "synced_rows": synced_rows,
            "skipped_codes": skipped_codes,
            "failed_codes": failed_codes,
        }
        logger.log_event(job_name=job_name, status="PENDING" if result['retry_codes'] else "SUCCESS", payload=result)
        return result
    except Exception as exc:
        session.rollback()
        logger.log_event(
            job_name=job_name,
            status="FAILED",
            event="failed",
            payload={
                "year": now.year,
                "month": now.month,
                "error": str(exc),
            },
        )
        raise
    finally:
        session.close()
