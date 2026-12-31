import json
from datetime import datetime

from backend.config import get_settings
from backend.jobs.run_automation import run_daily_workspace_automation_job
from backend.jobs.sync_workspace_data import run_close_sync_workspace_data_job
from backend.services.operations.job_logging_service import JobLoggingService
from tests.market.test_stocks import FakeTwStockClient
from tests.market.test_daily_data_readiness import market_clock
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from zoneinfo import ZoneInfo


def _read_daily_job_records(log_dir):
    log_files = sorted(log_dir.glob("jobs-*.log"))
    assert log_files
    return [json.loads(line) for line in log_files[0].read_text(encoding="utf-8").splitlines() if line.strip()]


def test_sync_workspace_job_writes_daily_log_when_skipped(client, tmp_path, monkeypatch):
    log_dir = tmp_path / "job-logs"
    monkeypatch.setenv("MME_JOB_LOG_DIR", str(log_dir))
    get_settings.cache_clear()
    monkeypatch.setattr("backend.jobs.sync_workspace_data.TradingCalendarService.is_trading_day", lambda self, target_date=None: False)
    monkeypatch.setattr("backend.services.market.daily_data_readiness.market_now",
                        lambda: datetime(2026, 10, 24, 10, tzinfo=ZoneInfo('Asia/Taipei')))
    def unexpected_source(*args, **kwargs):
        raise AssertionError('No market requests on a closed day')

    monkeypatch.setattr("backend.jobs.sync_workspace_data.MarketDataService.sync_history_batch", unexpected_source)

    result = run_close_sync_workspace_data_job()

    assert result["skipped"] is True
    progress = client.get(f"/api/v1/jobs/sync/progress/{result['run_id']}").json()
    assert progress['status'] == 'skipped' and progress['finished_at'] is not None
    assert progress['error_message'] == 'non_trading_day'
    records = _read_daily_job_records(log_dir)
    assert records[0]["job_name"] == "sync-workspace-close-data"
    assert records[0]["status"] == "RUNNING"
    assert records[0]["task_name"] == "Sync workspace close data"
    assert records[0]["completion"] == {"finished": False, "successful": False}
    assert records[1]["job_name"] == "sync-workspace-close-data"
    assert records[1]["status"] == "SKIPPED"
    assert records[1]["summary"] == "Task skipped: non_trading_day"
    assert records[1]["completion"] == {"finished": True, "successful": False}
    assert records[1]["payload"]["reason"] == "non_trading_day"
    assert {"label": "reason", "value": "non_trading_day"} in records[1]["updates"]
    get_settings.cache_clear()


def test_automation_job_writes_execution_status_details(client, tmp_path, monkeypatch, market_clock):
    log_dir = tmp_path / "job-logs"
    monkeypatch.setenv("MME_JOB_LOG_DIR", str(log_dir))
    get_settings.cache_clear()
    _, end = seed_trend_entry_history()
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)

    bootstrap_response = client.post(
        "/api/v1/portfolio/bootstrap",
        json={
            "username": "logger",
            "email": "logger@example.com",
            "initial_cash": 1_200_000,
            "available_cash": 1_000_000,
            "positions": [{'code': '2330', 'quantity': 1000, 'avg_cost': 200, 'market_price': 100}],
        },
    )
    assert bootstrap_response.status_code == 200
    user_id = bootstrap_response.json()["user_id"]

    config_response = client.get(f"/api/v1/strategies/automation/{user_id}")
    assert config_response.status_code == 200

    watchlist_response = client.post(
        "/api/v1/watchlist",
        json={"user_id": user_id, "code": "2330", "note": "daily-check"},
    )
    assert watchlist_response.status_code == 201

    monkeypatch.setattr("backend.jobs.run_automation.TwStockClient", FakeTwStockClient)

    result = run_daily_workspace_automation_job()

    assert result["skipped"] is False
    assert result["processed_users"] == 1
    assert len(result["execution_details"]) == 1
    assert result["execution_details"][0]["code"] == "2330"
    assert result["execution_details"][0]["execution"]["status"] == "SKIPPED"

    records = _read_daily_job_records(log_dir)
    assert records[0]["job_name"] == "run-daily-workspace-automation"
    assert records[0]["status"] == "RUNNING"
    assert records[0]["summary"] == "Task started."
    assert records[1]["job_name"] == "run-daily-workspace-automation"
    assert records[1]["status"] == "SUCCESS"
    assert records[1]["task_description"] == (
        "Evaluate automation rules and apply resulting trade actions to each workspace."
    )
    assert records[1]["completion"] == {"finished": True, "successful": True}
    assert records[1]["payload"]["execution_details"][0]["code"] == "2330"
    assert records[1]["payload"]["execution_details"][0]["execution"]["status"] == "SKIPPED"
    assert {"label": "processed_users", "value": result["processed_users"]} in records[1]["updates"]
    assert {"label": "applied_users", "value": result["applied_users"]} in records[1]["updates"]
    assert {
        "label": "execution_summary",
        "value": {"total": 1, "applied": 0, "skipped": 1, "failed": 0},
    } in records[1]["updates"]
    get_settings.cache_clear()


def test_job_logging_service_writes_clear_failure_details(tmp_path):
    logger = JobLoggingService(log_dir=str(tmp_path), timezone="Asia/Taipei")

    logger.log_event(
        job_name="sync-stock-universe",
        status="FAILED",
        event="failed",
        payload={"error": "upstream timeout"},
        occurred_at=datetime(2026, 3, 30, 15, 45, 12),
    )

    records = _read_daily_job_records(tmp_path)
    assert len(records) == 1
    assert records[0]["time"] == {
        "date": "2026-03-30",
        "time": "15:45:12",
        "timezone": "Asia/Taipei",
    }
    assert records[0]["task_name"] == "Sync stock universe"
    assert records[0]["summary"] == "Task failed: upstream timeout"
    assert records[0]["completion"] == {"finished": True, "successful": False}
    assert {"label": "error", "value": "upstream timeout"} in records[0]["updates"]
