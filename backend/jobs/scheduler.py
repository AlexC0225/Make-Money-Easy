from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from backend.config import get_settings
from backend.jobs.us_monitor import run_us_monitor
from backend.jobs.run_automation import run_daily_workspace_automation_job
from backend.jobs.sync_stocks import run_sync_stocks_job
from backend.jobs.sync_listed_history import run_listed_history_job, run_otc_history_job
from backend.jobs.sync_workspace_data import run_close_sync_workspace_data_job
from backend.services.evidence.research_archive import archive_reports
from backend.services.selection.forward_tracking import run_forward_tracking
from backend.services.selection.selection_engine import run_daily_selection


def build_scheduler() -> BackgroundScheduler:
    settings = get_settings()
    scheduler = BackgroundScheduler(timezone=settings.scheduler_timezone)

    scheduler.add_job(
        archive_reports,
        CronTrigger(hour=21, minute=30, timezone='Asia/Taipei'),
        id='archive-twse-research', replace_existing=True, max_instances=1,
        coalesce=True, misfire_grace_time=1800,
    )
    if settings.personal_access_enabled:
        scheduler.add_job(
            run_forward_tracking, 'interval', minutes=30,
            next_run_time=datetime.now(scheduler.timezone) + timedelta(seconds=30),
            id='track-taiwan-breakouts', replace_existing=True, max_instances=1,
            coalesce=True, misfire_grace_time=300,
        )
        scheduler.add_job(
            run_us_monitor, 'interval', minutes=15,
            next_run_time=datetime.now(scheduler.timezone) + timedelta(seconds=5),
            id='refresh-us-monitor', replace_existing=True, max_instances=1,
            coalesce=True, misfire_grace_time=300,
        )
        scheduler.add_job(
            run_daily_selection,
            CronTrigger(hour=21, minute=40, timezone='Asia/Taipei'),
            id='daily-listed-selection', replace_existing=True, max_instances=1,
            coalesce=True, misfire_grace_time=1800,
        )
    if settings.listed_history_enabled:
        for job, name, delay in (
            (run_listed_history_job, 'sync-listed-history', 10),
            (run_otc_history_job, 'sync-otc-history', 20),
        ):
            scheduler.add_job(
                job, 'interval', minutes=2,
                next_run_time=datetime.now(scheduler.timezone) + timedelta(seconds=delay),
                id=name, replace_existing=True, max_instances=1,
                coalesce=True, misfire_grace_time=60,
            )
    scheduler.add_job(
        run_sync_stocks_job,
        CronTrigger(hour=6, minute=0, timezone=settings.scheduler_timezone),
        id="sync-stock-universe",
        replace_existing=True,
    )
    scheduler.add_job(
        run_close_sync_workspace_data_job,
        CronTrigger(hour=14, minute=10, timezone=settings.scheduler_timezone),
        id="sync-workspace-close-data",
        replace_existing=True,
    )
    scheduler.add_job(
        run_daily_workspace_automation_job,
        CronTrigger(hour=9, minute=30, timezone=settings.scheduler_timezone),
        id="run-daily-workspace-automation",
        replace_existing=True,
    )
    scheduler.add_job(
        run_close_sync_workspace_data_job,
        CronTrigger(hour='7,15-20', minute=0, timezone=settings.scheduler_timezone),
        id='retry-workspace-close-data',
        replace_existing=True,
    )
    return scheduler


def describe_scheduler_jobs() -> list[dict[str, str]]:
    scheduler = build_scheduler()
    jobs = []
    for job in scheduler.get_jobs():
        next_run_time = getattr(job, 'next_run_time', None) or job.trigger.get_next_fire_time(
            None, datetime.now(scheduler.timezone))
        jobs.append(
            {
                "id": job.id,
                "next_run_time": next_run_time.isoformat() if next_run_time else "n/a",
            }
        )
    return jobs
