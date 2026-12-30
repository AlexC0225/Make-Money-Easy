"""Single-worker, single-attempt durable backtests. Run with --once for one job."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import logging
from contextlib import contextmanager
from threading import Event, Thread

from sqlalchemy import select, update

from backend.db.models.backtest_job import BacktestJob
from backend.db.models.user import User
from backend.db.session import create_db_and_tables, get_session_factory
from backend.jobs.strategy_validation import recover_validations, run_validation_once
from backend.services.backtests.backtest_service import BacktestReplayUnavailable, BacktestService, BacktestServiceError

logger = logging.getLogger(__name__)


def recover_interrupted():
    """Only call when the previous single worker has stopped."""
    with get_session_factory()() as db:
        recover_validations(db)
        db.execute(update(BacktestJob).where(BacktestJob.status == 'running').values(
            status='failed', error_code='worker_interrupted',
            error_message='執行程序中斷，本次任務未完成。', finished_at=datetime.now(timezone.utc)))
        db.commit()


@contextmanager
def running_worker():
    recover_interrupted()
    stop = Event()

    def consume(take_job):
        while not stop.is_set():
            try:
                if take_job():
                    continue
            except Exception:
                logger.exception('Backtest worker could not process queue')
            stop.wait(0.5)

    # Full-universe studies can take minutes. Keep the original queue responsive.
    workers = [
        Thread(target=consume, args=(_run_backtest_once,), name='backtest-worker', daemon=True),
        Thread(target=consume, args=(run_validation_once,), name='validation-worker', daemon=True),
    ]
    for worker in workers:
        worker.start()
    try:
        yield
    finally:
        stop.set()
        for worker in workers:
            worker.join()


def run_once():
    return _run_backtest_once() or run_validation_once()


def _run_backtest_once():
    factory = get_session_factory()
    with factory() as db:
        job_id = db.scalar(select(BacktestJob.id).where(BacktestJob.status == 'queued')
                           .order_by(BacktestJob.created_at, BacktestJob.id).limit(1))
        db.rollback()
        if job_id is None:
            return False
        claimed = db.execute(update(BacktestJob).where(BacktestJob.id == job_id, BacktestJob.status == 'queued')
                             .values(status='running', started_at=datetime.now(timezone.utc)))
        db.commit()
        if claimed.rowcount != 1:
            return False
    with factory() as db:
        try:
            row = db.get(BacktestJob, job_id)
            owner = db.get(User, row.owner_id)
            if owner is None or not owner.login_enabled:
                raise BacktestServiceError('成員已停用，任務未執行。')
            result = BacktestService(db).execute_experiment(deepcopy(row.experiment_json), owner_id=row.owner_id)
            row = db.get(BacktestJob, job_id)
            row.status, row.result_id = 'succeeded', result.id
            row.finished_at = datetime.now(timezone.utc)
            db.commit()
        except Exception as exc:
            db.rollback()
            row = db.get(BacktestJob, job_id)
            row.status = 'failed'
            row.error_code = 'snapshot_unavailable' if isinstance(exc, BacktestReplayUnavailable) else 'execution_failed'
            row.error_message = str(exc)[:255] if isinstance(exc, BacktestServiceError) else '回測執行失敗，請聯絡管理者檢查任務。'
            row.finished_at = datetime.now(timezone.utc)
            db.commit()
            logger.exception('Backtest job %s failed', job_id)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once', action='store_true', required=True)
    parser.add_argument('--recover-interrupted', action='store_true',
                        help='Mark abandoned running jobs failed; previous worker must be stopped.')
    args = parser.parse_args()
    create_db_and_tables()
    if args.recover_interrupted:
        recover_interrupted()
    run_once()


if __name__ == '__main__':
    main()
