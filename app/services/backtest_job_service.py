from uuid import uuid4

from sqlalchemy import select

from app.db.models.backtest_job import BacktestJob
from app.services.backtest_service import BacktestService, BacktestServiceError


def serialize_job(row: BacktestJob) -> dict:
    return {**{key: getattr(row, key) for key in (
        'id', 'status', 'result_id', 'error_code', 'error_message',
        'created_at', 'started_at', 'finished_at')}, 'request': row.experiment_json['request']}


class BacktestJobService:
    def __init__(self, session):
        self.session = session

    def submit(self, spec):
        snapshot = BacktestService(self.session).prepare_experiment(spec)
        # Release the market read transaction before persisting the immutable inputs.
        self.session.rollback()
        row = BacktestJob(id=str(uuid4()), owner_id=spec.user_id, status='queued', experiment_json=snapshot)
        self.session.add(row)
        self.session.flush()
        return serialize_job(row)

    def get(self, job_id, owner_id):
        row = self.session.scalar(select(BacktestJob).where(
            BacktestJob.id == job_id, BacktestJob.owner_id == owner_id))
        if row is None:
            raise BacktestServiceError('找不到可存取的回測任務。')
        return serialize_job(row)

    def list(self, owner_id, limit=20):
        rows = self.session.scalars(select(BacktestJob).where(BacktestJob.owner_id == owner_id)
                                    .order_by(BacktestJob.created_at.desc(), BacktestJob.id.desc()).limit(limit))
        return [serialize_job(row) for row in rows]
