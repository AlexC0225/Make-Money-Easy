from uuid import uuid4

from app.services import daily_data_readiness
from app.db.session import get_session_factory
from app.services.automation_service import AutomationService
from app.services.job_logging_service import JobLoggingService
from app.services.market_data_service import MarketDataService
from app.services.sync_progress_service import SyncProgressService
from app.services.trading_calendar_service import TradingCalendarService
from app.services.twstock_client import TwStockClient


def run_close_sync_workspace_data_job() -> dict[str, object]:
    logger = JobLoggingService()
    job_name = 'sync-workspace-close-data'
    logger.log_event(job_name=job_name, status='RUNNING', event='started')
    now = daily_data_readiness.market_now()
    progress = SyncProgressService('scheduler')
    with get_session_factory()() as session:
        client = TwStockClient()
        market = MarketDataService(session, client, executor_role='scheduler')
        try:
            if not TradingCalendarService().is_trading_day(now.date()):
                run_id = str(uuid4())
                progress.start_run(run_id, job_name, 0)
                progress.skip_run(run_id, 'non_trading_day')
                result = dict(run_id=run_id, skipped=True, reason='non_trading_day', year=now.year, month=now.month,
                              codes=[], synced_codes=0, synced_rows=0, skipped_codes=[], failed_codes=[])
                logger.log_event(job_name=job_name, status='SKIPPED', payload=result)
                return result
            codes = AutomationService(session, client).resolve_daily_sync_codes()
            target_date = daily_data_readiness.DailyDataReadiness().expected_date(now)
            _, synced_codes, synced_rows, skipped_codes, failed_codes = market.sync_history_batch(
                codes=codes, year=target_date.year, month=target_date.month,
            )
            result = dict(run_id=market.progress_run_id, skipped=False,
                          readiness={code: state.model_dump(mode='json') for code, state in market.history_readiness.items()},
                          retry_codes=[code for code, state in market.history_readiness.items() if state.retryable],
                          year=target_date.year, month=target_date.month, codes=codes,
                          synced_codes=synced_codes, synced_rows=synced_rows,
                          skipped_codes=skipped_codes, failed_codes=failed_codes)
            state = progress.get_run(market.progress_run_id)
            status = 'SUCCESS' if state.status == 'completed' else state.status.upper()
            logger.log_event(job_name=job_name, status=status, payload=result)
            return result
        except Exception as exc:
            session.rollback()
            run_id = market.progress_run_id or str(uuid4())
            if market.progress_run_id is None:
                progress.start_run(run_id, job_name, 0)
            progress.fail_run(run_id, str(exc))
            logger.log_event(job_name=job_name, status='FAILED', event='failed',
                             payload={'run_id': run_id, 'year': now.year, 'month': now.month, 'error': str(exc)})
            raise
