from uuid import uuid4
from datetime import timezone
from dataclasses import asdict
from copy import deepcopy

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError

from backend.db.models.backtest_job import BacktestJob
from backend.services.backtests.backtest_service import BacktestService, BacktestServiceError
from backend.services.backtests.backtest_experiment import content_version, json_value, replay_unavailable_reason
from backend.services.portfolio.simulation_cash import visible_study


class BacktestSubmissionConflict(BacktestServiceError):
    pass


def serialize_job(row: BacktestJob) -> dict:
    data = {key: getattr(row, key) for key in (
        'id', 'status', 'result_id', 'error_code', 'error_message', 'submission_key', 'source_job_id')}
    for key in ('created_at', 'started_at', 'finished_at'):
        value = getattr(row, key)
        data[key] = (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value).astimezone(timezone.utc) if value else None
    if row.experiment_json.get('source_candidate'):
        data['source_candidate'] = row.experiment_json['source_candidate']
    return {**data, 'request': row.experiment_json['request']}


class BacktestJobService:
    def __init__(self, session):
        self.session = session

    def _jobs(self, owner_id):
        return select(BacktestJob).where(
            BacktestJob.owner_id == owner_id,
            visible_study(self.session, BacktestJob.experiment_json['request']),
        )

    def _existing_submission(self, owner_id, submission_key, fingerprint):
        row = self.session.scalar(select(BacktestJob).where(
            BacktestJob.owner_id == owner_id, BacktestJob.submission_key == submission_key))
        if row is not None and (row.request_fingerprint != fingerprint or (
                not self.session.info.get('local_personal_mode') and row.experiment_json['request'].get('cash_source'))):
            raise BacktestSubmissionConflict('此提交識別已用於不同條件，請以新識別建立另一個實驗。')
        return row

    def submit(self, spec, submission_key=None, *, cash_confirmed=False):
        submission_key = submission_key or str(uuid4())
        request = {key: json_value(value) for key, value in asdict(spec).items()}
        # Keep pre-candidate submission identities valid after this additive change.
        if request.get('source_candidate_batch_id') is None:
            request.pop('source_candidate_batch_id', None)
        # Older clients identify only the account. A confirmed amount is part of
        # the submission, so reusing its key cannot retrieve a different budget.
        source = request.pop('cash_source', None)
        if source:
            request['cash_scope'] = source['scope']
            if not cash_confirmed:
                request.pop('initial_cash')
        fingerprint = content_version(request)
        existing = self._existing_submission(spec.user_id, submission_key, fingerprint)
        if existing is not None:
            return serialize_job(existing)
        snapshot = BacktestService(self.session).prepare_experiment(spec)
        return self._enqueue(spec.user_id, submission_key, fingerprint, snapshot)

    def retry(self, job_id, owner_id, submission_key=None):
        source = self.session.scalar(self._jobs(owner_id).where(BacktestJob.id == job_id))
        if source is None:
            raise BacktestServiceError('找不到可存取的回測任務。')
        submission_key = submission_key or str(uuid4())
        fingerprint = content_version({'retry_of': job_id})
        existing = self._existing_submission(owner_id, submission_key, fingerprint)
        if existing is not None:
            return serialize_job(existing)
        if source.status != 'failed':
            raise BacktestSubmissionConflict('只有失敗任務可重試；建立另一個研究請使用新的回測提交。')
        service = BacktestService(self.session)
        unavailable = replay_unavailable_reason(
            source.experiment_json, service.strategy_service.strategies, service.settings)
        if unavailable:
            raise BacktestSubmissionConflict(unavailable)
        return self._enqueue(owner_id, submission_key, fingerprint, deepcopy(source.experiment_json), source_job_id=job_id)

    def _enqueue(self, owner_id, submission_key, fingerprint, snapshot, source_job_id=None):
        # Release the market read transaction before persisting the immutable inputs.
        self.session.rollback()
        row = BacktestJob(id=str(uuid4()), owner_id=owner_id, status='queued', experiment_json=snapshot,
                          submission_key=submission_key, request_fingerprint=fingerprint, source_job_id=source_job_id)
        self.session.add(row)
        try:
            self.session.flush()
        except IntegrityError:
            self.session.rollback()
            existing = self._existing_submission(owner_id, submission_key, fingerprint)
            if existing is None:
                raise
            return serialize_job(existing)
        return serialize_job(row)

    def get(self, job_id, owner_id):
        row = self.session.scalar(self._jobs(owner_id).where(BacktestJob.id == job_id))
        if row is None:
            raise BacktestServiceError('找不到可存取的回測任務。')
        return serialize_job(row)

    def list(self, owner_id, limit=20, before_id=None):
        # SQLite stores server-default timestamps without fractional seconds;
        # datetime bind values include fractions. Compare normalized instants,
        # with UUID as tie-breaker, rather than their differing text formats.
        sort_time = (func.julianday(BacktestJob.created_at)
                     if self.session.get_bind().dialect.name == 'sqlite' else BacktestJob.created_at)
        statement = self._jobs(owner_id)
        if before_id:
            anchor = self.session.execute(statement.with_only_columns(sort_time, BacktestJob.id).where(
                BacktestJob.id == before_id))
            cursor = anchor.first()
            if cursor is None:
                raise BacktestServiceError('找不到可存取的回測任務。')
            statement = statement.where(or_(sort_time < cursor[0],
                and_(sort_time == cursor[0], BacktestJob.id < cursor[1])))
        rows = self.session.scalars(statement.order_by(sort_time.desc(), BacktestJob.id.desc()).limit(limit))
        return [serialize_job(row) for row in rows]
