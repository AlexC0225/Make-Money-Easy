from backend.db.session import get_session_factory
from backend.db.repositories.user_repository import UserRepository
from backend.services.operations.job_logging_service import JobLoggingService
from backend.services.trading.automation_service import AutomationService
from backend.services.trading.automation_job_service import AutomationJobService
from backend.services.market.trading_calendar_service import TradingCalendarService
from backend.services.market.twstock_client import TwStockClient
from backend.services.market import daily_data_readiness
from backend.services.trading.execution_summary import execution_counts, execution_status


def _run_member(owner_id: int, executor_role: str) -> dict:
    with get_session_factory()() as session:
        jobs = AutomationJobService(session)
        job = jobs.start(owner_id, executor_role)
        try:
            if not TradingCalendarService().is_trading_day(daily_data_readiness.market_now().date()):
                return jobs.finish(job.id, processed=0, reason='non_trading_day')
            summary = AutomationService(session, TwStockClient()).run_daily_automation(
                user_id=owner_id, on_result=lambda detail: jobs.record(job.id, detail),
            )
            return jobs.finish(job.id, processed=summary.processed_users,
                               reason='no_enabled_plan' if not summary.processed_users else None)
        except Exception:
            session.rollback()
            return jobs.finish(job.id, processed=0, reason='execution_failed', failed=True)


def run_daily_workspace_automation_job(user_id: int | None = None, executor_role: str = 'scheduler') -> dict[str, object]:
    logger = JobLoggingService()
    job_name = 'run-daily-workspace-automation'
    logger.log_event(job_name=job_name, status='RUNNING', event='started')
    if user_id is not None:
        result = _run_member(user_id, executor_role)
    else:
        with get_session_factory()() as session:
            owners = [config.user_id for config in UserRepository(session).list_enabled_automation_configs()]
        attempts = [_run_member(owner_id, executor_role) for owner_id in owners]
        details = [detail for attempt in attempts for detail in attempt['execution_details']]
        counts = execution_counts(details)
        result = dict(run_ids=[attempt['run_id'] for attempt in attempts], counts=counts,
                      processed_users=sum(attempt['processed_users'] for attempt in attempts),
                      applied_users=sum(attempt['applied_users'] for attempt in attempts),
                      failed_users=sorted({owner for attempt in attempts for owner in attempt['failed_users']}),
                      execution_details=details, skipped=all(attempt['skipped'] for attempt in attempts),
                      status=execution_status(counts))
        if result['skipped']:
            result.update(status='skipped', reason=attempts[0]['reason'] if attempts else 'no_enabled_plan')
        elif any(attempt['status'] == 'failed' for attempt in attempts):
            result['status'] = 'partial' if counts['applied'] or counts['skipped'] else 'failed'
    logger.log_event(job_name=job_name, status='SUCCESS' if result['status'] == 'completed' else result['status'].upper(), payload=result)
    return result
