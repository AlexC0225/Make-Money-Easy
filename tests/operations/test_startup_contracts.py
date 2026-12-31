from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from threading import Barrier
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import inspect, select, text

from backend.config import Settings
from backend.db.base import Base
from backend.db.migrations import REVISIONS, revision_table
from backend.db.session import create_db_and_tables, get_engine
from backend.jobs import scheduler
from tests.backtests.test_backtest_funds import run_trend_backtest
from tests.market.test_quote_freshness import market_clock, quote_source
from tests.trading.test_atomic_orders import prepare_buy


@pytest.mark.parametrize('shared,history,count', [(False, True, 10), (True, True, 7), (True, False, 5)])
def test_workspace_schedule_registration(monkeypatch, shared, history, count):
    settings = Settings(_env_file=None, shared_deployment=shared, local_personal_mode=True,
                        scheduler_timezone='Asia/Taipei', listed_history_enabled=history)
    monkeypatch.setattr(scheduler, 'get_settings', lambda: settings)
    tz = ZoneInfo('Asia/Taipei')
    start = datetime.now(tz)
    jobs = scheduler.build_scheduler().get_jobs()
    end = datetime.now(tz)
    by_id = {job.id: job for job in jobs}
    daily = {'archive-twse-research': (21, 30), 'sync-stock-universe': (6, 0),
             'sync-workspace-close-data': (14, 10), 'run-daily-workspace-automation': (9, 30)}
    intervals = {}
    if not shared:
        daily['daily-listed-selection'] = (21, 40)
        intervals.update({'track-taiwan-breakouts': (30, 30), 'refresh-us-monitor': (5, 15)})
    if history:
        intervals.update({'sync-listed-history': (10, 2), 'sync-otc-history': (20, 2)})
    assert len(jobs) == len(by_id) == count
    assert set(by_id) == set(daily) | set(intervals) | {'retry-workspace-close-data'}
    assert all(str(j.trigger.timezone) == 'Asia/Taipei' for j in jobs)
    midnight = datetime(2026, 10, 23, tzinfo=tz)
    for key, (hour, minute) in daily.items():
        trigger = by_id[key].trigger
        due = midnight.replace(hour=hour, minute=minute)
        assert trigger.get_next_fire_time(None, due - timedelta(seconds=1)) == due
        assert trigger.get_next_fire_time(None, due) == due
        assert trigger.get_next_fire_time(due, due) == due + timedelta(days=1)
    retry = by_id['retry-workspace-close-data'].trigger
    previous = None
    for hour in (7, 15, 16, 17, 18, 19, 20, 31):
        previous = retry.get_next_fire_time(previous, previous or midnight)
        assert previous == midnight + timedelta(hours=hour)
    for key, (delay, minutes) in intervals.items():
        job = by_id[key]
        assert start <= job.next_run_time - timedelta(seconds=delay) <= end
        assert job.trigger.interval == timedelta(minutes=minutes)


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_concurrent_upgrade_keeps_ledger_and_retires_only_once(client, market_clock, quote_source):
    request = prepare_buy(client, market_clock, quote_source)
    assert client.post('/api/v1/strategies/run', json=request).json()['execution']['status'] == 'APPLIED'
    saved = run_trend_backtest(client, date(2025, 10, 8), date(2025, 10, 9), initial_cash=200_000)
    config = f"/api/v1/strategies/automation/{request['user_id']}"
    version = client.get(config).json()['version']

    def ledger():
        rows = {}
        for path in ('portfolio', 'portfolio/trades', 'portfolio/positions', f"backtests/{saved['id']}"):
            response = client.get('/api/v1/' + path)
            assert response.status_code == 200
            rows[path] = response.json()
        return rows

    before = ledger()
    assert len(before['portfolio/trades']) == 1
    # Reproduce both the revision ledger and the missing tables of the 0033 fixture.
    new_tables = {'tpex_report_months', 'tpex_report_days', 'us_watch_items', 'opportunity_decisions'}
    with get_engine().begin() as db:
        if db.dialect.name == 'postgresql':
            assert db.scalar(text('SELECT current_schema()')).startswith('mme_test_')
        else:
            assert db.dialect.name == 'sqlite' and db.engine.url.database.endswith('test.db')
        Base.metadata.drop_all(db, tables=[Base.metadata.tables[name] for name in new_tables])
        assert new_tables.isdisjoint(inspect(db).get_table_names())
        db.execute(text("UPDATE automation_configs SET strategy_name='retired', enabled=TRUE WHERE user_id=:uid"),
                   {'uid': request['user_id']})
        db.execute(revision_table.delete().where(revision_table.c.revision >= '0034'))

    def boot():
        ready.wait(timeout=10)
        create_db_and_tables()

    for _ in range(2):
        ready = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            launches = [pool.submit(boot) for _ in range(2)]
            for launch in launches:
                launch.result(timeout=60)
        with get_engine().connect() as connection:
            revisions = sorted(connection.scalars(select(revision_table.c.revision)))
            assert new_tables.issubset(inspect(connection).get_table_names())
        assert revisions == sorted(key for key, _, _ in REVISIONS)
        assert '0038_opportunity_decisions' in revisions
        after = client.get(config).json()
        assert not after['enabled'] and after['strategy_name'] == 'retired'
        assert after['version'] == version + 1
        assert ledger() == before
