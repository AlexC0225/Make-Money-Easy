from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.models.sync_job import SyncJob
from app.db.session import get_session_factory


@dataclass(slots=True)
class SyncProgressState:
    run_id: str
    job_name: str
    status: str
    total_codes: int
    completed_codes: int = 0
    synced_codes: int = 0
    synced_rows: int = 0
    skipped_codes: list[str] = field(default_factory=list)
    failed_codes: list[str] = field(default_factory=list)
    pending_codes: list[str] = field(default_factory=list)
    results: list[dict] = field(default_factory=list)
    current_code: str | None = None
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    finished_at: datetime | None = None
    error_message: str | None = None


class SyncProgressConflict(Exception):
    pass


class SyncProgressService:
    def __init__(self, executor_role: str = 'api'):
        self.executor_role = executor_role

    def recover_interrupted(self) -> int:
        with get_session_factory()() as db, db.begin():
            rows = list(db.scalars(select(SyncJob).where(
                SyncJob.status == 'running', SyncJob.executor_role == self.executor_role,
            ).with_for_update()))
            for row in rows:
                state = self._deserialize(row.progress)
                state.status = 'failed'
                state.finished_at = datetime.now(timezone.utc)
                state.current_code = None
                state.error_message = 'Sync process interrupted; completed stock results are retained. Start a new sync to continue.'
                row.status, row.progress = state.status, self._serialize(state)
            return len(rows)

    @staticmethod
    def _serialize(state: SyncProgressState) -> dict:
        data = asdict(state)
        for key in ('started_at', 'finished_at'):
            data[key] = data[key].isoformat() if data[key] else None
        return data

    @staticmethod
    def _deserialize(data: dict) -> SyncProgressState:
        data = dict(data)
        for key in ('started_at', 'finished_at'):
            data[key] = datetime.fromisoformat(data[key]) if data[key] else None
        return SyncProgressState(**data)

    @contextmanager
    def _edit(self, run_id: str):
        with get_session_factory()() as db, db.begin():
            row = db.scalar(select(SyncJob).where(SyncJob.run_id == run_id).with_for_update())
            state = self._deserialize(row.progress) if row else None
            yield state
            if row is not None:
                row.status = state.status
                row.progress = self._serialize(state)

    def start_run(self, run_id: str, job_name: str, total_codes: int) -> SyncProgressState:
        state = SyncProgressState(
            run_id=run_id,
            job_name=job_name,
            status="running",
            total_codes=total_codes,
        )
        try:
            with get_session_factory()() as db, db.begin():
                db.add(SyncJob(run_id=run_id, status=state.status, executor_role=self.executor_role, progress=self._serialize(state)))
        except IntegrityError as exc:
            if self.get_run(run_id) is not None:
                raise SyncProgressConflict('This sync identifier already exists. Use a new identifier.') from exc
            raise
        return state

    def set_total(self, run_id: str, total: int) -> None:
        with self._edit(run_id) as state:
            if state is not None:
                state.total_codes = total

    def list_runs(self, limit: int = 20, offset: int = 0) -> list[SyncProgressState]:
        with get_session_factory()() as db:
            rows = db.scalars(select(SyncJob).order_by(SyncJob.created_at.desc(), SyncJob.run_id.desc()).limit(limit).offset(offset))
            return [self._deserialize(row.progress) for row in rows]

    def set_current_code(self, run_id: str, code: str | None) -> SyncProgressState | None:
        with self._edit(run_id) as state:
            if state is None:
                return None
            state.current_code = code
            return state

    def mark_code_success(self, run_id: str, code: str | None, synced_rows: int = 0, pending_reason: str | None = None) -> SyncProgressState | None:
        with self._edit(run_id) as state:
            if state is None:
                return None
            state.current_code = code
            state.completed_codes += 1
            state.synced_codes += 1
            state.synced_rows += synced_rows
            if pending_reason and code:
                state.pending_codes.append(code)
            state.results.append({'code': code, 'status': 'pending' if pending_reason else 'applied', 'synced_rows': synced_rows, 'reason': pending_reason})
            return state

    def mark_code_skipped(self, run_id: str, code: str | None) -> SyncProgressState | None:
        with self._edit(run_id) as state:
            if state is None:
                return None
            state.current_code = code
            state.completed_codes += 1
            if code and code not in state.skipped_codes:
                state.skipped_codes.append(code)
            state.results.append({'code': code, 'status': 'skipped', 'synced_rows': 0, 'reason': 'Requested history already available.'})
            return state

    def mark_code_failure(self, run_id: str, code: str | None, error_message: str | None = None) -> SyncProgressState | None:
        with self._edit(run_id) as state:
            if state is None:
                return None
            state.current_code = code
            state.completed_codes += 1
            if code and code not in state.failed_codes:
                state.failed_codes.append(code)
            if error_message:
                state.error_message = error_message
            state.results.append({'code': code, 'status': 'failed', 'synced_rows': 0, 'reason': error_message})
            return state

    def complete_run(self, run_id: str) -> SyncProgressState | None:
        with self._edit(run_id) as state:
            if state is None:
                return None
            state.status = ('partial' if state.synced_codes or state.skipped_codes else 'failed') if state.failed_codes or state.pending_codes else 'completed'
            state.finished_at = datetime.now(timezone.utc)
            state.current_code = None
            return state

    def fail_run(self, run_id: str, error_message: str) -> SyncProgressState | None:
        with self._edit(run_id) as state:
            if state is None:
                return None
            state.status = "failed"
            state.error_message = error_message
            state.finished_at = datetime.now(timezone.utc)
            return state

    def skip_run(self, run_id: str, reason: str) -> SyncProgressState | None:
        with self._edit(run_id) as state:
            if state is not None:
                state.status = 'skipped'
                state.error_message = reason
                state.finished_at = datetime.now(timezone.utc)
            return state

    def get_run(self, run_id: str) -> SyncProgressState | None:
        with get_session_factory()() as db:
            row = db.get(SyncJob, run_id)
            return self._deserialize(row.progress) if row else None
