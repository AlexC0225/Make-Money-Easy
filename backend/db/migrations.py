"""Ordered additive migrations for existing SQLite and PostgreSQL workspaces."""

from sqlalchemy import Column, DateTime, MetaData, String, Table, func, inspect, select, text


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
    ("0004_quote_provenance", "realtime_quotes", (("provenance_json", "JSON"),)),
    ("0005_order_quote_evidence", "orders", (("quote_evidence", "JSON"),)),
    ("0006_nullable_quote_time", "realtime_quotes", ()),
    ("0007_order_rejection", "orders", (
        ("rejection_code", "VARCHAR(64)"), ("rejection_reason", "VARCHAR(255)"),
    )),
    ("0008_position_assessment", "positions", (("last_assessment", "JSON"),)),
    ("0009_automation_version", "automation_configs", (("version", "INTEGER NOT NULL DEFAULT 1"),)),
    ("0010_verified_sessions", "auth_sessions", ()),
    ("0011_member_admin_role", "users", (("is_admin", "BOOLEAN NOT NULL DEFAULT FALSE"),)),
    ("0012_login_throttle", "users", (
        ("failed_login_count", "INTEGER NOT NULL DEFAULT 0"),
        ("login_locked_until", "TIMESTAMP WITH TIME ZONE"),
    )),
    ("0013_member_login_enabled", "users", (("login_enabled", "BOOLEAN NOT NULL DEFAULT FALSE"),)),
    ("0014_backtest_owner", "backtest_results", (
        ("owner_id", "INTEGER REFERENCES users(id)"), ("ownership_evidence", "JSON"),
    )),
    ("0015_signal_context", "strategy_runs", (
        ("scope", "VARCHAR(16)"), ("owner_id", "INTEGER REFERENCES users(id)"),
        ("portfolio_context", "JSON"),
        ("strategy_version", "VARCHAR(64)"), ("analysis_context", "VARCHAR(32)"),
        ("analysis_batch_id", "VARCHAR(64)"),
    )),
    ("0016_backtest_experiments", "backtest_results", (
        ("experiment_json", "JSON"), ("source_result_id", "INTEGER REFERENCES backtest_results(id)"),
    )),
    ("0017_backtest_jobs", "backtest_jobs", ()),
    ("0018_backtest_job_idempotency", "backtest_jobs", (
        ("submission_key", "VARCHAR(128)"), ("request_fingerprint", "VARCHAR(64)"),
        ("source_job_id", "VARCHAR(36) REFERENCES backtest_jobs(id)"),
    )),
    ("0019_sync_jobs", "sync_jobs", ()),
    ("0020_automation_jobs", "automation_jobs", ()),
    ("0021_candidate_batches", "candidate_batches", ()),
    ("0022_execution_identity", "strategy_runs", (
        ("execution_key", "VARCHAR(64)"), ("execution_attempt", "INTEGER"),
        ("retry_of_id", "INTEGER REFERENCES strategy_runs(id)"),
        ("replay_count", "INTEGER NOT NULL DEFAULT 0"),
    )),
    ("0023_automation_policies", "automation_configs", (
        ("execution_policy", "JSON"), ("allocation_policy", "JSON"),
    )),
    ("0024_position_entry_source", "positions", (
        ("entry_trade_id", "INTEGER REFERENCES trades(id)"),
    )),
    ("0025_minute_preflights", "minute_preflights", ()),
    ("0026_minute_sync_jobs", "minute_sync_jobs", ()),
    ("0027_minute_snapshots", "minute_snapshots", ()),
    ("0028_research_exclusions", "research_exclusions", ()),
    ("0029_strategy_validation_jobs", "strategy_validation_jobs", ()),
    ("0030_market_report_months", "market_report_months", ()),
    ("0031_market_report_days", "market_report_days", ()),
    ("0032_trade_decisions", "trade_decisions", ()),
    ("0033_candidate_price_slices", "candidate_price_slices", ()),
    ("0034_retire_previous_automation_rules", "automation_configs", ()),
    ("0035_tpex_report_months", "tpex_report_months", ()),
    ("0036_tpex_report_days", "tpex_report_days", ()),
    ("0037_us_watch_items", "us_watch_items", ()),
    ("0038_opportunity_decisions", "opportunity_decisions", ()),
)


def _allow_unknown_quote_time(connection) -> None:
    columns = inspect(connection).get_columns('realtime_quotes')
    if next(column for column in columns if column['name'] == 'quote_time')['nullable']:
        return
    if connection.dialect.name == 'postgresql':
        connection.exec_driver_sql('ALTER TABLE realtime_quotes ALTER COLUMN quote_time DROP NOT NULL')
        return
    if connection.dialect.name != 'sqlite':
        raise RuntimeError('Nullable quote timestamp migration requires SQLite or PostgreSQL.')
    # SQLite cannot drop NOT NULL in place. Rebuild this child table inside the
    # migration transaction, preserving all reflected columns, rows and indexes.
    reflected = MetaData()
    original = Table('realtime_quotes', reflected, autoload_with=connection)
    replacement = original.to_metadata(reflected, name='realtime_quotes_nullable')
    replacement.c.quote_time.nullable = True
    for index in replacement.indexes:
        index.name = f'migration_{index.name}'
    replacement.create(connection)
    connection.execute(replacement.insert().from_select(list(original.columns.keys()), select(original)))
    original.drop(connection)
    connection.exec_driver_sql('ALTER TABLE realtime_quotes_nullable RENAME TO realtime_quotes')
    for index in replacement.indexes:
        index.drop(connection)
    for index in original.indexes:
        index.create(connection)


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
            if revision == '0006_nullable_quote_time':
                _allow_unknown_quote_time(connection)
            columns = {column["name"] for column in inspect(connection).get_columns(table_name)}
            for name, definition in additions:
                if name not in columns:
                    connection.exec_driver_sql(f"ALTER TABLE {table_name} ADD COLUMN {name} {definition}")
            if revision == '0013_member_login_enabled':
                connection.execute(text("UPDATE users SET login_enabled=TRUE WHERE id=(SELECT MIN(id) FROM users) AND hashed_password LIKE :password_format"), {'password_format': 'scrypt_v1$%'})
            if revision == '0014_backtest_owner':
                connection.exec_driver_sql('CREATE INDEX IF NOT EXISTS ix_backtest_results_owner_id ON backtest_results (owner_id)')
            if revision == '0015_signal_context':
                connection.exec_driver_sql('CREATE INDEX IF NOT EXISTS ix_strategy_runs_owner_id ON strategy_runs (owner_id)')
            if revision == '0018_backtest_job_idempotency':
                connection.exec_driver_sql('CREATE UNIQUE INDEX IF NOT EXISTS uq_backtest_jobs_owner_submission ON backtest_jobs (owner_id, submission_key)')
            if revision == '0022_execution_identity':
                connection.exec_driver_sql('CREATE UNIQUE INDEX IF NOT EXISTS uq_strategy_execution_attempt ON strategy_runs (owner_id, execution_key, execution_attempt)')
            if revision == '0034_retire_previous_automation_rules':
                # Retire the plan, never replay an old instruction with a new rule.
                # Fills, originating strategy runs and research history stay intact.
                connection.execute(text("""
                    UPDATE automation_configs
                       SET enabled = FALSE, version = version + 1, updated_at = CURRENT_TIMESTAMP
                     WHERE enabled = TRUE AND strategy_name NOT IN
                           ('sma200_trend', 'donchian_20_10', 'momentum_12_1')
                """))
            connection.execute(revision_table.insert().values(revision=revision))
