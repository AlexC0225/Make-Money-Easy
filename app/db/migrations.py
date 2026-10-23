"""Ordered additive migrations for existing SQLite and PostgreSQL workspaces."""

from sqlalchemy import Column, DateTime, MetaData, String, Table, func, inspect, select


revision_table = Table(
    "schema_revisions", MetaData(),
    Column("revision", String(64), primary_key=True),
    Column("applied_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
)

# Revision contents are immutable once released. Append new revisions below.
REVISIONS = (
    ("0001_existing_automation_columns", "automation_configs", (
        ("position_sizing_mode", "VARCHAR(32) NOT NULL DEFAULT 'fixed_shares'"),
        ("cash_allocation_pct", "FLOAT NOT NULL DEFAULT 10.0"),
        ("max_open_positions", "INTEGER NOT NULL DEFAULT 20"),
    )),
    ("0002_daily_trading_status", "daily_prices", (("trading_status", "VARCHAR(32)"),)),
    ("0003_daily_source_fetched_at", "daily_prices", (("source_fetched_at", "TIMESTAMP WITH TIME ZONE"),)),
)


def upgrade_schema(engine, metadata) -> None:
    with engine.begin() as connection:
        # API and scheduler can start together; serialize schema creation/upgrades.
        if connection.dialect.name == "sqlite":
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        elif connection.dialect.name == "postgresql":
            connection.exec_driver_sql("SELECT pg_advisory_xact_lock(5066053)")
        revision_table.create(connection, checkfirst=True)
        applied = set(connection.scalars(select(revision_table.c.revision)))
        known = {revision for revision, _, _ in REVISIONS}
        if applied - known:
            raise RuntimeError("Database schema is newer than this application; use the matching application version.")
        metadata.create_all(bind=connection)
        for revision, table_name, additions in REVISIONS:
            if revision in applied:
                continue
            columns = {column["name"] for column in inspect(connection).get_columns(table_name)}
            for name, definition in additions:
                if name not in columns:
                    connection.exec_driver_sql(f"ALTER TABLE {table_name} ADD COLUMN {name} {definition}")
            connection.execute(revision_table.insert().values(revision=revision))
