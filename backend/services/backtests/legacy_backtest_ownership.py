"""Local operator recovery only; never infer ownership from the current admin."""
from datetime import datetime, timezone

from sqlalchemy import update

from backend.db.models.strategy import BacktestResult
from backend.db.repositories.user_repository import UserRepository


def assign_legacy_backtests(db, *, login: str, result_ids: list[int], evidence: str) -> None:
    """Assign explicitly verified legacy IDs atomically; caller commits the transaction."""
    ids = set(result_ids)
    if not ids or any(value <= 0 for value in ids) or not evidence.strip() or len(evidence) > 500:
        raise ValueError('Provide positive result IDs and a provenance note of 1-500 characters.')
    connection = db.connection()
    if connection.dialect.name == 'sqlite' and not connection.connection.driver_connection.in_transaction:
        # Python sqlite3's legacy mode does not begin on SELECT; a bare SAVEPOINT
        # would otherwise commit when released, before our caller commits.
        connection.exec_driver_sql('BEGIN IMMEDIATE')
    user = UserRepository(db).get_by_login(login)
    if user is None:
        raise ValueError('Member not found.')
    # A conditional write prevents reassignment even if another operator races us.
    # A savepoint also rolls back partial matches when any supplied ID is invalid.
    with db.begin_nested():
        assigned = list(db.scalars(
            update(BacktestResult)
            .where(BacktestResult.id.in_(ids), BacktestResult.owner_id.is_(None))
            .values(owner_id=user.id, ownership_evidence={
                'source': 'local_operator_verified', 'note': evidence.strip(),
                'assigned_at': datetime.now(timezone.utc).isoformat(),
            })
            .returning(BacktestResult.id)
        ))
        if set(assigned) != ids:
            raise ValueError('Every result must exist and have no owner; no assignments were applied.')
