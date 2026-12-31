from copy import deepcopy
from datetime import date

import pytest
from sqlalchemy import delete

from backend.db.models.market_data import DailyPrice
from backend.db.models.strategy import BacktestResult
from backend.db.session import get_session_factory
from backend.services.backtests.backtest_experiment import _data_version
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.backtests.test_backtest_preflight import request_payload
from tests.market.test_daily_data_readiness import market_clock


def split_history(*codes, missing_resume=False):
    seed_trend_entry_history(codes)
    with get_session_factory()() as db:
        db.execute(delete(DailyPrice).where(DailyPrice.trade_date.between(
            date(2025, 6, 11), date(2025, 6, 18 if missing_resume else 17))))
        db.commit()


def payload(start, end, codes='0050'):
    return {**request_payload(start, end, codes), 'strategy_name': 'donchian_20_10'}


@pytest.mark.parametrize('codes,start,missing_resume', [
    ('0050', '2025-06-10', False),       # The initial buy-and-hold allocation crosses the split.
    ('0050,2330', '2025-06-18', False),  # Only the indicator warmup crosses it.
    ('0050', '2025-06-10', True),        # A stale last price would be carried into the new unit.
])
def test_unverified_split_blocks_both_execution_paths(client, market_clock, codes, start, missing_resume):
    split_history(*codes.split(','), missing_resume=missing_resume)
    request = payload(start, '2025-06-18', codes)
    report = client.post('/api/v1/backtests/preflight', json=request).json()
    assert not report['can_run']
    etf, *others = report['stocks']
    assert etf['code'] == '0050' and etf['status'] == 'unavailable'
    assert 'unverified_split' in etf['reason_codes']
    assert all('unverified_split' not in row['reason_codes'] for row in others)
    for endpoint in ('/api/v1/backtests/run', '/api/v1/backtest-jobs'):
        response = client.post(endpoint, json=request)
        assert response.status_code == 400
        assert '2025-06-18' in response.text and '一拆四' in response.text
    assert client.get('/api/v1/backtests').json() == []
    assert client.get('/api/v1/backtest-jobs').json() == []


@pytest.mark.parametrize('start,end', [('2025-06-09', '2025-06-10'), ('2025-07-16', '2025-07-17')])
def test_split_outside_actual_inputs_does_not_block_0050(client, market_clock, start, end):
    split_history('0050')
    response = client.post('/api/v1/backtests/run', json=payload(start, end))
    assert response.status_code == 201, response.text
    study = response.json()
    assert study['rerun_available']
    if start == '2025-07-16':
        assert study['experiment']['market_summary']['0050']['first_date'] == '2025-06-18'
    assert client.post(f"/api/v1/backtests/{study['id']}/rerun").status_code == 201


def test_old_split_study_remains_readable_but_only_adjusted_data_can_replay(client, market_clock, monkeypatch):
    from backend.services.market import twse_splits

    split_history('0050')
    with monkeypatch.context() as previous_version:
        previous_version.setattr(twse_splits, 'unverified_split_reason', lambda *args, **kwargs: None)
        original = client.post('/api/v1/backtests/run', json=payload('2025-06-10', '2025-06-18')).json()

    path = f"/api/v1/backtests/{original['id']}"
    saved = client.get(path).json()
    assert saved['result'] == original['result']
    assert not saved['rerun_available'] and '一拆四' in saved['rerun_unavailable_reason']
    assert client.post(path + '/rerun').status_code == 409
    assert len(client.get('/api/v1/backtests').json()) == 1

    # A trusted snapshot can explicitly establish a consistent price basis.
    with get_session_factory()() as db:
        row = db.get(BacktestResult, original['id'])
        snapshot = deepcopy(row.experiment_json)
        snapshot['market']['0050']['adjustment'] = 'adjusted'
        snapshot['data_version'] = _data_version(snapshot['market'], snapshot['sessions'], snapshot['start_indices'])
        row.experiment_json = snapshot
        db.commit()
    assert client.post(path + '/rerun').status_code == 201
