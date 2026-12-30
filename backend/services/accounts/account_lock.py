"""Hold the account's write boundary until the caller commits or rolls back."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.db.models.user import Account


def lock_account(session: Session, user_id: int) -> Account | None:
    connection = session.connection()
    if connection.dialect.name == 'sqlite':
        # sqlite3 legacy transaction mode does not BEGIN on SELECT. Acquire the
        # database write reservation before reading the balance or positions.
        if not connection.connection.driver_connection.in_transaction:
            connection.exec_driver_sql('BEGIN IMMEDIATE')
    return session.scalar(
        select(Account).where(Account.user_id == user_id).with_for_update()
        .execution_options(populate_existing=True)
    )
