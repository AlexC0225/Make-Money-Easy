from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select

from backend.db.models.automation_job import AutomationJob
from backend.db.session import get_session_factory
from backend.services.trading.execution_summary import execution_counts, execution_status


def summarize_attempt(owner_id: int, details: list[dict], processed: int = 1) -> dict:
    counts = execution_counts(details)
    return dict(skipped=False, reason=None, processed_users=processed,
                applied_users=int(counts['applied'] > 0), failed_users=[owner_id] if counts['failed'] else [],
                execution_details=details, counts=counts, status=execution_status(counts))


def serialize_attempt(row: AutomationJob) -> dict:
    def utc(value):
        return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value
    return {**row.result, 'run_id': row.id, 'status': row.status,
            'started_at': utc(row.created_at), 'finished_at': utc(row.finished_at)}


class AutomationJobService:
    def __init__(self, session):
        self.session = session

    def start(self, owner_id: int, executor_role: str) -> AutomationJob:
        row = AutomationJob(id=str(uuid4()), owner_id=owner_id, executor_role=executor_role,
                            status='running', result=summarize_attempt(owner_id, [], processed=0))
        self.session.add(row)
        self.session.commit()
        return row

    def record(self, run_id: str, detail: dict) -> None:
        row = self.session.get(AutomationJob, run_id)
        row.result = summarize_attempt(row.owner_id, [*row.result['execution_details'], detail])
        # The detail and its ledger mutations become visible together.
        self.session.commit()

    def finish(self, run_id: str, *, processed: int, reason: str | None = None, failed: bool = False) -> dict:
        row = self.session.get(AutomationJob, run_id)
        result = summarize_attempt(row.owner_id, row.result['execution_details'], processed)
        if reason:
            result.update(reason=reason, skipped=not failed)
        if failed:
            result['failed_users'] = [row.owner_id]
        row.status = 'failed' if failed else 'skipped' if reason else result['status']
        row.result = {**result, 'status': row.status}
        row.finished_at = datetime.now(timezone.utc)
        self.session.commit()
        return serialize_attempt(row)

    def get(self, run_id: str, owner_id: int) -> dict | None:
        row = self.session.scalar(select(AutomationJob).where(AutomationJob.id == run_id, AutomationJob.owner_id == owner_id))
        return serialize_attempt(row) if row else None

    def list(self, owner_id: int, limit: int, offset: int) -> list[dict]:
        rows = self.session.scalars(select(AutomationJob).where(AutomationJob.owner_id == owner_id)
                                   .order_by(AutomationJob.created_at.desc(), AutomationJob.id.desc()).limit(limit).offset(offset))
        return [serialize_attempt(row) for row in rows]


def recover_automation_interrupted(executor_role: str) -> int:
    with get_session_factory()() as db, db.begin():
        rows = list(db.scalars(select(AutomationJob).where(
            AutomationJob.status == 'running', AutomationJob.executor_role == executor_role,
        ).with_for_update()))
        for row in rows:
            row.status = 'failed'
            row.finished_at = datetime.now(timezone.utc)
            row.result = {**row.result, 'status': 'failed', 'reason': 'execution_interrupted', 'skipped': False, 'failed_users': [row.owner_id]}
        return len(rows)
