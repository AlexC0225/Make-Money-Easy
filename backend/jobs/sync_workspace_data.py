from uuid import uuid4

from backend.config import get_settings
from backend.services.market import daily_data_readiness
from backend.db.session import get_session_factory
from backend.services.trading.automation_service import AutomationService
from backend.services.operations.job_logging_service import JobLoggingService
from backend.services.market.listed_history import ListedHistoryService
from backend.services.market.market_data_service import MarketDataService
from backend.services.operations.sync_progress_service import SyncProgressService
from backend.services.market.trading_calendar_service import TradingCalendarService
from backend.services.market.twstock_client import TwStockClient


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
            target_date = daily_data_readiness.DailyDataReadiness().expected_date(now)
            listed = otc = None
            if get_settings().listed_history_enabled:
                history = ListedHistoryService(session, client)
                listed = history.sync_close(target_date)
                otc_history = ListedHistoryService(session, client, market='OTC')
                otc = otc_history.sync_close(target_date)
                codes = history.other_codes
            else:
                codes = AutomationService(session, client).resolve_daily_sync_codes()
            synced_codes, synced_rows, skipped_codes, failed_codes = 0, 0, [], []
            if codes or listed is None:
                _, synced_codes, synced_rows, skipped_codes, failed_codes = market.sync_history_batch(
                    codes=codes, year=target_date.year, month=target_date.month,
                )
            reports = [report for report in (listed, otc) if report and report.status != 'skipped']
            if listed:
                added = sum(report.synced_rows for report in reports)
                synced_codes += added
                synced_rows += added
                codes = list(dict.fromkeys([*history.listed, *otc_history.listed, *codes]))
            run_id = market.progress_run_id or (reports[0] if reports else listed).run_id
            idle = not reports and market.progress_run_id is None
            result = dict(run_id=run_id, skipped=idle,
                          listed_run_id=listed.run_id if listed else None,
                          otc_run_id=otc.run_id if otc else None,
                          otc_failed_dates=otc.failed_codes if otc else [],
                          otc_pending_dates=otc.pending_codes if otc else [],
                          failed_dates=listed.failed_codes if listed else [],
                          pending_dates=listed.pending_codes if listed else [],
                          readiness={code: state.model_dump(mode='json') for code, state in market.history_readiness.items()},
                          retry_codes=[code for code, state in market.history_readiness.items() if state.retryable],
                          year=target_date.year, month=target_date.month, codes=codes,
                          synced_codes=synced_codes, synced_rows=synced_rows,
                          skipped_codes=skipped_codes, failed_codes=failed_codes)
            states = {report.status for report in reports}
            if market.progress_run_id:
                states.add(progress.get_run(market.progress_run_id).status)
            if idle:
                result['reason'] = listed.error_message
                status = 'SKIPPED'
            else:
                status = 'SUCCESS' if states == {'completed'} else 'FAILED' if states == {'failed'} else 'PARTIAL'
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
