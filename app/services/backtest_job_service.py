from uuid import uuid4
from datetime import timezone

from sqlalchemy import and_, func, or_, select

from app.db.models.backtest_job import BacktestJob
from app.services.backtest_service import BacktestService, BacktestServiceError


def serialize_job(row: BacktestJob) -> dict:
    data = {key: getattr(row, key) for key in (
        'id', 'status', 'result_id', 'error_code', 'error_message')}
    for key in ('created_at', 'started_at', 'finished_at'):
        value = getattr(row, key)
        data[key] = (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value).astimezone(timezone.utc) if value else None
    return {**data, 'request': row.experiment_json['request']}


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

    def list(self, owner_id, limit=20, before_id=None):
        # SQLite stores server-default timestamps without fractional seconds;
        # datetime bind values include fractions. Compare normalized instants,
        # with UUID as tie-breaker, rather than their differing text formats.
        sort_time = (func.julianday(BacktestJob.created_at)
                     if self.session.get_bind().dialect.name == 'sqlite' else BacktestJob.created_at)
        statement = select(BacktestJob).where(BacktestJob.owner_id == owner_id)
        if before_id:
            anchor = self.session.execute(select(sort_time, BacktestJob.id).where(
                BacktestJob.id == before_id, BacktestJob.owner_id == owner_id))
            cursor = anchor.first()
            if cursor is None:
                raise BacktestServiceError('找不到可存取的回測任務。')
            statement = statement.where(or_(sort_time < cursor[0],
                and_(sort_time == cursor[0], BacktestJob.id < cursor[1])))
        rows = self.session.scalars(statement.order_by(sort_time.desc(), BacktestJob.id.desc()).limit(limit))
        return [serialize_job(row) for row in rows]
